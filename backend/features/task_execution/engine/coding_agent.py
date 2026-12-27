"""内置编码子 Agent 与独立验收 Agent。

这里不调用任何外部代码 Agent 进程：每个任务由平台自己的 LLM 客户端驱动
一个受控工具循环，直接在工作区内读写文件、执行命令和测试。

两种工具协议：
- native：使用 OpenAI 兼容接口的 ``tools`` / ``tool_calls``；
- json：兼容不支持函数调用的模型，要求模型每轮返回一个 JSON 工具动作。

默认先尝试 native，首次调用被模型服务以“不支持 tools/function”拒绝时，
自动切换为 JSON 协议重开本任务会话。
"""

from __future__ import annotations

import json
from contextlib import nullcontext
import platform
import re
import shlex
import time
from difflib import SequenceMatcher
from dataclasses import dataclass, field
from typing import Any, Callable

from backend.shared.config import AGENTS
from .agent_workspace import (
    AgentWorkspace,
    WorkspaceError,
    core_command,
    core_script,
    inline_code,
    windows_retry_commands,
)
from backend.shared.engine.llm_client import ChatResult, LLMClient, LLMError


class AgentError(RuntimeError):
    """子 Agent 运行失败。"""


class AgentConfigError(AgentError):
    """执行配置不足（例如没有编码模型 Key）。"""


class AgentCancelled(AgentError):
    """用户停止了本次执行。"""


class AgentLoopError(AgentError):
    """模型反复提交完全相同的工具调用，已中止本次尝试。"""


def split_acceptance(acceptance: str) -> list[str]:
    items = [
        item.strip(" -•\t")
        for item in re.split(r"[；;。\n]+", str(acceptance or ""))
        if item.strip(" -•\t")
    ]
    return items


def _truncate(text: str, limit: int = 4000) -> str:
    text = str(text or "")
    if len(text) <= limit:
        return text
    return text[:limit] + f"…（截断，原长 {len(text)}）"


def _preview(value: Any, limit: int = 500) -> str:
    if isinstance(value, str):
        return _truncate(value, limit)
    try:
        return _truncate(json.dumps(value, ensure_ascii=False), limit)
    except (TypeError, ValueError):
        return _truncate(str(value), limit)


def _redact_text(text: str, secrets: list[str]) -> str:
    for secret in secrets:
        if secret and len(secret) >= 6:
            text = text.replace(secret, "***")
    return text


def redact_value(value: Any, secrets: list[str]) -> Any:
    if not secrets:
        return value
    if isinstance(value, str):
        return _redact_text(value, secrets)
    if isinstance(value, dict):
        return {key: redact_value(item, secrets) for key, item in value.items()}
    if isinstance(value, list):
        return [redact_value(item, secrets) for item in value]
    return value


def extract_json_object(text: str) -> dict | None:
    """从模型回复中提取一个 JSON 对象（兼容代码块与前后说明）。"""
    if not isinstance(text, str) or not text.strip():
        return None
    candidates = [text.strip()]
    for block in re.findall(r"```(?:json)?\s*(.*?)```", text, re.S | re.I):
        candidates.append(block.strip())
    for candidate in candidates:
        try:
            value = json.loads(candidate)
            if isinstance(value, dict):
                return value
        except ValueError:
            pass
        start = candidate.find("{")
        while start >= 0:
            try:
                value, _end = json.JSONDecoder().raw_decode(candidate[start:])
                if isinstance(value, dict):
                    return value
            except ValueError:
                pass
            start = candidate.find("{", start + 1)
    return None


_ENV_PREFIX_RE = re.compile(r"^(?:[A-Za-z_][A-Za-z0-9_]*=\S+\s+)+")
_PYTEST_PREFIX_RE = re.compile(r"^(?:python3?\s+-m\s+)?pytest\b")
_RUNNER_PREFIX_RE = re.compile(
    r"^(?:python3?\s+-m\s+pytest\s+|pytest\s+|python3?\s+-c\s+|node\s+-e\s+)"
)


def _extract_pytest_targets(command: str) -> tuple[str, ...]:
    try:
        tokens = shlex.split(command)
    except ValueError:
        tokens = command.split()
    targets: list[str] = []
    idx = 0
    while idx < len(tokens):
        tok = tokens[idx]
        if tok in {"-k", "-m"} and idx + 1 < len(tokens):
            targets.append(f"{tok}:{tokens[idx + 1]}")
            idx += 2
            continue
        if (tok.startswith("-k") or tok.startswith("-m")) and len(tok) > 2:
            targets.append(tok)
        elif ".py" in tok or "::" in tok:
            targets.append(tok)
        idx += 1
    return tuple(targets)


def _commands_are_similar(previous: str, current: str) -> bool:
    prev_norm = " ".join(previous.strip().split())
    curr_norm = " ".join(current.strip().split())
    if not prev_norm or not curr_norm:
        return False
    if prev_norm == curr_norm:
        return True
    prev_env = _ENV_PREFIX_RE.match(prev_norm)
    curr_env = _ENV_PREFIX_RE.match(curr_norm)
    if (prev_env.group(0) if prev_env else "") != (curr_env.group(0) if curr_env else ""):
        return False
    prev_body = prev_norm[prev_env.end():] if prev_env else prev_norm
    curr_body = curr_norm[curr_env.end():] if curr_env else curr_norm
    if _PYTEST_PREFIX_RE.match(prev_body) and _PYTEST_PREFIX_RE.match(curr_body):
        prev_targets = _extract_pytest_targets(prev_body)
        curr_targets = _extract_pytest_targets(curr_body)
        if prev_targets and curr_targets and prev_targets != curr_targets:
            return False
    prev_runner = _RUNNER_PREFIX_RE.match(prev_body)
    curr_runner = _RUNNER_PREFIX_RE.match(curr_body)
    if prev_runner and curr_runner and prev_runner.group(0) == curr_runner.group(0):
        prev_body = prev_body[prev_runner.end():]
        curr_body = curr_body[curr_runner.end():]
    limit = min(len(prev_body), len(curr_body))
    if limit < 30:
        return False
    common = 0
    while common < limit and prev_body[common] == curr_body[common]:
        common += 1
    return common / limit >= 0.85


def _tool_schema(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required,
                "additionalProperties": False,
            },
        },
    }


_ID_REFERENCE = re.compile(r"\b(?:N?FR-\d+|DES-\d+|IDEA-\d+|IA-\d+|DEC-\d+)\b")


def _task_refs(task: dict) -> set[str]:
    """Collect linked IDs plus IDs mentioned in the task's own text."""
    refs = {
        str(item)
        for item in list(task.get("requirement_ids") or []) + list(task.get("design_ids") or [])
        if str(item).strip()
    }
    blob = " ".join(
        str(task.get(key) or "")
        for key in ("name", "description", "acceptance", "steps", "inputs", "outputs", "deliverables")
    )
    refs.update(_ID_REFERENCE.findall(blob))
    return refs


_LEADING_ID = re.compile(r"^\s*(?:[-*]\s+((?:N?FR)-\d+)\b|\|\s*(DES-\d+)\s*\|)")
_CONSTRAINT_LINE = re.compile(r"^\|\s*约束\s*C\d+")
_COMMAND_FILE = re.compile(r"[\w./\\-]+\.(?:md|py|js|json|html|css|txt|csv|yml|yaml)\b", re.I)
_READ_ONLY_TOOLS = {"read_file", "run_command", "search_files", "list_files", "read_context"}
_WRITE_TOOLS_EXEC = {"write_file", "edit_file", "append_file"}


def _read_target(name: str, payload: dict) -> str:
    """Normalize a read-only call target so rotating slices map to one file."""
    if name == "run_command":
        command = str(payload.get("command") or "")
        files = list(dict.fromkeys(_COMMAND_FILE.findall(command)))
        if files:
            return "file:" + files[0].replace("\\", "/").lower()
        return "cmd:" + (core_script(command) or command.strip()[:120].lower())
    path = payload.get("path")
    if path:
        return "file:" + str(path).replace("\\", "/").lower()
    return name


def _leading_id(line: str) -> str:
    match = _LEADING_ID.match(line)
    return match.group(1) or match.group(2) if match else ""


def _task_design(text: str, task: dict) -> str:
    """Keep verbatim design excerpts relevant to this task, prioritized by linked IDs."""
    if len(text) <= 5000:
        return text
    refs = _task_refs(task)
    lines = text.splitlines()
    target_headings = {
        title
        for line in lines
        if line.startswith("## ")
        for title in [line[3:].strip()]
        if title and any(title in str(task.get(key) or "") for key in ("name", "description", "inputs", "steps"))
    }
    scored: list[tuple[int, int, str]] = []
    current_section = ""
    current_ref = ""
    current_ref_matched = False
    for index, line in enumerate(lines):
        if line.startswith("## "):
            current_section = line[3:].strip()
            current_ref = ""
            current_ref_matched = False
            scored.append((0 if current_section in target_headings else 1, index, line))
            continue
        leading = _leading_id(line)
        if leading:
            current_ref = leading
            current_ref_matched = leading in refs
        if current_ref and not current_ref_matched and line.startswith("  "):
            # Acceptance lines of unrelated requirements are not task context.
            continue
        if index == 0 or line.startswith("# "):
            scored.append((1, index, line))
        elif current_ref_matched:
            # Matched requirement/design line and its indented acceptance lines.
            scored.append((0, index, line))
        elif current_section in target_headings:
            if line.startswith("| ---") or line.startswith("| 设计编号") or line.startswith("| 项"):
                scored.append((0, index, line))
            elif leading and len(line) > 400:
                # Other modules' long design rows are not this task's source text.
                continue
            elif any(ref in line for ref in refs) or _CONSTRAINT_LINE.match(line):
                scored.append((1, index, line))
            else:
                scored.append((2, index, line))
        elif len(line) <= 400 and (
            _CONSTRAINT_LINE.match(line) or any(ref in line for ref in refs)
        ):
            scored.append((2, index, line))
        elif len(line) <= 400 and not leading:
            scored.append((3, index, line))
        else:
            # Unrelated long content (e.g. another module's design row) stays out.
            continue
    budget = 5500 if task.get("design_ids") else 12000
    chosen: set[int] = set()
    used = 0
    for priority in (0, 1, 2, 3):
        for item_priority, index, line in scored:
            if item_priority != priority:
                continue
            size = len(line) + 1
            if used + size <= budget:
                chosen.add(index)
                used += size
    selected = "\n".join(lines[index] for index in sorted(chosen))
    if selected != text:
        selected += (
            f"\n以上为按任务关联的设计原文摘录。原文共 {len(text)} 字符，"
            "仅在某条验收条件确需原文细节时再用 read_context 按偏移补读。"
        )
    return selected


def _compact_history(messages: list[dict]) -> None:
    """Compress older successful reads in the model conversation only."""
    # Keep the latest batch complete, including parallel native tool results.
    last = max((i for i, m in enumerate(messages) if m["role"] == "assistant"), default=0)
    for message in messages[:last]:
        text = message.get("content") or ""
        if message["role"] not in ("user", "tool") or len(text) < 2400:
            continue
        if message["role"] == "user" and not text.startswith('{"tool_result":'):
            continue
        try:
            envelope = json.loads(text)
        except ValueError:
            continue
        payload = envelope.get("tool_result") if message["role"] == "user" else envelope
        if not isinstance(payload, dict) or payload.get("ok") is not True:
            continue
        content = payload.get("content")
        if isinstance(content, str) and len(content) > 2000:
            payload["content"] = content[:850] + "\n…（历史摘录，需要时重新读取）…\n" + content[-450:]
            message["content"] = json.dumps(envelope, ensure_ascii=False)


def _execution_window(messages: list[dict], events: list[dict]) -> list[dict]:
    """Keep the task and whole recent tool batches. Never trim the audit log."""
    starts = [i for i, msg in enumerate(messages) if msg["role"] == "assistant"]
    if len(starts) < 2:
        return messages
    # Each native assistant call must travel with all its tool replies. JSON
    # mode uses the same boundary, but responds with a user message.
    start = len(messages)
    size = 0
    for index in reversed(starts[-5:]):
        batch_size = sum(len(json.dumps(m, ensure_ascii=False)) for m in messages[index:start])
        if size and size + batch_size > 20000:
            break
        start = index
        size += batch_size
    if start == starts[0]:
        return messages
    past_turns = starts.index(start)
    notes = []
    for event in reversed(events):
        if event["turn"] > past_turns:
            continue
        args, result = event["args"], event["result"]
        target = (args.get("path") or args.get("command") or "") if isinstance(args, dict) else ""
        outcome = "成功" if event["ok"] else "失败"
        if not event["ok"]:
            outcome += " " + _truncate(str(result.get("error") or result.get("output") or ""), 180)
        bindings = ", ".join(str(x) for x in (args.get("acceptance_ids") or [])[:10])
        notes.append(f"{event['turn']} {event['tool']} {bindings} {_truncate(str(target), 120)} {outcome}")
        if len(notes) == 10:
            break
    prefix = [dict(m) for m in messages[:starts[0]]]
    prefix[-1]["content"] += (
        f"\n早期 {past_turns} 轮已压缩，以下最近操作仅供定位，不能作为验收依据。必要时重新读取。\n"
        + "\n".join(reversed(notes))
    )
    return prefix + messages[start:]


WRITE_TOOLS = [
    _tool_schema(
        "read_context", "按字符偏移读取原始设计上下文，每次最多 4000 字符。不能作为验收证据。",
        {"offset": {"type": "integer", "minimum": 0}}, ["offset"],
    ),
    _tool_schema(
        "list_files",
        "列出工作区内的文件（相对路径）。先了解已有代码和交付物，再动手。",
        {
            "path": {"type": "string", "description": "相对路径，默认 ."},
            "max_depth": {"type": "integer", "description": "目录深度，默认 2，最大 6"},
        },
        [],
    ),
    _tool_schema(
        "read_file",
        "读取工作区内的文本文件内容。",
        {
            "path": {"type": "string", "description": "相对路径"},
            "start_line": {"type": "integer", "description": "起始行，默认 1"},
            "end_line": {"type": "integer", "description": "结束行（包含）"},
        },
        ["path"],
    ),
    _tool_schema(
        "write_file",
        "创建或覆盖工作区内的文本文件。适合新文件和较大改写。",
        {
            "path": {"type": "string", "description": "相对路径"},
            "content": {"type": "string", "description": "完整文件内容"},
        },
        ["path", "content"],
    ),
    _tool_schema(
        "append_file",
        "在文件末尾追加文本。长文档或长代码请先 write_file 写骨架，再用 append_file 分段追加。",
        {
            "path": {"type": "string", "description": "相对路径"},
            "content": {"type": "string", "description": "要追加的文本"},
        },
        ["path", "content"],
    ),
    _tool_schema(
        "edit_file",
        "在文件中做一次精确替换。old_text 必须与文件原文完全一致；多处匹配时需 replace_all=true。",
        {
            "path": {"type": "string", "description": "相对路径"},
            "old_text": {"type": "string", "description": "要替换的原文"},
            "new_text": {"type": "string", "description": "替换后的文本"},
            "replace_all": {"type": "boolean", "description": "替换全部匹配，默认 false"},
        },
        ["path", "old_text", "new_text"],
    ),
    _tool_schema(
        "search_files",
        "在工作区文件中按正则/文本搜索，返回文件、行号和该行内容。",
        {
            "pattern": {"type": "string", "description": "搜索表达式"},
            "path": {"type": "string", "description": "相对目录，默认 ."},
            "file_glob": {"type": "string", "description": "文件名 glob，例如 *.py"},
        },
        ["pattern"],
    ),
    _tool_schema(
        "run_command",
        "在工作区根目录运行 shell 命令（测试、启动校验、检查文件等）。不能访问工作区外路径、不能联网安装依赖。",
        {
            "command": {"type": "string", "description": "要执行的命令"},
            "timeout": {"type": "number", "description": "可选超时秒数"},
        },
        ["command"],
    ),
]

VERIFY_TOOLS = []
for tool in WRITE_TOOLS:
    function = tool["function"]
    if function["name"] in {"list_files", "search_files", "read_context"}:
        VERIFY_TOOLS.append(tool)
    elif function["name"] in {"run_command", "read_file"}:
        parameters = function["parameters"]
        VERIFY_TOOLS.append(_tool_schema(
            function["name"],
            function["description"],
            {
                **parameters["properties"],
                "acceptance_ids": {
                    "type": "array", "items": {"type": "string"},
                    "description": "必填：本次检查实际覆盖的验收项 ID 数组（如 [\"local:T1:01\"]）；仅收集背景或试探时传空数组 []。",
                },
            },
            [*parameters["required"], "acceptance_ids"],
        ))

FINISH_TOOL = _tool_schema(
    "submit_task",
    "任务实现、自测并检查完验收标准后调用。调用后本任务结束。",
    {
        "summary": {"type": "string", "description": "完成内容、改动的文件和已运行的验证"},
        "notes": {"type": "string", "description": "可选：限制、风险或留给下游的说明"},
    },
    ["summary"],
)

VERIFY_FINISH_TOOL = _tool_schema(
    "submit_verification",
    "完整检查并实际运行验证后提交验收结论。必须为每条验收标准给出证据。",
    {
        "passed": {"type": "boolean", "description": "全部验收项通过才为 true"},
        "summary": {"type": "string", "description": "验收结论概述"},
        "checks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "acceptance_id": {"type": "string", "description": "原样填写验收项 ID"},
                    "passed": {"type": "boolean"},
                    "evidence": {
                        "type": "string",
                        "description": "实际查看/运行的文件、命令与结果摘要",
                    },
                    "error": {"type": "string", "description": "未通过原因"},
                },
                "required": ["acceptance_id", "passed", "evidence"],
                "additionalProperties": False,
            },
        },
    },
    ["passed", "summary", "checks"],
)


@dataclass
class ToolEvent:
    tool: str
    args: Any
    ok: bool
    result: Any
    duration_ms: int
    turn: int

    def as_dict(self) -> dict:
        return {
            "kind": "tool",
            "tool": self.tool,
            "args": self.args,
            "ok": bool(self.ok),
            "result": self.result,
            "duration_ms": int(self.duration_ms),
            "turn": self.turn,
        }


@dataclass
class AgentRunResult:
    summary: str
    final: dict = field(default_factory=dict)
    tool_events: list[dict] = field(default_factory=list)
    usage: dict = field(default_factory=dict)
    turns: int = 0
    protocol: str = "native"
    model: str = ""
    commands_run: int = 0

    def as_dict(self) -> dict:
        return {
            "summary": self.summary,
            "final": self.final,
            "tool_events": self.tool_events,
            "usage": self.usage,
            "turns": self.turns,
            "protocol": self.protocol,
            "model": self.model,
            "commands_run": self.commands_run,
        }


def _add_usage(total: dict, usage: dict) -> None:
    for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
        if isinstance(usage.get(key), (int, float)):
            total[key] = int(total.get(key, 0) + usage[key])


class CodingAgent:
    """一个任务会话（执行或独立验收），每次实例只运行一个任务。"""

    def __init__(
        self,
        workspace: AgentWorkspace,
        llm: LLMClient,
        *,
        mode: str = "execute",
        max_turns: int = 40,
        max_tokens: int = 8192,
        max_commands: int = 80,
        tool_protocol: str = "auto",
        emit: Callable[[dict], None] | None = None,
        secrets: list[str] | None = None,
        cancel_check: Callable[[], bool] | None = None,
        workspace_has_files: bool = False,
    ) -> None:
        if mode not in {"execute", "verify"}:
            raise AgentError("mode 必须是 execute 或 verify")
        if tool_protocol not in {"auto", "native", "json"}:
            raise AgentError("tool_protocol 必须是 auto / native / json")
        self.workspace = workspace
        self.llm = llm
        self.mode = mode
        self.max_turns = max(1, int(max_turns))
        self.max_tokens = max(512, int(max_tokens))
        self.max_commands = max(0, int(max_commands))
        self.tool_protocol = tool_protocol
        self.protocol = "json" if tool_protocol == "json" else "native"
        self.emit = emit
        self.secrets = [item for item in (secrets or []) if item]
        self.cancel_check = cancel_check
        self.workspace_has_files = bool(workspace_has_files)
        self._last_tool_fingerprint = ""
        self._repeat_count = 0
        self._last_run_command = ""
        self._similar_count = 0
        self.commands_run = 0
        self.tool_events: list[dict] = []
        self._design_context = ""
        self._seen_lines: dict[str, dict[int, str]] = {}
        self._redundant_reads = 0
        self._command_results: dict[str, str] = {}
        self._redundant_commands = 0
        self._context_reads = 0
        self._recent_tools: list[str] = []
        self._context_loop_detected = False
        self._has_write = False
        self._pre_write_reads = 0
        self._pre_write_targets: dict[str, int] = {}
        self.task_files = None
        self._reserved_modules: set[str] = set()
        self._pre_write_loop_detected = False
        self._post_write_reads = 0
        self._post_write_targets: dict[str, int] = {}
        self._post_write_loop_detected = False
        self._native_started = False
        self._acceptance_checks: list[dict] = []
        self._binding_reminders = 0
        self._wrote_files = False

        self.tools = WRITE_TOOLS + [FINISH_TOOL] if mode == "execute" else VERIFY_TOOLS + [VERIFY_FINISH_TOOL]
        self.finish_tool = "submit_task" if mode == "execute" else "submit_verification"
        self._tool_map = {item["function"]["name"]: item for item in self.tools}

    # ------------------------------------------------------------------ 对外入口
    def run(self, task: dict, context: dict, *, feedback: list[dict] | None = None) -> AgentRunResult:
        task = task if isinstance(task, dict) else {}
        raw_checks = task.get("acceptance_checks")
        self._acceptance_checks = (
            [row for row in raw_checks if isinstance(row, dict) and row.get("id")]
            if isinstance(raw_checks, list)
            else []
        )
        self._binding_reminders = 0
        self._wrote_files = False
        repair_pending = self.mode == "execute" and bool(feedback)
        base_messages = self._build_messages(task, context, feedback=feedback)
        messages = list(base_messages)
        if self.protocol == "json":
            messages = self._with_json_protocol(base_messages)
        started = time.perf_counter()
        usage: dict = {}
        self.run_usage = usage  # 异常退出时仍可统计已完成的请求。
        last_text = ""
        turns = 0
        self._native_started = False
        warn_turns: set[int] = set()
        if self.max_turns >= 6:
            first_warn = max(3, int(self.max_turns * 0.75))
            second_warn = max(first_warn + 1, int(self.max_turns * 0.90))
            if first_warn < self.max_turns:
                warn_turns.add(first_warn)
            if second_warn < self.max_turns:
                warn_turns.add(second_warn)
        try:
            while turns < self.max_turns:
                if self.cancel_check and self.cancel_check():
                    raise AgentCancelled("用户停止了执行。")
                turns += 1
                try:
                    _compact_history(messages)
                    request = _execution_window(messages, self.tool_events)
                    if repair_pending and not self._has_write and (
                        max(self._pre_write_targets.values(), default=0) >= 2
                        or self._pre_write_reads >= 5
                    ):
                        request = [*request, {"role": "user", "content": (
                            "返工已重复读取。现在只允许写入、修改或提交。先用 write_file 新建缺失交付物，"
                            "已有文件只做必要编辑。若信息不足，submit_task 说明缺口。\n" + base_messages[1]["content"][-1200:]
                        )}]
                        repair_pending = False
                        original_tools = self.tools
                        self.tools = [tool for tool in original_tools
                                      if tool["function"]["name"] in _WRITE_TOOLS_EXEC or tool == FINISH_TOOL]
                        try:
                            result = self._call_model(request)
                        finally:
                            self.tools = original_tools
                    else:
                        result = self._call_model(request)
                except LLMError as exc:
                    if (
                        self.protocol == "native"
                        and self.tool_protocol == "auto"
                        and not self._native_started
                        and self._looks_like_tool_unsupported(exc)
                    ):
                        self.protocol = "json"
                        messages = self._with_json_protocol(base_messages)
                        turns -= 1
                        continue
                    raise
                if self.cancel_check and self.cancel_check():
                    raise AgentCancelled("用户停止了执行。")
                _add_usage(usage, result.usage)
                if result.finish_reason == "length":
                    raise AgentError("模型输出被截断（finish_reason=length），本任务未能完整提交。")
                self._native_started = True
                last_text = result.content or last_text
                if self.protocol == "native":
                    finished = self._consume_native(messages, result, turns)
                else:
                    finished = self._consume_json(messages, result, turns)
                if self.mode == "execute" and not finished and (
                    self._context_loop_detected or self._pre_write_loop_detected
                    or self._post_write_loop_detected
                ):
                    if self._context_loop_detected and not self._has_write:
                        finished = {
                            "summary": "执行 Agent 反复读取设计上下文但未生成交付物，已提前停止空转。",
                            "notes": "read_context 循环保护触发，未生成交付物。",
                        }
                    elif self._pre_write_loop_detected and not self._has_write:
                        if self.workspace_has_files:
                            finished = {
                                "summary": (
                                    "执行 Agent 反复读取已有文件但未做具体修改，已提前停止空转；"
                                    "交由独立验收核对当前工作区。"
                                ),
                                "notes": "已有产物但未做修改且反复读取同一文件，已停止编码循环。",
                            }
                        else:
                            finished = {
                                "summary": (
                                    "执行 Agent 反复读取同一文件但未写出交付物，已提前停止空转；"
                                    "交由独立验收核对当前工作区。"
                                ),
                                "notes": "未生成交付物且反复读取同一文件，已停止编码循环。",
                            }
                    elif self._post_write_loop_detected and self._has_write:
                        finished = {
                            "summary": (
                                "最后一次有效写入后反复读取或执行检查命令，未继续修改或提交，"
                                "已停止编码循环，交由独立验收核对当前工作区。"
                            ),
                            "notes": "写后重复读取/检查保护触发，未判定验收通过。",
                        }
                    else:
                        finished = {
                            "summary": "重复读取或重复执行相同检查，停止空转。请独立验收当前工作区，未满足的条件须返工。",
                            "notes": "重复工具调用保护触发，未判定验收通过。",
                        }
                if self.mode == "execute" and not finished and (
                    self._redundant_reads >= 6 or self._redundant_commands >= 4
                ):
                    if not self._has_write and self.workspace_has_files:
                        finished = {
                            "summary": (
                                "执行 Agent 反复读取已有文件但未做具体修改，已提前停止空转；"
                                "交由独立验收核对当前工作区。"
                            ),
                            "notes": "已有产物但未做修改且反复读取同一文件，已停止编码循环。",
                        }
                    elif not self._has_write:
                        finished = {
                            "summary": (
                                "执行 Agent 反复读取同一文件但未写出交付物，已提前停止空转；"
                                "交由独立验收核对当前工作区。"
                            ),
                            "notes": "未生成交付物且反复读取同一文件，已停止编码循环。",
                        }
                    else:
                        finished = {
                            "summary": "重复读取或重复执行相同检查，停止空转。请独立验收当前工作区，未满足的条件须返工。",
                            "notes": "重复工具调用保护触发，未判定验收通过。",
                        }
                if self.cancel_check and self.cancel_check():
                    raise AgentCancelled("用户停止了执行。")
                if finished is not None:
                    summary = str(finished.get("summary") or last_text or "").strip()
                    if self.mode == "verify" and not summary:
                        summary = "独立验收已提交。"
                    if not summary:
                        summary = "任务已提交。"
                    return AgentRunResult(
                        summary=self._redact(summary),
                        final=self._redact(finished),
                        tool_events=self._redact(self.tool_events),
                        usage=usage,
                        turns=turns,
                        protocol=self.protocol,
                        model=str(self.llm.settings.model),
                        commands_run=self.commands_run,
                    )
                if turns in warn_turns:
                    messages.append({
                        "role": "user",
                        "content": self._turn_budget_reminder(turns),
                    })
            if self.mode == "execute":
                # 执行 Agent 到达轮次上限时，不再把整个任务当成基础设施工失败：
                # 保留当前工作区产物并交给独立验收 Agent 判断；如果产物确实不完整，
                # 验收会失败并触发返工。这样可以避免模型在最后阶段反复加长命令时，
                # 把已经完成的工作全部丢掉。
                summary = (
                    last_text.strip()
                    or "执行 Agent 达到最大模型轮次，已根据当前工作区产物停止并提交。"
                )
                summary += (
                    "\n\n[执行轮次上限保护] 任务未在模型轮次内自行 submit_task；"
                    "请独立验收 Agent 按验收标准检查当前工作区。"
                )
                return AgentRunResult(
                    summary=self._redact(summary),
                    final={
                        "summary": self._redact(summary),
                        "notes": "达到最大模型轮次上限保护",
                    },
                    tool_events=self._redact(self.tool_events),
                    usage=usage,
                    turns=turns,
                    protocol=self.protocol,
                    model=str(self.llm.settings.model),
                    commands_run=self.commands_run,
                )
            raise AgentError(f"任务超过最大模型轮次（{self.max_turns}），未能提交完成结果。")
        except AgentError:
            raise
        except LLMError:
            raise
        finally:
            _ = time.perf_counter() - started

    # ------------------------------------------------------------------ 消息
    def _build_messages(self, task: dict, context: dict, *, feedback: list[dict] | None) -> list[dict]:
        requirement = str(context.get("requirement") or "").strip()
        design_context = str(context.get("design_context") or "").strip()
        self._design_context = design_context
        design_text = (
            f"\n项目设计/编排上下文：\n{_task_design(design_context, task)}\n"
            if design_context
            else ""
        )
        plan = context.get("plan") or []
        upstream = context.get("upstream_results") or {}
        task_id = str(task.get("id") or task.get("task_id") or "")
        acceptance_items = split_acceptance(task.get("acceptance") or "")
        role = str(task.get("agent_role") or (AGENTS.get(task.get("agent") or "") or {}).get("role") or "")
        workspace_files = self.workspace.list_files(".", max_depth=3, limit=200).get("entries", [])
        self._reserved_modules = set(task.get("reserved_modules") or [])
        files_text = "\n".join(f"- {item}" for item in workspace_files[:200]) or "（工作区为空）"
        plan_lines = []
        nodes = [n for n in plan if isinstance(n, dict)] if isinstance(plan, list) else []
        current = next((n for n in nodes if (n.get("id") or n.get("task_id")) == task_id), None)
        parents = set(current.get("depends_on") or current.get("deps") or []) if current else set()
        for node in nodes:
            node_id = node.get("id") or node.get("task_id")
            deps = node.get("depends_on") or node.get("deps") or []
            if current and node_id != task_id and node_id not in parents and task_id not in deps:
                continue
            plan_lines.append(
                f"- {node_id}｜{node.get('name') or ''}｜"
                f"{(node.get('agent_name') or node.get('agent') or '未指派')}｜"
                f"依赖: {', '.join(str(dep) for dep in deps) if deps else '无'}"
            )
        plan_text = "\n".join(plan_lines[:120]) or "（无计划摘要）"
        upstream_lines = []
        for source, result in (upstream.items() if isinstance(upstream, dict) else []):
            if not isinstance(result, dict):
                continue
            summary = str(result.get("summary") or "").strip()
            if not summary:
                continue
            upstream_lines.append(f"- {source}：{_truncate(summary, 1200)}")
        upstream_text = "\n".join(upstream_lines[:40]) or "（暂无上游交付摘要）"
        feedback_lines = []
        for entry in feedback or []:
            if not isinstance(entry, dict):
                continue
            checks = entry.get("checks") or []
            for check in checks:
                if not isinstance(check, dict):
                    continue
                if check.get("passed"):
                    continue
                feedback_lines.append(
                    f"- {check.get('item') or '验收项'}：{check.get('error') or '未通过'}"
                    + (f"（证据：{_truncate(str(check.get('evidence') or ''), 500)}）" if check.get("evidence") else "")
                )
            reason = entry.get("failure_reason") or (entry.get("error") if not checks else "")
            if reason:
                feedback_lines.append(f"- 上一轮失败原因：{_truncate(str(reason), 1000)}")
            if entry.get("summary"):
                feedback_lines.append(f"- 上一轮验收结论：{_truncate(str(entry['summary']), 1000)}")
            if entry.get("next_action"):
                feedback_lines.append(f"- 本轮必须执行的下一步：{_truncate(str(entry['next_action']), 1200)}")
        feedback_text = "\n".join(feedback_lines) or "（无）"
        role_text = f"你是 {task.get('agent_name') or task.get('agent') or '任务'}，职责：{role or '按任务说明交付'}。"
        guidance: list[str] = []
        for label, key, limit in (
            ("交付物", "deliverables", 12),
            ("任务步骤", "steps", 16),
            ("输入", "inputs", 10),
            ("输出", "outputs", 10),
            ("上游交付与本任务输入", "handoff_files", 30),
            ("其他任务文件（只读）", "readonly_files", 40),
            ("允许写入的文件范围", "scope_paths", 16),
            ("建议验证命令", "verification_commands", 10),
            ("建议验证探针", "verification_probes", 10),
            ("需要保留的证据", "evidence_required", 10),
        ):
            values = task.get(key)
            if not isinstance(values, list) or not values:
                continue
            cleaned = [_truncate(str(item), 900) for item in values[:limit] if str(item).strip()]
            if cleaned:
                guidance.append(f"{label}：\n" + "\n".join(f"  - {item}" for item in cleaned))
        if task.get("verification_statement"):
            guidance.append("验证说明：" + _truncate(str(task["verification_statement"]), 1200))
        if task.get("write_scope"):
            guidance.append("写域：" + _truncate(str(task["write_scope"]), 600))
        if task.get("module"):
            guidance.append("所属模块：" + str(task["module"]))
        if task.get("requirement_ids"):
            guidance.append("关联需求：" + "、".join(str(item) for item in task["requirement_ids"][:30]))
        if task.get("design_ids"):
            guidance.append("关联设计：" + "、".join(str(item) for item in task["design_ids"][:30]))
        if platform.system() == "Windows":
            guidance.append(
                "run_command 使用 Windows cmd.exe。每次只运行一条命令，不用分号拼接、$? 或 Bash 语法。"
                "退出码由工具返回。收到 retry_commands 时逐条原样重试，逐条保留原 acceptance_ids。"
            )
        guidance_text = "\n".join(guidance) or "（任务只给出了简要说明和验收标准）"

        if self.mode == "execute":
            system = (
                "你是 SE Workflow Studio 的内置编码子 Agent。你在当前运行专属的工作区内真实完成软件开发任务。"
                f"\n{role_text}"
                f"\n运行环境：{platform.system()}。若需要生成本地 Web 应用，默认使用 5050 端口，避免占用平台自身的 5000 端口；测试与验证优先使用跨平台 Python 单条命令，Windows 下不要使用 bash 的 ;、&&、$? 等写法。"
                "\n硬性要求："
                "\n1. 以可运行、可维护、可验收为目标，不要只写伪代码或口头方案；需要写代码的任务必须落盘。"
                "\n2. 先检查工作区现状和已完成的代码，再开始修改；保持与已完成交付物一致。"
                "\n3. 只操作工作区内的相对路径，不要读取 .env，不要读取或修改系统文件，不要修改平台源码。"
                "\n4. 不要联网安装依赖；优先使用当前环境已有依赖。"
                "\n5. 自主运行必要的测试、检查或启动验证并修复错误；不要伪造测试结果。"
                "\n6. 最终必须调用 submit_task，summary 写清完成内容、改动文件和实际运行的验证。"
                "\n7. 如果确实无法完成，也必须调用 submit_task 说明阻塞原因、已尝试的内容和剩余问题。"
                "\n8. 任务失败后可能被返工，提交前请再次对照验收标准逐条自检。"
                "\n9. 不要无止境地重复检查。相同工具和相同参数不要连续调用超过两次；已有明确结果就继续下一步，完成必要验证后及时 submit_task。"
                "\n10. 单次 write_file / append_file 的 content 尽量不超过 6000 字符；长文档或长代码必须先写骨架/前几节，再分段追加，或拆成多个文件。不要在一次模型回复里生成超过输出上限的超长文件。"
                "\n11. 设计/文档任务以交付物覆盖验收项为准，不要为了编号连续性、措辞风格、示例数量等非验收细节反复检查或改写。"
                "\n12. 同一条验证命令成功运行后不要通过追加打印、逐步加长脚本等方式反复执行；需要继续检查时改用稳定命令，并尽快 submit_task。"
                "\n13. 续跑先核对已有产物，避免重复创建或覆盖已有文件。若只是上次检查命令出错，修正命令并实测即可。"
                "不要换行号逐段复读已读文件；缺少具体信息时优先 search_files。满足验收标准后立即 submit_task。"
                "\n14. 若上一轮因反复读取设计上下文或同一文件且未写出交付物而停止，本轮必须直接使用上方已提供的设计原文摘录、"
                "完整验收标准和交付物要求先落盘交付物（代码任务先写可运行的入口文件与核心实现，文档任务先写骨架）；"
                "仅在有明确信息缺口时再按需补读，不得仅靠切换 offset 或行号反复翻页。"
                "\n15. 当前任务的说明、交付物和验收项决定本轮范围。整体任务图和设计只提供接口背景。"
                "保留已有文件，优先补齐本任务缺失交付物。需要入口时只加载现存且属于当前阶段的模块，"
                "把未来接入点写入交接文档，不提前实现后续任务。"
                "\n16. 返工先按失败项逐条补文件或修正断言，再对这些项做有限、会退出的验证。"
                "已知文件缺失时先落盘，禁止用重复命令确认缺失。"
            )
            user = (
                f"项目需求：\n{_truncate(requirement, 12000) or '（未提供）'}\n\n"
                f"{design_text}"
                f"整体任务图（按依赖）：\n{plan_text}\n\n"
                f"当前任务：{task_id} · {task.get('name') or ''}\n"
                f"任务说明：\n{_truncate(str(task.get('description') or ''), 6000) or '（无）'}\n\n"
                f"验收标准（每条都需要满足）：\n"
                + ("\n".join(f"- {item}" for item in acceptance_items) or "（验收标准为空，请按任务说明实现并说明验证方式）")
                + f"\n\n任务交付与验证指引：\n{guidance_text}\n"
                + f"\n\n上游已完成任务摘要：\n{upstream_text}\n\n"
                f"当前工作区文件：\n{files_text}\n\n"
                f"上一轮失败原因与返工要求（如无则忽略）：\n{feedback_text}\n"
            )
        else:
            system = (
                "你是 SE Workflow Studio 的独立验收 Agent。你不实现任务，只对已完成的真实工作区进行验收。"
                f"\n运行环境：{platform.system()}。Windows 下请使用单条跨平台命令（如 python test.py），不要使用 bash 的 ;、&&、$? 等写法。"
                "\n要求："
                "\n1. 不要相信执行 Agent 的总结，必须自己读取文件并运行命令/测试核实。"
                "\n2. 不得修改工作区文件；只使用只读工具和 run_command。"
                "\n3. 在 run_command 或 read_file 的 acceptance_ids 中标明本次实际检查覆盖的 ID。"
                "正式检查在调用前填写实际覆盖的 acceptance_ids，环境探测不绑定。断言失败或超时应如实提交失败及原因，禁止原样反复执行；修复后必须针对原项有效复测。"
                "标记「须运行命令」的条目必须执行核对实际结果的命令，仅阅读源代码或打印成功文字无效。"
                "提交时每个验收 ID 对应一个 check，evidence 简述观察结果，平台会附上真实工具记录。"
                "\n4. 任意一条未通过、无法核实或缺少有效证据时，passed 必须为 false，并写明 error。"
                "\n5. 完成后必须调用 submit_verification 提交结论；不要只返回一段文字。"
                "\n6. 不要重复运行相同参数的检查命令；已有证据足够时及时提交。"
                "\n7. 只按任务验收标准和验证指引核查。不要引入验收标准之外的阻塞要求，不要检查文档编号连续性、措辞风格或与验收无关的内部细节。"
                "\n8. 验收应高效：先读取关键文件和运行验证命令；不要反复或扩展检查。工具调用建议不超过 12 次，证据足够后立即调用 submit_verification。"
                "\n9. 某条验收项无法核实时，记录失败并停止继续调查，把剩余预算用于提交结论。"
            )
            human_note = str(context.get("human_note") or "").strip()
            human_note_block = (
                f"\n人工补充说明（供核对上下文，不可替代实际命令验证）：\n{_truncate(human_note, 1500)}\n"
                if human_note
                else ""
                "\n10. 按当前任务验收项检查当前阶段的交付物。仅在当前验收项明确要求时检查完整应用行为。"
                "当前入口若引用缺失资源，按实际影响记录证据。确认必需文件缺失后记录失败并继续检查其他条目，"
                "不要反复启动服务。使用有界、自动退出的检查命令。"
            )
            user = (
                f"项目需求：\n{_truncate(requirement, 10000) or '（未提供）'}\n\n"
                f"{design_text}"
                f"整体任务图：\n{plan_text}\n\n"
                f"被验收任务：{task_id} · {task.get('name') or ''}\n"
                f"任务说明：\n{_truncate(str(task.get('description') or ''), 5000) or '（无）'}\n\n"
                f"验收标准：\n"
                + ("\n".join(
                    f"- [{row['id']}] {row['text']}" + ("（须运行命令）" if row.get("requires_command") else "")
                    for row in task.get("acceptance_checks", [])
                ) or "（验收标准为空，无法确认完成）")
                + f"\n\n任务交付与验证指引（请优先实际运行其中的验证命令/探针）：\n{guidance_text}\n"
                + f"\n\n执行 Agent 的提交摘要：\n{_truncate(str(context.get('agent_summary') or ''), 4000)}\n"
                + human_note_block
                + f"\n上游任务摘要：\n{upstream_text}\n\n"
                f"当前工作区文件：\n{files_text}\n"
            )
        if self.mode == "execute" and self._reserved_modules:
            user += "\n其他任务负责的模块（只读）：" + "、".join(sorted(self._reserved_modules))
        if self.mode == "execute" and feedback:
            user += "\n优先补交：" + "、".join(str(item) for item in task.get("deliverables") or [])
            user += "\n先写缺失的文档和测试，再修正入口引用。不要生成后续模块或占位实现。"
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]

    def _with_json_protocol(self, messages: list[dict]) -> list[dict]:
        tool_lines = []
        for item in self.tools:
            fn = item["function"]
            tool_lines.append(
                f"- {fn['name']}：{fn['description']}；参数 schema：{json.dumps(fn['parameters'], ensure_ascii=False)}"
            )
        extra = (
            "\n\n这只模型不支持 native tool calling，因此本会话采用 JSON 工具协议："
            "\n你每次回复必须只包含一个 JSON 对象，不要代码块，也不要附加解释。"
            "\n调用工具：{\"tool\":\"工具名\",\"args\":{...}}"
            "\n完成执行任务：{\"tool\":\"submit_task\",\"args\":{\"summary\":\"...\",\"notes\":\"...\"}}"
            "\n完成验收任务：{\"tool\":\"submit_verification\",\"args\":{\"passed\":true,\"summary\":\"...\",\"checks\":[...]}}"
            "\n可用工具：\n" + "\n".join(tool_lines)
        )
        copied = [dict(item) for item in messages]
        if copied and copied[0].get("role") == "system":
            copied[0]["content"] = str(copied[0].get("content") or "") + extra
        return copied

    @staticmethod
    def _looks_like_tool_unsupported(exc: LLMError) -> bool:
        if exc.status not in {400, 404, 422}:
            return False
        haystack = f"{exc.message} {exc.detail}".lower()
        return any(word in haystack for word in ("tool", "function", "unsupported", "not support"))

    # ------------------------------------------------------------------ 模型调用
    def _call_model(self, messages: list[dict]) -> ChatResult:
        if self.protocol == "native":
            return self.llm.chat(
                messages,
                json_mode=False,
                temperature=self.llm.settings.temperature,
                max_tokens=self.max_tokens,
                tools=self.tools,
                tool_choice="auto",
            )
        return self.llm.chat(
            messages,
            json_mode=False,
            temperature=self.llm.settings.temperature,
            max_tokens=self.max_tokens,
        )

    # ------------------------------------------------------------------ native
    def _consume_native(
        self, messages: list[dict], result: ChatResult, turn: int
    ) -> dict | None:
        calls = result.tool_calls or []
        content = result.content or ""
        if not calls:
            if self.mode == "execute":
                summary = content.strip()
                if not summary:
                    raise AgentError("模型既没有工具调用，也没有返回完成说明。")
                return {"summary": summary}
            # 验收 Agent 必须是结构化提交；给模型一次明确要求，避免静默结束。
            messages.append({"role": "assistant", "content": content or "（空回复）"})
            messages.append(
                {
                    "role": "user",
                    "content": "请调用 submit_verification 工具提交结构化验收结论（passed/summary/checks）。",
                }
            )
            return None
        assistant: dict[str, Any] = {
            "role": "assistant",
            "content": content or "",
        }
        assistant["tool_calls"] = calls
        messages.append(assistant)
        finished: dict | None = None
        for call in calls:
            function = call.get("function") or {}
            name = str(function.get("name") or "")
            raw_args = function.get("arguments")
            args = self._parse_args(raw_args)
            if args is None:
                payload = {"ok": False, "error": "工具参数不是合法 JSON对象"}
                self._record_tool(name, raw_args, payload, 0, turn)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.get("id"),
                        "content": json.dumps(payload, ensure_ascii=False),
                    }
                )
                continue
            payload, final = self._dispatch(name, args, turn)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call.get("id"),
                    "content": json.dumps(payload, ensure_ascii=False),
                }
            )
            if final is not None:
                finished = final
        return finished

    # ------------------------------------------------------------------ json
    def _consume_json(
        self, messages: list[dict], result: ChatResult, turn: int
    ) -> dict | None:
        text = result.content or ""
        obj = extract_json_object(text)
        if obj is None:
            messages.append({"role": "assistant", "content": text})
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "无法解析为 JSON 工具动作。请只返回一个 JSON 对象，"
                        "格式为 {\"tool\":\"...\",\"args\":{...}}，或调用 submit_task / submit_verification。"
                    ),
                }
            )
            return None
        name = str(obj.get("tool") or "").strip()
        raw_args = obj.get("args")
        args = raw_args if isinstance(raw_args, dict) else {}
        if not name:
            if self.mode == "execute" and isinstance(obj.get("final"), str):
                return {"summary": obj["final"]}
            messages.append({"role": "assistant", "content": text})
            messages.append(
                {
                    "role": "user",
                    "content": "JSON 缺少 tool 字段。请返回 {\"tool\":\"工具名\",\"args\":{...}}。",
                }
            )
            return None
        payload, final = self._dispatch(name, args, turn)
        messages.append({"role": "assistant", "content": text})
        messages.append(
            {
                "role": "user",
                "content": json.dumps({"tool_result": payload}, ensure_ascii=False),
            }
        )
        return final

    # ------------------------------------------------------------------ 工具分发
    @staticmethod
    def _parse_args(raw: Any) -> dict | None:
        if isinstance(raw, dict):
            return raw
        if not raw:
            return {}
        if not isinstance(raw, str):
            return None
        try:
            value = json.loads(raw)
        except ValueError:
            return None
        return value if isinstance(value, dict) else None

    def _track_progress(self, name: str, payload: dict) -> None:
        if self.mode != "execute":
            return
        wrote = name in _WRITE_TOOLS_EXEC and bool(payload.get("ok"))
        if wrote:
            self._has_write = True
            self._post_write_reads = 0
            self._post_write_targets.clear()
            self._post_write_loop_detected = False
            self._context_reads = 0
            self._recent_tools.clear()
            self._context_loop_detected = False
        if name in _WRITE_TOOLS_EXEC or not payload.get("ok"):
            self._command_results.clear()
            self._seen_lines.clear()
            self._redundant_commands = 0
        elif name == "run_command":
            cmd, output = payload["command"], payload["output"]
            if payload.get("truncated") or not output.strip():
                self._command_results.clear()
                self._redundant_commands = 0
            elif self._command_results.get(cmd) == output:
                self._redundant_commands += 1
                payload["hint"] = "相同命令已成功且输出未变。检查完成请立即 submit_task，不要循环复查。"
            else:
                self._command_results[cmd] = output
                self._redundant_commands = 0
        self._recent_tools.append(name)
        self._recent_tools = self._recent_tools[-12:]
        if name == "read_context" and payload.get("ok"):
            self._context_reads += 1
            if self._context_reads >= 12 or self._recent_tools.count("read_context") >= 6:
                self._context_loop_detected = True
                payload["hint"] = (
                    "已连续多次读取设计上下文且未写出交付物，"
                    "请立即开始写文件或调用 submit_task。"
                )
        if name != "read_file" or not payload.get("ok") or payload.get("truncated"):
            self._redundant_reads = 0
        else:
            # Compare actual returned lines, not just arguments: files can change
            # between calls, and a partially overlapping range may contain new work.
            seen = self._seen_lines.setdefault(payload["path"], {})
            lines = dict(enumerate(payload["content"].splitlines(), payload["start_line"]))
            if not lines or any(seen.get(n) != line for n, line in lines.items()):
                seen.update(lines)
                self._redundant_reads = 0
            else:
                self._redundant_reads += 1
                if self._redundant_reads >= 2:
                    payload["hint"] = "这些行已读且未变化。请执行必要修改或验证；已完成则立即 submit_task。"
        if not self._has_write and name in _READ_ONLY_TOOLS and payload.get("ok") and not wrote:
            target = _read_target(name, payload)
            self._pre_write_reads += 1
            self._pre_write_targets[target] = self._pre_write_targets.get(target, 0) + 1
            if self._pre_write_targets[target] >= 3:
                if self.workspace_has_files:
                    payload["hint"] = (
                        "已有产物且尚未做修改，不要继续复读；"
                        "直接针对上一轮验收失败项用 edit_file 做具体修复，然后 submit_task。"
                    )
                else:
                    payload["hint"] = (
                        "同一文件已多次复读且未写出交付物；上方消息已提供设计原文与验收标准，"
                        "请立即先写出可运行的入口文件与核心实现，再针对具体缺口补读。"
                    )
            if self._pre_write_reads >= 10 and max(self._pre_write_targets.values()) >= 5:
                self._pre_write_loop_detected = True
        if self._has_write and name in _READ_ONLY_TOOLS and payload.get("ok") and not wrote:
            # Rotating line ranges or python -c slices produce distinct fingerprints;
            # normalize them to the inspected file so repeated re-inspection stops.
            target = _read_target(name, payload)
            self._post_write_reads += 1
            self._post_write_targets[target] = self._post_write_targets.get(target, 0) + 1
            if (
                self._redundant_reads >= 4
                or self._redundant_commands >= 3
                or (self._post_write_reads >= 10 and max(self._post_write_targets.values()) >= 4)
            ):
                self._post_write_loop_detected = True
                payload["hint"] = (
                    "最后一次有效写入后已反复读取或检查同一文件，"
                    "请立即调用 submit_task 交由独立验收；不要继续复读或加长检查命令。"
                )

    def _dispatch(self, name: str, args: dict, turn: int) -> tuple[dict, dict | None]:
        started = time.perf_counter()
        payload: dict[str, Any] = {
            "ok": False,
            "error": f"工具未执行：{name}",
        }
        if name not in self._tool_map:
            payload = {"ok": False, "error": f"未知工具：{name}"}
            self._record_tool(name, args, payload, started, turn)
            return payload, None
        if self.mode == "verify" and name in {"write_file", "edit_file", "append_file"}:
            payload = {"ok": False, "error": "验收 Agent 不允许修改文件。"}
            self._record_tool(name, args, payload, started, turn)
            return payload, None
        try:
            fingerprint = name + ":" + json.dumps(
                args, ensure_ascii=False, sort_keys=True, default=str
            )
        except (TypeError, ValueError):
            fingerprint = name + ":" + str(args)
        if fingerprint == self._last_tool_fingerprint:
            self._repeat_count += 1
        else:
            self._last_tool_fingerprint = fingerprint
            self._repeat_count = 1
        # 模型有时不会逐字重复，而是不断给同一条命令追加打印、变体或更长的
        # 脚本。对连续的 run_command 做去前缀、区分不同测试目标后的相似度比较，
        # 既拦截“相似重复”退化，又避免把合法的不同 pytest 用例或不同环境变量探测误杀。
        similar = False
        if name == "run_command" and isinstance(args, dict):
            command = str(args.get("command") or "")
            previous = self._last_run_command
            if command:
                if previous:
                    similar = _commands_are_similar(previous, command)
                self._similar_count = self._similar_count + 1 if similar else 1
                self._last_run_command = command
            else:
                self._similar_count = 0
                self._last_run_command = ""
        else:
            self._similar_count = 0
            self._last_run_command = ""
        repeat_level = max(self._repeat_count, self._similar_count)
        if repeat_level == 2 and name in {"run_command", "read_file"} and self.tool_events:
            previous_result = self.tool_events[-1].get("result") or {}
            if self.mode == "verify":
                covered = {
                    key for event in self.tool_events
                    for key in ((event.get("args") or {}).get("acceptance_ids") or [])
                    if isinstance(key, str)
                }
                pending = [row["id"] for row in self._acceptance_checks if row["id"] not in covered]
                correction = f"尚未绑定检查的 ID：{pending}。只补缺失检查，失败或无法验证时如实提交。"
            else:
                correction = "先补缺失交付物，失败时修复具体原因后复测，完成后提交。"
            if isinstance(previous_result, dict):
                correction += f" 上次退出码：{previous_result.get('exit_code', '无')}。"
            repeat_guidance = correction
        else:
            repeat_guidance = ""
        if repeat_level >= 3:
            hint_action = (
                "请基于已有检查结果立即调用 submit_verification 提交结论，或改用不同的单条合并命令。"
                if self.mode == "verify"
                else "请使用已有结果继续，或调用 submit_task 结束任务。"
            )
            payload = {
                "ok": False,
                "error": (
                    "检测到重复调用：你已经用相同或高度相似的参数连续调用同一工具 "
                    f"{repeat_level} 次。不要再次调用或继续加长同一条命令；{hint_action}"
                ),
            }
            self._record_tool(name, args, payload, started, turn)
            if repeat_level >= 5:
                if self.mode == "execute":
                    return payload, {
                        "summary": (
                            "模型在完成前反复使用相同或相似参数调用工具，已根据当前工作区产物"
                            "停止执行并提交，交由独立验收判断是否完成。"
                        ),
                        "notes": "工具调用循环保护触发",
                    }
                raise AgentLoopError(
                    f"工具调用循环：{name} 连续重复 {repeat_level} 次，已中止本次尝试。"
                )
            return payload, None
        try:
            if name in _WRITE_TOOLS_EXEC:
                target = self.workspace.resolve(args.get("path") or "")
                path = target.relative_to(self.workspace.root).as_posix()
                if target.stem.lower() in self._reserved_modules or (self.task_files and self.task_files.protected(path)):
                    raise WorkspaceError(f"{path} 由其他任务交付，只允许读取。")
            if name == "read_context":
                offset = args.get("offset")
                if type(offset) is not int or not 0 <= offset < len(self._design_context):
                    raise WorkspaceError("设计上下文偏移超出范围。")
                payload = {"ok": True, "offset": offset, "total": len(self._design_context),
                           "content": self._design_context[offset:offset + 4000]}
            elif name == "list_files":
                payload = {"ok": True, **self.workspace.list_files(
                    str(args.get("path") or "."), int(args.get("max_depth") or 2)
                )}
            elif name == "read_file":
                payload = {"ok": True, **self.workspace.read_file(
                    str(args.get("path") or ""),
                    int(args.get("start_line") or 1),
                    args.get("end_line"),
                )}
            elif name == "write_file":
                payload = {"ok": True, **self.workspace.write_file(
                    str(args.get("path") or ""), str(args.get("content") or "")
                )}
                self._wrote_files = True
            elif name == "append_file":
                payload = {"ok": True, **self.workspace.append_file(
                    str(args.get("path") or ""), str(args.get("content") or "")
                )}
                self._wrote_files = True
            elif name == "edit_file":
                payload = {"ok": True, **self.workspace.edit_file(
                    str(args.get("path") or ""),
                    str(args.get("old_text") or ""),
                    str(args.get("new_text") or ""),
                    bool(args.get("replace_all")),
                )}
                self._wrote_files = True
            elif name == "search_files":
                payload = {"ok": True, **self.workspace.search_files(
                    str(args.get("pattern") or ""),
                    str(args.get("path") or "."),
                    str(args.get("file_glob") or "*"),
                )}
            elif name == "run_command":
                if self.commands_run >= self.max_commands:
                    payload = {
                        "ok": False,
                        "error": f"本任务已达到命令执行次数上限（{self.max_commands}）。",
                    }
                else:
                    self.commands_run += 1
                    with self.task_files.protect_command() if self.task_files else nullcontext():
                        payload = {"ok": True, **self.workspace.run_command(
                            str(args.get("command") or ""),
                            args.get("timeout"),
                        )}
                    if payload.get("exit_code") != 0 or payload.get("timed_out"):
                        payload["ok"] = False
            elif name == self.finish_tool:
                final = dict(args)
                if name == "submit_task":
                    if not str(final.get("summary") or "").strip():
                        payload = {"ok": False, "error": "submit_task.summary 不能为空。"}
                        self._record_tool(name, args, payload, started, turn)
                        return payload, None
                    payload = {"ok": True, "submitted": True}
                    self._record_tool(name, args, payload, started, turn)
                    return payload, final
                if name == "submit_verification":
                    error = self._verification_shape_error(final)
                    if not error:
                        error = self._verification_binding_reminder(final, turn)
                    if error:
                        payload = {"ok": False, "error": error}
                        self._record_tool(name, args, payload, started, turn)
                        return payload, None
                    payload = {"ok": True, "submitted": True}
                    self._record_tool(name, args, payload, started, turn)
                    return payload, final
            else:
                payload = {"ok": False, "error": f"工具 {name} 未实现"}
        except (WorkspaceError, OSError, ValueError, TypeError) as exc:
            payload = {"ok": False, "error": str(exc)}
        self._track_progress(name, payload)
        if repeat_guidance:
            payload["hint"] = (payload.get("hint", "") + " " + repeat_guidance).strip()
        self._record_tool(name, args, payload, started, turn)
        return payload, None

    def _turn_budget_reminder(self, turns: int) -> str:
        remaining = max(0, self.max_turns - turns)
        if self.mode == "verify":
            return (
                f"[轮次预算提醒] 独立验收已使用 {turns}/{self.max_turns} 轮（剩余 {remaining} 轮）。"
                "请尽快完成剩余关键核对（调用 run_command / read_file 时显式填写 acceptance_ids），"
                "并立即调用 submit_verification 提交结论。"
            )
        if not self._wrote_files:
            return (
                f"[轮次预算提醒] 已使用 {turns}/{self.max_turns} 轮（剩余 {remaining} 轮），"
                "且尚未写入任何文件。请停止继续遍历代码库，立即用 write_file 落盘交付物、"
                "运行必要验证并调用 submit_task。"
            )
        return (
            f"[轮次预算提醒] 已使用 {turns}/{self.max_turns} 轮（剩余 {remaining} 轮）。"
            "请收敛当前修改，运行必要测试验证并尽快调用 submit_task 提交成果。"
        )

    def _verification_binding_reminder(self, final: dict, turn: int) -> str:
        if (
            self.mode != "verify"
            or final.get("passed") is not True
            or not self._acceptance_checks
            or self._binding_reminders >= 2
            or turn >= self.max_turns
        ):
            return ""
        valid_ids = {str(row["id"]) for row in self._acceptance_checks}
        has_unbound_command = False
        has_unbound_read = False
        for event in self.tool_events:
            tool = event.get("tool")
            if tool not in {"run_command", "read_file"}:
                continue
            event_args = event.get("args") if isinstance(event.get("args"), dict) else {}
            raw_ids = event_args.get("acceptance_ids")
            bound = (
                [item for item in raw_ids if isinstance(item, str) and item in valid_ids]
                if isinstance(raw_ids, list)
                else []
            )
            if bound:
                continue
            result = event.get("result") if isinstance(event.get("result"), dict) else {}
            if tool == "run_command":
                if (
                    event.get("ok")
                    and type(result.get("exit_code")) is int
                    and result["exit_code"] == 0
                    and not result.get("timed_out")
                ):
                    has_unbound_command = True
            elif tool == "read_file":
                if event.get("ok") and bool(str(result.get("content") or "").strip()):
                    has_unbound_read = True
        if not has_unbound_command and not has_unbound_read:
            return ""
        preview = normalize_verification(final, self._acceptance_checks, self.tool_events)
        criteria_by_id = {str(row["id"]): row for row in self._acceptance_checks}
        missing_ids: list[str] = []
        for check in preview.get("checks") or []:
            if str(check.get("error") or "").startswith("没有绑定到该 ID 的实际"):
                cid = str(check.get("acceptance_id") or "")
                requires_cmd = bool((criteria_by_id.get(cid) or {}).get("requires_command"))
                if (requires_cmd and has_unbound_command) or (
                    not requires_cmd and (has_unbound_command or has_unbound_read)
                ):
                    missing_ids.append(cid)
        if not missing_ids:
            return ""
        self._binding_reminders += 1
        ids_json = json.dumps(missing_ids, ensure_ascii=False)
        return (
            "提交未生效：你已运行过验证工具，但未在参数中传入 acceptance_ids，"
            f"导致以下验收项缺少绑定证据：{', '.join(missing_ids)}。"
            f"请再执行 1 次验证命令（run_command）并显式传入 acceptance_ids: {ids_json}，"
            "确认通过后立即再次调用 submit_verification。"
        )

    @staticmethod
    def _verification_shape_error(final: dict) -> str:
        if not isinstance(final.get("passed"), bool):
            return "submit_verification.passed 必须是布尔值。"
        checks = final.get("checks")
        if not isinstance(checks, list) or not checks:
            return "submit_verification.checks 必须是非空数组。"
        for check in checks:
            if not isinstance(check, dict):
                return "checks 的每一项必须是对象。"
            if not isinstance(check.get("acceptance_id"), str) or not check["acceptance_id"].strip():
                return "每个 check 必须包含 acceptance_id。"
            if not isinstance(check.get("passed"), bool):
                return "每个 check 的 passed 必须是布尔值。"
        return ""

    def _record_tool(
        self,
        name: str,
        args: Any,
        payload: dict,
        started: float,
        turn: int,
    ) -> None:
        duration = int((time.perf_counter() - started) * 1000) if isinstance(started, float) else 0
        if name in {"write_file", "append_file"}:
            event_args = {
                "path": args.get("path") if isinstance(args, dict) else args,
                "chars": len(str(args.get("content") or "")) if isinstance(args, dict) else 0,
                "append": name == "append_file",
            }
        elif name == "edit_file":
            event_args = {
                "path": args.get("path") if isinstance(args, dict) else args,
                "old": _preview((args or {}).get("old_text") if isinstance(args, dict) else "", 120),
                "new": _preview((args or {}).get("new_text") if isinstance(args, dict) else "", 120),
            }
        elif name == "submit_task":
            event_args = {"summary": _preview((args or {}).get("summary") if isinstance(args, dict) else "", 1500)}
        elif name == "submit_verification":
            event_args = {
                "passed": (args or {}).get("passed") if isinstance(args, dict) else None,
                "checks": len((args or {}).get("checks") or []) if isinstance(args, dict) else 0,
            }
        else:
            event_args = args
        event = ToolEvent(
            tool=name,
            args=self._redact(event_args),
            ok=bool(payload.get("ok", True)),
            result=self._redact(self._event_result(payload)),
            duration_ms=duration,
            turn=turn,
        ).as_dict()
        self.tool_events.append(event)
        if self.emit:
            self.emit({"kind": "tool", **event})

    @staticmethod
    def _event_result(payload: dict) -> Any:
        if not isinstance(payload, dict):
            return _preview(payload, 1200)
        compact: dict[str, Any] = {}
        for key, value in payload.items():
            if key in {"content"}:
                compact[key] = _preview(value, 1500)
            elif key in {"old_text", "new_text"}:
                continue
            elif key == "output":
                compact[key] = _preview(value, 4000)
            elif key == "matches":
                compact[key] = value[:20] if isinstance(value, list) else value
            elif key == "entries":
                compact[key] = value[:80] if isinstance(value, list) else value
            else:
                compact[key] = value
        return compact

    def _redact(self, value: Any) -> Any:
        return redact_value(value, self.secrets)


_SHELL_SYNTAX_MARKERS = (
    "不是内部或外部命令",
    "系统找不到指定的命令",
    "not recognized as an internal or external command",
    "'tail' is not recognized",
    "'head' is not recognized",
    "'select-object' is not recognized",
)


def _shell_syntax_error(result: dict) -> bool:
    """Only shell-layer syntax/pipe errors may be superseded by a core rerun."""
    if not isinstance(result, dict):
        return False
    if result.get("exit_code") == 255:
        return True
    text = str(result.get("output") or result.get("error") or "")
    lowered = text.lower()
    return any(
        (marker in text if not marker.isascii() else marker in lowered)
        for marker in _SHELL_SYNTAX_MARKERS
    )


def _shell_retest_covers(failed_command: str, passed_command: str) -> bool:
    """Whether a later successful command is a retest of a shell-broken command."""
    script = core_script(failed_command)
    if script and script == core_script(passed_command):
        return True
    failed_code = inline_code(failed_command)
    passed_code = inline_code(passed_command)
    if failed_code and passed_code:
        left = re.sub(r"[\s\"'`]+", "", failed_code).lower()
        right = re.sub(r"[\s\"'`]+", "", passed_code).lower()
        return SequenceMatcher(None, left, right).ratio() >= 0.6
    return False


def _failed_tool_info(event: dict) -> dict:
    args = event.get("args") or {}
    result = event.get("result") or {}
    output = str(result.get("output") or result.get("error") or "").strip()
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    snippet = _preview(" | ".join(lines[-3:] or lines[:3]), 240) if lines else ""
    return {
        "tool": event.get("tool"),
        "turn": event.get("turn"),
        "exit_code": result.get("exit_code"),
        "timed_out": bool(result.get("timed_out")),
        "command": _preview(str(args.get("command") or ""), 240)
        if event.get("tool") == "run_command"
        else "",
        "path": str(args.get("path") or ""),
        "output_preview": snippet,
    }


def _failed_event_reason(event: dict) -> str:
    tool = event.get("tool")
    args = event.get("args") or {}
    result = event.get("result") or {}
    parts = []
    if event.get("turn") is not None:
        parts.append(f"第 {event['turn']} 轮")
    parts.append(str(tool))
    if tool == "run_command":
        code = result.get("exit_code")
        parts.append(f"退出码 {code} (exit_code={code})" if code is not None else "命令未返回退出码")
        if result.get("timed_out"):
            parts.append("超时")
        if result.get("retry_commands"):
            parts.append("预检拦截")
        target = _preview(str(args.get("command") or "").strip(), 200)
    else:
        target = str(args.get("path") or "").strip()
        if args.get("start_line") or args.get("end_line"):
            target += f":{args.get('start_line') or 1}-{args.get('end_line') or ''}"
        target = _preview(target, 200)
    snippet = _failed_tool_info(event)["output_preview"]
    return (
        f"绑定检查失败（{' '.join(parts)}）：{target}"
        + (f" — {snippet}" if snippet else "")
    )


def normalize_verification(
    final: dict,
    acceptance_checks: list[dict],
    tool_events: list[dict],
    *,
    error: str = "",
) -> dict:
    """以本次验收工具记录为准，按 ID 绑定模型结论与实际检查。"""
    reports: dict[str, list[dict]] = {row["id"]: [] for row in acceptance_checks}
    unknown_ids = []
    for report in final.get("checks") or []:
        identifier = report["acceptance_id"]
        if identifier in reports:
            reports[identifier].append(report)
        else:
            unknown_ids.append(identifier)

    history: dict[str, list[dict]] = {identifier: [] for identifier in reports}
    observed: dict[str, dict[tuple, dict]] = {identifier: {} for identifier in reports}
    pending: dict[str, set[str]] = {identifier: set() for identifier in reports}
    for event in tool_events:
        tool = event["tool"]
        if tool not in {"run_command", "read_file"}:
            continue
        args = event["args"]
        identifiers = args.get("acceptance_ids")
        if not isinstance(identifiers, list):
            continue
        result = event["result"]
        if tool == "run_command":
            key = (tool, str(args.get("command") or ""))
            passed = (
                event["ok"] and type(result.get("exit_code")) is int
                and result["exit_code"] == 0 and not result.get("timed_out")
            )
        else:
            key = (tool, str(args.get("path") or ""), str(args.get("start_line")), str(args.get("end_line")))
            passed = event["ok"] and bool(str(result.get("content") or "").strip())
        for identifier in identifiers:
            if isinstance(identifier, str) and identifier in observed:
                record = {**event, "passed": passed}
                history[identifier].append(record)
                if tool == "run_command":
                    # Only a preflight rejection can be retried as separate scripts.
                    # An actual exit code, timeout or policy rejection remains binding.
                    retry = result.get("retry_commands")
                    if (retry and not event["ok"] and result.get("exit_code") is None
                            and not result.get("timed_out") and retry == windows_retry_commands(key[1])):
                        pending[identifier].update(retry)
                        continue
                    if passed:
                        pending[identifier].discard(key[1])
                        script = core_script(key[1])
                        if script:
                            pending[identifier].discard(script)
                observed[identifier][key] = record

    # A shell-layer pipe/syntax error (e.g. cmd.exe `2>&1 | tail -40`) is not a
    # business failure: if the same ID later passed the underlying core script,
    # that success supersedes the stale failure while history keeps full audit.
    notes: dict[str, list[str]] = {identifier: [] for identifier in reports}
    for identifier, entries in history.items():
        successes: list[tuple[int, str]] = []
        for index, record in enumerate(entries):
            if record["tool"] == "run_command" and record["passed"]:
                successes.append((index, str(record["args"].get("command") or "")))
        superseded = []
        for index, record in enumerate(entries):
            if record["passed"] or record["tool"] != "run_command":
                continue
            command = str(record["args"].get("command") or "")
            core = core_command(command)
            if not core:
                continue
            covered = any(
                success_index > index and _shell_retest_covers(command, success_command)
                for success_index, success_command in successes
            )
            if covered and _shell_syntax_error(record["result"]):
                superseded.append(("run_command", command))
                notes[identifier].append(f"壳层语法错误已由核心命令复测覆盖：{_preview(core, 180)}")
        for key in superseded:
            observed[identifier].pop(key, None)

    checks = []
    for criterion in acceptance_checks:
        identifier = criterion["id"]
        reports_for_id = reports[identifier]
        report = reports_for_id[0] if len(reports_for_id) == 1 else {}
        evidence = list(observed[identifier].values())
        relevant = (
            [event for event in evidence if event["tool"] == "run_command"]
            if criterion.get("requires_command") else evidence
        )
        reason = error
        if not reason:
            if not criterion["text"]:
                reason = "任务计划未提供该验收 ID 对应的原始验收标准。"
            elif not reports_for_id:
                reason = "未提交该 ID 的验收结果。"
            elif len(reports_for_id) > 1:
                reason = "同一验收 ID 被重复提交。"
            elif pending[identifier]:
                reason = "以下命令尚未逐条复测通过：" + "、".join(sorted(pending[identifier]))
            elif not relevant:
                reason = (
                    "没有绑定到该 ID 的实际命令检查（该验收标准要求 run_command 证据）。"
                    if criterion.get("requires_command")
                    else "没有绑定到该 ID 的实际检查。"
                )
            elif any(not event["passed"] for event in relevant):
                first_failed = next(event for event in relevant if not event["passed"])
                reason = _failed_event_reason(first_failed)
            elif report.get("passed") is not True:
                reason = str(report.get("error") or "验收未通过。")
            elif not str(report.get("evidence") or "").strip():
                reason = "验收缺少实际观察结果说明。"
        failed_events = [event for event in relevant if not event["passed"]]
        checks.append({
            "acceptance_id": identifier,
            "item": criterion["text"] or identifier,
            "passed": not reason,
            "evidence": str(report.get("evidence") or ""),
            "tool_evidence": history[identifier],
            "failed_tool": _failed_tool_info(failed_events[0]) if failed_events else None,
            "note": "；".join(notes[identifier]),
            "error": reason,
        })

    raw_passed = final.get("passed") is True
    summary = error or str(final.get("summary") or "")
    if unknown_ids:
        summary = f"提交了不属于当前任务的验收 ID：{', '.join(unknown_ids)}。"
    elif not checks:
        summary = summary or "缺少验收标准，无法验收。"
    elif raw_passed:
        failed_checks = [check for check in checks if not check["passed"]]
        if failed_checks:
            first_error = next((check["error"] for check in failed_checks if check["error"]), "")
            summary = (
                "以下验收项未通过证据校验："
                + ", ".join(check["acceptance_id"] for check in failed_checks)
                + ("。" + first_error[:300] if first_error else "。")
            )
    return {
        "passed": raw_passed and bool(checks) and not unknown_ids and all(check["passed"] for check in checks),
        "summary": summary,
        "checks": checks,
        "raw_passed": raw_passed,
    }
