"""M3 任务分配算法 · 参考实现（占位，待王硕真实编排/分配算法代码替换）。

纯函数 API：对 V5 方案做分层（波次）+ 负载均衡分配，确定性输出，便于契约测试。
"""
from __future__ import annotations

PRIORITY_RANK = {"P0": 0, "P1": 1, "P2": 2}


def _wave_levels(nodes):
    by_id = {n["id"]: n for n in nodes}
    levels = {}

    def resolve(tid, stack):
        if tid in levels:
            return levels[tid]
        if tid in stack:
            raise ValueError(f"依赖成环，无法分层：{tid}")
        stack.add(tid)
        deps = [d for d in by_id[tid].get("depends_on", []) if d in by_id]
        levels[tid] = 1 + max((resolve(d, stack) for d in deps), default=0)
        stack.discard(tid)
        return levels[tid]

    for node in nodes:
        resolve(node["id"], set())
    return levels


def assign(plan, agents=None, preferred_bonus=0.5):
    nodes = plan["nodes"]
    catalog = list(agents) if agents else [a["id"] for a in plan.get("agents", [])]
    catalog = catalog or sorted({n.get("agent") for n in nodes if n.get("agent")})
    for node in nodes:
        if node.get("agent") and node["agent"] not in catalog:
            catalog.append(node["agent"])

    levels = _wave_levels(nodes)
    ordered = sorted(nodes, key=lambda n: (
        levels[n["id"]], PRIORITY_RANK.get(n.get("priority"), 9),
        -float(n.get("effort", 0) or 0), n["id"]))

    load = {a: 0.0 for a in catalog}
    counts = {a: 0 for a in catalog}
    assignments = []
    for node in ordered:
        effort = float(node.get("effort", 0) or 0)
        preferred = node.get("agent")

        def score(agent):
            return load[agent] + (0.0 if agent == preferred else effort * preferred_bonus)

        chosen = min(catalog, key=lambda a: (score(a), a))
        load[chosen] += effort
        counts[chosen] += 1
        assignments.append({
            "task_id": node["id"], "agent": chosen, "wave": levels[node["id"]],
            "effort": effort, "priority": node.get("priority"),
            "preferred": preferred, "role_match": chosen == preferred,
        })

    loads = [load[a] for a in catalog]
    waves = max(levels.values()) if levels else 0
    makespan = round(sum(max((a["effort"] for a in assignments if a["wave"] == w), default=0)
                         for w in range(1, waves + 1)), 2)
    balance = (min(loads) / max(loads)) if max(loads) > 0 else 1.0
    role_match_rate = sum(1 for a in assignments if a["role_match"]) / len(assignments) if assignments else 1.0
    return {
        "assignments": assignments,
        "per_agent": [{"agent": a, "effort": round(load[a], 2), "tasks": counts[a]} for a in catalog],
        "waves": waves, "makespan": makespan,
        "balance": round(balance, 3), "role_match_rate": round(role_match_rate, 3),
        "total_effort": round(sum(loads), 2),
    }
