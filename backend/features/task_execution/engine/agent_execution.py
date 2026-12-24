"""内置代码 Agent 的真实任务执行管理器。

与 ``ExecutionManager`` 的 simulated/http 模式并行存在，不改变旧模式的行为：

- 每个任务由独立子 Agent 会话 + 独立验收 Agent 会话完成；
- 共享本次运行的工作区，验收通过后写入 git checkpoint；
- 验收失败自动返工，达到上限后进入人工干预；
- 全部任务通过后再执行一次整体交付验收；
- 工作区、事件和验收证据写入执行记录，供页面轮询与下载。
- 正常任务通过最终交付验收后，最终工作区会自动复制到项目根目录
  ``deliverables/``；内置演示案例由构建脚本另行输出到 ``examples/``。

执行是后台线程驱动的，HTTP 请求只负责启动/查询/停止/人工决定，不会占用
请求线程等待模型调用。
"""

from __future__ import annotations

import copy
import json
import logging
import os
import re
import shutil
import tempfile
import threading
import time
import uuid
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from backend.shared.config import AGENTS, ROOT
from .agent_workspace import (
    AgentWorkspace,
    WorkspaceError,
    safe_path_segment,
    workspace_for_run,
)
from .coding_agent import (
    AgentCancelled,
    AgentConfigError,
    CodingAgent,
    normalize_verification,
    split_acceptance,
)
from .execution_runtime import (
    ExecutionError,
    ExecutionGateError,
    execution_gate_reason,
)
from backend.shared.engine.graph import topological_order
from backend.shared.engine.llm_client import LLMClient, LLMError

LOGGER = logging.getLogger(__name__)

MAX_EVENTS = 2400
RUN_ID_PATTERN = re.compile(r"(?P<plan_id>[A-Za-z0-9_-]{4,40})-[0-9]{14}-[0-9a-f]{4}")
DELIVERABLE_IGNORE = shutil.ignore_patterns(
    ".git",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "*.pyc",
    ".venv",
    "venv",
)
_INVALID_PATH_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
DELIVERY_ACCEPTANCE = [
    "工作区包含完成全部任务所需的真实交付文件，内容完整，不是占位或伪造产物。",
    "存在 README 或等效使用说明，能说明如何启动或使用交付物。",
    "可在当前工作区实际运行必要的测试、构建或验证命令，并得到通过结果。",
    "交付物满足原始需求的核心范围，关键功能不是空壳。",
]


def _deliverable_project_name(plan: dict, plan_id: str) -> str:
    """给正常任务的交付物取一个可读的名称，优先使用任务计划里的项目名。"""
    decomposition = plan.get("task_decomposition") if isinstance(plan, dict) else None
    if isinstance(decomposition, dict):
        source = decomposition.get("source")
        if isinstance(source, dict):
            for key in ("project_name",):
                value = str(source.get(key) or "").strip()
                if value:
                    return value
            context = source.get("context")
            if isinstance(context, dict):
                value = str(context.get("project_name") or "").strip()
                if value:
                    return value
    requirement = plan.get("requirement") if isinstance(plan, dict) else None
    if isinstance(requirement, dict):
        for key in ("raw", "summary"):
            value = str(requirement.get(key) or "").strip()
            if value:
                return value
    elif isinstance(requirement, str) and requirement.strip():
        return requirement.strip()
    meta = plan.get("meta") if isinstance(plan, dict) else None
    if isinstance(meta, dict):
        for key in ("source_project_name", "project_name", "spec_title"):
            value = str(meta.get(key) or "").strip()
            if value:
                return value
    return f"deliverable-{plan_id[:8]}"


def _safe_deliverable_name(value: str, fallback: str = "deliverable") -> str:
    cleaned = _INVALID_PATH_CHARS.sub("-", str(value or "")).strip(" .-")
    cleaned = re.sub(r"\s+", "-", cleaned)
    return cleaned[:48].strip(" .-") or fallback


class AgentExecutionError(ExecutionError):
    """Agent 执行请求不合法或执行器不可用。"""


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _display_path(path: Path) -> str:
    resolved = Path(path).resolve()
    try:
        return resolved.relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return str(resolved)


def _relative_workspace(root: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return str(path)


def _redact_text(text: str, secrets: list[str]) -> str:
    value = str(text or "")
    for secret in secrets:
        if secret and len(secret) >= 6:
            value = value.replace(secret, "***")
    return value


def _redact_failed_tool(tool: Any, secrets: list[str]) -> dict | None:
    if not isinstance(tool, dict):
        return None
    return {
        **tool,
        "command": _redact_text(str(tool.get("command") or ""), secrets),
        "path": _redact_text(str(tool.get("path") or ""), secrets),
        "output_preview": _redact_text(str(tool.get("output_preview") or ""), secrets),
    }


def _downstream_tasks(session: dict, task_id: str) -> list[str]:
    """All direct/indirect dependents of task_id, in execution order."""
    children: dict[str, list[str]] = {}
    for child, parents in (session.get("predecessors") or {}).items():
        for parent in parents or []:
            children.setdefault(parent, []).append(child)
    visited = {task_id}
    queue = list(children.get(task_id, []))
    while queue:
        current = queue.pop(0)
        if current in visited:
            continue
        visited.add(current)
        queue.extend(children.get(current, []))
    order = session.get("order") or []
    return [item for item in order if item in visited and item != task_id]


def _workspace_has_files(workspace: AgentWorkspace) -> bool:
    """Read-only check for any non-.git file in the task workspace."""
    for current, dirs, files in os.walk(workspace.root):
        dirs[:] = [name for name in dirs if name != ".git"]
        if files:
            return True
    return False


def _no_artifact_verification(task: dict, agent_result: Any = None) -> dict:
    """Verification result when the executor produced no files at all."""
    notes = str((getattr(agent_result, "final", None) or {}).get("notes") or "").strip()
    summary = str(getattr(agent_result, "summary", "") or "").strip()
    failure_reason = notes or summary or "执行 Agent 未写出任何交付物。"
    deliverables = "、".join(
        str(item) for item in (task.get("deliverables") or [])[:6] if str(item).strip()
    ) or "任务要求的交付物"
    next_action = (
        "下一轮禁止先反复读取已有设计文档或切换 read_context 偏移；"
        "直接使用上方已提供的设计原文摘录、完整验收标准和交付物要求，"
        f"先落盘「{deliverables}」的入口文件/骨架（长文档或代码先写核心部分再分段补齐），"
        "再针对具体缺口补读原文，完成后调用 submit_task。"
    )
    return {
        "passed": False,
        "raw_passed": False,
        "summary": "执行 Agent 未生成任何交付物，已跳过独立验收以避免浪费 Token。",
        "failure_reason": failure_reason,
        "next_action": next_action,
        "checks": [
            {
                "acceptance_id": criterion["id"],
                "item": criterion["text"] or criterion["id"],
                "passed": False,
                "evidence": "",
                "tool_evidence": [],
                "failed_tool": None,
                "note": "",
                "error": "工作区无任何交付物，执行 Agent 未写出文件。",
            }
            for criterion in task.get("acceptance_checks") or []
        ],
    }


def _human_options(blocked_downstream: list[str]) -> list[dict]:
    skip_description = "跳过当前任务，后续依赖它的任务将标记为阻塞。"
    if blocked_downstream:
        skip_description += "具体阻塞任务：" + "、".join(blocked_downstream) + "。"
    return [
        {
            "id": "retry",
            "label": "重试当前任务",
            "description": "重新创建一个执行 Agent 会话，带着上次验收反馈继续尝试。",
        },
        {
            "id": "skip",
            "label": "跳过并继续",
            "description": skip_description,
        },
        {
            "id": "abort",
            "label": "终止执行",
            "description": "停止本次执行，保留已经完成的任务结果。",
        },
    ]


def _plan_design_context(plan: dict) -> str:
    """从 TaskPlan 的来源上下文提取设计规格，供代码 Agent 参考架构与约束。"""
    decomposition = plan.get("task_decomposition") if isinstance(plan, dict) else None
    if not isinstance(decomposition, dict):
        return ""
    raw_source = decomposition.get("source")
    source = raw_source if isinstance(raw_source, dict) else {}
    raw_context = source.get("context")
    context = raw_context if isinstance(raw_context, dict) else {}
    raw_handoff = context.get("design_handoff")
    handoff = raw_handoff if isinstance(raw_handoff, dict) else {}
    content = str(context.get("design_content") or handoff.get("design_content") or "")
    if not content:
        raw_documents = decomposition.get("documents")
        documents = raw_documents if isinstance(raw_documents, dict) else {}
        content = str(documents.get("orchestration_md") or documents.get("tasks_md") or "")
    return content[:20000]


def _task_acceptance(plan: dict, node: dict) -> tuple[str, list[str]]:
    """优先使用 TaskPlan 的完整验收条目，而不是 Studio 节点的 300 字截断文本。"""
    task_id = str(node.get("id") or "")
    decomposition = plan.get("task_decomposition") if isinstance(plan, dict) else None
    if isinstance(decomposition, dict):
        for task in decomposition.get("tasks") or []:
            if not isinstance(task, dict) or str(task.get("task_id") or "") != task_id:
                continue
            criteria = task.get("acceptance_criteria") or task.get("completion_criteria") or []
            if isinstance(criteria, str):
                criteria = [criteria]
            items = [
                str(item).strip()
                for item in criteria
                if str(item).strip()
            ]
            if items:
                return "；".join(items), items
            break
    acceptance = str(node.get("acceptance") or "")
    return acceptance, split_acceptance(acceptance)


def _task_acceptance_checks(
    node: dict, items: list[str], planned_acceptance: dict[str, str]
) -> list[dict]:
    checks = [
        {"id": identifier, "text": planned_acceptance.get(identifier, ""), "requires_command": True}
        for identifier in dict.fromkeys(node.get("acceptance_ids") or [])
    ]
    mapped_texts = {check["text"] for check in checks}
    checks.extend(
        {"id": f"local:{node['id']}:{index:02d}", "text": item}
        for index, item in enumerate(dict.fromkeys(items), 1)
        if item not in mapped_texts
    )
    return checks


def _derived_phase_acceptance(node: dict) -> list[str]:
    """M5 的设计/交付任务以评审门和质量门为准，可能没有需求级验收文本。

    真实 Agent 执行仍需要可核查的完成条件：从任务声明的交付物派生最低限度的
    验收项，交给独立验收 Agent 读取/检查，不虚构测试结果。
    """
    deliverables = [
        str(item).strip()
        for item in (node.get("deliverables") or [])
        if str(item).strip()
    ]
    title = str(node.get("name") or node.get("id") or "任务")
    first = (
        "交付物已写入工作区且内容完整：" + "、".join(deliverables[:6]) + "。"
        if deliverables
        else f"任务「{title}」声明的交付内容已写入工作区并可核对。"
    )
    return [first, "交付物与任务说明一致，可被后续任务读取使用或复核。"]


class AgentExecutionManager:
    """线程安全的 Agent 任务执行会话管理器。"""

    def __init__(
        self,
        *,
        settings=None,
        llm_factory: Callable | None = None,
        workspace_root: str | Path | None = None,
        deliverables_root: str | Path | None = None,
        publish_deliverables: bool = True,
        max_retries: int | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._sessions: dict[str, dict] = {}
        self._runtimes: dict[str, dict] = {}
        self._plan_settings: dict[str, Any] = {}
        self._settings = settings
        self._llm_factory = llm_factory
        self._workspace_root = Path(workspace_root) if workspace_root else None
        self._deliverables_root = Path(deliverables_root) if deliverables_root else None
        self._publish_deliverables = bool(publish_deliverables)
        self._max_retries_override = max_retries

    # ------------------------------------------------------------------ 配置
    def configure(self, settings) -> None:
        with self._lock:
            self._settings = settings

    def set_llm_factory(self, factory: Callable | None) -> None:
        with self._lock:
            self._llm_factory = factory

    def _make_llm(self, settings) -> LLMClient:
        with self._lock:
            factory = self._llm_factory
        if factory is not None:
            return factory(settings)
        client_settings = replace(
            settings,
            api_key=settings.effective_coding_api_key,
            base_url=settings.effective_coding_base_url,
            model=settings.effective_coding_model,
            temperature=settings.coding_temperature,
            timeout=settings.coding_timeout,
        )
        return LLMClient(client_settings)

    @staticmethod
    def _secrets(settings) -> list[str]:
        return [
            item
            for item in (
                getattr(settings, "api_key", ""),
                getattr(settings, "coding_api_key", ""),
                getattr(settings, "execution_api_key", ""),
                getattr(settings, "api_access_key", ""),
            )
            if item
        ]

    def _workspace_root_for(self, settings) -> Path:
        with self._lock:
            override = self._workspace_root
        return override if override is not None else settings.workspace_root

    def _deliverables_root_for(self) -> Path:
        with self._lock:
            override = self._deliverables_root
            workspace_override = self._workspace_root
        if override is not None:
            return override
        if workspace_override is not None:
            # 测试或自定义工作区运行时，把正常交付物放在工作区旁边的
            # deliverables/，避免测试污染仓库根目录。
            return workspace_override.parent / "deliverables"
        return ROOT / "deliverables"

    # ------------------------------------------------------------------ 启动
    def resume(self, run_id: str, plan: dict) -> dict:
        """Restart only the unfinished tasks, using the same gate as a new run."""
        with self._lock:
            found = self.get_run(run_id, self._settings)
            if not found:
                raise ExecutionGateError("找不到原执行记录。")
            saved, source = found
            plan_id = saved["plan_id"]
            active = self._sessions.get(plan_id)
            thread = self._runtimes.get(plan_id, {}).get("thread")
            if (thread and thread.is_alive()) or (active and active["status"] == "running"):
                raise ExecutionGateError("当前计划正在执行，请勿重复续跑。")
            if active and active["run_id"] != run_id and active["status"] == "waiting_human":
                raise ExecutionGateError("另一次执行正在等待人工决定。")
            if not self.can_resume(saved, source):
                raise ExecutionGateError("此状态不允许续跑；归档失败请单独重试归档。")
            try:
                return self.start(plan_id, plan, _resume=saved)
            except ExecutionError:
                raise
            except (KeyError, TypeError, ValueError, AttributeError, OSError, WorkspaceError) as exc:
                raise ExecutionGateError("无法验证执行记录或工作区，请检查原始文件。") from exc

    @staticmethod
    def can_resume(session: dict, source: str) -> bool:
        status = session.get("status")
        if session.get("execution_mode") != "agent" or (session.get("delivery") or {}).get("passed"):
            return False
        return status in {"failed", "cancelled", "waiting_human", "completed_with_issues"} or (
            source == "saved" and status == "running"
        )

    def start(self, plan_id: str, plan: dict, *, inject_conflict: bool = False,
              _resume: dict | None = None) -> dict:
        with self._lock:
            settings = self._settings
            existing = self._sessions.get(plan_id)
            if existing is not None and existing.get("status") == "running":
                raise AgentExecutionError("当前计划正在执行真实 Agent；请先停止再重新开始。")
        if settings is None:
            raise AgentExecutionError("尚未配置 Agent 执行器。")
        if not getattr(settings, "coding_configured", False):
            raise AgentExecutionError(
                "尚未配置编码模型：请在 .env 中设置 LLM_API_KEY 或 CODING_LLM_API_KEY。"
            )
        gate_reason = execution_gate_reason(plan, simulated=False)
        if gate_reason:
            raise ExecutionGateError(f"计划未通过执行就绪门禁：{gate_reason}")
        nodes = plan.get("nodes") or []
        if not nodes:
            raise AgentExecutionError("当前方案没有任务节点，无法执行")
        ids = [str(node.get("id")) for node in nodes if node.get("id")]
        if len(set(ids)) != len(ids):
            raise AgentExecutionError("任务节点 ID 重复，无法建立唯一执行顺序；请先修正任务图。")
        edges = [
            {"from": edge.get("from"), "to": edge.get("to")}
            for edge in (plan.get("edges") or [])
            if edge.get("from") in ids and edge.get("to") in ids
        ]
        order = topological_order(ids, edges)
        if order is None:
            raise AgentExecutionError("任务依赖存在环，无法按依赖顺序执行；请先在工作流程图中断开循环依赖。")
        predecessors: dict[str, list[str]] = {item: [] for item in ids}
        for edge in edges:
            predecessors[edge["to"]].append(edge["from"])

        task_plan = plan.get("task_decomposition") or {}
        source = task_plan.get("source") or {}
        planned_acceptance = {
            row["id"]: row["text"]
            for requirement in source.get("requirements") or []
            for row in requirement.get("acceptance") or []
            if row.get("id") and row.get("text")
        }
        tasks: dict[str, dict] = {}
        for node in nodes:
            node_id = str(node["id"])
            agent = str(node.get("agent") or "")
            agent_meta = AGENTS.get(agent) or {}
            acceptance, acceptance_items = _task_acceptance(plan, node)
            if not acceptance_items and str(node.get("phase") or "") in {"design", "delivery"}:
                acceptance_items = _derived_phase_acceptance(node)
                acceptance = "；".join(acceptance_items)
            tasks[node_id] = {
                "id": node_id,
                "name": str(node.get("name") or node_id),
                "agent": agent,
                "agent_name": str(node.get("agent_name") or agent_meta.get("name") or agent or "未指派"),
                "agent_role": str(node.get("role") or agent_meta.get("role") or ""),
                "priority": str(node.get("priority") or "P1"),
                "module": str(node.get("module") or ""),
                "effort": node.get("effort"),
                "description": str(node.get("description") or ""),
                "acceptance": acceptance,
                "acceptance_items": acceptance_items,
                "acceptance_checks": _task_acceptance_checks(node, acceptance_items, planned_acceptance),
                "requirement_ids": list(node.get("requirement_ids") or []),
                "design_ids": list(node.get("design_ids") or []),
                "acceptance_ids": list(node.get("acceptance_ids") or []),
                "deliverables": list(node.get("deliverables") or []),
                "steps": list(node.get("steps") or []),
                "inputs": list(node.get("inputs") or []),
                "outputs": list(node.get("outputs") or []),
                "scope_paths": list(node.get("scope_paths") or []),
                "write_scope": str(node.get("write_scope") or ""),
                "verification_commands": list(node.get("verification_commands") or []),
                "verification_probes": list(node.get("verification_probes") or []),
                "verification_statement": str(node.get("verification_statement") or ""),
                "verification_method": str(node.get("verification_method") or ""),
                "evidence_required": list(node.get("evidence_required") or []),
                "phase": str(node.get("phase") or ""),
                "owner_role": str(node.get("owner_role") or ""),
                "status": "pending",
                "attempts": 0,
                "retries": 0,
                "failure_count": 0,
                "result": None,
                "conflicts": [],
                "history": [],
                "verification": None,
                "started_at": None,
                "finished_at": None,
                "checkpoint": "",
            }
        missing = [
            task["id"] for task in tasks.values()
            if not task["acceptance_checks"] or any(not row["text"] for row in task["acceptance_checks"])
        ]
        if missing:
            raise AgentExecutionError(
                "以下任务缺少验收标准或无法匹配验收 ID，不能进入真实 Agent 执行："
                + "、".join(missing)
                + "。请补充任务验收条件或重新生成上游任务计划。"
            )

        requirement = (
            (plan.get("requirement") or {}).get("raw")
            if isinstance(plan.get("requirement"), dict)
            else str(plan.get("requirement") or "")
        )
        design_context = _plan_design_context(plan)
        project_name = _deliverable_project_name(plan, plan_id)
        run_id = f"{plan_id}-{datetime.now().strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:4]}"
        workspace_root = self._workspace_root_for(settings)
        if _resume is None:
            workspace_dir = workspace_for_run(workspace_root, plan_id, run_id)
        else:
            run_id = _resume["run_id"]
            workspace_dir = workspace_root.expanduser().resolve() / safe_path_segment(plan_id) / run_id
            git_dir = workspace_dir / ".git"
            if not git_dir.is_dir() or git_dir.resolve() != git_dir:
                raise ExecutionGateError("原工作区不存在或 Git 检查点目录异常。")
        max_retries = (
            int(self._max_retries_override)
            if self._max_retries_override is not None
            else int(getattr(settings, "agent_max_retries", 2))
        )
        workspace = AgentWorkspace(
            workspace_dir,
            initialize_git=_resume is None,
            allow_install=bool(getattr(settings, "agent_allow_install", False)),
            command_timeout=float(getattr(settings, "agent_command_timeout", 120.0)),
        )
        meta = plan.get("meta") or {}
        try:
            plan_revision = int((task_plan if task_plan else meta).get("revision") or 1)
        except (TypeError, ValueError):
            plan_revision = 1
        session: dict[str, Any] = {
            "plan_id": plan_id,
            "run_id": run_id,
            "plan_version": {
                "revision": plan_revision,
                "task_plan_id": task_plan.get("plan_id") or meta.get("task_plan_id"),
                "version": task_plan.get("plan_version") or meta.get("task_plan_version"),
                "source_requirement_version": (
                    task_plan.get("source_requirement_version") or meta.get("source_requirement_version")
                ),
            },
            "requirement": requirement,
            "design_context": design_context,
            "project_name": project_name,
            "publish_deliverables": bool(self._publish_deliverables),
            "deliverable": None,
            "status": "running",
            "phase": "queued",
            "started_at": _now(),
            "finished_at": None,
            "current_task": None,
            "order": order,
            "predecessors": predecessors,
            "tasks": tasks,
            "events": [],
            "human": None,
            "execution_mode": "agent",
            "execution_backend": "agent",
            "executor_endpoint": "",
            "workspace": _display_path(workspace_dir),
            "workspace_meta": workspace.snapshot_meta(),
            "model": str(getattr(settings, "effective_coding_model", "")),
            "max_retries": max_retries,
            "acceptance_gaps": [],
            "summary": {
                "total": len(tasks),
                "completed": 0,
                "skipped": 0,
                "failed": 0,
                "blocked": 0,
                "waiting_human": 0,
            },
            "delivery": None,
            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
            "stats": {
                "attempts": 0,
                "tool_calls": 0,
                "commands": 0,
                "retries": 0,
            },
            "execution_record": _display_path(
                workspace_dir.parent / f"{workspace_dir.name}.execution.json"
            ),
        }
        if _resume is not None:
            self._restore_tasks(session, _resume, workspace)
            self._refresh_summary(session)
        self._event(
            session,
            "断点续跑" if _resume else "执行开始",
            f"内置代码 Agent 真实执行：共 {len(tasks)} 个任务；模型 {session['model']}；"
            f"工作区 {session['workspace']}；自动返工上限 {max_retries} 次。",
            kind="status",
        )
        with self._lock:
            if self._sessions.get(plan_id, {}).get("status") == "running":
                raise ExecutionGateError("当前计划正在执行。")
            if plan_id in self._runtimes:
                old = self._runtimes[plan_id]
                old_cancel = old.get("cancel")
                if old_cancel is not None:
                    old_cancel.set()
            if _resume is not None:
                self._persist_session(session, required=True)
            self._sessions[plan_id] = session
            self._plan_settings[plan_id] = settings
            self._runtimes[plan_id] = {
                "run_id": run_id,
                "cancel": threading.Event(),
                "thread": None,
                "epoch": 0,
            }
            if _resume is None:
                self._persist_session(session)
        self._spawn_worker(plan_id)
        return self.get(plan_id) or copy.deepcopy(session)

    @staticmethod
    def _restore_tasks(session: dict, saved: dict, workspace: AgentWorkspace) -> None:
        for key in ("plan_version", "order", "predecessors", "requirement", "design_context"):
            if session[key] != saved[key]:
                raise ExecutionGateError("计划版本、依赖或设计已变化，请重新执行。")
        if saved["tasks"].keys() != session["tasks"].keys():
            raise ExecutionGateError("任务集合发生变化。")
        runtime = {"status", "attempts", "retries", "failure_count", "result", "conflicts",
                   "history", "verification", "started_at", "finished_at", "checkpoint"}
        completed = set()
        checkpoints = set()
        for tid in session["order"]:
            task = session["tasks"][tid]
            old = saved["tasks"][tid]
            if any(old[k] != v for k, v in task.items() if k not in runtime):
                raise ExecutionGateError(f"{tid} 任务定义或验收标准已变化。")
            if old["status"] != "completed":
                for key in ("attempts", "retries", "history", "conflicts", "last_feedback"):
                    if key in old:
                        task[key] = old[key]
                continue
            if not completed.issuperset(session["predecessors"][tid]):
                raise ExecutionGateError(f"{tid} 的前置任务未完成。")
            verification = old.get("verification") or {}
            last = (old.get("history") or [{}])[-1]
            checks = verification.get("checks") or []
            if not (old.get("result", {}).get("verified") is True and last.get("passed") is True
                    and last.get("attempt") == old["attempts"] and last.get("verification") == verification
                    and verification.get("passed") is True and old.get("checkpoint")
                    and old["result"].get("checkpoint") == old["checkpoint"]):
                raise ExecutionGateError(f"{tid} 缺少已通过的验收记录或检查点。")
            for criterion in task["acceptance_checks"]:
                rows = [r for r in checks if r["acceptance_id"] == criterion["id"]]
                if len(rows) != 1 or not normalize_verification(
                    {"passed": verification["raw_passed"], "checks": rows},
                    [criterion], rows[0]["tool_evidence"],
                )["passed"]:
                    raise ExecutionGateError(f"{tid} 验收证据不完整，不能跳过。")
            completed.add(tid)
            checkpoints.add(old["checkpoint"])
            session["tasks"][tid] = old
        if completed and not workspace.matches_checkpoints(checkpoints):
            raise ExecutionGateError("已验收的工作区文件或 Git 检查点已变化，请核对后重试。")
        for key in ("started_at", "events", "stats", "usage"):
            session[key] = saved[key]
        session["resumes"] = [*saved.get("resumes", []), {
            "at": _now(), "from_phase": saved["phase"], "from_task": saved.get("current_task"),
            "retained": [tid for tid in session["order"] if tid in completed],
            "previous_delivery": saved.get("delivery"),
        }]

    # ------------------------------------------------------------------ 查询 / 控制
    def get(self, plan_id: str) -> dict | None:
        with self._lock:
            session = self._sessions.get(plan_id)
            return copy.deepcopy(session) if session else None

    def get_run(self, run_id: str, settings) -> tuple[dict, str] | None:
        """读取指定运行，不把历史记录装回当前执行会话。"""
        match = RUN_ID_PATTERN.fullmatch(run_id)
        if not match:
            return None
        plan_id = match["plan_id"]
        session = self.get(plan_id)
        if session and session.get("run_id") == run_id and session.get("execution_mode") == "agent":
            return session, "live"
        root = self._workspace_root_for(settings).expanduser().resolve()
        record = root / safe_path_segment(plan_id) / f"{safe_path_segment(run_id)}.execution.json"
        try:
            if record.resolve() != record:
                return None
            session = json.loads(record.read_text(encoding="utf-8"))
        except (OSError, ValueError, RuntimeError):
            return None
        if (
            isinstance(session, dict)
            and session.get("run_id") == run_id
            and session.get("plan_id") == plan_id
            and session.get("execution_mode") == "agent"
            and isinstance(session.get("tasks"), dict)
        ):
            return session, "saved"
        return None

    def latest_resumable_run(self, plan_id: str, settings) -> str | None:
        """Find the newest saved run eligible for resume (including after a restart)."""
        root = self._workspace_root_for(settings).expanduser().resolve() / safe_path_segment(plan_id)
        if not root.is_dir():
            return None
        candidates: list[tuple[float, str]] = []
        try:
            for path in root.glob("*.execution.json"):
                run_id = path.name[: -len(".execution.json")]
                if not RUN_ID_PATTERN.fullmatch(run_id):
                    continue
                try:
                    if path.resolve() != path:
                        continue
                    session = json.loads(path.read_text(encoding="utf-8"))
                    mtime = path.stat().st_mtime
                except (OSError, ValueError, RuntimeError):
                    continue
                if (
                    isinstance(session, dict)
                    and session.get("run_id") == run_id
                    and session.get("plan_id") == plan_id
                    and self.can_resume(session, "saved")
                ):
                    candidates.append((mtime, run_id))
        except OSError:
            return None
        return max(candidates)[1] if candidates else None

    @staticmethod
    def can_retry_archive(session: dict, record_source: str) -> bool:
        status = (session.get("deliverable") or {}).get("status")
        return (
            session.get("publish_deliverables") is True
            and (session.get("delivery") or {}).get("passed") is True
            and (status == "failed" or (status == "publishing" and record_source == "saved"))
        )

    def retry_archive(self, run_id: str, settings) -> tuple[dict, str] | None:
        """仅归档已验收的工作区。重复提交返回该次运行现有的交付物。"""
        with self._lock:
            found = self.get_run(run_id, settings)
            if found is None:
                return None
            session, record_source = found
            if (session.get("deliverable") or {}).get("status") == "published":
                return session, record_source
            if not self.can_retry_archive(session, record_source):
                raise ExecutionGateError("本次运行没有可重试的归档，请先完成最终验收。")
            if record_source == "live":
                session = self._sessions[session["plan_id"]]
                settings = self._plan_settings.get(session["plan_id"]) or settings
            self._archive_session(session, settings)
            session["finished_at"] = session.get("finished_at") or _now()
            self._persist_session(session)
            return copy.deepcopy(session), record_source

    def run_artifact_root(self, session: dict, settings) -> tuple[Path | None, str | None]:
        """优先使用该次运行的归档，必要时读取原工作区。"""
        deliverable = session.get("deliverable") or {}
        raw = deliverable.get("path") if deliverable.get("status") == "published" else None
        if raw:
            archive = ROOT / Path(raw)
            base = self._deliverables_root_for().resolve()
            try:
                resolved = archive.resolve()
                if resolved == base / archive.name and resolved.is_dir():
                    return resolved, "deliverable"
            except (OSError, RuntimeError):
                pass
        root = self._workspace_root_for(settings).expanduser().resolve()
        workspace = root / safe_path_segment(session["plan_id"]) / safe_path_segment(session["run_id"])
        try:
            if workspace.resolve() == workspace and workspace.is_dir():
                return workspace, "workspace"
        except (OSError, RuntimeError):
            pass
        return None, None

    def register_snapshot(self, plan_id: str, state: dict) -> None:
        """登记只读历史会话（用于预置演示案例，不启动后台线程）。"""
        if not isinstance(state, dict) or not state.get("tasks"):
            raise AgentExecutionError("执行记录快照格式不正确。")
        with self._lock:
            self._sessions[plan_id] = copy.deepcopy(state)
            self._runtimes.pop(plan_id, None)
            self._plan_settings.pop(plan_id, None)

    def clear(self, plan_id: str) -> None:
        with self._lock:
            runtime = self._runtimes.pop(plan_id, None)
            if runtime and runtime.get("cancel") is not None:
                runtime["cancel"].set()
            self._sessions.pop(plan_id, None)
            self._plan_settings.pop(plan_id, None)

    def stop(self, plan_id: str) -> dict:
        with self._lock:
            session = self._sessions.get(plan_id)
            if session is None:
                raise AgentExecutionError("尚未开始执行")
            if session.get("status") not in {"running", "waiting_human"}:
                return copy.deepcopy(session)
            runtime = self._runtimes.get(plan_id)
            if runtime and runtime.get("cancel") is not None:
                runtime["cancel"].set()
            current = session.get("current_task")
            if current and current in session["tasks"]:
                task = session["tasks"][current]
                task["status"] = "cancelled"
                task["finished_at"] = _now()
                task["result"] = {
                    "summary": "用户停止了执行。",
                    "output": "",
                    "artifacts": [],
                    "checks": [],
                    "error": "执行被用户中止",
                    "needs_human": False,
                    "mode": "agent",
                    "verified": False,
                }
            session["status"] = "cancelled"
            session["phase"] = "cancelled"
            session["current_task"] = None
            session["human"] = None
            session["finished_at"] = _now()
            self._event(session, "执行停止", "用户手动停止了本次真实 Agent 执行。", kind="status")
            self._refresh_summary(session)
            self._persist_session(session)
            return copy.deepcopy(session)

    def decide(self, plan_id: str, option: str, note: str = "") -> dict:
        with self._lock:
            session = self._sessions.get(plan_id)
            if session is None:
                raise AgentExecutionError("尚未开始执行")
            human = session.get("human")
            if not human:
                raise AgentExecutionError("当前没有待人工处理的问题")
            if option not in {"retry", "skip", "abort"}:
                raise AgentExecutionError("人工决定必须是 retry / skip / abort")
            task = session["tasks"].get(human["task_id"])
            if task is None:
                raise AgentExecutionError("待处理任务已不存在")
            session["human"] = None
            session["current_task"] = None
            if option == "abort":
                task["status"] = "failed"
                task["finished_at"] = _now()
                result = task.get("result") or {"output": "", "checks": []}
                result.update(
                    {
                        "summary": "人工决定终止执行。",
                        "error": human.get("problem", ""),
                        "needs_human": False,
                    }
                )
                task["result"] = result
                session["status"] = "cancelled"
                session["phase"] = "cancelled"
                session["finished_at"] = _now()
                self._refresh_summary(session)
                self._event(session, "人工终止", note or "人工决定终止执行。", kind="status")
                self._persist_session(session)
                return copy.deepcopy(session)
            if option == "skip":
                task["status"] = "skipped"
                task["finished_at"] = _now()
                result = {
                    **(task.get("result") or {"output": "", "checks": []}),
                    "summary": "人工决定跳过该任务，继续后续任务。",
                    "error": human.get("problem", ""),
                    "needs_human": False,
                    "verified": False,
                }
                task["result"] = result
                session["status"] = "running"
                session["phase"] = "queued"
                self._event(session, "人工跳过", f"{task['id']} 已跳过。{note}", kind="status")
                self._persist_session(session)
                self._spawn_worker(plan_id)
                return copy.deepcopy(session)
            # retry
            task["status"] = "pending"
            task["finished_at"] = None
            task["failure_count"] = 0
            task["result"] = None
            task["verification"] = None
            session["status"] = "running"
            session["phase"] = "queued"
            self._event(session, "人工重试", f"{task['id']} 将重新执行。{note}", kind="status")
            self._persist_session(session)
            self._spawn_worker(plan_id)
            return copy.deepcopy(session)

    # ------------------------------------------------------------------ 后台线程
    def _spawn_worker(self, plan_id: str) -> None:
        with self._lock:
            runtime = self._runtimes.get(plan_id)
            if runtime is None:
                return
            runtime["epoch"] = int(runtime.get("epoch") or 0) + 1
            epoch = runtime["epoch"]
            cancel = threading.Event()
            runtime["cancel"] = cancel
            run_id = runtime["run_id"]
            worker = threading.Thread(
                target=self._worker,
                args=(plan_id, run_id, cancel, epoch),
                daemon=True,
                name=f"agent-run-{plan_id[:16]}",
            )
            runtime["thread"] = worker
        worker.start()

    def _worker(self, plan_id: str, run_id: str, cancel: threading.Event, epoch: int) -> None:
        def stale() -> bool:
            with self._lock:
                runtime = self._runtimes.get(plan_id)
                return (
                    runtime is None
                    or runtime.get("run_id") != run_id
                    or int(runtime.get("epoch") or 0) != epoch
                )

        try:
            while True:
                if cancel.is_set() or stale():
                    return
                with self._lock:
                    session = self._sessions.get(plan_id)
                    if session is None or session.get("run_id") != run_id:
                        return
                    if session.get("status") != "running":
                        return
                next_id = self._pick_next_task(plan_id, run_id)
                if next_id is None:
                    self._complete_session(plan_id, run_id, cancel)
                    return
                self._process_task(plan_id, run_id, next_id, cancel)
                with self._lock:
                    session = self._sessions.get(plan_id)
                    if session is None or session.get("run_id") != run_id:
                        return
                    if session.get("status") != "running" or cancel.is_set() or stale():
                        return
        except Exception as exc:  # noqa: BLE001 - 后台线程必须留下可诊断状态
            LOGGER.exception("Agent 执行线程异常：plan=%s run=%s", plan_id, run_id)
            self._mark_worker_failure(plan_id, run_id, exc)
        finally:
            with self._lock:
                runtime = self._runtimes.get(plan_id)
                if (
                    runtime
                    and runtime.get("run_id") == run_id
                    and int(runtime.get("epoch") or 0) == epoch
                ):
                    runtime["thread"] = None

    def _plan_settings_for(self, plan_id: str):
        with self._lock:
            return self._plan_settings.get(plan_id)

    def _pick_next_task(self, plan_id: str, run_id: str) -> str | None:
        with self._lock:
            session = self._sessions.get(plan_id)
            if session is None or session.get("run_id") != run_id or session.get("status") != "running":
                return None
            for task_id in session["order"]:
                task = session["tasks"].get(task_id)
                if not task or task.get("status") != "pending":
                    continue
                parents = [
                    session["tasks"].get(parent_id)
                    for parent_id in session["predecessors"].get(task_id, [])
                ]
                parents = [parent for parent in parents if parent is not None]
                blocked = [
                    parent for parent in parents
                    if parent.get("status") in {"failed", "blocked", "cancelled", "skipped"}
                ]
                if blocked:
                    task["status"] = "blocked"
                    task["finished_at"] = _now()
                    task["result"] = {
                        "summary": "前置任务未成功完成，当前任务被阻塞。",
                        "output": "",
                        "artifacts": [],
                        "checks": [],
                        "error": "依赖未完成：" + "、".join(parent["id"] for parent in blocked),
                        "needs_human": False,
                        "mode": "agent",
                        "verified": False,
                    }
                    self._event(
                        session,
                        "任务阻塞",
                        f"{task_id} 因前置任务 {'、'.join(parent['id'] for parent in blocked)} 未完成而阻塞。",
                        kind="status",
                        task_id=task_id,
                    )
                    self._persist_session(session)
                    continue
                if all(parent.get("status") == "completed" for parent in parents):
                    return task_id
            return None

    # ------------------------------------------------------------------ 单任务
    def _process_task(
        self, plan_id: str, run_id: str, task_id: str, cancel: threading.Event
    ) -> None:
        settings = self._plan_settings_for(plan_id)
        if settings is None:
            return
        with self._lock:
            session = self._sessions.get(plan_id)
            if session is None or session.get("run_id") != run_id:
                return
            if session.get("status") != "running" or cancel.is_set():
                return
            task = session["tasks"][task_id]
            task["status"] = "running"
            if not task.get("started_at"):
                task["started_at"] = _now()
            task["failure_count"] = 0
            session["current_task"] = task_id
            session["phase"] = "executing"
            workspace_display = session.get("workspace") or ""
            self._persist_session(session)
        workspace_path = Path(workspace_display)
        if not workspace_path.is_absolute():
            workspace_path = ROOT / workspace_path
        workspace = AgentWorkspace(
            workspace_path,
            allow_install=bool(getattr(settings, "agent_allow_install", False)),
            command_timeout=float(getattr(settings, "agent_command_timeout", 120.0)),
            initialize_git=False,
        )
        secrets = self._secrets(settings)
        try:
            llm = self._make_llm(settings)
        except Exception as exc:  # noqa: BLE001
            self._fail_task_as_human(plan_id, run_id, task_id, "无法创建编码模型客户端", str(exc))
            return

        local_retries = 0
        evidence_failure_streak = 0
        previous_failed_ids: set[str] = set()
        while True:
            if cancel.is_set():
                return
            with self._lock:
                session = self._sessions.get(plan_id)
                if session is None or session.get("run_id") != run_id:
                    return
                if session.get("status") != "running" or cancel.is_set():
                    return
                task = session["tasks"][task_id]
                task["attempts"] += 1
                attempt_no = task["attempts"]
                session["stats"]["attempts"] += 1
                session["phase"] = "executing"
                session["current_task"] = task_id
                self._event(
                    session,
                    "任务开始",
                    f"{task_id} {task['name']} · {task['agent_name']} · 第 {attempt_no} 次执行"
                    + (f"（自动返工第 {local_retries} 次）" if local_retries else ""),
                    kind="status",
                    task_id=task_id,
                    attempt=attempt_no,
                )
                self._persist_session(session)
                plan_summary = self._plan_for_context(session)
                upstream = self._upstream_results(session)
                task_copy = copy.deepcopy(task)
                requirement = session["requirement"]
            feedback = self._last_feedback(task_copy)
            agent_context = {
                "requirement": requirement,
                "design_context": session.get("design_context") or "",
                "plan": plan_summary,
                "upstream_results": upstream,
            }
            def emit_agent(event: dict) -> None:
                self._record_tool_event(
                    plan_id, run_id, task_id, attempt_no, "executor", event
                )

            started_perf = time.perf_counter()
            agent_result = None
            agent_error = ""
            fatal = False
            try:
                executor = CodingAgent(
                    workspace,
                    llm,
                    mode="execute",
                    max_turns=int(getattr(settings, "agent_max_turns", 40)),
                    max_tokens=int(getattr(settings, "agent_max_tokens", 8192)),
                    max_commands=int(getattr(settings, "agent_max_commands", 80)),
                    tool_protocol=str(getattr(settings, "agent_tool_protocol", "auto") or "auto"),
                    emit=emit_agent,
                    secrets=secrets,
                    cancel_check=cancel.is_set,
                    workspace_has_files=_workspace_has_files(workspace),
                )
                agent_result = executor.run(task_copy, agent_context, feedback=feedback)
            except AgentCancelled:
                return
            except Exception as exc:  # noqa: BLE001
                agent_error = _redact_text(str(exc), secrets)
                if isinstance(exc, LLMError) and exc.status in {401, 403, 404}:
                    fatal = True
                if isinstance(exc, AgentConfigError):
                    fatal = True
            if cancel.is_set():
                return
            if agent_result is not None:
                self._accumulate_usage(plan_id, run_id, agent_result.usage)
            if agent_result is None:
                self._record_attempt(
                    plan_id,
                    run_id,
                    task_id,
                    attempt_no=attempt_no,
                    agent_summary="",
                    agent_final={},
                    agent_usage={},
                    agent_turns=0,
                    agent_protocol="",
                    agent_commands=0,
                    verification=None,
                    passed=False,
                    error=agent_error or "执行 Agent 未返回结果",
                    duration_ms=int((time.perf_counter() - started_perf) * 1000),
                )
                if fatal or local_retries >= int(getattr(settings, "agent_max_retries", 2)):
                    self._fail_task_as_human(
                        plan_id,
                        run_id,
                        task_id,
                        "执行 Agent 调用失败",
                        agent_error or "模型调用失败",
                        attempt=attempt_no,
                    )
                    return
                local_retries += 1
                with self._lock:
                    session = self._sessions.get(plan_id)
                    if session and session.get("run_id") == run_id:
                        session["tasks"][task_id]["retries"] += 1
                        session["stats"]["retries"] += 1
                        session["tasks"][task_id]["failure_count"] = local_retries
                        session["tasks"][task_id]["last_feedback"] = {
                            "error": agent_error,
                            "summary": f"上一轮执行失败：{agent_error}",
                            "checks": [],
                        }
                        self._event(
                            session,
                            "自动返工",
                            f"{task_id} 执行失败，准备第 {local_retries} 次自动返工：{agent_error}",
                            kind="status",
                            task_id=task_id,
                            attempt=attempt_no,
                        )
                        self._persist_session(session)
                continue

            # ------------------------------------------------------------------ 独立验收
            verification = None
            verification_error = ""
            verification_usage: dict = {}
            verification_turns = 0
            if not _workspace_has_files(workspace):
                verification = _no_artifact_verification(task_copy, agent_result)
                with self._lock:
                    session = self._sessions.get(plan_id)
                    if session is None or session.get("run_id") != run_id:
                        return
                    if session.get("status") != "running" or cancel.is_set():
                        return
                    self._event(
                        session,
                        "跳过独立验收",
                        f"{task_id} 工作区无任何交付物，已跳过独立验收以避免浪费 Token。",
                        kind="warning",
                        task_id=task_id,
                        attempt=attempt_no,
                    )
            else:
                with self._lock:
                    session = self._sessions.get(plan_id)
                    if session is None or session.get("run_id") != run_id:
                        return
                    if session.get("status") != "running" or cancel.is_set():
                        return
                    session["phase"] = "verifying"
                    self._event(
                        session,
                        "独立验收",
                        f"{task_id} 提交执行结果，开始独立验收 Agent 检查。",
                        kind="status",
                        task_id=task_id,
                        attempt=attempt_no,
                    )
                    self._persist_session(session)
                    requirement = session["requirement"]
                    plan_summary = self._plan_for_context(session)
                    upstream = self._upstream_results(session)

                def emit_verify(event: dict) -> None:
                    self._record_tool_event(
                        plan_id, run_id, task_id, attempt_no, "verifier", event
                    )

                verifier = None
                try:
                    verifier = CodingAgent(
                        workspace,
                        llm,
                        mode="verify",
                        max_turns=max(8, int(getattr(settings, "agent_max_turns", 40)) // 2),
                        max_tokens=int(getattr(settings, "agent_max_tokens", 8192)),
                        max_commands=int(getattr(settings, "agent_max_commands", 80)),
                        tool_protocol=str(getattr(settings, "agent_tool_protocol", "auto") or "auto"),
                        emit=emit_verify,
                        secrets=secrets,
                        cancel_check=cancel.is_set,
                    )
                    verify_result = verifier.run(
                        task_copy,
                        {
                            "requirement": requirement,
                            "design_context": session.get("design_context") or "",
                            "plan": plan_summary,
                            "agent_summary": agent_result.summary,
                        },
                    )
                    verification_usage = verify_result.usage
                    verification_turns = verify_result.turns
                    self._accumulate_usage(plan_id, run_id, verification_usage)
                    verification = normalize_verification(
                        verify_result.final,
                        task_copy["acceptance_checks"],
                        verify_result.tool_events,
                    )
                    verification["usage"] = verification_usage
                    verification["turns"] = verification_turns
                except AgentCancelled:
                    return
                except Exception as exc:  # noqa: BLE001
                    verification_error = _redact_text(str(exc), secrets)
                    verification = normalize_verification(
                        {}, task_copy["acceptance_checks"], verifier.tool_events if verifier else [],
                        error=f"独立验收 Agent 未能完成验收：{verification_error}",
                    )
            if cancel.is_set():
                return
            passed = bool(verification and verification.get("passed"))
            failed_ids = {
                str(check.get("acceptance_id") or "")
                for check in (verification or {}).get("checks") or []
                if not check.get("passed")
            }
            evidence_mismatch = bool(
                (verification or {}).get("raw_passed")
                and not passed
                and not verification_error
                and failed_ids
            )
            if evidence_mismatch and failed_ids == previous_failed_ids:
                evidence_failure_streak += 1
            elif evidence_mismatch:
                evidence_failure_streak = 1
            else:
                evidence_failure_streak = 0
            previous_failed_ids = failed_ids
            evidence_breaker = evidence_failure_streak >= 2
            duration_ms = int((time.perf_counter() - started_perf) * 1000)
            self._record_attempt(
                plan_id,
                run_id,
                task_id,
                attempt_no=attempt_no,
                agent_summary=agent_result.summary,
                agent_final=agent_result.final,
                agent_usage=agent_result.usage,
                agent_turns=agent_result.turns,
                agent_protocol=agent_result.protocol,
                agent_commands=agent_result.commands_run,
                verification=verification,
                passed=passed,
                error="" if passed else (verification_error or (verification or {}).get("summary") or "验收未通过"),
                duration_ms=duration_ms,
            )
            if not passed:
                if cancel.is_set():
                    return
                max_retries = int(getattr(settings, "agent_max_retries", 2))
                if local_retries < max_retries and not evidence_breaker:
                    local_retries += 1
                    with self._lock:
                        session = self._sessions.get(plan_id)
                        if session is None or session.get("run_id") != run_id:
                            return
                        task = session["tasks"][task_id]
                        task["retries"] += 1
                        task["failure_count"] = local_retries
                        task["verification"] = verification
                        task["last_feedback"] = verification or {
                            "summary": "验收未通过",
                            "checks": [],
                        }
                        session["stats"]["retries"] += 1
                        self._event(
                            session,
                            "自动返工",
                            f"{task_id} 验收未通过，准备第 {local_retries} 次自动返工："
                            + _redact_text(str((verification or {}).get("summary") or ""), secrets),
                            kind="status",
                            task_id=task_id,
                            attempt=attempt_no,
                        )
                        self._persist_session(session)
                    feedback = [verification]
                    continue
                self._wait_for_human(
                    plan_id,
                    run_id,
                    task_id,
                    agent_result,
                    verification,
                    attempt_no,
                    local_retries,
                    evidence_breaker=evidence_breaker,
                )
                return

            # ------------------------------------------------------------------ 通过：提交 checkpoint
            if cancel.is_set():
                return
            changed: list[str] = []
            try:
                changed = workspace.changed_files()
                commit = workspace.commit(f"task {task_id}: {task_copy.get('name') or task_id}")
            except (OSError, WorkspaceError) as exc:
                commit = {"ok": False, "error": str(exc)}
            with self._lock:
                session = self._sessions.get(plan_id)
                if session is None or session.get("run_id") != run_id:
                    return
                if session.get("status") != "running" or cancel.is_set():
                    return
                task = session["tasks"][task_id]
                task["status"] = "completed"
                task["finished_at"] = _now()
                task["failure_count"] = 0
                task["verification"] = verification
                task["result"] = {
                    "summary": agent_result.summary,
                    "output": str((agent_result.final or {}).get("notes") or ""),
                    "artifacts": changed,
                    "checks": list((verification or {}).get("checks") or []),
                    "error": "",
                    "needs_human": False,
                    "agent": task["agent_name"],
                    "duration_ms": duration_ms,
                    "mode": "agent",
                    "verified": True,
                    "verification": verification,
                    "checkpoint": commit.get("commit") or "",
                    "attempts": task["attempts"],
                    "usage": agent_result.usage,
                }
                task["checkpoint"] = commit.get("commit") or ""
                session["current_task"] = None
                session["phase"] = "queued"
                self._event(
                    session,
                    "任务完成",
                    f"{task_id} 已通过独立验收"
                    + (f"，checkpoint {commit.get('commit')}" if commit.get("commit") else "")
                    + f"；本次改动 {len(changed)} 个文件。",
                    kind="status",
                    task_id=task_id,
                    attempt=attempt_no,
                )
                if not commit.get("ok"):
                    self._event(
                        session,
                        "checkpoint 警告",
                        f"{task_id} 验收通过，但 git checkpoint 失败：{commit.get('error')}",
                        kind="warning",
                        task_id=task_id,
                    )
                self._refresh_summary(session)
                self._persist_session(session)
            return

    # ------------------------------------------------------------------ 人工 / 失败
    def _wait_for_human(
        self,
        plan_id: str,
        run_id: str,
        task_id: str,
        agent_result,
        verification: dict | None,
        attempt_no: int,
        local_retries: int,
        *,
        evidence_breaker: bool = False,
    ) -> None:
        with self._lock:
            session = self._sessions.get(plan_id)
            if session is None or session.get("run_id") != run_id:
                return
            task = session["tasks"][task_id]
            checks = list((verification or {}).get("checks") or [])
            failed = [check for check in checks if not check.get("passed")]
            secrets = self._secrets(self._plan_settings_for(plan_id) or object())
            raw_passed = bool((verification or {}).get("raw_passed"))
            summary = str((verification or {}).get("summary") or "").strip()
            problem = (
                summary
                or " / ".join(
                    str(check.get("error") or check.get("item") or "未通过")[:120]
                    for check in failed[:3]
                )
                or "验收未通过"
            )[:240]
            problem = _redact_text(problem, secrets)
            if evidence_breaker:
                headline = (
                    "独立验收已判定通过，但证据校验连续失败，"
                    "已停止自动返工避免继续消耗 Token"
                )
                category = "evidence_validation_breaker"
                detail = (
                    "连续 2 次独立验收均判定通过，但同一批验收项未通过平台证据校验；"
                    "已提前停止自动返工。请检查下方失败命令与证据，或选择重试。"
                )
            elif raw_passed and failed:
                headline = f"独立验收已判定通过，但 {len(failed)} 条验收项未通过证据校验"
                category = "evidence_validation_failed"
                detail = "自动返工未解决证据校验冲突，请查看下方具体失败命令与退出码。"
            elif failed:
                headline = f"独立验收未通过（{len(failed)} 条验收项失败）"
                category = "verification_failed"
                detail = "自动返工未通过独立验收，请查看下方失败项与工具证据。"
            else:
                headline = "执行或验收未能完成"
                category = "verification_failed"
                detail = "自动返工仍未得到有效验收结果。"
            failure_reason = _redact_text(
                str((verification or {}).get("failure_reason") or "").strip(), secrets
            )
            if failure_reason and failure_reason not in problem:
                detail += f" 上次停止原因：{failure_reason[:240]}。"
            detail += (
                f" 自动返工 {local_retries} 次，任务累计尝试 {attempt_no} 次。"
            )
            failed_checks = [
                {
                    "acceptance_id": check.get("acceptance_id"),
                    "item": _redact_text(str(check.get("item") or ""), secrets),
                    "error": _redact_text(str(check.get("error") or "未通过"), secrets),
                    "failed_tool": _redact_failed_tool(check.get("failed_tool"), secrets),
                }
                for check in failed
            ]
            blocked_downstream = _downstream_tasks(session, task_id)
            task["status"] = "waiting_human"
            task["failure_count"] = local_retries
            task["verification"] = verification
            task["result"] = {
                "summary": agent_result.summary if agent_result is not None else "执行失败",
                "output": str((agent_result.final or {}).get("notes") or "") if agent_result is not None else "",
                "artifacts": [],
                "checks": checks,
                "error": problem,
                "needs_human": True,
                "agent": task["agent_name"],
                "mode": "agent",
                "verified": False,
            }
            session["status"] = "waiting_human"
            session["phase"] = "waiting_human"
            session["current_task"] = task_id
            session["human"] = {
                "task_id": task_id,
                "task_name": task["name"],
                "headline": headline,
                "category": category,
                "raw_passed": raw_passed,
                "problem": problem,
                "failure_reason": failure_reason,
                "detail": detail,
                "failed_checks": failed_checks,
                "blocked_downstream": blocked_downstream,
                "attempts": attempt_no,
                "options": _human_options(blocked_downstream),
                "created_at": _now(),
            }
            self._event(
                session,
                "需要人工干预",
                f"{task_id} {headline}。",
                kind="status",
                task_id=task_id,
                attempt=attempt_no,
            )
            self._refresh_summary(session)
            self._persist_session(session)

    def _fail_task_as_human(
        self,
        plan_id: str,
        run_id: str,
        task_id: str,
        problem: str,
        detail: str,
        *,
        attempt: int = 0,
    ) -> None:
        with self._lock:
            session = self._sessions.get(plan_id)
            if session is None or session.get("run_id") != run_id:
                return
            task = session["tasks"][task_id]
            settings = self._plan_settings_for(plan_id)
            secrets = self._secrets(settings) if settings is not None else []
            detail = _redact_text(str(detail), secrets)
            status_match = re.search(r"HTTP\s*(\d{3})|\b(40[0-9]|429|50[0-9])\b", detail)
            http_code = next((group for group in status_match.groups() if group), "") if status_match else ""
            short_problem = _redact_text(str(problem), secrets)[:240]
            headline = (
                f"模型接口调用失败（HTTP {http_code}）"
                if http_code
                else (short_problem or "执行 Agent 调用失败")
            )
            blocked_downstream = _downstream_tasks(session, task_id)
            task["status"] = "waiting_human"
            task["result"] = {
                "summary": "执行 Agent 调用失败，需要人工处理。",
                "output": "",
                "artifacts": [],
                "checks": [],
                "error": detail,
                "needs_human": True,
                "agent": task["agent_name"],
                "mode": "agent",
                "verified": False,
            }
            session["status"] = "waiting_human"
            session["phase"] = "waiting_human"
            session["current_task"] = task_id
            session["human"] = {
                "task_id": task_id,
                "task_name": task["name"],
                "headline": headline,
                "category": "llm_error",
                "raw_passed": False,
                "problem": short_problem,
                "detail": detail,
                "failed_checks": [],
                "blocked_downstream": blocked_downstream,
                "attempts": attempt or task["attempts"],
                "options": _human_options(blocked_downstream),
                "created_at": _now(),
            }
            self._event(
                session,
                "需要人工干预",
                f"{task_id} 执行失败：{_redact_text(str(detail)[:500], secrets)}",
                kind="status",
                task_id=task_id,
                attempt=attempt,
            )
            self._refresh_summary(session)
            self._persist_session(session)

    def _mark_worker_failure(self, plan_id: str, run_id: str, exc: Exception) -> None:
        with self._lock:
            session = self._sessions.get(plan_id)
            if session is None or session.get("run_id") != run_id:
                return
            settings = self._plan_settings_for(plan_id)
            secrets = self._secrets(settings) if settings is not None else []
            message = _redact_text(f"{type(exc).__name__}: {exc}", secrets)
            current = session.get("current_task")
            if current and current in session["tasks"]:
                task = session["tasks"][current]
                if task.get("status") == "running":
                    task["status"] = "waiting_human"
                    task["result"] = {
                        "summary": "执行运行时异常，需要人工处理。",
                        "output": "",
                        "artifacts": [],
                        "checks": [],
                        "error": message,
                        "needs_human": True,
                        "mode": "agent",
                        "verified": False,
                    }
                    blocked_downstream = _downstream_tasks(session, current)
                    session["human"] = {
                        "task_id": current,
                        "task_name": task["name"],
                        "headline": "Agent 执行运行时异常",
                        "category": "runtime_error",
                        "raw_passed": False,
                        "problem": "Agent 执行运行时异常",
                        "detail": message,
                        "failed_checks": [],
                        "blocked_downstream": blocked_downstream,
                        "attempts": task.get("attempts", 0),
                        "options": _human_options(blocked_downstream),
                        "created_at": _now(),
                    }
                    session["status"] = "waiting_human"
                    session["phase"] = "waiting_human"
                else:
                    session["status"] = "failed"
                    session["phase"] = "failed"
                    session["finished_at"] = _now()
                    self._event(
                        session,
                        "执行失败",
                        f"执行线程异常：{message}",
                        kind="error",
                    )
            else:
                session["status"] = "failed"
                session["phase"] = "failed"
                session["finished_at"] = _now()
                self._event(session, "执行失败", f"执行线程异常：{message}", kind="error")
            self._refresh_summary(session)
            self._persist_session(session)

    # ------------------------------------------------------------------ 完成 / 交付验收
    def _complete_session(self, plan_id: str, run_id: str, cancel: threading.Event) -> None:
        with self._lock:
            session = self._sessions.get(plan_id)
            if session is None or session.get("run_id") != run_id or session.get("status") != "running":
                return
            settings = self._plan_settings_for(plan_id)
            tasks = list(session["tasks"].values())
            statuses = [task["status"] for task in tasks]
            if any(status in {"failed", "cancelled"} for status in statuses):
                self._finalize_session(plan_id, run_id, "failed")
                return
            if any(status in {"blocked", "skipped"} for status in statuses) or any(
                status != "completed" for status in statuses
            ):
                self._finalize_session(plan_id, run_id, "completed_with_issues")
                return
            session["phase"] = "delivery_verification"
            self._event(
                session,
                "最终交付验收",
                "全部任务已通过独立验收，开始整体交付验收。",
                kind="status",
            )
            requirement = session["requirement"]
            plan_summary = self._plan_for_context(session)
            task_summaries = "\n".join(
                f"- {task['id']} {task['name']}：{((task.get('result') or {}).get('summary') or '')}"
                for task in tasks
            )
            workspace_display = session["workspace"]
            self._persist_session(session)
        if settings is None:
            return
        workspace_path = Path(workspace_display)
        if not workspace_path.is_absolute():
            workspace_path = ROOT / workspace_path
        workspace = AgentWorkspace(
            workspace_path,
            allow_install=bool(getattr(settings, "agent_allow_install", False)),
            command_timeout=float(getattr(settings, "agent_command_timeout", 120.0)),
            initialize_git=False,
        )
        delivery_checks = [
            {"id": f"delivery:{index:02d}", "text": item, "requires_command": index >= 3}
            for index, item in enumerate(DELIVERY_ACCEPTANCE, 1)
        ]
        delivery_task = {
            "id": "__delivery__",
            "name": "整体交付验收",
            "agent": "qa",
            "agent_name": "交付验收 Agent",
            "agent_role": "整体交付验收",
            "description": "检查完整工作区的交付完整性、启动说明、测试结果和核心功能。",
            "acceptance": "\n".join(DELIVERY_ACCEPTANCE),
            "acceptance_items": list(DELIVERY_ACCEPTANCE),
            "acceptance_checks": delivery_checks,
            "verification_commands": list(
                dict.fromkeys(
                    command
                    for task in tasks
                    for command in (task.get("verification_commands") or [])
                    if str(command).strip()
                )
            )[:40],
        }

        def emit_delivery(event: dict) -> None:
            self._record_tool_event(
                plan_id, run_id, "__delivery__", 1, "delivery", event
            )

        delivery: dict[str, Any] = {
            "status": "failed",
            "passed": False,
            "summary": "",
            "checks": [],
            "started_at": _now(),
            "finished_at": None,
        }
        verifier = None
        try:
            llm = self._make_llm(settings)
            verifier = CodingAgent(
                workspace,
                llm,
                mode="verify",
                max_turns=max(8, int(getattr(settings, "agent_max_turns", 40)) // 2),
                max_tokens=int(getattr(settings, "agent_max_tokens", 8192)),
                max_commands=int(getattr(settings, "agent_max_commands", 80)),
                tool_protocol=str(getattr(settings, "agent_tool_protocol", "auto") or "auto"),
                emit=emit_delivery,
                secrets=self._secrets(settings),
                cancel_check=cancel.is_set,
            )
            result = verifier.run(
                delivery_task,
                {
                    "requirement": requirement,
                    "design_context": session.get("design_context") or "",
                    "plan": plan_summary,
                    "agent_summary": task_summaries,
                },
            )
            self._accumulate_usage(plan_id, run_id, result.usage)
            verification = normalize_verification(result.final, delivery_checks, result.tool_events)
            delivery.update(
                {
                    "status": "passed" if verification["passed"] else "failed",
                    "passed": verification["passed"],
                    "summary": verification["summary"],
                    "checks": verification["checks"],
                    "usage": result.usage,
                    "finished_at": _now(),
                }
            )
        except AgentCancelled:
            return
        except Exception as exc:  # noqa: BLE001
            message = _redact_text(str(exc), self._secrets(settings))
            delivery.update(
                {
                    "status": "failed",
                    "passed": False,
                    "summary": f"最终交付验收执行失败：{message}",
                    "checks": normalize_verification(
                        {}, delivery_checks, verifier.tool_events if verifier else [], error=message
                    )["checks"],
                    "finished_at": _now(),
                }
            )
        if cancel.is_set():
            return
        with self._lock:
            session = self._sessions.get(plan_id)
            if session is None or session.get("run_id") != run_id:
                return
            if session.get("status") != "running":
                return
            session["delivery"] = delivery
            self._event(
                session,
                "最终交付验收",
                ("通过：" if delivery["passed"] else "未通过：")
                + (delivery.get("summary") or ""),
                kind="status",
            )
            self._finalize_session(
                plan_id, run_id, "completed" if delivery["passed"] else "failed"
            )

    def _finalize_session(self, plan_id: str, run_id: str, status: str) -> None:
        with self._lock:
            session = self._sessions.get(plan_id)
            if session is None or session.get("run_id") != run_id:
                return
            if session.get("status") in {"cancelled", "failed"} and session.get("finished_at"):
                return
            session["status"] = status
            session["phase"] = "finished" if status == "completed" else status
            session["current_task"] = None
            if status == "completed" and session.get("publish_deliverables"):
                settings = self._plan_settings.get(plan_id) or self._settings
                self._archive_session(session, settings)
            session["finished_at"] = _now()
            self._refresh_summary(session)
            counts = session["summary"]
            self._event(
                session,
                "执行结束",
                f"完成 {counts.get('completed', 0)} 个，跳过 {counts.get('skipped', 0)} 个，"
                f"失败 {counts.get('failed', 0)} 个，阻塞 {counts.get('blocked', 0)} 个。",
                kind="status",
            )
            self._persist_session(session)

    def _archive_session(self, session: dict, settings) -> None:
        """在会话锁内发布完整归档，保留已经通过的验收证据。"""
        project_name = session.get("project_name") or ""
        previous = session.get("deliverable") or {}
        attempts = int(previous.get("attempts") or bool(previous)) + 1
        session["status"] = session["phase"] = "archiving"
        session["deliverable"] = {
            "status": "publishing", "project_name": project_name, "attempts": attempts,
        }
        self._persist_session(session)

        try:
            root = self._deliverables_root_for().resolve()
            root.mkdir(parents=True, exist_ok=True)
            slug = _safe_deliverable_name(project_name)
            target = root / f"{slug}-{safe_path_segment(session['run_id'])}"
            # 若此前在完整副本更名后、状态写盘前中断，可直接确认原归档。
            if previous.get("status") != "publishing" or not target.is_dir():
                source, _ = self.run_artifact_root(session, settings)
                if source is None:
                    raise AgentExecutionError("原工作区不存在，无法归档。")
                with tempfile.TemporaryDirectory(prefix=".archive-", dir=root, ignore_cleanup_errors=True) as temporary:
                    staged = Path(temporary) / "files"
                    shutil.copytree(source, staged, ignore=DELIVERABLE_IGNORE)
                    if target.exists():
                        raise FileExistsError(f"归档路径已存在：{target}")
                    staged.rename(target)
            if target.resolve() != target:
                raise AgentExecutionError("归档路径不在交付物目录内。")
            display = _display_path(target)
        except (OSError, RuntimeError, ExecutionError) as exc:
            message = _redact_text(str(exc), self._secrets(settings) if settings else [])
            session["status"] = session["phase"] = "archive_failed"
            session["deliverable"].update(status="failed", error=message, failed_at=_now())
            self._event(session, "交付物归档失败", f"验收已通过，尚未交付。{message}", kind="status")
            return
        session["status"] = "completed"
        session["phase"] = "finished"
        session["deliverable"].update(status="published", path=display, name=target.name, published_at=_now())
        self._event(session, "交付物归档", f"验收已通过，交付物已保存到 {display}。", kind="status")

    # ------------------------------------------------------------------ 记录 / 事件
    @staticmethod
    def _event(
        session: dict,
        title: str,
        detail: str,
        *,
        kind: str = "info",
        task_id: str | None = None,
        attempt: int | None = None,
    ) -> None:
        event: dict[str, Any] = {
            "at": _now(),
            "kind": kind,
            "title": title,
            "detail": detail,
        }
        if task_id:
            event["task_id"] = task_id
        if attempt is not None:
            event["attempt"] = attempt
        session["events"].append(event)
        if len(session["events"]) > MAX_EVENTS:
            del session["events"][: len(session["events"]) - MAX_EVENTS]

    def _record_tool_event(
        self,
        plan_id: str,
        run_id: str,
        task_id: str,
        attempt: int,
        role: str,
        event: dict,
    ) -> None:
        with self._lock:
            session = self._sessions.get(plan_id)
            if session is None or session.get("run_id") != run_id:
                return
            if session.get("status") != "running":
                return
            tool = str(event.get("tool") or "tool")
            role_label = {
                "executor": "执行 Agent",
                "verifier": "验收 Agent",
                "delivery": "交付验收",
            }.get(role, role)
            raw_args = event.get("args")
            args = raw_args if isinstance(raw_args, dict) else {}
            if tool == "run_command":
                detail = f"命令：{args.get('command') or ''}"
            elif tool in {"read_file", "write_file", "edit_file"}:
                detail = f"文件：{args.get('path') or ''}"
            else:
                detail = str(event.get("args") or "")[:600]
            record = {
                "at": _now(),
                "kind": "tool",
                "title": f"{role_label} · {tool}",
                "detail": detail,
                "task_id": task_id,
                "attempt": attempt,
                "role": role,
                "tool": tool,
                "args": args,
                "result": event.get("result"),
                "ok": bool(event.get("ok")),
                "duration_ms": int(event.get("duration_ms") or 0),
                "turn": event.get("turn"),
            }
            session["events"].append(record)
            session["stats"]["tool_calls"] += 1
            if tool == "run_command":
                session["stats"]["commands"] += 1
            if len(session["events"]) > MAX_EVENTS:
                del session["events"][: len(session["events"]) - MAX_EVENTS]
            if tool in {"write_file", "append_file", "edit_file", "run_command"}:
                self._persist_session(session)

    def _record_attempt(
        self,
        plan_id: str,
        run_id: str,
        task_id: str,
        *,
        attempt_no: int,
        agent_summary: str,
        agent_final: dict,
        agent_usage: dict,
        agent_turns: int,
        agent_protocol: str,
        agent_commands: int,
        verification: dict | None,
        passed: bool,
        error: str,
        duration_ms: int,
    ) -> None:
        with self._lock:
            session = self._sessions.get(plan_id)
            if session is None or session.get("run_id") != run_id:
                return
            task = session["tasks"][task_id]
            entry = {
                "attempt": attempt_no,
                "at": _now(),
                "agent_summary": agent_summary,
                "agent_final": agent_final,
                "agent_usage": agent_usage,
                "agent_turns": agent_turns,
                "agent_protocol": agent_protocol,
                "agent_commands": agent_commands,
                "verification": verification,
                "passed": passed,
                "error": error,
                "duration_ms": duration_ms,
            }
            task.setdefault("history", []).append(entry)
            if len(task["history"]) > 30:
                del task["history"][: len(task["history"]) - 30]
            task["verification"] = verification
            self._event(
                session,
                "验收通过" if passed else "验收未通过",
                f"{task_id} 第 {attempt_no} 次尝试："
                + (
                    str((verification or {}).get("summary") or "通过")
                    if passed
                    else str(error or "未通过")
                ),
                kind="status",
                task_id=task_id,
                attempt=attempt_no,
            )
            self._persist_session(session)

    @staticmethod
    def _last_feedback(task: dict) -> list[dict]:
        feedback = task.get("last_feedback")
        return [feedback] if isinstance(feedback, dict) else []

    @staticmethod
    def _plan_for_context(session: dict) -> list[dict]:
        result = []
        for node_id in session["order"]:
            task = session["tasks"].get(node_id)
            if not task:
                continue
            result.append(
                {
                    "id": node_id,
                    "name": task.get("name"),
                    "agent": task.get("agent"),
                    "agent_name": task.get("agent_name"),
                    "depends_on": list(session["predecessors"].get(node_id, [])),
                }
            )
        return result

    @staticmethod
    def _upstream_results(session: dict) -> dict:
        upstream: dict[str, dict] = {}
        for task_id, task in session["tasks"].items():
            if task.get("status") != "completed":
                continue
            result = task.get("result") or {}
            upstream[task_id] = {
                "summary": result.get("summary") or "",
                "verification": task.get("verification"),
            }
        return upstream

    def _accumulate_usage(self, plan_id: str, run_id: str, usage: dict) -> None:
        if not isinstance(usage, dict):
            return
        with self._lock:
            session = self._sessions.get(plan_id)
            if session is None or session.get("run_id") != run_id:
                return
            total = session.setdefault("usage", {})
            for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
                if isinstance(usage.get(key), (int, float)):
                    total[key] = int(total.get(key, 0) + usage[key])

    def _refresh_summary(self, session: dict) -> dict:
        tasks = list(session["tasks"].values())
        statuses = [str(task.get("status") or "pending") for task in tasks]
        summary = {
            "total": len(tasks),
            "completed": statuses.count("completed"),
            "skipped": statuses.count("skipped"),
            "failed": statuses.count("failed") + statuses.count("cancelled"),
            "blocked": statuses.count("blocked"),
            "waiting_human": statuses.count("waiting_human"),
            "pending": statuses.count("pending") + statuses.count("running"),
            "unverified": sum(
                1
                for task in tasks
                if task.get("status") == "completed"
                and not (task.get("result") or {}).get("verified")
            ),
            "attempts": sum(int(task.get("attempts") or 0) for task in tasks),
            "retries": sum(int(task.get("retries") or 0) for task in tasks),
            "tool_calls": int((session.get("stats") or {}).get("tool_calls") or 0),
            "commands": int((session.get("stats") or {}).get("commands") or 0),
            "usage": copy.deepcopy(session.get("usage") or {}),
        }
        session["summary"] = summary
        return summary

    # ------------------------------------------------------------------ 持久化
    def _record_path(self, session: dict) -> Path:
        workspace = session.get("workspace") or ""
        path = Path(workspace)
        if not path.is_absolute():
            path = ROOT / path
        return path.parent / f"{path.name}.execution.json"

    def _persist_session(self, session: dict, *, required: bool = False) -> None:
        try:
            record_path = self._record_path(session)
            record_path.parent.mkdir(parents=True, exist_ok=True)
            saved_at = _now()
            payload = json.dumps({**session, "last_saved_at": saved_at}, ensure_ascii=False, indent=2)
            fd, temp_name = tempfile.mkstemp(
                prefix=f".{record_path.stem}.", suffix=".tmp", dir=str(record_path.parent)
            )
            os.close(fd)
            temp_path = Path(temp_name)
            try:
                temp_path.write_text(payload, encoding="utf-8")
                os.replace(temp_path, record_path)
                session["last_saved_at"] = saved_at
            finally:
                if temp_path.exists():
                    try:
                        temp_path.unlink()
                    except OSError:
                        pass
        except OSError as exc:
            if required:
                raise ExecutionGateError("续跑记录无法保存，未启动执行。") from exc
            LOGGER.warning("无法写入执行记录：%s", exc)


AGENT_EXECUTION_MANAGER = AgentExecutionManager()


def configure_agent_execution(settings) -> None:
    """按配置切换 Agent 执行器的模型参数。"""
    AGENT_EXECUTION_MANAGER.configure(settings)
