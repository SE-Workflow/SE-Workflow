"""真实代码 Agent 使用的受控工作区。

工作区负责三件事：

1. 把文件访问限制在一次运行自己的目录内（路径解析后必须仍在根目录下）；
2. 为子 Agent 提供确定性的文件、搜索与命令工具；
3. 用 git 记录每个通过验收的任务 checkpoint，并给出本次任务改动的文件。

这不是操作系统级沙箱。Shell 命令仍以当前用户身份运行，因此额外做了
危险命令/联网安装拦截、超时、输出截断和环境变量脱敏。它适合本机可信
环境里的展示与开发，不应当用于执行不可信第三方代码。
"""

from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
import time
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

MAX_READ_CHARS = 60_000
MAX_WRITE_CHARS = 2_000_000
MAX_TOOL_OUTPUT_CHARS = 24_000
MAX_COMMAND_LENGTH = 8_000

IGNORED_DIRS = {
    ".git",
    ".venv",
    "venv",
    "env",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "dist",
    "build",
    ".idea",
    ".vscode",
}

_SECRET_ENV_MARKERS = (
    "API_KEY",
    "ACCESS_KEY",
    "SECRET",
    "TOKEN",
    "PASSWORD",
    "CREDENTIAL",
    "PRIVATE_KEY",
)


class WorkspaceError(ValueError):
    """工作区操作不合法（越界、二进制文件、危险命令等）。"""


def safe_path_segment(value: str) -> str:
    """把 plan_id / run_id 变成安全的单层目录名。"""
    raw = str(value or "").strip()
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", raw).strip("._-")
    return (cleaned or "run")[:120]


def _truncate(text: str, limit: int) -> tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    return text[:limit] + f"\n\n…（已截断，原始长度 {len(text)} 字符）", True


def _decode_output(raw: bytes) -> str:
    for encoding in ("utf-8", "utf-8-sig", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


_SCRIPT_TOKEN = r"(?:python(?:3|\.exe)?|py|node)\s+[\w./\\-]+\.(?:py|js|cjs|mjs)"
_SIMPLE_SCRIPT = _SCRIPT_TOKEN + r"(?:\s+[\w./\\:=+@%,-]+)*"
_INLINE_SCRIPT = re.compile(
    r"^\s*(?:python(?:3|\.exe)?|py|node)\s+(?:-[cE]|/c)\s+(?P<code>[\s\S]+?)\s*$",
    re.IGNORECASE,
)
_WINDOWS_PIPE_SUFFIX = re.compile(
    r"\s*(?:2>&1\s*)?\|\s*(?:tail|head|select-object|out-string|more)\b.*$",
    re.IGNORECASE,
)
_WINDOWS_PIPE_RETRY = re.compile(
    r"^\s*(?P<core>" + _SIMPLE_SCRIPT + r")\s*(?:2>&1\s*)?\|\s*"
    r"(?P<filter>tail|head|select-object|out-string|more)\b.*$",
    re.IGNORECASE,
)


def core_command(command: str) -> str:
    """Strip a read-only truncation pipe / 2>&1 suffix to get the core command."""
    return _WINDOWS_PIPE_SUFFIX.sub("", str(command or "")).strip()


def core_script(command: str) -> str:
    """Extract the interpreter + script path from a command string."""
    match = re.search(_SCRIPT_TOKEN, str(command or ""), re.IGNORECASE)
    return match.group(0).strip() if match else ""


def inline_code(command: str) -> str:
    """Extract the body of an inline `python -c` / `node -e` command."""
    match = _INLINE_SCRIPT.match(str(command or ""))
    return match.group("code").strip() if match else ""


def windows_pipe_retry(command: str) -> tuple[str, str] | None:
    """Recognize Unix/PowerShell truncation pipes rejected by Windows cmd.exe."""
    if platform.system() != "Windows":
        return None
    match = _WINDOWS_PIPE_RETRY.match(str(command or ""))
    if not match:
        return None
    return match.group("core").strip(), match.group("filter")


def windows_retry_commands(command: str) -> list[str]:
    """Recognize only simple script chains or truncation pipes, never split quoted code."""
    if platform.system() != "Windows":
        return []
    pipe = windows_pipe_retry(command)
    if pipe:
        return [pipe[0]]
    if ";" not in command:
        return []
    scripts = []
    for part in command.strip().rstrip(";").split(";"):
        part = part.strip()
        if scripts and re.fullmatch(r'echo "(?:EXIT=)?\$\?"', part):
            continue
        if not re.fullmatch(r"(?:python(?:3|\.exe)?|py|node) [\w./\\-]+\.(?:py|js|cjs|mjs)", part):
            return []
        scripts.append(part)
    return scripts


class AgentWorkspace:
    """一次运行内所有子 Agent 共享的工作区。"""

    def __init__(
        self,
        root: str | Path,
        *,
        allow_install: bool = False,
        command_timeout: float = 120.0,
        max_output_chars: int = MAX_TOOL_OUTPUT_CHARS,
        initialize_git: bool = True,
    ) -> None:
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.allow_install = bool(allow_install)
        self.command_timeout = float(command_timeout)
        self.max_output_chars = int(max_output_chars)
        self.git_available = shutil.which("git") is not None
        self.git_error = ""
        if initialize_git:
            self._initialize_git()

    # ------------------------------------------------------------------ 路径
    def resolve(self, relative: str | Path, *, allow_root: bool = False) -> Path:
        raw = Path(str(relative or ".").strip() or ".")
        if raw.is_absolute():
            raise WorkspaceError("文件工具只接受工作区内的相对路径。")
        candidate = (self.root / raw).resolve()
        try:
            inside = candidate == self.root or self.root in candidate.parents
        except ValueError:
            inside = False
        if not inside:
            raise WorkspaceError("路径越出工作区边界。")
        if candidate == self.root and not allow_root:
            raise WorkspaceError("该操作需要一个工作区内的文件路径。")
        relative_parts = candidate.relative_to(self.root).parts
        if any(part == ".git" for part in relative_parts):
            raise WorkspaceError("不允许直接访问 .git 目录。")
        if candidate.name == ".env" or candidate.name.startswith(".env.") and candidate.name != ".env.example":
            raise WorkspaceError("不允许读取或写入 .env 密钥文件。")
        return candidate

    @staticmethod
    def _relative(root: Path, path: Path) -> str:
        return path.relative_to(root).as_posix()

    @staticmethod
    def _ensure_text(content: str) -> None:
        if len(content) > MAX_WRITE_CHARS:
            raise WorkspaceError(
                f"写入内容过大（{len(content)} 字符，上限 {MAX_WRITE_CHARS}）。"
                "请拆分文件后分多次写入。"
            )

    # ------------------------------------------------------------------ 文件工具
    def list_files(self, path: str = ".", max_depth: int = 2, limit: int = 250) -> dict:
        base = self.resolve(path, allow_root=True)
        if not base.exists():
            return {"path": path, "entries": [], "note": "路径不存在"}
        if base.is_file():
            return {"path": self._relative(self.root, base), "entries": [self._relative(self.root, base)]}
        max_depth = max(1, min(int(max_depth or 2), 6))
        entries: list[str] = []
        base_depth = len(base.relative_to(self.root).parts)
        for current, dirs, files in os.walk(base):
            current_path = Path(current)
            depth = len(current_path.relative_to(self.root).parts) - base_depth
            dirs[:] = sorted(
                d for d in dirs if d not in IGNORED_DIRS and not d.startswith(".browser-")
            )
            if depth >= max_depth:
                dirs[:] = []
            for name in sorted(files):
                relative = self._relative(self.root, current_path / name)
                entries.append(relative)
                if len(entries) >= limit:
                    return {
                        "path": self._relative(self.root, base) or ".",
                        "entries": entries,
                        "truncated": True,
                    }
        return {"path": self._relative(self.root, base) or ".", "entries": entries}

    def read_file(
        self,
        path: str,
        start_line: int = 1,
        end_line: int | None = None,
        limit: int = MAX_READ_CHARS,
    ) -> dict:
        target = self.resolve(path)
        if not target.exists() or not target.is_file():
            raise WorkspaceError(f"文件不存在：{path}")
        raw = target.read_bytes()
        if b"\x00" in raw[:4096]:
            raise WorkspaceError(f"疑似二进制文件，不支持直接读取：{path}")
        text = _decode_output(raw)
        lines = text.splitlines()
        total_lines = len(lines)
        start = max(1, int(start_line or 1))
        end = int(end_line) if end_line is not None else total_lines
        end = max(start, min(end, total_lines))
        selected = lines[start - 1 : end]
        content = "\n".join(selected)
        content, truncated = _truncate(content, max(1000, int(limit)))
        return {
            "path": self._relative(self.root, target),
            "start_line": start,
            "end_line": end,
            "total_lines": total_lines,
            "content": content,
            "truncated": truncated,
        }

    def write_file(self, path: str, content: str) -> dict:
        if not isinstance(content, str):
            raise WorkspaceError("content 必须是字符串。")
        self._ensure_text(content)
        target = self.resolve(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        existed = target.exists()
        target.write_text(content, encoding="utf-8", newline="\n")
        return {
            "path": self._relative(self.root, target),
            "chars": len(content),
            "created": not existed,
        }

    def append_file(self, path: str, content: str) -> dict:
        """在文件末尾追加文本；用于长文档/长代码分段写入，避免单次输出过长。"""
        if not isinstance(content, str):
            raise WorkspaceError("content 必须是字符串。")
        self._ensure_text(content)
        target = self.resolve(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        existed = target.exists()
        current = target.read_text(encoding="utf-8") if existed else ""
        if len(current) + len(content) > MAX_WRITE_CHARS:
            raise WorkspaceError(
                f"追加后文件过大（上限 {MAX_WRITE_CHARS} 字符）。请拆分为多个文件。"
            )
        with target.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
        return {
            "path": self._relative(self.root, target),
            "chars": len(content),
            "created": not existed,
        }

    def edit_file(
        self,
        path: str,
        old_text: str,
        new_text: str,
        replace_all: bool = False,
    ) -> dict:
        target = self.resolve(path)
        if not target.exists() or not target.is_file():
            raise WorkspaceError(f"文件不存在：{path}")
        if not isinstance(old_text, str) or not old_text:
            raise WorkspaceError("old_text 不能为空。")
        if not isinstance(new_text, str):
            raise WorkspaceError("new_text 必须是字符串。")
        text = target.read_text(encoding="utf-8")
        count = text.count(old_text)
        if count == 0:
            raise WorkspaceError("未找到 old_text；请先 read_file 确认原文。")
        if count > 1 and not replace_all:
            raise WorkspaceError(
                f"old_text 出现 {count} 次；请提供更精确的片段，或设置 replace_all=true。"
            )
        self._ensure_text(text)
        updated = text.replace(old_text, new_text) if replace_all else text.replace(old_text, new_text, 1)
        if len(updated) > MAX_WRITE_CHARS:
            raise WorkspaceError(f"修改后文件过大（{len(updated)} 字符）。")
        target.write_text(updated, encoding="utf-8", newline="\n")
        return {
            "path": self._relative(self.root, target),
            "replaced": count if replace_all else 1,
        }

    def search_files(
        self,
        pattern: str,
        path: str = ".",
        file_glob: str = "*",
        limit: int = 120,
    ) -> dict:
        base = self.resolve(path, allow_root=True)
        if not pattern:
            raise WorkspaceError("pattern 不能为空。")
        try:
            regex = re.compile(pattern, re.IGNORECASE)
        except re.error:
            regex = re.compile(re.escape(pattern), re.IGNORECASE)
        matches: list[dict] = []
        if base.is_file():
            files: Iterable[Path] = [base]
        else:
            files = []
            for current, dirs, names in os.walk(base):
                dirs[:] = sorted(d for d in dirs if d not in IGNORED_DIRS)
                for name in sorted(names):
                    files.append(Path(current) / name)
        for file_path in files:
            try:
                if not file_path.match(file_glob or "*"):
                    continue
                if file_path.stat().st_size > 2_000_000:
                    continue
                raw = file_path.read_bytes()
                if b"\x00" in raw[:4096]:
                    continue
                text = _decode_output(raw)
            except OSError:
                continue
            for number, line in enumerate(text.splitlines(), start=1):
                if regex.search(line):
                    matches.append(
                        {
                            "path": self._relative(self.root, file_path),
                            "line": number,
                            "text": line.strip()[:400],
                        }
                    )
                    if len(matches) >= limit:
                        return {"pattern": pattern, "matches": matches, "truncated": True}
        return {"pattern": pattern, "matches": matches}

    # ------------------------------------------------------------------ 命令
    def _sanitized_env(self) -> dict[str, str]:
        env = {
            key: value
            for key, value in os.environ.items()
            if not any(marker in key.upper() for marker in _SECRET_ENV_MARKERS)
        }
        # 不把平台自己的模型配置交给生成项目里的命令。
        for key in list(env):
            upper = key.upper()
            if upper.startswith(("LLM_", "CODING_", "MODEL_", "EXECUTION_", "OPENAI_")):
                env.pop(key, None)
        env.setdefault("PYTHONIOENCODING", "utf-8")
        env.setdefault("PYTHONUTF8", "1")
        env.setdefault("PIP_DISABLE_PIP_VERSION_CHECK", "1")
        return env

    @staticmethod
    def _dangerous_reason(command: str, *, allow_install: bool) -> str:
        lowered = command.lower().strip()
        if len(command) > MAX_COMMAND_LENGTH:
            return "命令过长。"
        if not lowered:
            return "命令为空。"
        hard_blocks = (
            r"\bformat(?:\.com)?\b",
            r"\bshutdown\b",
            r"\brestart-computer\b",
            r"\bstop-computer\b",
            r"\breg(?:\.exe)?\s+delete\b",
            r"\bbcdedit\b",
            r"\bdiskpart\b",
            r"\bmkfs(?:\.\w+)?\b",
            r"\b(?:rm|del|erase)\b[^\n]*(?:/|\\\\)(?:\s|$)",
            r"\bgit\s+push\b",
            r"\b(?:curl|wget)\b",
            r"\binvoke-webrequest\b",
            r"\biwr\b",
            r"\bgit\s+(?:clone|fetch|pull)\b",
            r"\bnet\s+user\b",
            r"\bicacls\b",
            r"\btakeown\b",
            r"\brm\s+(?:-[a-z]+\s+)*(?:\.|\*)(?:\s|$)",
            r"\bgit\s+(?:reset\s+--hard|clean\s+-[a-z]*f)",
            r"\bremove-item\b[^\n]*(?:-recurse|-r)[^\n]*(?:\.|\*)(?:\s|$)",
        )
        for pattern in hard_blocks:
            if re.search(pattern, lowered):
                return "检测到危险或需要联网的命令，已拦截。"
        traversal = re.search(r"(?<![A-Za-z0-9_.])\.\.(?![A-Za-z0-9_.])", command)
        if traversal:
            return "命令不能使用 .. 跳出工作区。"
        if re.search(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/]", command):
            return "命令不能引用工作区之外的绝对路径。"
        if not allow_install:
            install = re.search(
                r"\b(?:pip3?|pipx|npm|pnpm|yarn|apt-get|apt|choco|winget|brew|uv)\b[^\n]*"
                r"\b(?:install|add)\b",
                lowered,
            )
            if install or re.search(r"\bpython(?:\.exe)?\s+-m\s+pip\s+install\b", lowered):
                return "当前未开启依赖安装（AGENT_ALLOW_INSTALL=false），已拦截该命令。"
        return ""

    def run_command(self, command: str, timeout: float | None = None) -> dict:
        if not isinstance(command, str):
            raise WorkspaceError("command 必须是字符串。")
        reason = self._dangerous_reason(command, allow_install=self.allow_install)
        if reason:
            raise WorkspaceError(reason)
        retry = windows_retry_commands(command)
        if retry:
            pipe = windows_pipe_retry(command)
            if pipe:
                message = (
                    f"Windows cmd.exe 不支持 '{pipe[1]}' 截断管道，未执行。"
                    f"请直接运行核心命令并保留原 acceptance_ids：{pipe[0]}"
                )
            else:
                message = (
                    "Windows cmd.exe 不支持用分号串联命令。未执行，"
                    "请逐条调用 run_command，保留原验收 ID。"
                )
            return {
                "ok": False, "command": command, "exit_code": None, "timed_out": False,
                "error": message,
                "retry_commands": retry,
            }
        limit = float(timeout or self.command_timeout)
        limit = max(1.0, min(limit, 1800.0))
        started = time.perf_counter()
        # Windows 上 cmd 子进程可继承 stdout 管道，单杀 cmd 后读取仍会无限等待。
        # 用临时文件收集输出，超时只终止本次命令的进程树。
        with tempfile.TemporaryFile() as capture:
            process = subprocess.Popen(
                command, cwd=str(self.root), shell=True, stdout=capture,
                stderr=subprocess.STDOUT, env=self._sanitized_env(),
            )
            try:
                exit_code = process.wait(timeout=limit)
                timed_out = False
            except subprocess.TimeoutExpired:
                if os.name == "nt" and process.poll() is None:
                    try:
                        subprocess.run(
                            [str(Path(os.environ["SystemRoot"]) / "System32/taskkill.exe"),
                             "/PID", str(process.pid), "/T", "/F"],
                            capture_output=True, timeout=5, creationflags=subprocess.CREATE_NO_WINDOW,
                        )
                    except (OSError, subprocess.TimeoutExpired):
                        pass
                if process.poll() is None:
                    process.kill()
                process.wait(timeout=5)
                exit_code, timed_out = -1, True
            capture.seek(0)
            output = _decode_output(capture.read() or b"")
        if timed_out:
            output += f"\n命令超过 {limit:g} 秒被终止。"
        output, truncated = _truncate(output, self.max_output_chars)
        return {
            "command": command,
            "exit_code": exit_code,
            "output": output,
            "timed_out": timed_out,
            "truncated": truncated,
            "duration_ms": int((time.perf_counter() - started) * 1000),
        }

    # ------------------------------------------------------------------ git checkpoint
    def _git(self, *args: str, check: bool = False) -> subprocess.CompletedProcess:
        if not self.git_available:
            raise WorkspaceError("当前环境没有 git，无法创建 checkpoint。")
        return subprocess.run(
            ["git", *args],
            cwd=str(self.root),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=check,
        )

    def _initialize_git(self) -> None:
        if not self.git_available:
            self.git_error = "当前环境没有 git，任务通过后无法创建 checkpoint。"
            return
        try:
            if (self.root / ".git").exists():
                # 重新打开工作区时不能把未验收的文件变成新基线。
                return
            if self._git("init", "-q").returncode:
                self.git_error = "工作区 git 初始化失败。"
                return
            with (self.root / ".git/info/exclude").open("a", encoding="utf-8") as f:
                f.write("\n__pycache__/\n.pytest_cache/\n*.py[co]\n")
            self._git("config", "user.email", "agents@se-workflow.local")
            self._git("config", "user.name", "SE Workflow Agents")
            self._git("add", "-A")
            staged = self._git("diff", "--cached", "--quiet")
            if staged.returncode != 0:
                self._git("commit", "-q", "-m", "run: 初始工作区")
            else:
                # 空仓库需要一个 HEAD，后续 diff/checkpoint 才有基线。
                self._git("commit", "--allow-empty", "-q", "-m", "run: 初始工作区")
        except (OSError, WorkspaceError) as exc:
            self.git_error = f"git 初始化失败：{exc}"

    def changed_files(self) -> list[str]:
        if not self.git_available:
            return []
        # 只读列出相对 HEAD 的修改和未跟踪文件，验收通过后才暂存。
        tracked = self._git("diff", "HEAD", "--name-only", "-z", "--diff-filter=ACMR")
        new = self._git("ls-files", "-z", "--others", "--exclude-standard")
        return sorted({path for result in (tracked, new) if not result.returncode
                       for path in result.stdout.split("\0") if path})

    def commit(self, message: str) -> dict:
        if not self.git_available:
            return {"ok": False, "error": "当前环境没有 git"}
        if not message:
            message = "task: checkpoint"
        message = " ".join(message.split())[:200]
        try:
            self._git("add", "-A")
            staged = self._git("diff", "--cached", "--quiet")
            if staged.returncode == 0:
                head = self._git("rev-parse", "--short", "HEAD")
                return {"ok": True, "commit": head.stdout.strip(), "changed": False}
            commit = self._git("commit", "-q", "-m", message)
            if commit.returncode != 0:
                return {
                    "ok": False,
                    "error": _truncate(commit.stdout.strip(), 1000)[0],
                }
            head = self._git("rev-parse", "--short", "HEAD")
            return {"ok": True, "commit": head.stdout.strip(), "changed": True}
        except OSError as exc:
            return {"ok": False, "error": f"git checkpoint 失败：{exc}"}

    def matches_checkpoints(self, checkpoints: set[str]) -> bool:
        """Allow unfinished untracked files, never silently reuse changed tracked outputs."""
        if not self.git_available or self.head() not in checkpoints:
            return False
        if self._git("diff", "--quiet", "HEAD", "--").returncode != 0:
            return False
        return all(
            re.fullmatch(r"[0-9a-f]{4,64}", commit)
            and self._git("merge-base", "--is-ancestor", commit, "HEAD").returncode == 0
            for commit in checkpoints
        )

    def head(self) -> str:
        if not self.git_available:
            return ""
        result = self._git("rev-parse", "--short", "HEAD")
        return result.stdout.strip() if result.returncode == 0 else ""

    # ------------------------------------------------------------------ 产物
    def iter_files(self) -> Iterable[Path]:
        for current, dirs, names in os.walk(self.root):
            dirs[:] = sorted(d for d in dirs if d not in IGNORED_DIRS)
            for name in sorted(names):
                yield Path(current) / name

    def artifact_list(self) -> list[str]:
        return [self._relative(self.root, path) for path in self.iter_files()]

    def snapshot_meta(self) -> dict:
        return {
            "root": str(self.root),
            "head": self.head(),
            "git_available": self.git_available,
            "git_error": self.git_error,
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }


def workspace_for_run(root: str | Path, plan_id: str, run_id: str) -> Path:
    """返回并创建本次运行独立的工作区目录。"""
    base = Path(root).expanduser().resolve()
    target = base / safe_path_segment(plan_id) / safe_path_segment(run_id)
    target.mkdir(parents=True, exist_ok=True)
    return target


def normalize_artifact_path(root: str | Path, artifact: str) -> Path:
    """把执行结果中展示的相对路径限制在运行工作区内。"""
    base = Path(root).expanduser().resolve()
    candidate = (base / artifact).resolve()
    if candidate != base and base not in candidate.parents:
        raise WorkspaceError("产物路径越出工作区边界。")
    return candidate


def iter_run_artifacts(root: Path) -> Iterable[Path]:
    """列出可供测试模块下载的普通产物文件。"""
    ignored = IGNORED_DIRS - {"build", "dist"}

    def is_local(path: Path) -> bool:
        try:
            return path.resolve() == path
        except (OSError, RuntimeError):
            return False

    for current, dirs, names in os.walk(root):
        parent = Path(current)
        dirs[:] = sorted(
            name for name in dirs if name not in ignored and is_local(parent / name)
        )
        for name in sorted(names):
            if name == ".env" or (name.startswith(".env.") and name != ".env.example"):
                continue
            path = parent / name
            if is_local(path) and path.is_file():
                yield path


def zip_workspace(root: str | Path, buffer: Any, *, files: Iterable[Path] | None = None) -> None:
    """把工作区打包进一个 zip 文件对象（不含 .git 与缓存目录）。"""
    import zipfile

    base = Path(root).expanduser().resolve()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        if files is not None:
            for path in files:
                archive.write(path, path.relative_to(base).as_posix())
            return
        for current, dirs, names in os.walk(base):
            dirs[:] = sorted(d for d in dirs if d not in IGNORED_DIRS)
            for name in sorted(names):
                path = Path(current) / name
                archive.write(path, path.relative_to(base).as_posix())
