"""M2 任务文档 · 参考实现（占位，待吴文儒真实任务文档代码替换）。

纯函数 API：从 V5 方案（可选叠加 M1 冻结 SRS）生成逐任务说明文档与需求覆盖报告。
"""
from __future__ import annotations

import re

REQUIREMENT_MODULE = "规划与需求"


def _acceptance_items(text):
    parts = re.split(r"[。；;]\s*", str(text or "").strip())
    return [p.strip() for p in parts if p.strip()]


def build_task_docs(plan, spec=None):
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

    covered = {rid for d in docs for rid in d["requirement_refs"]}
    coverage = {
        "requirement_ids": requirement_ids,
        "covered": sorted(covered),
        "missing": [r for r in requirement_ids if r not in covered],
        "ratio": (len(covered) / len(requirement_ids)) if requirement_ids else 1.0,
    }
    return {"docs": docs, "coverage": coverage}


def render_markdown(result):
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
