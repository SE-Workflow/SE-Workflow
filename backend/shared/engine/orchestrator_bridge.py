"""外部 Agent 编排引擎（agent-orchestrator v1.2.0）与主项目的桥接层。

职责：
- 把主项目当前的任务 / Agent 描述转换成外部引擎的 ``TaskSpec`` / ``AgentProfile``；
- 调用 ``OrchestrationService``（HEFT + 可选 LLM 提示），得到 ``OrchestrationPlan``；
- 用 ``to_legacy_orchestration`` 转回现有 ``build_plan`` 认识的结构；
- 为结果页的「Agent 编排」Tab 生成外部报告 HTML。

设计边界：
- 外部引擎不直接依赖 Flask / 当前 engine；本文件是唯一适配层；
- 真实 LLM 只提供提示，最终指派/排期由确定性 HEFT 决定；
- 外部引擎不可用时抛出 ``ExternalOrchestrationError``，由 pipeline 决定回退。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from agent_orchestrator import (
    AgentProfile,
    LLMClientAdapter,
    OrchestrationConfig,
    OrchestrationMode,
    OrchestrationPlan,
    OrchestrationService,
    agents_from_catalog,
    render_plan_html,
    tasks_from_decomposition,
    to_legacy_orchestration,
)

from backend.shared.config import AGENTS, MAX_EFFORT, MIN_EFFORT, Settings
from .llm_client import LLMClient

LOGGER = logging.getLogger(__name__)


class ExternalOrchestrationError(RuntimeError):
    """外部编排引擎调用失败（LLM 不可用、输入非法等）。"""

    def __init__(self, message: str, *, hint: str = "", detail: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint
        self.detail = detail

    def as_dict(self) -> dict:
        return {"error": self.message, "hint": self.hint, "detail": self.detail}


@dataclass
class ExternalOrchestrationResult:
    """桥接层的统一返回。"""

    plan: OrchestrationPlan
    legacy: dict
    tasks: list[Any] = field(default_factory=list)
    agents: list[Any] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    mode: str = "algorithmic"

    @property
    def metrics(self) -> dict:
        return dict(self.plan.metrics or {})

    @property
    def meta(self) -> dict:
        return dict(self.plan.meta or {})


# ----------------------------------------------------------------------
# 当前项目 → 外部引擎
# ----------------------------------------------------------------------
# 主项目 Agent 目录默认资源画像：至少声明 CPU，避免 resource_capacity 为空
# 导致多维资源约束在主流程中永远不生效。宿主可在 config/agents.py 覆盖。
DEFAULT_AGENT_CAPACITY = 4
DEFAULT_AGENT_RESOURCE_CAPACITY = {"cpu": 4.0}


def agent_catalog(tasks: list[dict] | None = None) -> dict[str, dict]:
    """把主项目 AGENTS 配置转成外部引擎可识别的目录。

    不能只转 id/name/role/color/icon：容量、效率、技能、多维资源、成本权重、
    可用时间都是 Filter/Score 的输入，丢掉它们会让 HEFT 退化成“只按建议分”。

    任务声明了 cpu 之外的资源（如 gpu）时，按任务峰值补足容量，避免 Agent
    因“未声明该资源”被全部过滤；显式配置的容量不会被调低。
    """
    per_agent_peaks: dict[str, dict[str, float]] = {}
    global_peaks: dict[str, float] = {}
    for task in tasks or []:
        if not isinstance(task, dict):
            continue
        agent_id = str(task.get("suggested_agent") or task.get("agent") or "")
        for name, value in _as_dict(task.get("resources")).items():
            try:
                peak = float(value)
            except (TypeError, ValueError):
                continue
            if peak <= 0:
                continue
            key = str(name)
            global_peaks[key] = max(global_peaks.get(key, 0.0), peak)
            if agent_id:
                bucket = per_agent_peaks.setdefault(agent_id, {})
                bucket[key] = max(bucket.get(key, 0.0), peak)

    catalog: dict[str, dict] = {}
    for agent_id, meta in AGENTS.items():
        resource_capacity = dict(
            meta.get("resource_capacity") or DEFAULT_AGENT_RESOURCE_CAPACITY
        )
        for name, peak in global_peaks.items():
            resource_capacity[name] = max(
                float(resource_capacity.get(name, 0.0)), peak
            )
        for name, peak in per_agent_peaks.get(agent_id, {}).items():
            resource_capacity[name] = max(
                float(resource_capacity.get(name, 0.0)), peak
            )
        item = {
            "id": agent_id,
            "name": meta.get("name", agent_id),
            "role": meta.get("role", ""),
            "color": meta.get("color", "#64748b"),
            "icon": meta.get("icon", "•"),
            "capacity": (
                DEFAULT_AGENT_CAPACITY
                if meta.get("capacity") in (None, "")
                else int(meta["capacity"])
            ),
            "efficiency": (
                1.0 if meta.get("efficiency") in (None, "")
                else float(meta["efficiency"])
            ),
            "cost_weight": (
                1.0 if meta.get("cost_weight") in (None, "")
                else float(meta["cost_weight"])
            ),
            "available_from": (
                0.0 if meta.get("available_from") in (None, "")
                else float(meta["available_from"])
            ),
            "resource_capacity": resource_capacity,
        }
        if meta.get("skills"):
            item["skills"] = list(meta["skills"])
        if meta.get("skill_aliases"):
            item["skill_aliases"] = list(meta["skill_aliases"])
        catalog[agent_id] = item
    return catalog


def _dependency_map(edges: list[dict] | None) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for edge in edges or []:
        if not isinstance(edge, dict):
            continue
        source = str(edge.get("from") or "")
        target = str(edge.get("to") or "")
        if source and target:
            result.setdefault(target, [])
            if source not in result[target]:
                result[target].append(source)
    return result


def _as_dict(value: Any) -> dict:
    return dict(value) if isinstance(value, dict) else {}


def task_payload_from_tasks(
    tasks: list[dict],
    *,
    edges: list[dict] | None = None,
) -> list[dict]:
    """把当前任务列表转成外部 ``tasks_from_decomposition`` 的输入。

    不能只转 id/name/effort/agent：资源、截止期、到达时间、技能、PERT、
    成本与 WBS 追溯字段都是模块3 的调度/审计输入，必须在接缝处保真。
    """
    dependencies = _dependency_map(edges)
    payload: list[dict] = []
    for task in tasks or []:
        if not isinstance(task, dict) or not task.get("id"):
            continue
        task_id = str(task["id"])
        depends_on = list(task.get("depends_on") or [])
        for parent in dependencies.get(task_id, []):
            if parent not in depends_on:
                depends_on.append(parent)
        item = {
            "id": task_id,
            "name": str(task.get("name") or task_id),
            "description": str(task.get("description") or ""),
            "module": str(task.get("module") or "通用"),
            "priority": str(task.get("priority") or "P1"),
            # 编排前就统一到产品允许的工作量边界：
            # 之前是 HEFT 用 16.5 排完、schema 再静默改成 15，报告与甘特对不上。
            "effort": min(
                MAX_EFFORT,
                max(MIN_EFFORT, float(task.get("effort") or 1.0)),
            ),
            "effort_original": float(task.get("effort") or 1.0),
            "suggested_agent": str(
                task.get("agent") or task.get("suggested_agent") or ""
            ),
            "acceptance": str(task.get("acceptance") or ""),
            "depends_on": depends_on,
            "required_skills": list(task.get("required_skills") or []),
            "resources": _as_dict(task.get("resources")),
            "release_time": float(task.get("release_time") or 0.0),
            "deadline": task.get("deadline"),
            "optimistic": task.get("optimistic"),
            "pessimistic": task.get("pessimistic"),
            "cost": task.get("cost"),
            "wbs_code": str(task.get("wbs_code") or ""),
            "module_id": str(task.get("module_id") or ""),
            "work_package_id": str(task.get("work_package_id") or ""),
            "owner_role": str(task.get("owner_role") or ""),
            "requirement_ids": list(task.get("requirement_ids") or []),
            "acceptance_ids": list(task.get("acceptance_ids") or []),
            "upstream_status": str(task.get("upstream_status") or ""),
            "deliverables": list(task.get("deliverables") or []),
            "steps": list(task.get("steps") or []),
            "inputs": list(task.get("inputs") or []),
            "outputs": list(task.get("outputs") or []),
        }
        payload.append(item)
    return payload


def task_payload_from_plan(plan: dict) -> list[dict]:
    """从当前统一 plan（nodes + edges）构造外部任务输入。"""
    nodes = plan.get("nodes") or []
    edges = plan.get("edges") or []
    return task_payload_from_tasks(nodes, edges=edges)


# ----------------------------------------------------------------------
# 调用外部引擎
# ----------------------------------------------------------------------
def _enrich_assignments(legacy: dict) -> None:
    """把外部通用 role 文案补上主项目 Agent 的职责，便于当前看板展示。"""
    assignments = legacy.get("assignments") or {}
    for item in assignments.values():
        agent = AGENTS.get(item.get("agent", ""), {})
        role = str(item.get("role") or "")
        duty = str(agent.get("role") or "")
        if duty and duty not in role:
            item["role"] = f"{duty}；{role}" if role else duty


def orchestrate(
    requirement: str,
    tasks: list[dict],
    *,
    settings: Settings | None = None,
    use_llm: bool = False,
    edges: list[dict] | None = None,
    config: OrchestrationConfig | None = None,
) -> ExternalOrchestrationResult:
    """调用外部引擎完成编排，并返回 legacy + 完整外部计划。"""
    payload = task_payload_from_tasks(tasks, edges=edges)
    if not payload:
        raise ExternalOrchestrationError("没有可编排的任务", hint="请先完成任务分解。")

    specs = tasks_from_decomposition({"tasks": payload})
    agents = agents_from_catalog(agent_catalog(payload))
    if not agents:
        raise ExternalOrchestrationError("Agent 目录为空", hint="请检查 config/agents.py。")

    service = OrchestrationService(config or OrchestrationConfig())
    if use_llm:
        if settings is None or not settings.configured:
            raise ExternalOrchestrationError(
                "外部编排的 LLM 模式需要配置 LLM_API_KEY",
                hint="在 .env 中配置 Key，或改用确定性 HEFT 模式。",
            )
        client = LLMClient(settings)
        service = OrchestrationService(
            config or OrchestrationConfig(),
            llm_port=LLMClientAdapter(client),
        )
        mode = OrchestrationMode.LLM_ASSISTED
    else:
        mode = OrchestrationMode.ALGORITHMIC

    try:
        plan = service.orchestrate(requirement, specs, agents, mode=mode)
    except Exception as exc:  # noqa: BLE001 - 外部包异常类型较多，统一转成桥接错误
        LOGGER.warning("外部编排引擎失败：%s", exc)
        raise ExternalOrchestrationError(
            "外部编排引擎执行失败",
            hint="请检查任务数据、Agent 配置，或稍后重试。",
            detail=str(exc)[:600],
        ) from exc

    if use_llm and plan.meta.get("mode") != OrchestrationMode.LLM_ASSISTED.value:
        raise ExternalOrchestrationError(
            "外部编排的 LLM 未能给出有效编排提示",
            hint="已保留任务分解结果，稍后可重试或改用确定性 HEFT。",
            detail="LLM 返回为空或未形成有效依赖/指派。",
        )

    legacy = to_legacy_orchestration(plan)
    _enrich_assignments(legacy)
    warnings = list(plan.warnings or [])
    # 把工作量钳制从“静默”变成“显式告警”：HEFT 用的就是钳制后的值，
    # 这样报告、甘特图与落库 plan 的工期一致。
    clamped = [
        item for item in payload
        if abs(float(item.get("effort_original", item["effort"])) - item["effort"]) > 1e-9
    ]
    if clamped:
        detail = "、".join(
            f"{item['id']} {item['effort_original']:g}→{item['effort']:g}"
            for item in clamped[:8]
        )
        suffix = f" 等 {len(clamped)} 个" if len(clamped) > 8 else ""
        message = (
            f"有 {len(clamped)} 个任务工作量超出 {MIN_EFFORT:g}–{MAX_EFFORT:g} 人天，"
            f"已在编排前统一到边界（{detail}{suffix}），工期按调整后的值计算。"
        )
        if message not in warnings:
            warnings.insert(0, message)
            plan.warnings.insert(0, message)
    return ExternalOrchestrationResult(
        plan=plan,
        legacy=legacy,
        tasks=specs,
        agents=agents,
        warnings=warnings,
        mode=str(plan.meta.get("mode") or mode.value),
    )


def _peak_concurrency(intervals: list[tuple[float, float]]) -> int:
    events: list[tuple[float, int]] = []
    for start, finish in intervals:
        if finish <= start:
            continue
        events.append((start, 1))
        events.append((finish, -1))
    events.sort(key=lambda item: (item[0], item[1]))
    peak = current = 0
    for _, delta in events:
        current += delta
        peak = max(peak, current)
    return peak


def _schedule_payload(result: ExternalOrchestrationResult) -> dict:
    """把外部结果转成 finalize_plan 需要的 schedule 结构。

    ``OrchestrationPlan.to_dict()`` 的 assignments 是 list；``finalize_plan``
    需要按 task_id 索引的 dict，并且要带上 legacy 层补全后的业务角色和
    追溯编号。这里显式转换，避免两个消费方各用一套结构。
    """
    snapshot = result.plan.to_dict()
    assignments = {
        item.task_id: item.to_dict()
        for item in result.plan.assignments
    }
    legacy_assignments = (result.legacy or {}).get("assignments") or {}
    for task_id, item in assignments.items():
        legacy_item = legacy_assignments.get(task_id) or {}
        for key in ("role", "owner_role", "requirement_ids", "acceptance_ids"):
            value = legacy_item.get(key)
            if value not in (None, "", []):
                item[key] = value
    return {
        **snapshot,
        "assignments": assignments,
    }


def apply_schedule_to_plan(plan: dict, result: ExternalOrchestrationResult) -> dict:
    """把一次 HEFT 结果回填到统一 plan。

    采用 copy-on-write：所有修改先落在 working 副本上，只有 finalize 成功
    后才替换原 plan。这样保存/补算中途失败不会留下“节点已改、边还没改”的
    部分快照，也不会把旧 scheduled_* 与新 assignment 混在一起。
    """
    if not isinstance(plan, dict):
        raise ValueError("plan 必须是 JSON 对象")
    import copy

    from .schema import finalize_plan

    working = copy.deepcopy(plan)
    snapshot = result.plan.to_dict()
    schedule = _schedule_payload(result)

    meta = dict(working.get("meta") or {})
    orchestrator = dict(meta.get("orchestrator") or {})
    orchestrator.update(
        {
            "name": "agent-orchestrator",
            "version": "1.2.0",
            "mode": result.mode,
            "policy": result.plan.policy.value,
            "metrics": result.metrics,
            "warnings": list(result.warnings or []),
            "llm_degraded": bool(result.meta.get("llm_degraded")),
            "requested_mode": result.meta.get("requested_mode"),
            "config": result.meta.get("config"),
        }
    )
    meta["orchestrator"] = orchestrator
    meta["orchestration_config"] = dict(result.meta.get("config") or {})
    meta["orchestration_summary"] = (
        result.meta.get("summary")
        or meta.get("orchestration_summary")
        or ""
    )

    warnings = list(working.get("warnings") or []) + list(result.warnings or [])
    finalized = finalize_plan(
        requirement=working.get("requirement") or "",
        nodes=working.get("nodes") or [],
        edges=working.get("edges") or [],
        stages=working.get("stages") or [],
        meta=meta,
        warnings=warnings,
        parallel_groups=working.get("parallel_groups") or [],
        schedule=schedule,
    )
    for key, value in finalized.items():
        working[key] = value

    working["orchestration"] = snapshot
    document = working.get("agent_document")
    if isinstance(document, dict) and document.get("markdown"):
        document["stale"] = True
        document["stale_reason"] = "排期已更新，请重新生成编排文档。"

    plan.clear()
    plan.update(working)
    return plan


def ensure_schedule_snapshot(plan: dict) -> dict:
    """旧方案没有 HEFT 快照时补算一次并回填，避免前端退回 CPM。

    只迁移没有快照 / 快照已标记 stale 的方案；失败时不写半成品，只把
    现有快照标成 stale，下一次入口会继续尝试补算。
    """
    snapshot = plan.get("orchestration")
    if isinstance(snapshot, dict) and snapshot and not snapshot.get("stale"):
        return plan
    task_plan = plan.get("task_decomposition") or {}
    if str((task_plan.get("orchestration") or {}).get("engine") or (plan.get("meta") or {}).get("engine")) == "spec2plan":
        # 任务分解来自 M5 时，重排也必须回到 M5：HEFT 的写域/容量口径与它不同，
        # 混用会让同一张任务图出现两套稳定但互相矛盾的排期。
        try:
            from .spec2plan_runtime import resequence

            return resequence(plan)
        except Exception as exc:  # noqa: BLE001 - 保留旧快照并显式标 stale
            LOGGER.warning("Spec2Plan 重排失败（plan=%s）：%s", plan.get("id"), str(exc)[:200])
            if isinstance(snapshot, dict):
                snapshot["stale"] = True
                snapshot["stale_reason"] = f"Spec2Plan 重排失败：{str(exc)[:180]}"
            return plan
    try:
        apply_schedule_to_plan(plan, orchestrate_from_plan(plan, prefer_snapshot=False))
    except Exception as exc:  # noqa: BLE001 - 兼容旧数据，失败只告警
        LOGGER.warning("补算 HEFT 排期失败（plan=%s）：%s", plan.get("id"), str(exc)[:200])
        current = plan.get("orchestration")
        if isinstance(current, dict):
            current["stale"] = True
            current["stale_reason"] = f"HEFT 补算失败：{str(exc)[:180]}"
        else:
            plan["orchestration"] = {
                "stale": True,
                "stale_reason": f"HEFT 补算失败：{str(exc)[:180]}",
            }
    return plan


def result_from_snapshot(plan: dict) -> ExternalOrchestrationResult | None:
    """从 plan 里持久化的 HEFT 快照重建结果，不重新调度。"""
    snapshot = plan.get("orchestration")
    if not isinstance(snapshot, dict) or not snapshot or snapshot.get("stale"):
        return None
    try:
        orchestration_plan = OrchestrationPlan.from_dict(snapshot)
    except Exception:  # noqa: BLE001 - 旧快照损坏时回退重算
        LOGGER.warning("plan 中的编排快照无法解析，将重新计算", exc_info=True)
        return None
    payload = task_payload_from_plan(plan)
    specs = tasks_from_decomposition({"tasks": payload})
    raw_profiles = (orchestration_plan.meta or {}).get("agent_profiles") or []
    agents = [
        AgentProfile.from_dict(item)
        for item in raw_profiles
        if isinstance(item, dict) and item.get("id")
    ]
    if not agents:
        agents = agents_from_catalog(agent_catalog(payload))
    legacy = to_legacy_orchestration(orchestration_plan)
    _enrich_assignments(legacy)
    return ExternalOrchestrationResult(
        plan=orchestration_plan,
        legacy=legacy,
        tasks=specs,
        agents=agents,
        warnings=list(orchestration_plan.warnings or []),
        mode=str((orchestration_plan.meta or {}).get("mode") or "algorithmic"),
    )


def orchestrate_from_plan(
    plan: dict,
    *,
    settings: Settings | None = None,
    use_llm: bool = False,
    prefer_snapshot: bool = True,
) -> ExternalOrchestrationResult:
    """按当前统一 plan（编辑后的节点/边）生成外部编排结果。

    默认优先读取保存时的 HEFT 快照：报告页每次刷新都重跑一遍 HEFT，会让
    同一项目出现 97.5 / 93.5 / 90.5 三个工期。只有保存/强制重算时才关闭快照。
    """
    if prefer_snapshot:
        snapshot_result = result_from_snapshot(plan)
        if snapshot_result is not None:
            return snapshot_result
    raw_meta = plan.get("meta") or {}
    raw_config = raw_meta.get("orchestration_config") or raw_meta.get("config")
    config = (
        OrchestrationConfig.from_dict(raw_config)
        if isinstance(raw_config, dict) and raw_config
        else OrchestrationConfig(
            reduce_edges=False,
            honor_suggestion=True,
            suggestion_tolerance=0.15,
        )
    )
    requirement = plan.get("requirement") or ""
    if isinstance(requirement, dict):
        requirement = requirement.get("raw") or requirement.get("summary") or "当前方案"
    return orchestrate(
        str(requirement or "当前方案"),
        plan.get("nodes") or [],
        settings=settings,
        use_llm=use_llm,
        edges=plan.get("edges") or [],
        config=config,
    )


def render_report(result: ExternalOrchestrationResult) -> str:
    """渲染外部包的完整 HTML 报告。"""
    return render_plan_html(result.plan, result.tasks, result.agents)


def _report_task_view(task) -> dict:
    priority = getattr(task.priority, "value", task.priority)
    return {
        "id": task.id,
        "name": task.name,
        "description": task.description,
        "module": task.module,
        "priority": priority,
        "effort": task.effort,
        "acceptance": task.acceptance,
        "suggested_agent": task.suggested_agent,
        "required_skills": list(task.required_skills),
        "resources": dict(task.resources),
        "release_time": task.release_time,
        "deadline": task.deadline,
        "optimistic": task.optimistic,
        "pessimistic": task.pessimistic,
        "cost": task.cost,
        "wbs_code": task.wbs_code,
    }


def _report_agent_view(agent) -> dict:
    return {
        "id": agent.id,
        "name": agent.name,
        "role": agent.role,
        "color": agent.color,
        "icon": agent.icon,
        "capacity": agent.capacity,
        "efficiency": agent.efficiency,
        "enabled": agent.enabled,
        "resource_capacity": dict(agent.resource_capacity),
        "cost_weight": agent.cost_weight,
        "available_from": agent.available_from,
    }


def _annotate_report_edges(plan_payload: dict) -> None:
    """补充报告默认使用的“关键链 + 每个任务主依赖”标记。"""
    edges = plan_payload.get("edges") or []
    assignments = {
        str(item.get("task_id")): item
        for item in (plan_payload.get("assignments") or [])
        if isinstance(item, dict)
    }
    incoming: dict[str, list[dict]] = {}
    for edge in edges:
        edge["essential"] = bool(edge.get("critical"))
        incoming.setdefault(str(edge.get("to")), []).append(edge)

    def finish_of(edge: dict) -> float:
        assignment = assignments.get(str(edge.get("from"))) or {}
        finish = assignment.get("finish")
        if finish is None:
            return 0.0
        try:
            return float(finish)
        except (TypeError, ValueError):
            return 0.0

    for group in incoming.values():
        primary = sorted(
            group,
            key=lambda item: (
                finish_of(item),
                1 if item.get("critical") else 0,
            ),
            reverse=True,
        )[0]
        primary["essential"] = True


def report_payload(result: ExternalOrchestrationResult) -> dict:
    """返回独立排期报告页面所需的数据，字段与 HTML 报告内嵌 DATA 一致。"""
    plan_payload = result.plan.to_dict()
    _annotate_report_edges(plan_payload)
    return {
        "plan": plan_payload,
        "tasks": {task.id: _report_task_view(task) for task in result.tasks},
        "agents": {agent.id: _report_agent_view(agent) for agent in result.agents},
        "extras": {
            "quality": None,
            "risk": None,
            "execution": None,
            "tradeoffs": None,
        },
    }


def external_snapshot(result: ExternalOrchestrationResult) -> dict:
    """给前端/API 的精简外部编排快照。"""
    return {
        "version": "1.2.0",
        "mode": result.mode,
        "metrics": result.metrics,
        "critical_path": list(result.plan.critical_path),
        "warnings": list(result.warnings),
        "meta": result.meta,
        "plan": result.plan.to_dict(),
    }
