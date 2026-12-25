"""调度质量指标。

工业界调度器上线后必须用一组可量化指标评估编排好坏，而不是只看能不能
跑通。本模块从四个维度度量：

- 工期：makespan（实际调度完工时间）与关键路径长度；
- 利用率：各 Agent 忙碌时间占比；
- 负载均衡：利用率变异系数（CV）与基尼系数；
- 并行度：平均并行度与并行任务占比。

并给出一个透明的综合健康度评分（``health_score``），权重在文档中固定。
"""

from __future__ import annotations

import math

from .models import AgentProfile, Stage, TaskSpec
from .scheduler import SchedulingResult
from .timeline import AgentTimeline


def _union_busy_time(timeline: AgentTimeline) -> float:
    """合并重叠区间，返回 Agent 实际忙碌时长（容量允许并行时不重复计）。"""
    if not timeline.entries:
        return 0.0
    intervals = sorted(
        ((e.start, e.finish) for e in timeline.entries),
        key=lambda item: item[0],
    )
    total = 0.0
    cur_start, cur_end = intervals[0]
    for start, finish in intervals[1:]:
        if start <= cur_end:
            cur_end = max(cur_end, finish)
        else:
            total += cur_end - cur_start
            cur_start, cur_end = start, finish
    total += cur_end - cur_start
    return round(total, 2)


def _gini(values: list[float]) -> float:
    """基尼系数：0 为绝对均衡，趋近 1 为高度集中。"""
    if not values:
        return 0.0
    total = sum(values)
    if total <= 0:
        return 0.0
    ordered = sorted(values)
    n = len(ordered)
    weighted = sum((i + 1) * value for i, value in enumerate(ordered))
    return round((2 * weighted) / (n * total) - (n + 1) / n, 4)


def _concurrency_profile(
    assignments: list,
    makespan: float,
) -> dict:
    """按时间积分计算真实并发度。

    - ``avg_concurrency``：整个工期内平均同时执行的任务数（时间加权，
      不是 total_effort / makespan 这种“工作量强度”）；
    - ``parallel_time_ratio``：至少 2 个任务同时执行的时间占比；
    - ``peak``：峰值并发。
    """
    if makespan <= 0:
        return {
            "avg_concurrency": 0.0,
            "parallel_time_ratio": 0.0,
            "parallel_time": 0.0,
            "peak": 0,
        }
    events: list[tuple[float, int]] = []
    for item in assignments:
        if item.finish <= item.start:
            continue
        events.append((item.start, 1))
        events.append((item.finish, -1))
    # 同一时刻先结束后开始：首尾相接不算并发
    events.sort(key=lambda event: (event[0], event[1]))

    area = 0.0
    parallel_time = 0.0
    peak = 0
    current = 0
    last_time = 0.0
    for time_value, delta in events:
        segment = max(0.0, time_value - last_time)
        area += current * segment
        if current >= 2:
            parallel_time += segment
        current += delta
        peak = max(peak, current)
        last_time = time_value
    return {
        "avg_concurrency": round(area / makespan, 2),
        "parallel_time_ratio": round(parallel_time / makespan, 3),
        "parallel_time": round(parallel_time, 2),
        "peak": peak,
    }


def compute_metrics(
    result: SchedulingResult,
    tasks: dict[str, TaskSpec],
    agents: list[AgentProfile],
    stages: list[Stage],
) -> dict:
    """汇总全部调度质量指标。"""
    assignments = result.assignments
    makespan = max((a.finish for a in assignments), default=0.0)
    total_effort = sum(float(t.effort) for t in tasks.values())

    agent_stats: dict[str, dict] = {}
    utilizations: list[float] = []
    engaged_utilizations: list[float] = []
    capacity_utilizations: list[float] = []
    for agent in agents:
        timeline = result.timelines[agent.id]
        busy = _union_busy_time(timeline)
        utilization = round(busy / makespan, 3) if makespan else 0.0
        task_count = sum(1 for a in assignments if a.agent_id == agent.id)
        allocated = timeline.allocated_effort()
        slot_utilization = (
            round(allocated / (makespan * agent.capacity), 3)
            if makespan and agent.capacity
            else 0.0
        )
        utilizations.append(utilization)
        capacity_utilizations.append(slot_utilization)
        if task_count:
            engaged_utilizations.append(utilization)
        agent_stats[agent.id] = {
            "tasks": task_count,
            "effort": round(
                sum(
                    float(tasks[a.task_id].effort)
                    for a in assignments
                    if a.agent_id == agent.id
                ),
                1,
            ),
            "busy_time": busy,
            "allocated_time": allocated,
            "utilization": utilization,
            "slot_utilization": slot_utilization,
            "capacity": agent.capacity,
        }

    mean_util = sum(utilizations) / len(utilizations) if utilizations else 0.0
    mean_engaged = (
        sum(engaged_utilizations) / len(engaged_utilizations)
        if engaged_utilizations else 0.0
    )
    # 负载均衡只在“真正承接了任务”的 Agent 之间比较；
    # 把闲置 Agent 的 0% 也算进 CV，会把“没人可分”误判成“分配不均”。
    variance = (
        sum((u - mean_engaged) ** 2 for u in engaged_utilizations)
        / len(engaged_utilizations)
        if engaged_utilizations else 0.0
    )
    cv = round(math.sqrt(variance) / mean_engaged, 4) if mean_engaged else 0.0
    variance_all = (
        sum((u - mean_util) ** 2 for u in utilizations) / len(utilizations)
        if utilizations else 0.0
    )
    cv_all = round(math.sqrt(variance_all) / mean_util, 4) if mean_util else 0.0
    gini = _gini(utilizations)

    concurrency = _concurrency_profile(assignments, makespan)
    # 兼容旧字段：parallel_ratio 是“处于多任务阶段的任务占比”，
    # 新 UI 应使用 parallel_time_ratio（时间口径）。
    parallel_task_count = sum(
        len(stage.node_ids) for stage in stages if stage.parallel
    )
    parallel_ratio = (
        round(parallel_task_count / len(tasks), 3) if tasks else 0.0
    )
    avg_parallelism = round(total_effort / makespan, 2) if makespan else 0.0
    # 兼容旧字段名，但语义改为真实时间加权并发；工作量强度另存，避免把
    # “任务很密”误读成“同时在跑很多任务”。
    workload_intensity = avg_parallelism
    avg_parallelism = concurrency["avg_concurrency"]
    engaged_count = len(engaged_utilizations)

    # 健康度：在岗利用率 35% + 在岗均衡 35% + 并发利用 30%
    balance_health = max(0.0, 1.0 - min(cv, 1.0))
    parallel_health = min(
        concurrency["avg_concurrency"] / max(1.0, float(engaged_count)),
        1.0,
    )
    health = round(
        0.35 * mean_engaged
        + 0.35 * balance_health
        + 0.30 * parallel_health,
        3,
    )

    # ---- 截止期达成情况
    deadline_details: list[dict] = []
    late_count = 0
    for assignment in assignments:
        task = tasks[assignment.task_id]
        if task.deadline is None:
            continue
        on_time = assignment.finish <= task.deadline + 1e-9
        if not on_time:
            late_count += 1
        deadline_details.append({
            "task_id": assignment.task_id,
            "deadline": task.deadline,
            "finish": round(assignment.finish, 2),
            "on_time": on_time,
        })

    # ---- 成本汇总
    total_cost = round(sum(item.score.cost for item in assignments), 2)
    cost_by_agent: dict[str, float] = {}
    for item in assignments:
        cost_by_agent[item.agent_id] = round(
            cost_by_agent.get(item.agent_id, 0.0) + item.score.cost, 2
        )

    return {
        "makespan": round(makespan, 2),
        "critical_path_length": result.critical_length,
        "total_effort": round(total_effort, 1),
        "agent_stats": agent_stats,
        "utilization": {
            "mean": round(mean_util, 3),
            "mean_all": round(mean_util, 3),
            "mean_engaged": round(mean_engaged, 3),
            "min": round(min(utilizations), 3) if utilizations else 0,
            "max": round(max(utilizations), 3) if utilizations else 0,
            "spread": round(max(utilizations) - min(utilizations), 3)
            if utilizations
            else 0,
            "agents_total": len(agents),
            "agents_engaged": engaged_count,
            "agents_idle": max(0, len(agents) - engaged_count),
        },
        "capacity_utilization": {
            "mean": round(
                sum(capacity_utilizations) / len(capacity_utilizations), 3
            ) if capacity_utilizations else 0.0,
            "min": round(min(capacity_utilizations), 3)
            if capacity_utilizations else 0.0,
            "max": round(max(capacity_utilizations), 3)
            if capacity_utilizations else 0.0,
        },
        "load_balance": {
            "cv": cv,
            "cv_all": cv_all,
            "gini": gini,
            "basis": "engaged_agents",
        },
        "parallelism": {
            "avg_parallelism": avg_parallelism,
            "avg_concurrency": concurrency["avg_concurrency"],
            "workload_intensity": workload_intensity,
            "parallel_ratio": parallel_ratio,
            "parallel_time_ratio": concurrency["parallel_time_ratio"],
            "parallel_time": concurrency["parallel_time"],
            "peak_concurrency": concurrency["peak"],
            "parallel_tasks": parallel_task_count,
            "critical_tasks": len(result.critical_path),
            "critical_links": len(result.critical_links),
        },
        "deadlines": {
            "total": len(deadline_details),
            "late": late_count,
            "details": deadline_details,
        },
        "cost": {
            "total": total_cost,
            "by_agent": cost_by_agent,
        },
        "health_score": health,
    }
