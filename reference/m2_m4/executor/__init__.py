"""M4 执行阶段与执行可视化 · 参考实现（占位，待倪宇铮真实执行/可视化代码替换）。

纯函数 API：按波次拓扑推进，依赖失败则下游跳过；runner 可注入用于故障演练，
默认 runner 确定性成功，便于契约测试与端到端门禁。
"""
from __future__ import annotations


def default_runner(task, agent):
    duration = round(max(0.5, float(task.get("effort", 1) or 1) * 0.5), 2)
    return {"status": "succeeded", "duration": duration, "artifacts": [f"{task['task_id']}-out"]}


def run(plan, assignment, runner=None):
    runner = runner or default_runner
    nodes = {n["id"]: n for n in plan["nodes"]}
    by_task = {a["task_id"]: a for a in assignment["assignments"]}
    waves = {}
    for task_id, info in by_task.items():
        waves.setdefault(info["wave"], []).append(task_id)

    log = {}
    index = 0
    order = []
    for wave in sorted(waves):
        for task_id in sorted(waves[wave]):
            node = nodes[task_id]
            deps = [d for d in node.get("depends_on", []) if d in by_task]
            blocked = [d for d in deps if log[d]["status"] != "succeeded"]
            if blocked:
                log[task_id] = {"task_id": task_id, "agent": by_task[task_id]["agent"], "wave": wave,
                                "status": "skipped", "duration": 0.0, "artifacts": [],
                                "blocked_by": blocked, "start_index": None, "end_index": None}
                continue
            result = runner({"task_id": task_id, "effort": node.get("effort", 1),
                             "priority": node.get("priority")}, by_task[task_id]["agent"])
            index += 1
            log[task_id] = {"task_id": task_id, "agent": by_task[task_id]["agent"], "wave": wave,
                            "status": result.get("status", "succeeded"),
                            "duration": float(result.get("duration", 0) or 0),
                            "artifacts": list(result.get("artifacts", [])),
                            "error": result.get("error"),
                            "start_index": index, "end_index": index}
            order.append(task_id)

    tasks = [log[t] for t in sorted(log)]
    counts = {"succeeded": 0, "failed": 0, "skipped": 0}
    for task in tasks:
        counts[task["status"]] = counts.get(task["status"], 0) + 1
    makespan = round(sum(max((t["duration"] for t in tasks if t["wave"] == w and t["status"] == "succeeded"),
                             default=0) for w in sorted({t["wave"] for t in tasks})), 2)
    return {"tasks": tasks, "order": order, "counts": counts,
            "makespan": makespan, "waves": assignment["waves"]}


def build_timeline(result):
    rows = {}
    for task in result["tasks"]:
        if task["status"] == "succeeded":
            rows.setdefault(task["agent"], []).append({
                "task_id": task["task_id"], "wave": task["wave"], "start": task["start_index"],
                "end": task["end_index"], "duration": task["duration"]})
    return {"rows": [{"agent": agent, "bars": sorted(bars, key=lambda b: b["start"])}
                     for agent, bars in sorted(rows.items())],
            "waves": result["waves"]}
