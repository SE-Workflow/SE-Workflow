"""任务排序：HEFT upward rank 与关键路径（CPM）。

HEFT（Heterogeneous Earliest Finish Time）是异构计算领域被引用最广的
静态 DAG 调度算法之一，其核心是用 **upward rank** 给任务排序：

    rank_u(t) = w̄(t) + max_{s ∈ succ(t)}( c̄(t,s) + rank_u(s) )

其中 w̄ 是任务在各 Agent 上的平均执行成本，c̄ 是平均通信（交接）成本。
rank 越大表示该任务离最终收口越远、越应优先调度。

本模块同时提供基于工作量的 CPM 关键路径，以及融合业务优先级的最终
调度顺序，供不同调度策略使用。
"""

from __future__ import annotations

from dataclasses import dataclass

from .dag import DAG
from .models import AgentProfile, Priority, TaskSpec

# 浮点比较容差：浮动小于该值视为关键活动
_FLOAT_TOLERANCE = 1e-6


@dataclass
class RankResult:
    """HEFT rank 计算结果。"""

    upward: dict[str, float]
    downward: dict[str, float]
    avg_exec: dict[str, float]
    order: list[str]


def _avg_execution_cost(
    task: TaskSpec,
    agents: list[AgentProfile],
) -> float:
    """任务在全部可用 Agent 上的平均执行时长。"""
    efficiencies = [a.efficiency for a in agents if a.enabled and a.efficiency > 0]
    if not efficiencies:
        return float(task.effort)
    durations = [float(task.effort) / eff for eff in efficiencies]
    return sum(durations) / len(durations)


def compute_ranks(
    dag: DAG,
    tasks: dict[str, TaskSpec],
    agents: list[AgentProfile],
    *,
    network,
) -> RankResult:
    """计算 HEFT upward / downward rank 及按 upward 降序的任务列表。"""
    # rank 在任务落位前计算，使用 Agent 对的平均通信成本（经典 HEFT 做法）
    avg_communication = network.average_latency([agent.id for agent in agents])
    topo = dag.topological_order()
    avg_exec = {
        task_id: _avg_execution_cost(tasks[task_id], agents) for task_id in topo
    }

    # ---- upward rank：逆拓扑序
    upward: dict[str, float] = {}
    for task_id in reversed(topo):
        successors = dag.successors(task_id)
        if not successors:
            upward[task_id] = avg_exec[task_id]
        else:
            best = max(avg_communication + upward[s] for s in successors)
            upward[task_id] = avg_exec[task_id] + best

    # ---- downward rank：正拓扑序
    downward: dict[str, float] = {}
    for task_id in topo:
        predecessors = dag.predecessors(task_id)
        if not predecessors:
            downward[task_id] = 0.0
        else:
            downward[task_id] = max(
                downward[p] + avg_exec[p] + avg_communication
                for p in predecessors
            )

    order = sorted(topo, key=lambda t: (-upward[t], t))
    return RankResult(upward=upward, downward=downward, avg_exec=avg_exec, order=order)


def critical_path(
    dag: DAG,
    tasks: dict[str, TaskSpec],
) -> tuple[list[str], float]:
    """CPM 关键路径：基于工作量的最长路径，返回 (路径, 总工作量)。"""
    topo = dag.topological_order()
    earliest_finish: dict[str, float] = {}
    parent: dict[str, str] = {}

    for task_id in topo:
        effort = float(tasks[task_id].effort)
        predecessors = dag.predecessors(task_id)
        if not predecessors:
            earliest_finish[task_id] = effort
            continue
        best_pred = max(predecessors, key=lambda p: earliest_finish[p])
        earliest_finish[task_id] = earliest_finish[best_pred] + effort
        parent[task_id] = best_pred

    if not topo:
        return [], 0.0
    end = max(topo, key=lambda t: earliest_finish[t])
    path = [end]
    while path[-1] in parent:
        path.append(parent[path[-1]])
    return list(reversed(path)), round(earliest_finish[end], 2)


# 业务优先级对调度顺序的加权：P0/P1 在 rank 接近时提前
_PRIORITY_BONUS = {Priority.P0: 1.0, Priority.P1: 0.4, Priority.P2: 0.0}


def scheduling_order(
    rank_result: RankResult,
    tasks: dict[str, TaskSpec],
) -> list[str]:
    """融合 HEFT rank 与业务优先级的最终调度顺序。

    做法：以 upward rank 为主键，叠加一个相对 rank 量级较小的优先级
    bonus，使 P0 任务在 rank 接近时被提前，而不会打乱整体关键路径结构。
    """
    if not rank_result.upward:
        return []
    rank_scale = max(rank_result.upward.values()) or 1.0
    decorated = []
    for task_id, rank in rank_result.upward.items():
        bonus = _PRIORITY_BONUS[tasks[task_id].priority] * (0.08 * rank_scale)
        decorated.append((rank + bonus, task_id))
    decorated.sort(key=lambda item: (-item[0], item[1]))
    return [task_id for _, task_id in decorated]


# ----------------------------------------------------------------------
# 完整 CPM 进度分析：正推 / 逆推 / 总浮动 / 自由浮动
# ----------------------------------------------------------------------
@dataclass
class ActivityTime:
    """单个活动（任务）的 CPM 时间参数。"""

    task_id: str
    es: float          # 最早开始 Earliest Start
    ef: float          # 最早完成 Earliest Finish
    ls: float          # 最晚开始 Latest Start
    lf: float          # 最晚完成 Latest Finish
    tf: float          # 总浮动 Total Float = LS - ES
    ff: float          # 自由浮动 Free Float
    is_critical: bool  # 总浮动≈0 即关键活动


def schedule_analysis(
    dag: DAG,
    tasks: dict[str, TaskSpec],
) -> dict[str, ActivityTime]:
    """完整 CPM 网络分析，返回每个活动的 ES/EF/LS/LF/TF/FF。

    标准 CPM 在确定性活动时长上做网络计算，不考虑资源约束：
    - 正推：ES = max(前驱 EF)，EF = ES + duration；
    - 逆推：收口活动 LF = 项目工期，其余 LF = min(后继 LS)，LS = LF - duration；
    - 总浮动 TF = LS - ES（不影响总工期的可延迟量）；
    - 自由浮动 FF = min(后继 ES) - EF（不影响后继最早开始的可延迟量）。
    """
    topo = dag.topological_order()
    if not topo:
        return {}

    # ---- 正推
    earliest_start: dict[str, float] = {}
    earliest_finish: dict[str, float] = {}
    for node in topo:
        predecessors = dag.predecessors(node)
        earliest_start[node] = max(
            (earliest_finish[p] for p in predecessors), default=0.0
        )
        earliest_finish[node] = (
            earliest_start[node] + float(tasks[node].effort)
        )
    project_duration = max(earliest_finish.values())

    # ---- 逆推
    latest_finish: dict[str, float] = {}
    latest_start: dict[str, float] = {}
    for node in reversed(topo):
        successors = dag.successors(node)
        if not successors:
            latest_finish[node] = project_duration
        else:
            latest_finish[node] = min(latest_start[s] for s in successors)
        latest_start[node] = (
            latest_finish[node] - float(tasks[node].effort)
        )

    # ---- 浮动
    result: dict[str, ActivityTime] = {}
    for node in topo:
        total_float = latest_start[node] - earliest_start[node]
        successors = dag.successors(node)
        if not successors:
            free_float = project_duration - earliest_finish[node]
        else:
            free_float = (
                min(earliest_start[s] for s in successors)
                - earliest_finish[node]
            )
        result[node] = ActivityTime(
            task_id=node,
            es=round(earliest_start[node], 3),
            ef=round(earliest_finish[node], 3),
            ls=round(latest_start[node], 3),
            lf=round(latest_finish[node], 3),
            tf=round(total_float, 3),
            ff=round(free_float, 3),
            is_critical=abs(total_float) < _FLOAT_TOLERANCE,
        )
    return result


def critical_path_from_float(
    dag: DAG,
    analysis: dict[str, ActivityTime],
) -> list[str]:
    """根据 CPM 浮动（TF≈0）沿拓扑序提取关键活动。"""
    if not analysis:
        return []
    return [
        node for node in dag.topological_order()
        if analysis[node].is_critical
    ]
