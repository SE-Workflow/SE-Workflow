"""TaskPlan（序图三级 WBS）→ 当前 Studio plan 的桥接。

序图的任务分解结果是独立 TaskPlan：modules / work_packages / tasks /
dependencies / traceability。Studio 的编排、文档与执行仍使用统一的
plan.nodes / plan.edges / plan.stages 结构，因此这里做一次可靠转换：

1. TaskPlan.tasks → plan.nodes（人时换算人天、owner_role 映射 Agent）；
2. dependencies.edges → plan.edges；
3. dependencies.levels → 阶段提示；
4. 旧式 TaskPlan 才继续走外部编排；Spec2Plan 计划由模块 5 回填排期；
5. 附带 TaskPlan 快照，供结果页「任务分解」Tab 展示 WBS/文档。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, cast

from backend.shared.config import AGENTS
from . import spec2plan_runtime
from .agent_document import generate_agent_document
from .orchestrator_bridge import (
    ExternalOrchestrationError,
    apply_schedule_to_plan,
    orchestrate_from_plan,
)
from .schema import finalize_plan

ROLE_AGENT_KEYWORDS = (
    ("产品", "pm"),
    ("需求", "pm"),
    ("项目", "pm"),
    ("交互", "ux"),
    ("视觉", "ux"),
    ("设计", "ux"),
    ("架构", "architect"),
    ("技术负责人", "architect"),
    ("前端", "frontend"),
    ("web", "frontend"),
    ("移动", "mobile"),
    ("ios", "mobile"),
    ("android", "mobile"),
    ("客户端", "mobile"),
    ("后端", "backend"),
    ("服务端", "backend"),
    ("接口", "backend"),
    ("数据", "data"),
    ("算法", "data"),
    ("ai", "ai"),
    ("模型", "ai"),
    ("安全", "security"),
    ("测试", "qa"),
    ("质量", "qa"),
    ("运维", "devops"),
    ("devops", "devops"),
    ("发布", "devops"),
    ("运营", "ops"),
)


def agent_for_role(role: str) -> str:
    text = str(role or "").lower()
    for keyword, agent in ROLE_AGENT_KEYWORDS:
        if keyword in text:
            return agent
    return "backend"


def _effort_days(hours: object) -> float:
    """人时 → 人日，只做换算，不再把 0.5h 抬到 0.5 人日或把 200h 压到 15 人日。"""
    try:
        value = float(cast(Any, hours)) / 8.0
    except (TypeError, ValueError):
        value = 2.0
    return round(max(0.001, value), 4)


def _resource_dict(value: object) -> dict[str, float]:
    if not isinstance(value, dict):
        return {}
    result: dict[str, float] = {}
    for name, amount in value.items():
        try:
            result[str(name)] = float(amount)
        except (TypeError, ValueError):
            continue
    return result


def _module_map(task_plan: dict) -> dict[str, str]:
    return {
        module.get("module_id"): module.get("title") or module.get("module_id")
        for module in task_plan.get("modules") or []
        if module.get("module_id")
    }


def _task_acceptance(task: dict) -> str:
    criteria = task.get("acceptance_criteria") or task.get("completion_criteria") or []
    text = "；".join(str(item).strip() for item in criteria if str(item).strip())
    return text[:300]


def _task_edges(task_plan: dict, task_ids: set[str]) -> list[dict]:
    """合并 TaskPlan 的全局边和任务级 dependencies。

    不能因为全局 edges 非空就丢弃 task 级依赖：旧版/外部 TaskPlan 常常
    只有部分全局边，实测会导致 101 条依赖只剩 1 条边。
    """
    edges: list[dict] = []
    seen: set[tuple[str, str]] = set()

    def add(source: object, target: object) -> None:
        left = str(source or "")
        right = str(target or "")
        pair = (left, right)
        if (
            left in task_ids
            and right in task_ids
            and left != right
            and pair not in seen
        ):
            seen.add(pair)
            edges.append({"from": left, "to": right, "kind": "dependency"})

    dependencies = task_plan.get("dependencies") or {}
    for item in dependencies.get("edges") or []:
        if isinstance(item, dict):
            add(
                item.get("source") or item.get("from"),
                item.get("target") or item.get("to"),
            )
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            add(item[0], item[1])

    # 任务级 dependencies 是 authoritative 补充，不是全局边为空时的备用。
    for task in task_plan.get("tasks") or []:
        target = str(task.get("task_id") or "")
        for source in task.get("dependencies") or []:
            add(source, target)
    return edges


def _task_stages(task_plan: dict, task_ids: list[str]) -> list[dict]:
    levels = (task_plan.get("dependencies") or {}).get("levels") or {}
    grouped: dict[int, list[str]] = {}
    for task_id in task_ids:
        try:
            level = int(levels.get(task_id, 0))
        except (TypeError, ValueError):
            level = 0
        grouped.setdefault(level, []).append(task_id)
    return [
        {
            "level": level,
            "name": f"阶段 {level + 1}",
            "node_ids": ids,
            "parallel": len(ids) > 1,
        }
        for level, ids in sorted(grouped.items())
    ]


def _require_task_plan(task_plan: dict) -> None:
    if not isinstance(task_plan, dict) or not task_plan.get("tasks"):
        raise ValueError("TaskPlan 中没有可执行任务")


def plan_from_taskplan(task_plan: dict, *, orchestrate: bool = True) -> dict:
    """把 TaskPlan 转成 Studio plan；Spec2Plan 计划由模块 5 回填排期。"""
    _require_task_plan(task_plan)
    modules = _module_map(task_plan)
    tasks = task_plan.get("tasks") or []
    task_ids = [str(task.get("task_id")) for task in tasks if task.get("task_id")]
    id_set = set(task_ids)

    nodes = []
    for index, task in enumerate(tasks):
        task_id = str(task.get("task_id") or f"T{index + 1:02d}")
        role = str(task.get("owner_role") or "")
        hint = str(task.get("agent_hint") or "")
        agent_id = hint if hint in AGENTS else agent_for_role(role)
        agent_meta = AGENTS.get(agent_id) or AGENTS["backend"]
        priority = str(task.get("priority") or "P1").upper()
        if priority not in {"P0", "P1", "P2"}:
            priority = "P2" if priority == "P3" else "P1"
        nodes.append(
            {
                "id": task_id,
                "stable_key": str(task.get("stable_key") or ""),
                "name": task.get("title") or task_id,
                "description": task.get("description") or task.get("objective") or "暂无描述",
                "module": modules.get(task.get("module_id")) or "通用",
                "priority": priority,
                "effort": _effort_days(task.get("estimated_effort")),
                "effort_exact": True,
                "acceptance": _task_acceptance(task),
                "agent": agent_id,
                "agent_name": agent_meta["name"],
                "agent_color": agent_meta["color"],
                "agent_icon": agent_meta["icon"],
                "agent_role": agent_meta["role"],
                "role": role or agent_meta["role"],
                "order": index,
                "is_new": False,
                # 保留 TaskPlan 的上游追溯字段，后续文档/报告不能只看 agent。
                "owner_role": role,
                "engine_role": task.get("engine_role") or "",
                "requirement_ids": list(task.get("requirement_ids") or []),
                "acceptance_ids": list(task.get("acceptance_ids") or []),
                "support_requirement_ids": list(task.get("support_requirement_ids") or []),
                "verification_gap_requirement_ids": list(
                    task.get("verification_gap_requirement_ids") or []
                ),
                "verification_gap": bool(task.get("verification_gap")),
                "requirement_roles": dict(task.get("requirement_roles") or {}),
                "phase": str(task.get("phase") or ""),
                "tags": list(task.get("tags") or []),
                "source_refs": list(task.get("source_refs") or []),
                "verification_method": task.get("verification_method") or "",
                "verification_statement": task.get("verification_statement") or "",
                "verification_environment": task.get("verification_environment") or "",
                "verification_commands": list(task.get("verification_commands") or []),
                "verification_probes": list(task.get("verification_probes") or []),
                "evidence_required": list(task.get("evidence_required") or []),
                "scope_paths": list(task.get("scope_paths") or []),
                "scope_known": bool(task.get("scope_known")),
                "write_scope": task.get("write_scope") or "",
                "design_ids": list((task_plan.get("design_traceability") or {}).get(task_id, [])),
                "upstream_status": str(task.get("status") or ""),
                "deliverables": list(task.get("deliverables") or []),
                "steps": list(task.get("steps") or []),
                "inputs": list(task.get("inputs") or []),
                "outputs": list(task.get("outputs") or []),
                "resources": _resource_dict(
                    task.get("resources") or task.get("resource_requirements")
                ),
                "required_skills": list(task.get("required_skills") or []),
                "release_time": task.get("release_time"),
                "deadline": task.get("deadline"),
                "optimistic": task.get("optimistic"),
                "pessimistic": task.get("pessimistic"),
                "cost": task.get("cost"),
            }
        )

    source = task_plan.get("source") or {}
    requirement = {
        "raw": source.get("project_name") or task_plan.get("project_id") or "任务分解计划",
        "summary": source.get("summary") or task_plan.get("summary") or "",
        "domain": "软件工程",
        "scale": "中型",
        "platforms": [],
    }
    task_plan_id = str(task_plan.get("plan_id") or "")
    engine = "spec2plan" if spec2plan_runtime.is_spec2plan_plan(task_plan) else "task-decomposition"
    raw_validation = task_plan.get("validation_result")
    validation = raw_validation if isinstance(raw_validation, dict) else {}
    execution_ready = validation.get("execution_ready")
    if execution_ready is True:
        execution_gate = "ready"
    elif execution_ready is False:
        execution_gate = "blocked"
    else:
        execution_gate = "legacy" if validation else "missing"
    meta = {
        "engine": engine,
        "model": "spec2plan" if engine == "spec2plan" else "序图 TaskPlan",
        "generated_at": task_plan.get("created_at") or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "edited": False,
        "task_plan_id": task_plan_id,
        "task_plan_version": task_plan.get("plan_version"),
        "source_project_id": task_plan.get("source_project_id") or source.get("project_id"),
        "source_requirement_version": task_plan.get("source_requirement_version"),
        "execution_ready": execution_ready,
        "execution_gate": execution_gate,
        "acceptance_total": validation.get("acceptance_total"),
        "acceptance_covered": validation.get("acceptance_covered"),
        "audit_status": validation.get("audit_status"),
        "release_status": validation.get("release_status"),
        "readiness_status": validation.get("readiness_status"),
        "approval": validation.get("approval"),
    }
    warnings = list((task_plan.get("validation_result") or {}).get("issues") or [])
    plan = finalize_plan(
        requirement=requirement,
        nodes=nodes,
        edges=_task_edges(task_plan, id_set),
        stages=_task_stages(task_plan, task_ids),
        meta=meta,
        warnings=warnings,
    )
    plan["task_decomposition"] = task_plan

    if orchestrate and engine == "spec2plan":
        # 排期与编排文档统一由模块 5（spec2plan）提供，不再二次调用外部编排。
        try:
            plan = spec2plan_runtime.apply(plan)
        except Exception as exc:  # noqa: BLE001 - 保留可诊断的降级路径
            plan["warnings"].append(f"Spec2Plan 排期回填失败：{exc}")
            plan["agent_document"] = generate_agent_document(plan)
        return plan

    if orchestrate:
        try:
            external = orchestrate_from_plan(plan)
            # 让 finalize_plan 以本次 schedule 为唯一排期事实源，
            # 同时写回 orchestration 快照、业务角色和上游追溯字段。
            plan = apply_schedule_to_plan(plan, external)
            plan["task_decomposition"] = task_plan
        except ExternalOrchestrationError as exc:
            plan["warnings"].append(f"外部编排失败，保留 TaskPlan 的 Agent 指派：{exc.message}")

    plan["agent_document"] = generate_agent_document(plan)
    return plan
