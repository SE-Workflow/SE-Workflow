"""阶段（波次）划分与并行分组。

DAG 的最长路径分层天然对应执行波次（wave）：同一层任务之间没有依赖，
可以并行推进；层与层之间存在依赖，必须按序交接。这与工业界流水线
（CI pipeline stages、Argo workflow steps）的语义一致。
"""

from __future__ import annotations

from .dag import DAG
from .models import ParallelGroup, Stage, TaskSpec


def build_stages(
    dag: DAG,
    tasks: dict[str, TaskSpec],
    *,
    name_prefix: str = "阶段",
    stage_names: dict[int, str] | None = None,
) -> list[Stage]:
    """按 DAG 分层生成阶段，成员按分解顺序排列。"""
    levels = dag.levels()
    groups: dict[int, list[str]] = {}
    for task_id, level in levels.items():
        groups.setdefault(level, []).append(task_id)

    stage_names = stage_names or {}
    stages: list[Stage] = []
    for level in sorted(groups):
        node_ids = sorted(
            groups[level], key=lambda t: tasks[t].to_dict().get("order", 0)
        )
        effort = sum(float(tasks[t].effort) for t in node_ids)
        fallback_name = f"{name_prefix} {level + 1}"
        stages.append(
            Stage(
                level=level,
                name=stage_names.get(level, fallback_name),
                node_ids=node_ids,
                parallel=len(node_ids) > 1,
                effort=round(effort, 1),
            )
        )
    return stages


def build_parallel_groups(
    stages: list[Stage],
) -> list[ParallelGroup]:
    """把含多个任务的阶段转成显式并行组。"""
    groups: list[ParallelGroup] = []
    for stage in stages:
        if len(stage.node_ids) >= 2:
            groups.append(
                ParallelGroup(
                    name=f"{stage.name} · 可并行",
                    node_ids=list(stage.node_ids),
                    level=stage.level,
                )
            )
    return groups
