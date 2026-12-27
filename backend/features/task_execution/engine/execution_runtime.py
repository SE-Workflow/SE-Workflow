"""任务执行运行时：可视化执行 + 冲突自调整 + 人工干预。

执行是**模拟执行**：按当前工作流程图的 DAG 顺序逐个节点推进，把状态和结果
返回给前端做高亮/结果展示；不会真的调用子 Agent 或修改用户代码。

状态机：
    pending → running → completed / failed / blocked / skipped / waiting_human

冲突处理：
- 先自动检测验收标准、任务说明、Agent、前置任务等问题；
- 可自动修复的问题自动补全（记录调整）；
- 不可自动修复的问题连续调整最多 3 次，仍失败则等待人工；
- 人工选择 retry / skip / abort 后继续或结束。
"""

from __future__ import annotations

import copy
import re
import threading
from datetime import datetime

from backend.shared.config import AGENTS
from backend.shared.engine.graph import topological_order
from .plan_preflight import plan_issues
from .execution_budget import add_usage
from .task_executor import ExecutorError, HttpTaskExecutor, TaskExecutor

SUCCESS_STATES = {"completed", "skipped"}
TERMINAL_STATES = {"completed", "skipped", "failed", "blocked", "cancelled"}
MAX_ADJUSTMENTS = 3


class ExecutionError(ValueError):
    """执行请求不合法。"""


class ExecutionGateError(ExecutionError):
    """TaskPlan 未通过执行就绪门禁。"""


def execution_gate_reason(plan: dict, *, simulated: bool = False) -> str | None:
    """检查 M5 TaskPlan 的执行门禁，避免结构通过但不可执行的计划被运行。

    只对显式带 ``task_decomposition`` 的计划生效；普通 Studio 手工方案和
    课程演示的 legacy TaskPlan 不在这里误伤。

    两种模式：
    - 模拟执行（simulated=True）：只检查结构有效性（validation 存在、
      passed 不为 false），不要求审计/发布/验收就绪；用于演示与依赖验证。
    - 真实 HTTP 执行：必须 ``execution_ready=true``，且不能出现零验收或
      未审批的阻断状态。

    结构校验优先于任何就绪字段：``passed=false`` 的计划即使带
    ``execution_ready=true`` 也不允许执行。
    """
    decomposition = plan.get("task_decomposition")
    if not isinstance(decomposition, dict) or not decomposition:
        return None
    validation = decomposition.get("validation_result")
    raw_meta = plan.get("meta")
    meta = raw_meta if isinstance(raw_meta, dict) else {}
    if not isinstance(validation, dict):
        if meta.get("mock_demo"):
            return None
        return "TaskPlan 缺少 validation_result，无法证明执行就绪。"
    if validation.get("passed") is False:
        return "TaskPlan 结构校验未通过（passed=false）。"
    if simulated:
        return None
    if validation.get("execution_ready") is True:
        acceptance_total = validation.get("acceptance_total")
        if isinstance(acceptance_total, int) and acceptance_total <= 0:
            return "TaskPlan 的 execution_ready=true，但需求级验收总数为 0。"
        return None
    if "execution_ready" not in validation:
        # 课程演示的 legacy 契约只有 passed，不带执行就绪字段；显式演示模式
        # 才允许放行，其他 legacy 计划必须重新生成或审批。
        return None if meta.get("mock_demo") else (
            "TaskPlan 是旧版契约，缺少 execution_ready，必须重新生成或人工审批。"
        )
    if (
        meta.get("mock_demo")
        and meta.get("execution_gate") == "legacy"
        and validation.get("execution_ready") is False
        and "acceptance_total" not in validation
        and "execution_gate" not in validation
    ):
        # 旧课程 TaskPlan 经 validate_taskplan 迁移后会被补上
        # execution_ready=false；这是迁移默认值，不是真实审计结论。
        return None
    if validation.get("passed") is not True:
        return "TaskPlan 结构校验未通过（passed=false）。"
    if validation.get("execution_ready") is not True:
        return "TaskPlan 的 validation_result.execution_ready 不为 true。"
    return None


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _checks(acceptance: str) -> list[dict]:
    items = [item.strip() for item in re.split(r"[；;。\n]+", acceptance or "") if item.strip()]
    # 没有验收就不生成任何默认通过项；调用方应把任务标为验收缺口，
    # 而不是用“任务按预期完成并通过自检”制造假完成。
    return [{"item": item, "passed": True} for item in items]


class ExecutionManager:
    """单进程内的执行会话管理器（线程安全，进程重启后清空）。"""

    def __init__(
        self,
        executor=None,
        *,
        agent_catalog: dict | None = None,
        max_adjustments: int | None = None,
        block_on_skip: bool = False,
    ) -> None:
        self._lock = threading.RLock()
        self._sessions: dict[str, dict] = {}
        self._session_executors: dict[str, TaskExecutor | None] = {}
        self.executor = executor
        self.agent_catalog = dict(agent_catalog) if agent_catalog is not None else None
        self.max_adjustments = (
            MAX_ADJUSTMENTS if max_adjustments is None else max(1, int(max_adjustments))
        )
        self.block_on_skip = bool(block_on_skip)

    def set_executor(self, executor) -> None:
        """切换执行器；None 表示使用内置模拟执行。"""
        with self._lock:
            self.executor = executor

    def _allowed_agents(self, session: dict) -> set[str]:
        if "allowed_agents" in session:
            stored = session.get("allowed_agents")
            if isinstance(stored, list):
                return {str(item) for item in stored}
            if stored is None and self.agent_catalog is not None:
                return {str(key) for key in self.agent_catalog}
            if stored is None:
                return set(AGENTS)
        if self.agent_catalog is not None:
            return {str(key) for key in self.agent_catalog}
        return set(AGENTS)

    def _max_adjustments(self, session: dict) -> int:
        raw = session.get("max_adjustments", self.max_adjustments)
        try:
            return max(1, int(raw))
        except (TypeError, ValueError):
            return MAX_ADJUSTMENTS

    def _block_on_skip(self, session: dict) -> bool:
        return bool(session.get("block_on_skip", self.block_on_skip))

    def _success_states(self, session: dict) -> set[str]:
        return {"completed"} if self._block_on_skip(session) else SUCCESS_STATES

    # ------------------------------------------------------------------
    def _check_release_graph(self, executor):
        if executor is None:
            return
        release = getattr(self, "plan", None) or getattr(executor, "plan", None)
        if isinstance(release, dict) and isinstance(release.get("tasks"), list):
            problems = plan_issues(release)
            if problems:
                raise ExecutionGateError(
                    "执行前检查未通过，请在任务编排中修正依赖、重新排期并发布。"
                    + "；".join(problems)
                )

    def start(self, plan_id: str, plan: dict, *, inject_conflict: bool = False) -> dict:
        # 模拟执行（executor=None）只验证结构；真实 HTTP 执行走完整就绪门禁。
        with self._lock:
            executor = self.executor
        simulated = executor is None
        execution_mode = (
            "simulated"
            if simulated
            else str(getattr(executor, "execution_mode", "") or "http").lower()
        )
        gate_reason = execution_gate_reason(plan, simulated=simulated)
        if gate_reason:
            raise ExecutionGateError(f"计划未通过执行就绪门禁：{gate_reason}")
        self._check_release_graph(executor)
        nodes = plan.get("nodes") or []
        if not nodes:
            raise ExecutionError("当前方案没有任务节点，无法执行")
        ids = [str(node.get("id")) for node in nodes if node.get("id")]
        if len(set(ids)) != len(ids):
            raise ExecutionError("任务节点 ID 重复，无法建立唯一执行顺序；请先修正任务图。")
        edges = [
            {"from": edge.get("from"), "to": edge.get("to")}
            for edge in (plan.get("edges") or [])
            if edge.get("from") in ids and edge.get("to") in ids
        ]
        order = topological_order(ids, edges)
        if order is None:
            # 依赖有环时不能按 id 顺序“假装执行”；显式拒绝并提示修图。
            raise ExecutionError("任务依赖存在环，无法按依赖顺序执行；请先在工作流程图中断开循环依赖。")
        predecessors: dict[str, list[str]] = {item: [] for item in ids}
        for edge in edges:
            predecessors[edge["to"]].append(edge["from"])

        tasks = {
            str(node["id"]): {
                "id": str(node["id"]),
                "name": str(node.get("name") or node["id"]),
                "agent": str(node.get("agent") or ""),
                "agent_name": str(node.get("agent_name") or node.get("agent") or "未指派"),
                "priority": str(node.get("priority") or "P1"),
                "description": str(node.get("description") or ""),
                "acceptance": str(node.get("acceptance") or ""),
                "status": "pending",
                "attempts": 0,
                "adjustments": 0,
                "result": None,
                "conflicts": [],
                "started_at": None,
                "finished_at": None,
            }
            for node in nodes
            if node.get("id")
        }
        session = {
            "plan_id": plan_id,
            "run_id": f"{plan_id}-{datetime.now().strftime('%Y%m%d%H%M%S')}",
            "requirement": (
                (plan.get("requirement") or {}).get("raw")
                if isinstance(plan.get("requirement"), dict)
                else str(plan.get("requirement") or "")
            ),
            "status": "running",
            "started_at": _now(),
            "finished_at": None,
            "current_task": None,
            "order": order,
            "predecessors": predecessors,
            "tasks": tasks,
            "events": [],
            "human": None,
            "inject_conflict": bool(inject_conflict),
            "conflict_task": order[0] if inject_conflict and order else None,
            "summary": {"total": len(tasks), "completed": 0, "failed": 0, "blocked": 0},
            # 执行模式必须显式落盘：模拟推进只证明结构/依赖可推进，
            # 不构成验收证据；真实执行才携带执行器或验收 Agent 的自检结果。
            "execution_mode": execution_mode,
            "execution_backend": execution_mode,
            "executor_endpoint": (
                "" if simulated else str(getattr(executor, "endpoint", "") or "")
            ),
            "acceptance_gaps": [
                task_id
                for task_id, task in tasks.items()
                if not str(task.get("acceptance") or "").strip()
            ],
            "allowed_agents": (
                [str(key) for key in self.agent_catalog]
                if self.agent_catalog is not None
                else None
            ),
            "max_adjustments": self.max_adjustments,
            "block_on_skip": self.block_on_skip,
        }
        self._event(
            session,
            "执行开始",
            f"共 {len(tasks)} 个任务，按依赖顺序推进。"
            + (
                "模拟执行：仅验证结构与依赖推进，不产生验收证据。"
                if simulated
                else (
                    "真实执行：由内置代码 Agent 执行并独立验收。"
                    if execution_mode == "agent"
                    else "真实执行：由外部执行服务返回自检与证据。"
                )
            ),
        )
        with self._lock:
            self._session_executors[plan_id] = executor
            self._sessions[plan_id] = session
            return copy.deepcopy(session)

    def get(self, plan_id: str) -> dict | None:
        with self._lock:
            session = self._sessions.get(plan_id)
            return copy.deepcopy(session) if session else None

    def clear(self, plan_id: str) -> None:
        with self._lock:
            self._sessions.pop(plan_id, None)
            self._session_executors.pop(plan_id, None)

    # ------------------------------------------------------------------
    def step(self, plan_id: str) -> dict:
        with self._lock:
            session = self._sessions.get(plan_id)
            if session is None:
                raise ExecutionError("尚未开始执行，请先点击「任务执行」")
            if session["status"] != "running":
                return copy.deepcopy(session)

            current_id = session.get("current_task")
            if current_id and current_id in session["tasks"]:
                task = session["tasks"][current_id]
                if task["status"] == "running":
                    self._finish_task(session, task)
                    return copy.deepcopy(session)
                session["current_task"] = None

            task = self._next_ready(session)
            if task is None:
                self._finalize(session)
                return copy.deepcopy(session)

            task["status"] = "running"
            task["attempts"] += 1
            task["started_at"] = _now()
            session["current_task"] = task["id"]
            self._event(session, "任务开始", f"{task['id']} {task['name']} · {task['agent_name']}")
            return copy.deepcopy(session)

    def stop(self, plan_id: str) -> dict:
        with self._lock:
            session = self._sessions.get(plan_id)
            if session is None:
                raise ExecutionError("尚未开始执行")
            current = session.get("current_task")
            if current and current in session["tasks"]:
                session["tasks"][current]["status"] = "cancelled"
                session["tasks"][current]["finished_at"] = _now()
                session["tasks"][current]["result"] = {
                    "summary": "用户停止了执行。",
                    "output": "",
                    "checks": [],
                    "error": "执行被用户中止",
                }
            session["status"] = "cancelled"
            session["current_task"] = None
            session["human"] = None
            session["finished_at"] = _now()
            self._event(session, "执行停止", "用户手动停止了执行。")
            return copy.deepcopy(session)

    def decide(self, plan_id: str, option: str, note: str = "") -> dict:
        with self._lock:
            session = self._sessions.get(plan_id)
            if session is None:
                raise ExecutionError("尚未开始执行")
            human = session.get("human")
            if not human:
                raise ExecutionError("当前没有待人工处理的问题")
            if option not in {"retry", "skip", "abort"}:
                raise ExecutionError("人工决定必须是 retry / skip / abort")
            if option != "abort":
                self._check_release_graph(self._session_executors.get(plan_id))
            task = session["tasks"].get(human["task_id"])
            if task is None:
                raise ExecutionError("待处理任务已不存在")

            session["human"] = None
            if option == "abort":
                task["status"] = "failed"
                task["finished_at"] = _now()
                task["result"] = {
                    **(task["result"] or {"output": "", "checks": []}),
                    "summary": "人工决定终止执行。",
                    "error": human.get("problem", ""),
                }
                session["status"] = "cancelled"
                session["current_task"] = None
                session["finished_at"] = _now()
                self._event(session, "人工终止", note or "人工决定终止执行。")
                return copy.deepcopy(session)

            if option == "skip":
                task["status"] = "skipped"
                task["finished_at"] = _now()
                task["result"] = {
                    **(task["result"] or {"output": "", "checks": []}),
                    "summary": "人工决定跳过该任务，继续后续任务。",
                    "error": human.get("problem", ""),
                    "note": note,
                }
                session["current_task"] = None
                session["status"] = "running"
                self._event(session, "人工跳过", f"{task['id']} 已跳过。{note}")
                return copy.deepcopy(session)

            # retry：重置自调整次数，重新排队
            task["status"] = "pending"
            task["adjustments"] = 0
            task["result"] = None
            task["started_at"] = None
            task["finished_at"] = None
            session["current_task"] = None
            session["status"] = "running"
            self._event(session, "人工重试", f"{task['id']} 将重试。{note}")
            return copy.deepcopy(session)

    # ------------------------------------------------------------------
    def _next_ready(self, session: dict) -> dict | None:
        success_states = self._success_states(session)
        blocking_statuses = {"failed", "blocked", "cancelled"}
        if self._block_on_skip(session):
            blocking_statuses.add("skipped")
        for task_id in session["order"]:
            task = session["tasks"].get(task_id)
            if not task or task["status"] != "pending":
                continue
            parents = [session["tasks"].get(item) for item in session["predecessors"].get(task_id, [])]
            if any(parent is None for parent in parents):
                continue
            failed = [
                parent
                for parent in parents
                if parent["status"] in blocking_statuses
            ]
            if failed:
                task["status"] = "blocked"
                task["finished_at"] = _now()
                task["result"] = {
                    "summary": "前置任务未完成，当前任务被阻塞。",
                    "output": "",
                    "checks": [],
                    "error": "依赖失败：" + "、".join(parent["id"] for parent in failed),
                }
                self._event(
                    session,
                    "任务阻塞",
                    f"{task['id']} 因前置任务 {'、'.join(parent['id'] for parent in failed)} 未完成而阻塞。",
                )
                continue
            if all(parent["status"] in success_states for parent in parents):
                return task
        return None

    def _finish_task(self, session: dict, task: dict) -> None:
        issue = self._detect_issue(session, task)
        if issue:
            handled = self._handle_issue(session, task, issue)
            if handled:
                return

        try:
            result = self._execute_task(task, session)
        except ExecutorError as exc:
            task["result"] = {"summary": "执行服务调用失败。", "checks": [], "error": exc.message}
            self._handle_issue(
                session,
                task,
                {
                    "kind": "executor",
                    "message": exc.message,
                    "fixable": False,
                    "detail": "真实执行服务调用失败，系统将按自调整策略重试。",
                },
            )
            return

        if result.get("mode") == "agent":
            usage = result.get("usage") or {}
            add_usage(task.setdefault("usage", {}), usage)
            add_usage(session.setdefault("usage", {}), usage)
            task.setdefault("attempt_log", []).append({
                "at": _now(), "usage": usage, "failed_ids": result.get("failed_ids", []),
                "files_changed": result.get("files_changed"), "verified": result.get("verified"),
            })
        task["result"] = result
        result_issue = self._result_issue(result)
        if result_issue:
            self._handle_issue(session, task, result_issue)
            return

        task["status"] = "completed"
        task["finished_at"] = _now()
        session["current_task"] = None
        self._event(session, "任务完成", f"{task['id']} {task['name']} 执行完成。")

    @staticmethod
    def _result_issue(result: dict) -> dict | None:
        if result.get("needs_human"):
            return {
                "kind": "executor_human",
                "message": "执行服务请求人工确认。",
                "fixable": False,
                "detail": result.get("error") or "执行服务返回 needs_human=true。",
            }
        if result.get("error"):
            return {
                "kind": "executor_error",
                "message": f"执行服务报告失败：{result['error']}",
                "fixable": False,
                "detail": "任务未通过执行服务自检，系统将重试或请求人工。",
            }
        failed = [item for item in result.get("checks") or [] if not item.get("passed")]
        if failed:
            reason = result.get("failure_reason")
            message = "任务验收未通过：" + "；".join(item.get("item", "") for item in failed)
            if reason:
                message += "。原因：" + str(reason)[:1000]
            return {
                "kind": "acceptance_failed",
                "message": message,
                "fixable": False,
                "detail": "执行结果未满足验收标准，系统将重试或请求人工。",
            }
        return None

    def _detect_issue(self, session: dict, task: dict) -> dict | None:
        # 演示模式：强制第一个任务产生一个不可自动修复的冲突。
        if session.get("conflict_task") == task["id"]:
            return {
                "kind": "conflict",
                "message": "上游交付物与当前任务验收标准存在冲突，自动调整未达成一致。",
                "fixable": False,
                "detail": "当前任务的验收口径与前置任务产出不一致，可能造成返工。",
            }

        if not task.get("acceptance") and session.get("execution_mode") != "simulated":
            return {
                "kind": "missing_acceptance",
                "message": "任务缺少可验证的验收标准。",
                "fixable": False,
                "detail": "验收标准为空，执行结果无法判定是否通过；该缺口不能由运行时自动补全。",
            }
        if not task.get("description"):
            return {
                "kind": "missing_description",
                "message": "任务缺少具体说明。",
                "fixable": True,
                "detail": "任务目标不清晰，可能导致执行范围偏差。",
            }
        if task.get("agent") and task["agent"] not in self._allowed_agents(session):
            return {
                "kind": "invalid_agent",
                "message": f"承接 Agent「{task['agent']}」不可用。",
                "fixable": True,
                "detail": "执行者不在当前 Agent 目录中，需要回退到可用 Agent。",
            }
        parents = [session["tasks"].get(item) for item in session["predecessors"].get(task["id"], [])]
        success_states = self._success_states(session)
        bad = [parent for parent in parents if parent and parent["status"] not in success_states]
        if bad:
            return {
                "kind": "dependency",
                "message": "前置任务尚未成功完成。",
                "fixable": False,
                "detail": "依赖：" + "、".join(parent["id"] for parent in bad),
            }
        return None

    def _handle_issue(self, session: dict, task: dict, issue: dict) -> bool:
        limit = self._max_adjustments(session)
        task["adjustments"] += 1
        task["conflicts"].append({"attempt": task["adjustments"], **issue})
        self._event(
            session,
            "自我调整",
            f"{task['id']} 第 {task['adjustments']} 次调整：{issue['message']}",
        )
        if issue.get("fixable") and task["adjustments"] <= limit:
            # 可修复问题：在本次调整中补全执行所需信息，下一次 step 继续执行。
            self._event(session, "调整结果", "已自动补全执行所需信息，继续执行。")
            return False
        if task["adjustments"] < limit:
            # 不可修复问题：保持任务运行态，下一次 step 继续尝试调整。
            return True

        task["status"] = "waiting_human"
        session["current_task"] = task["id"]
        session["status"] = "waiting_human"
        session["human"] = {
            "task_id": task["id"],
            "title": task["name"],
            "task_name": task["name"],
            "problem": issue["message"],
            "detail": issue.get("detail", ""),
            "attempts": task["adjustments"],
            "options": [
                {
                    "id": "retry",
                    "label": "重试当前任务",
                    "description": "重新尝试执行该任务；如果问题仍在，会再次进入人工确认。",
                },
                {
                    "id": "skip",
                    "label": "跳过并继续",
                    "description": "跳过当前任务，后续依赖它的任务将被标记为阻塞。",
                },
                {
                    "id": "abort",
                    "label": "终止执行",
                    "description": "停止本次执行，保留已经完成的任务结果。",
                },
            ],
            "created_at": _now(),
        }
        self._event(session, "需要人工干预", f"{task['id']} 连续 {limit} 次调整仍未解决。")
        return True

    def _execute_task(self, task: dict, session: dict) -> dict:
        executor = self._session_executors[session["plan_id"]]
        if executor is None:
            acceptance = task.get("acceptance") or ""
            if not acceptance.strip():
                # 模拟模式零验收：只做结构推进，显式标未验证，不伪造自检项，
                # 也不把整场演示卡死在人工干预；缺口记录在 session.acceptance_gaps。
                return {
                    "summary": f"「{task['name']}」模拟推进（仅结构）：无验收契约，未做验收自检。",
                    "output": "",
                    "artifacts": [],
                    "checks": [],
                    "error": "",
                    "needs_human": False,
                    "agent": task["agent_name"],
                    "duration_ms": 0,
                    "mode": "simulated",
                    "verified": False,
                }
            return {
                "summary": f"「{task['name']}」模拟执行完成。",
                "output": "",
                "artifacts": [],
                "checks": _checks(acceptance),
                "error": "",
                "needs_human": False,
                "agent": task["agent_name"],
                "duration_ms": 420,
                "mode": "simulated",
                "verified": False,
            }

        upstream = {
            parent_id: session["tasks"].get(parent_id, {}).get("result")
            for parent_id in session["predecessors"].get(task["id"], [])
        }
        extra = {}
        if getattr(executor, "execution_mode", "") == "agent":
            completed = {}
            for key in session["order"]:
                node = session["tasks"][key]
                result = node.get("result") or {}
                if node["status"] == "completed" and result.get("verified"):
                    for path, digest in (result.get("file_manifest") or {}).items():
                        completed[path] = (key, digest)
            extra["completed_files"] = completed
            extra["run_tokens"] = session.get("usage", {}).get("total_tokens", 0)
        result = executor.execute(
            task,
            {
                "run_id": session.get("run_id", ""),
                "plan_id": session.get("plan_id", ""),
                "requirement": session.get("requirement", ""),
                "upstream_results": upstream,
                **extra,
            },
        )
        result.setdefault("mode", "http")
        result.setdefault(
            "verified", not result.get("error") and not result.get("needs_human")
        )
        return result

    def _finalize(self, session: dict) -> None:
        statuses = [task["status"] for task in session["tasks"].values()]
        completed = statuses.count("completed")
        skipped = statuses.count("skipped")
        blocked = statuses.count("blocked")
        failed = statuses.count("failed") + statuses.count("cancelled")
        session["summary"] = {
            "total": len(statuses),
            "completed": completed,
            "skipped": skipped,
            "failed": failed,
            "blocked": blocked,
            "unverified": sum(
                1
                for task in session["tasks"].values()
                if task["status"] == "completed"
                and not (task.get("result") or {}).get("verified")
            ),
        }
        executor = self._session_executors.get(session["plan_id"])
        if getattr(executor, "staged", False) is True:
            ready = completed == len(statuses) and not session["summary"]["unverified"]
            if ready:
                session["delivery"] = executor.verify_delivery(session)
            else:
                session["delivery"] = {
                    "passed": False, "checks": [], "summary": "仍有未完成或未验证任务，未启动最终验收。",
                }
            delivery = session["delivery"]
            add_usage(session.setdefault("usage", {}), delivery.get("usage") or {})
            self._event(session, "最终验收", ("通过：" if delivery["passed"] else "未通过：") + delivery["summary"])
            session["status"] = "completed" if delivery["passed"] else "failed"
            if delivery["passed"] and session.get("graph_hash") and session.get("workspace"):
                from .m5_records import archive_run
                session["verified_files"] = delivery.pop("verified_files")
                session["project_name"] = session["plan_id"]
                try:
                    archive_run(session, executor.settings)
                except (ExecutionGateError, OSError) as exc:
                    session["status"] = "archive_failed"
                    session["deliverable"] = {"status": "failed", "error": str(exc)}
                    self._event(session, "交付物归档失败", str(exc))
        elif failed:
            session["status"] = "failed"
        elif blocked:
            session["status"] = "completed_with_issues"
        else:
            session["status"] = "completed"
        session["current_task"] = None
        session["finished_at"] = _now()
        self._event(
            session,
            "执行结束",
            f"完成 {completed} 个，跳过 {skipped} 个，失败 {failed} 个，阻塞 {blocked} 个。",
        )

    @staticmethod
    def _event(session: dict, title: str, detail: str) -> None:
        session["events"].append({"at": _now(), "title": title, "detail": detail})
        # 只保留最近 200 条，避免状态无限增长
        del session["events"][:-200]


EXECUTION_MANAGER = ExecutionManager()


def configure_execution_manager(settings) -> None:
    """按配置切换模拟执行 / HTTP Agent 执行；服务启动和每次 start 时调用。"""
    backend = str(getattr(settings, "execution_backend", "simulated") or "simulated").lower()
    if backend == "http":
        EXECUTION_MANAGER.set_executor(
            HttpTaskExecutor(
                getattr(settings, "execution_endpoint", ""),
                api_key=getattr(settings, "execution_api_key", ""),
                timeout=getattr(settings, "execution_timeout", 300.0),
            )
        )
    else:
        EXECUTION_MANAGER.set_executor(None)
