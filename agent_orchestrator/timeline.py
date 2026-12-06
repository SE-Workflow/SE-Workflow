"""Agent 时间线与插入式时隙计算。

HEFT 的调度决策依赖每个 Agent 已排任务的时间线。本模块实现：

- ``AgentTimeline``：维护一个 Agent 上已调度区间，支持并发槽与多维资源
  （如 CPU / 内存 / GPU）两类容量约束；
- 插入策略（insertion policy）：在已有任务的空闲时隙中为新任务寻找最早
  可插入位置，而不是简单追加到队尾，从而压缩整体工期；
- 资源核算：基于事件扫描计算任意区间内各资源维度的峰值同时占用。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .models import ScheduleEntry


@dataclass
class AgentTimeline:
    """单个 Agent 的调度时间线。"""

    agent_id: str
    capacity: int = 4
    resource_capacity: dict[str, float] = field(default_factory=dict)
    entries: list[ScheduleEntry] = field(default_factory=list)
    # task_id -> 该任务的多维资源需求
    resource_requests: dict[str, dict[str, float]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.entries.sort(key=lambda e: e.start)

    # ------------------------------------------------------------------
    def add(
        self,
        task_id: str,
        start: float,
        finish: float,
        resources: dict[str, float] | None = None,
    ) -> ScheduleEntry:
        entry = ScheduleEntry(task_id=task_id, start=start, finish=finish)
        self.entries.append(entry)
        self.entries.sort(key=lambda e: e.start)
        if resources:
            self.resource_requests[task_id] = dict(resources)
        return entry

    def allocated_effort(self) -> float:
        return round(sum(e.finish - e.start for e in self.entries), 2)

    def last_finish(self) -> float:
        return self.entries[-1].finish if self.entries else 0.0

    # ------------------------------------------------------------------
    def _peak_concurrency(self, start: float, finish: float) -> int:
        """扫描区间 (start, finish) 内已有任务的并发峰值。"""
        events: list[tuple[float, int]] = []
        for entry in self.entries:
            if entry.finish <= start or entry.start >= finish:
                continue
            events.append((entry.start, 1))
            events.append((entry.finish, -1))
        events.sort(key=lambda item: (item[0], item[1]))
        peak = current = 0
        for _, delta in events:
            current += delta
            peak = max(peak, current)
        return peak

    def _peak_resource_usage(
        self, start: float, finish: float
    ) -> dict[str, float]:
        """返回区间内各资源维度的最大同时占用量（事件扫描）。"""
        relevant = [
            entry for entry in self.entries
            if not (entry.finish <= start or entry.start >= finish)
        ]
        peak: dict[str, float] = {name: 0.0 for name in self.resource_capacity}
        for resource_name in self.resource_capacity:
            events: list[tuple[float, float]] = []
            for entry in relevant:
                amount = self.resource_requests.get(
                    entry.task_id, {}
                ).get(resource_name, 0.0)
                if amount:
                    events.append((entry.start, amount))
                    events.append((entry.finish, -amount))
            events.sort(key=lambda item: (item[0], item[1]))
            current = 0.0
            for _, delta in events:
                current += delta
                peak[resource_name] = max(peak[resource_name], current)
        return peak

    def _is_free(
        self,
        start: float,
        finish: float,
        extra_resources: dict[str, float] | None = None,
    ) -> bool:
        # 并发槽约束
        if self._peak_concurrency(start, finish) >= self.capacity:
            return False
        # 多维资源约束：区间峰值 + 新需求不得超过容量
        if self.resource_capacity and extra_resources:
            peak = self._peak_resource_usage(start, finish)
            for name, request in extra_resources.items():
                available = self.resource_capacity.get(name)
                if available is None:
                    # Agent 未声明该资源维度，视为不提供
                    return False
                if peak.get(name, 0.0) + request > available + 1e-9:
                    return False
        return True

    def earliest_slot(
        self,
        ready_time: float,
        duration: float,
        *,
        available_from: float = 0.0,
        resources: dict[str, float] | None = None,
    ) -> float:
        """寻找满足并发槽与资源约束的最早开始时间（插入式）。

        候选起点包括：就绪时间、可用时间以及每个已排任务的结束点；
        逐个验证该起点起的 duration 区间是否有空闲并发槽与资源。
        """
        initial = max(ready_time, available_from, 0.0)
        candidates = [initial]
        candidates.extend(
            entry.finish
            for entry in self.entries
            if entry.finish > initial
        )
        for start in sorted(set(candidates)):
            if self._is_free(start, start + duration, resources):
                return start
        # 理论上不会走到：队尾之后一定有空
        return max(initial, self.last_finish())
