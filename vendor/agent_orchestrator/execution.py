"""离散事件模拟执行器：验证编排计划在真实执行中的表现。

HEFT 产出的是静态计划，实际执行会遇到任务失败、重试与节点故障。本模块在
不真正运行业务代码的前提下，用离散事件模拟（DES）驱动任务状态机：

- 状态机：READY → RUNNING → DONE / FAILED，失败按重试策略退避后重试；
- 故障注入：显式故障计划或失败概率（可设种子，结果可复现）；
- 沿 DAG 正推传播延迟，输出实际工期、重试次数、成功率与计划偏差。
"""

from __future__ import annotations

import logging
import random
from dataclasses import dataclass
from enum import Enum

from .dag import DAG
from .models import TaskAssignment

LOGGER = logging.getLogger(__name__)


class TaskState(str, Enum):
    """任务执行状态。"""

    READY = "ready"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


@dataclass
class RetryPolicy:
    """重试策略。"""

    max_retries: int = 2
    backoff: float = 0.5
    use_exponential: bool = False


@dataclass
class TaskExecution:
    """单个任务的模拟执行记录。"""

    task_id: str
    state: TaskState
    attempts: int = 0
    actual_start: float = 0.0
    actual_finish: float = 0.0
    retries: int = 0


@dataclass
class ExecutionReport:
    """整体模拟执行报告。"""

    executions: dict[str, TaskExecution]
    planned_makespan: float
    actual_makespan: float
    success_count: int
    failed_count: int
    total_retries: int
    on_time: bool

    def to_dict(self) -> dict:
        return {
            "planned_makespan": self.planned_makespan,
            "actual_makespan": round(self.actual_makespan, 2),
            "success_count": self.success_count,
            "failed_count": self.failed_count,
            "total_retries": self.total_retries,
            "on_time": self.on_time,
            "executions": {
                tid: {
                    "state": item.state.value,
                    "attempts": item.attempts,
                    "retries": item.retries,
                    "actual_start": round(item.actual_start, 2),
                    "actual_finish": round(item.actual_finish, 2),
                }
                for tid, item in self.executions.items()
            },
        }


def simulate_execution(
    dag: DAG,
    assignments: list[TaskAssignment] | dict[str, TaskAssignment],
    *,
    retry_policy: RetryPolicy | None = None,
    fault_plan: dict[str, int] | None = None,
    failure_probability: float = 0.0,
    seed: int | None = None,
    planned_makespan: float | None = None,
    deadline: float | None = None,
) -> ExecutionReport:
    """按 DAG 正推模拟执行，返回 :class:`ExecutionReport`。

    - ``fault_plan``：``{task_id: 成功前的失败次数}``，用于确定性故障注入；
    - ``failure_probability``：每次尝试独立随机失败的概率，与故障计划叠加；
    - 任务最早开始时间取「计划开始」与「全部前驱实际完成」的较大值，
      因此前置的重试延迟会沿依赖链传播。
    """
    retry_policy = retry_policy or RetryPolicy()
    fault_plan = fault_plan or {}
    rng = random.Random(seed)
    assignment_map = (
        assignments
        if isinstance(assignments, dict)
        else {item.task_id: item for item in assignments}
    )

    executions: dict[str, TaskExecution] = {}
    for task_id in dag.topological_order():
        assignment = assignment_map[task_id]
        predecessor_finish = max(
            (executions[p].actual_finish for p in dag.predecessors(task_id)),
            default=0.0,
        )
        duration = assignment.finish - assignment.start
        current_start = max(assignment.start, predecessor_finish)
        first_start = current_start
        forced_failures = int(fault_plan.get(task_id, 0))

        failures = 0
        state = TaskState.RUNNING
        while True:
            random_failure = (
                failure_probability > 0.0
                and rng.random() < failure_probability
            )
            if not (failures < forced_failures or random_failure):
                state = TaskState.DONE
                break
            failures += 1
            if failures > retry_policy.max_retries:
                LOGGER.error("任务 %s 重试 %d 次后仍失败", task_id, failures - 1)
                state = TaskState.FAILED
                break
            if retry_policy.use_exponential:
                backoff = retry_policy.backoff * (2 ** (failures - 1))
            else:
                backoff = retry_policy.backoff
            LOGGER.warning(
                "任务 %s 第 %d 次尝试失败，退避 %.2f 后重试",
                task_id, failures, backoff,
            )
            current_start += duration + backoff

        if state == TaskState.DONE:
            executions[task_id] = TaskExecution(
                task_id=task_id, state=TaskState.DONE,
                attempts=failures + 1,
                actual_start=first_start,
                actual_finish=current_start + duration,
                retries=failures,
            )
        else:
            executions[task_id] = TaskExecution(
                task_id=task_id, state=TaskState.FAILED,
                attempts=failures + 1,
                actual_start=first_start,
                actual_finish=current_start,
                retries=retry_policy.max_retries,
            )

    actual_makespan = max(
        (item.actual_finish for item in executions.values()), default=0.0
    )
    planned = (
        planned_makespan
        if planned_makespan is not None
        else max((a.finish for a in assignment_map.values()), default=0.0)
    )
    failed_count = sum(
        1 for item in executions.values()
        if item.state == TaskState.FAILED
    )
    on_time = (
        actual_makespan <= deadline + 1e-9 if deadline is not None else True
    )
    LOGGER.info(
        "执行模拟完成：成功 %d / 失败 %d / 总重试 %d / 实际工期 %.2f",
        len(executions) - failed_count, failed_count,
        sum(item.retries for item in executions.values()), actual_makespan,
    )
    return ExecutionReport(
        executions=executions,
        planned_makespan=planned,
        actual_makespan=actual_makespan,
        success_count=len(executions) - failed_count,
        failed_count=failed_count,
        total_retries=sum(item.retries for item in executions.values()),
        on_time=on_time,
    )
