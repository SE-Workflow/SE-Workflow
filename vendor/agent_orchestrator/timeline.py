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

from .exceptions import OrchestratorError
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
    # 最近一次 earliest_slot 失败/等待的原因，供甘特图与审计展示
    last_block_reason: str = ""
    last_block_kind: str = ""

    def __post_init__(self) -> None:
        self.entries.sort(key=lambda e: e.start)

    # ------------------------------------------------------------------
    def add(
        self,
        task_id: str,
        start: float,
        finish: float,
        resources: dict[str, float] | None = None,
        *,
        data_ready: float = 0.0,
        wait_reason: str = "",
        wait_kind: str = "",
    ) -> ScheduleEntry:
        entry = ScheduleEntry(
            task_id=task_id,
            start=start,
            finish=finish,
            resources=dict(resources or {}),
            data_ready=data_ready,
            wait_reason=wait_reason,
            wait_kind=wait_kind,
        )
        self.entries.append(entry)
        self.entries.sort(key=lambda e: e.start)
        if resources:
            self.resource_requests[task_id] = dict(resources)
        return entry

    def allocated_effort(self) -> float:
        return round(sum(e.finish - e.start for e in self.entries), 2)

    def last_finish(self) -> float:
        return max((entry.finish for entry in self.entries), default=0.0)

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
        ok, _, _ = self._check_free(start, finish, extra_resources)
        return ok

    def _check_free(
        self,
        start: float,
        finish: float,
        extra_resources: dict[str, float] | None = None,
    ) -> tuple[bool, str, str]:
        """检查区间是否可安排，并返回 (是否可行, 阻塞原因, 原因类型)。

        原因类型用于前端区分「等并发槽」和「等资源」；错误信息必须说清
        真实约束，而不是笼统地报一个与本次需求无关的容量数字。
        """
        if self.capacity < 1:
            return False, "并发容量为 0（配置错误）", "capacity"
        # 多维资源约束优先于并发槽：这样 cpu/gpu 不足时不会被误报成并发满
        if extra_resources:
            if not self.resource_capacity:
                return (
                    False,
                    "Agent 未声明任何多维资源容量",
                    "resource",
                )
            peak = self._peak_resource_usage(start, finish)
            for name, request in extra_resources.items():
                available = self.resource_capacity.get(name)
                if available is None:
                    return False, f"Agent 不提供资源 {name}", "resource"
                used = peak.get(name, 0.0)
                if used + request > available + 1e-9:
                    return (
                        False,
                        f"资源 {name} 不足（区间已占 {used:g}，本次需求 {request:g}，容量 {available:g}）",
                        "resource",
                    )
        peak_slots = self._peak_concurrency(start, finish)
        if peak_slots >= self.capacity:
            return (
                False,
                f"并发槽已满（已占 {peak_slots}/{self.capacity}）",
                "capacity",
            )
        return True, "", ""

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
        失败时保留最后一次真实阻塞原因，抛出的异常不再张冠李戴。
        """
        self.last_block_reason = ""
        self.last_block_kind = ""
        initial = max(ready_time, available_from, 0.0)
        candidates = [initial]
        candidates.extend(
            entry.finish
            for entry in self.entries
            if entry.finish > initial
        )
        for start in sorted(set(candidates)):
            ok, reason, kind = self._check_free(
                start, start + duration, resources
            )
            if ok:
                return start
            self.last_block_reason = reason
            self.last_block_kind = kind
        # 队尾之后没有任何已排任务，正常情况下并发为 0、一定可行。
        fallback = max(initial, self.last_finish())
        ok, reason, kind = self._check_free(
            fallback, fallback + duration, resources
        )
        if ok:
            return fallback
        self.last_block_reason = reason or self.last_block_reason
        self.last_block_kind = kind or self.last_block_kind
        detail = self.last_block_reason or "没有可用时隙"
        request = ""
        if resources:
            request = "；本次需求 " + "、".join(
                f"{name}={value:g}" for name, value in resources.items()
            )
        raise OrchestratorError(
            f"Agent {self.agent_id} 无法安排该任务：{detail}{request}"
        )
