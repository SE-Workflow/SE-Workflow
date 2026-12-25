"""资源约束排期下的关键链（critical chain）计算。

经典 CPM 的“关键路径”只按工作量求最长路径，不考虑 Agent 效率、交接延迟、
并发槽与多维资源。HEFT 排期完成后，真正决定 makespan 的可能是：

- 前置任务交付 + 交接延迟；
- 同 Agent 上前一个任务释放并发槽；
- 多维资源（CPU / GPU / 内存）释放；
- 任务到达时间 / Agent 可用时间。

本模块从实际排期反推一条“关键链”：从最晚完成的任务出发，每一步选择
真正卡住它开始时间的约束（依赖或同 Agent 资源），因此链的长度与 makespan
一致，不会再出现“关键路径长度 10.5 > 总工期 6.5”的自相矛盾。
"""

from __future__ import annotations

from .dag import DAG
from .models import TaskAssignment, TaskSpec
from .network import NetworkModel

_TOL = 1e-6


def schedule_critical_chain(
    assignments: list[TaskAssignment],
    dag: DAG,
    tasks: dict[str, TaskSpec],
    network: NetworkModel,
) -> tuple[list[str], float, list[dict]]:
    """返回 (关键链节点, 关键链工期, 链上的约束链接)。

    链接 ``type`` 为 ``dependency`` / ``resource`` / ``release``；
    ``dependency`` 表示等待前置交付（含跨 Agent 交接），``resource`` 表示
    等待同 Agent 的并发槽或资源释放，``release`` 表示任务到达 / Agent 可用。
    """
    if not assignments:
        return [], 0.0, []

    by_id = {item.task_id: item for item in assignments}
    end = max(assignments, key=lambda item: (item.finish, item.task_id))
    chain: list[str] = [end.task_id]
    links: list[dict] = []
    current = end

    # 防止异常数据导致死循环；正常链不会超过任务数
    for _ in range(len(assignments) + 1):
        predecessors = [
            by_id[task_id]
            for task_id in dag.predecessors(current.task_id)
            if task_id in by_id
        ]
        pred = None
        pred_ready = None
        if predecessors:
            pred = max(
                predecessors,
                key=lambda item: (
                    item.finish
                    + network.latency(item.agent_id, current.agent_id),
                    item.task_id,
                ),
            )
            pred_ready = pred.finish + network.latency(
                pred.agent_id, current.agent_id
            )

        # 同 Agent 上在 current 开始前最近完成的任务：它释放了并发槽/资源
        same_agent = [
            item for item in assignments
            if item.agent_id == current.agent_id
            and item.task_id != current.task_id
            and item.finish <= current.start + _TOL
        ]
        previous = max(
            same_agent,
            key=lambda item: (item.finish, item.task_id),
            default=None,
        )

        dep_match = pred is not None and abs(current.start - pred_ready) <= _TOL
        resource_match = (
            previous is not None
            and abs(current.start - previous.finish) <= _TOL
        )

        if dep_match:
            links.append(
                {
                    "from": pred.task_id,
                    "to": current.task_id,
                    "type": "dependency",
                    "wait": round(max(0.0, current.start - pred.finish), 2),
                }
            )
            chain.append(pred.task_id)
            current = pred
            continue

        if resource_match:
            links.append(
                {
                    "from": previous.task_id,
                    "to": current.task_id,
                    "type": "resource",
                    "wait": round(max(0.0, current.start - previous.finish), 2),
                }
            )
            chain.append(previous.task_id)
            current = previous
            continue

        # 没有精确卡点：若存在前置，则沿前置回溯（中间的空档是资源/到达等待）；
        # 若没有前置且开始时间 > 0，记录一个 release 链接后结束。
        if pred is not None and pred.finish <= current.start + _TOL:
            links.append(
                {
                    "from": pred.task_id,
                    "to": current.task_id,
                    "type": "dependency",
                    "wait": round(max(0.0, current.start - pred_ready), 2),
                }
            )
            chain.append(pred.task_id)
            current = pred
            continue

        if current.start > _TOL:
            links.append(
                {
                    "from": None,
                    "to": current.task_id,
                    "type": "release",
                    "wait": round(current.start, 2),
                }
            )
        break

    chain.reverse()
    links.reverse()
    return chain, round(end.finish, 2), links
