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
import platform
import re
import shlex
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from backend.shared.config import AGENTS
from .agent_workspace import AgentWorkspace, WorkspaceError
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


WRITE_TOOLS = [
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
    if function["name"] in {"list_files", "search_files"}:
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
        self._last_tool_fingerprint = ""
        self._repeat_count = 0
        self._last_run_command = ""
        self._similar_count = 0
        self.commands_run = 0
        self.tool_events: list[dict] = []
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
        base_messages = self._build_messages(task, context, feedback=feedback)
        messages = list(base_messages)
        if self.protocol == "json":
            messages = self._with_json_protocol(base_messages)
        started = time.perf_counter()
        usage: dict = {}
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
                    result = self._call_model(messages)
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
        design_text = (
            f"\n项目设计/编排上下文：\n{_truncate(design_context, 14000)}\n"
            if design_context
            else ""
        )
        plan = context.get("plan") or []
        upstream = context.get("upstream_results") or {}
        task_id = str(task.get("id") or task.get("task_id") or "")
        acceptance_items = split_acceptance(task.get("acceptance") or "")
        role = str(task.get("agent_role") or (AGENTS.get(task.get("agent") or "") or {}).get("role") or "")
        workspace_files = self.workspace.list_files(".", max_depth=3, limit=200).get("entries", [])
        files_text = "\n".join(f"- {item}" for item in workspace_files[:200]) or "（工作区为空）"
        plan_lines = []
        for node in plan if isinstance(plan, list) else []:
            if not isinstance(node, dict):
                continue
            node_id = node.get("id") or node.get("task_id")
            deps = node.get("depends_on") or node.get("deps") or []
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
            if entry.get("summary"):
                feedback_lines.append(f"- 上一轮验收结论：{_truncate(str(entry['summary']), 1000)}")
        feedback_text = "\n".join(feedback_lines) or "（无）"
        role_text = f"你是 {task.get('agent_name') or task.get('agent') or '任务'}，职责：{role or '按任务说明交付'}。"
        guidance: list[str] = []
        for label, key, limit in (
            ("交付物", "deliverables", 12),
            ("任务步骤", "steps", 16),
            ("输入", "inputs", 10),
            ("输出", "outputs", 10),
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
                f"上一轮验收反馈（如无则忽略）：\n{feedback_text}\n"
            )
        else:
            system = (
                "你是 SE Workflow Studio 的独立验收 Agent。你不实现任务，只对已完成的真实工作区进行验收。"
                f"\n运行环境：{platform.system()}。Windows 下请使用单条跨平台命令（如 python test.py），不要使用 bash 的 ;、&&、$? 等写法。"
                "\n要求："
                "\n1. 不要相信执行 Agent 的总结，必须自己读取文件并运行命令/测试核实。"
                "\n2. 不得修改工作区文件；只使用只读工具和 run_command。"
                "\n3. 在 run_command 或 read_file 的 acceptance_ids 中标明本次实际检查覆盖的 ID。"
                "只有最终用于确认该验收项通过的成功检查才填写 acceptance_ids；失败、试错或仅探测环境的命令不要填写 acceptance_ids，否则平台会判定该验收项未通过。"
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
            if name == "list_files":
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
            if check.get("error") == "没有绑定到该 ID 的实际检查。":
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


def _format_failed_tool_event(event: dict) -> str:
    tool = str(event.get("tool") or "")
    args = event.get("args") if isinstance(event.get("args"), dict) else {}
    result = event.get("result") if isinstance(event.get("result"), dict) else {}
    parts: list[str] = []
    if tool == "run_command":
        command = _preview(str(args.get("command") or "").strip(), 120)
        if command:
            parts.append(f"命令 `{command}`")
        if result.get("timed_out"):
            parts.append("执行超时")
        elif type(result.get("exit_code")) is int:
            parts.append(f"退出码 {result['exit_code']}")
        detail = _preview(str(result.get("error") or result.get("output") or "").strip(), 160)
        if detail:
            parts.append(detail)
    elif tool == "read_file":
        path = str(args.get("path") or "").strip()
        if path:
            parts.append(f"读取 `{path}`")
        detail = _preview(str(result.get("error") or "文件内容为空").strip(), 160)
        if detail:
            parts.append(detail)
    if parts:
        return "绑定到该 ID 的检查未通过：" + "，".join(parts) + "。"
    return "绑定到该 ID 的检查未通过，请查看工具结果。"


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

    observed: dict[str, dict[tuple, dict]] = {identifier: {} for identifier in reports}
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
                # 同一检查重跑时更新到最新位置，保留先后顺序以反映修正后的最终结果。
                observed[identifier].pop(key, None)
                observed[identifier][key] = {**event, "passed": passed}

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
        command_events = [event for event in relevant if event["tool"] == "run_command"]
        failed_latest = None
        if command_events and not command_events[-1]["passed"]:
            failed_latest = command_events[-1]
        elif relevant and not relevant[-1]["passed"]:
            failed_latest = relevant[-1]
        reason = error
        if not reason:
            if not criterion["text"]:
                reason = "任务计划未提供该验收 ID 对应的原始验收标准。"
            elif not reports_for_id:
                reason = "未提交该 ID 的验收结果。"
            elif len(reports_for_id) > 1:
                reason = "同一验收 ID 被重复提交。"
            elif not relevant:
                reason = "没有绑定到该 ID 的实际检查。"
            elif failed_latest is not None:
                reason = _format_failed_tool_event(failed_latest)
            elif report.get("passed") is not True:
                reason = str(report.get("error") or "验收未通过。")
            elif not str(report.get("evidence") or "").strip():
                reason = "验收缺少实际观察结果说明。"
        checks.append({
            "acceptance_id": identifier,
            "item": criterion["text"] or identifier,
            "passed": not reason,
            "evidence": str(report.get("evidence") or ""),
            "tool_evidence": evidence,
            "error": reason,
        })

    raw_passed = final.get("passed") is True
    summary = error or str(final.get("summary") or "")
    if unknown_ids:
        summary = f"提交了不属于当前任务的验收 ID：{', '.join(unknown_ids)}。"
    elif not checks:
        summary = summary or "缺少验收标准，无法验收。"
    elif raw_passed:
        failed = [check["acceptance_id"] for check in checks if not check["passed"]]
        if failed:
            summary = f"以下验收项未通过证据校验：{', '.join(failed)}。"
    return {
        "passed": raw_passed and bool(checks) and not unknown_ids and all(check["passed"] for check in checks),
        "summary": summary,
        "checks": checks,
        "raw_passed": raw_passed,
    }
