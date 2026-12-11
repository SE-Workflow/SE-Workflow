"""TaskPlan（序图三级 WBS）→ 当前 Studio plan 的桥接。

序图的任务分解结果是独立 TaskPlan：modules / work_packages / tasks /
dependencies / traceability。Studio 的编排、文档与执行仍使用统一的
plan.nodes / plan.edges / plan.stages 结构，因此这里做一次可靠转换：

1. TaskPlan.tasks → plan.nodes（人时换算人天、owner_role 映射 Agent）；
2. dependencies.edges → plan.edges；
3. dependencies.levels → 阶段提示；
4. 继续走现有外部 HEFT 编排，保留 TaskPlan 依赖；
5. 附带 TaskPlan 快照，供结果页「任务分解」Tab 展示 WBS/文档。
"""

from __future__ import annotations

from datetime import datetime

from config import AGENTS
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
    try:
        value = float(hours) / 8.0
    except (TypeError, ValueError):
        value = 2.0
    return round(min(15.0, max(0.5, value)) * 2) / 2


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
    return (text or f"完成「{task.get('title', '任务')}」并通过验收")[:300]


def _task_edges(task_plan: dict, task_ids: set[str]) -> list[dict]:
    edges: list[dict] = []
    seen: set[tuple[str, str]] = set()
    dependencies = task_plan.get("dependencies") or {}
    raw_edges = dependencies.get("edges") or []
    for item in raw_edges:
        if not isinstance(item, dict):
            continue
        source = str(item.get("source") or "")
        target = str(item.get("target") or "")
        if source in task_ids and target in task_ids and source != target and (source, target) not in seen:
            seen.add((source, target))
            edges.append({"from": source, "to": target, "kind": "dependency"})
    if edges:
        return edges
    # 某些 TaskPlan 只保留每个任务的 dependencies，没有全局 edges。
    for task in task_plan.get("tasks") or []:
        target = str(task.get("task_id") or "")
        for source in task.get("dependencies") or []:
            pair = (str(source), target)
            if pair[0] in task_ids and pair[1] in task_ids and pair[0] != pair[1] and pair not in seen:
                seen.add(pair)
                edges.append({"from": pair[0], "to": pair[1], "kind": "dependency"})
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
    """把 TaskPlan 转成 Studio plan，并尽量继续走 HEFT 编排。"""
    _require_task_plan(task_plan)
    modules = _module_map(task_plan)
    tasks = task_plan.get("tasks") or []
    task_ids = [str(task.get("task_id")) for task in tasks if task.get("task_id")]
    id_set = set(task_ids)

    nodes = []
    for index, task in enumerate(tasks):
        task_id = str(task.get("task_id") or f"T{index + 1:02d}")
        role = str(task.get("owner_role") or "")
        agent_id = agent_for_role(role)
        agent_meta = AGENTS.get(agent_id) or AGENTS["backend"]
        priority = str(task.get("priority") or "P1").upper()
        if priority not in {"P0", "P1", "P2"}:
            priority = "P2" if priority == "P3" else "P1"
        nodes.append(
            {
                "id": task_id,
                "name": task.get("title") or task_id,
                "description": task.get("description") or task.get("objective") or "暂无描述",
                "module": modules.get(task.get("module_id")) or "通用",
                "priority": priority,
                "effort": _effort_days(task.get("estimated_effort")),
                "acceptance": _task_acceptance(task),
                "agent": agent_id,
                "agent_name": agent_meta["name"],
                "agent_color": agent_meta["color"],
                "agent_icon": agent_meta["icon"],
                "agent_role": agent_meta["role"],
                "role": role or agent_meta["role"],
                "order": index,
                "is_new": False,
                # 保留 TaskPlan 的上游追溯字段，后续 HEFT/文档/报告不能只看 agent。
                "owner_role": role,
                "requirement_ids": list(task.get("requirement_ids") or []),
                "acceptance_ids": list(task.get("acceptance_ids") or []),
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
    meta = {
        "engine": "task-decomposition",
        "model": "序图 TaskPlan",
        "generated_at": task_plan.get("created_at") or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "edited": False,
        "task_plan_id": task_plan_id,
        "task_plan_version": task_plan.get("plan_version"),
        "source_project_id": task_plan.get("source_project_id") or source.get("project_id"),
        "source_requirement_version": task_plan.get("source_requirement_version"),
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

    if orchestrate:
        try:
            external = orchestrate_from_plan(plan)
            # 让 finalize_plan 以本次 schedule 为唯一排期事实源，
            # 同时写回 orchestration 快照、业务角色和上游追溯字段。
            plan = apply_schedule_to_plan(plan, external)
            plan["task_decomposition"] = task_plan
        except ExternalOrchestrationError as exc:
            plan["warnings"].append(f"HEFT 编排失败，保留 TaskPlan 的 Agent 指派：{exc.message}")

    plan["agent_document"] = generate_agent_document(plan)
    return plan
