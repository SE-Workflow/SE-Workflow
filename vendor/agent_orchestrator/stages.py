"""阶段（波次）划分与并行分组。

DAG 的最长路径分层天然对应执行波次（wave）：同一层任务之间没有依赖，
但**不等于一定能并行**——还要看 Agent 并发槽、多维资源与交接时间。
因此 ``build_stages`` 只负责结构分层，真正的 ``parallel / peak / waiting``
由 ``annotate_stages`` 用 HEFT 实际排期回填，避免把“同层”说成“可并行”。
"""

from __future__ import annotations

from .dag import DAG
from .models import ParallelGroup, Stage, TaskAssignment, TaskSpec


def build_stages(
    dag: DAG,
    tasks: dict[str, TaskSpec],
    *,
    name_prefix: str = "阶段",
    stage_names: dict[int, str] | None = None,
) -> list[Stage]:
    """按 DAG 分层生成阶段，成员按任务输入顺序排列。"""
    levels = dag.levels()
    groups: dict[int, list[str]] = {}
    for task_id, level in levels.items():
        groups.setdefault(level, []).append(task_id)

    # 旧实现用 ``to_dict().get("order")`` 排序，但 TaskSpec 没有顶层 order，
    # 实际永远是 no-op；这里用 dict 的插入顺序作为稳定的 WBS 顺序。
    order = {task_id: index for index, task_id in enumerate(tasks)}
    stage_names = stage_names or {}
    stages: list[Stage] = []
    for level in sorted(groups):
        node_ids = sorted(groups[level], key=lambda t: (order.get(t, 0), t))
        effort = sum(float(tasks[t].effort) for t in node_ids)
        fallback_name = f"{name_prefix} {level + 1}"
        stages.append(
            Stage(
                level=level,
                name=stage_names.get(level, fallback_name),
                node_ids=node_ids,
                parallel=False,
                effort=round(effort, 1),
            )
        )
    return stages


def _peak_concurrency(intervals: list[tuple[float, float]]) -> int:
    """半开区间 [start, finish) 的峰值并发；首尾相接不算重叠。"""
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


def annotate_stages(
    stages: list[Stage],
    assignments: list[TaskAssignment],
) -> None:
    """用实际排期回填阶段的起止、峰值并发与等待任务数。"""
    by_task = {item.task_id: item for item in assignments}
    for stage in stages:
        members = [by_task[node_id] for node_id in stage.node_ids if node_id in by_task]
        if not members:
            continue
        stage.start = round(min(item.start for item in members), 2)
        stage.finish = round(max(item.finish for item in members), 2)
        stage.peak = _peak_concurrency(
            [(item.start, item.finish) for item in members]
        )
        # 同层任务中，实际开始明显晚于数据就绪的，视为“在等资源”
        stage.waiting = sum(
            1 for item in members
            if item.wait_kind and item.start > item.data_ready + 1e-6
        )
        stage.parallel = stage.peak > 1


def build_parallel_groups(
    stages: list[Stage],
) -> list[ParallelGroup]:
    """把实际存在并发的阶段转成显式并行组；无并发的同层不再冒充“可并行”。"""
    groups: list[ParallelGroup] = []
    for stage in stages:
        if len(stage.node_ids) >= 2 and stage.parallel:
            groups.append(
                ParallelGroup(
                    name=f"{stage.name} · 同层并发 {stage.peak}",
                    node_ids=list(stage.node_ids),
                    level=stage.level,
                )
            )
    return groups
