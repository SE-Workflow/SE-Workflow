"""M2 任务文档：为序图 TaskPlan 和 Studio V5 方案生成说明文档。"""
from __future__ import annotations

import re

REQUIREMENT_MODULE = "规划与需求"


def _acceptance_items(text):
    parts = re.split(r"[。；;]\s*", str(text or "").strip())
    return [p.strip() for p in parts if p.strip()]


def _requirement_coverage(docs, requirement_ids):
    covered = {ref for doc in docs for ref in doc["requirement_refs"]}.intersection(requirement_ids)
    return {
        "requirement_ids": requirement_ids,
        "covered": sorted(covered),
        "missing": [ref for ref in requirement_ids if ref not in covered],
        "ratio": len(covered) / len(requirement_ids) if requirement_ids else 1.0,
    }


def _build_task_plan_docs(task_plan):
    modules = {module["module_id"]: module["title"] for module in task_plan["modules"]}
    tasks = task_plan["tasks"]
    task_ids = {task["task_id"] for task in tasks}
    levels = task_plan["dependencies"]["levels"]
    docs = []
    for task in tasks:
        task_id = task["task_id"]
        docs.append({
            "task_id": task_id,
            "title": task["title"],
            "module": modules.get(task["module_id"], task["module_id"]),
            "stage": levels.get(task_id, 0) + 1,
            "owner": task["owner_role"],
            "owner_name": task["owner_role"],
            "priority": task["priority"],
            "effort_days": task["estimated_effort"] / 8,
            "depends_on": [ref for ref in task["dependencies"] if ref in task_ids and ref != task_id],
            "description": task["description"],
            "acceptance": list(task["acceptance_criteria"]),
            "requirement_refs": list(task["requirement_ids"]),
        })
    # 序图计划的需求归属取自生成时绑定的审批规格。
    requirement_ids = [requirement["id"] for requirement in task_plan["source"]["requirements"]]
    result = {
        "docs": docs,
        "coverage": _requirement_coverage(docs, requirement_ids),
    }
    result["markdown"] = render_markdown(result)
    return result


def build_task_docs(plan, spec=None):
    """生成任务文档和覆盖报告，支持 TaskPlan、Studio 方案及其内嵌快照。"""
    task_plan = plan.get("task_decomposition")
    if task_plan:
        return _build_task_plan_docs(task_plan)
    if "tasks" in plan and "nodes" not in plan:
        return _build_task_plan_docs(plan)

    nodes = plan["nodes"]
    ids = {n["id"] for n in nodes}
    requirement_ids = []
    if spec:
        requirement_ids = [r.get("requirement_id") for r in spec.get("requirements", [])
                           if r.get("requirement_id")]
    requirement_tasks = {n["id"] for n in nodes if n.get("module") == REQUIREMENT_MODULE}

    docs = []
    for node in nodes:
        docs.append({
            "task_id": node["id"],
            "title": node.get("name") or node["id"],
            "module": node.get("module"),
            "stage": node.get("stage"),
            "owner": node.get("agent"),
            "owner_name": node.get("agent_name"),
            "priority": node.get("priority"),
            "effort_days": float(node.get("effort", 0) or 0),
            "depends_on": [d for d in node.get("depends_on", []) if d in ids],
            "description": node.get("description") or "",
            "acceptance": _acceptance_items(node.get("acceptance")),
            "requirement_refs": list(requirement_ids) if node["id"] in requirement_tasks else [],
        })

    return {"docs": docs, "coverage": _requirement_coverage(docs, requirement_ids)}


def render_markdown(result):
    """渲染文档，保留 TaskPlan 的完整 WBS、验收条件和需求追溯。"""
    if "markdown" in result:
        return result["markdown"]
    lines = ["# 任务文档", ""]
    for doc in result["docs"]:
        lines += [f"## {doc['task_id']} · {doc['title']}", ""]
        lines.append(f"- 模块：{doc['module']}｜阶段：{doc['stage']}")
        lines.append(f"- 负责 Agent：{doc['owner_name'] or doc['owner']}｜"
                     f"优先级：{doc['priority']}｜工作量：{doc['effort_days']} 人日")
        lines.append(f"- 依赖任务：{'、'.join(doc['depends_on']) or '无'}")
        if doc["requirement_refs"]:
            lines.append(f"- 需求条目：{'、'.join(doc['requirement_refs'])}")
        if doc["description"]:
            lines.append(f"- 说明：{doc['description']}")
        lines.append("- 验收标准：")
        for item in doc["acceptance"] or ["（待补充）"]:
            lines.append(f"  - {item}")
        lines.append("")
    return "\n".join(lines)
