"""不确定性与鲁棒分析：PERT 三点估算与蒙特卡洛模拟。

任务实际时长存在不确定性，确定性 HEFT 只给一个点估计。本模块：

- PERT 三点估算：用乐观 / 最可能 / 悲观时长计算期望与方差；
- 蒙特卡洛：从 Beta-PERT（或三角）分布反复采样，正推 DAG 得到工期分布，
  输出分位数与按期完工概率，支撑风险缓冲（buffer）决策。

仅使用标准库 ``random`` / ``statistics``，零第三方依赖。
"""

from __future__ import annotations

import random
import statistics
from dataclasses import dataclass

from .dag import DAG
from .models import TaskSpec


@dataclass
class PertEstimate:
    """单个任务的 PERT 三点估算结果。"""

    task_id: str
    optimistic: float
    most_likely: float
    pessimistic: float
    expected: float          # 期望时长 (a + 4m + b)/6
    variance: float          # 方差 ((b-a)/6)^2


def _three_point(task: TaskSpec) -> tuple[float, float, float]:
    """返回 (a, m, b)，并保证 a ≤ m ≤ b。"""
    m = float(task.effort)
    a = float(task.optimistic) if task.optimistic is not None else m
    b = float(task.pessimistic) if task.pessimistic is not None else m
    return min(a, m), m, max(b, m)


def pert_estimate(task: TaskSpec) -> PertEstimate:
    a, m, b = _three_point(task)
    expected = (a + 4 * m + b) / 6
    variance = ((b - a) / 6) ** 2
    return PertEstimate(
        task_id=task.id,
        optimistic=a, most_likely=m, pessimistic=b,
        expected=round(expected, 3),
        variance=round(variance, 4),
    )


def _sample_beta_pert(a, m, b, rng: random.Random) -> float:
    """Beta-PERT 采样：用 betavariate 构造以 mode 为中心的 Beta 分布。"""
    if b <= a:
        return m
    alpha = 1 + 4 * (m - a) / (b - a)
    beta = 1 + 4 * (b - m) / (b - a)
    return a + (b - a) * rng.betavariate(alpha, beta)


def _sample_triangular(a, m, b, rng: random.Random) -> float:
    """三角分布采样（标准库原生）。"""
    if b <= a:
        return m
    return rng.triangular(a, b, m)


@dataclass
class SimulationResult:
    """蒙特卡洛模拟结果。"""

    iterations: int
    samples: list[float]
    mean: float
    std: float
    percentiles: dict[str, float]
    on_time_probability: float | None
    deadline: float | None

    def histogram(self, bins: int = 12) -> dict:
        """把样本压缩成等宽直方图，供前端绘制工期分布。"""
        lo, hi = min(self.samples), max(self.samples)
        counts = [0] * bins
        if hi > lo:
            width = (hi - lo) / bins
            for value in self.samples:
                index = min(int((value - lo) / width), bins - 1)
                counts[index] += 1
        return {
            "bins": bins, "min": round(lo, 2), "max": round(hi, 2),
            "counts": counts,
        }

    def to_dict(self) -> dict:
        return {
            "iterations": self.iterations,
            "mean": self.mean,
            "std": self.std,
            "percentiles": self.percentiles,
            "on_time_probability": self.on_time_probability,
            "deadline": self.deadline,
            "histogram": self.histogram(),
        }


def _percentile(ordered: list[float], q: float) -> float:
    if not ordered:
        return 0.0
    index = (len(ordered) - 1) * q
    lower = int(index)
    upper = min(lower + 1, len(ordered) - 1)
    weight = index - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def monte_carlo(
    dag: DAG,
    tasks: list[TaskSpec],
    *,
    iterations: int = 1000,
    deadline: float | None = None,
    distribution: str = "beta_pert",
    seed: int | None = None,
) -> SimulationResult:
    """蒙特卡洛模拟：反复采样任务时长并正推 DAG，得到工期分布。

    正推计算的是逻辑网络工期（依赖约束），用于评估计划层面的完工风险；
    ``distribution`` 取 ``beta_pert``（默认）或 ``triangular``。
    """
    rng = random.Random(seed)
    task_map = {task.id: task for task in tasks}
    topo = dag.topological_order()
    sampler = (
        _sample_beta_pert if distribution == "beta_pert"
        else _sample_triangular
    )

    samples: list[float] = []
    for _ in range(max(1, iterations)):
        durations: dict[str, float] = {}
        for task_id in topo:
            a, m, b = _three_point(task_map[task_id])
            durations[task_id] = sampler(a, m, b, rng)
        finish: dict[str, float] = {}
        for task_id in topo:
            start = max(
                (finish[p] for p in dag.predecessors(task_id)),
                default=0.0,
            )
            finish[task_id] = start + durations[task_id]
        samples.append(max(finish.values(), default=0.0))

    ordered = sorted(samples)
    percentiles = {
        f"P{int(q * 100)}": round(_percentile(ordered, q), 2)
        for q in (0.5, 0.8, 0.9, 0.95)
    }
    on_time = (
        round(
            sum(1 for value in samples if value <= deadline) / len(samples),
            3,
        )
        if deadline is not None else None
    )
    return SimulationResult(
        iterations=len(samples),
        samples=ordered,
        mean=round(statistics.fmean(samples), 2),
        std=round(statistics.pstdev(samples), 2),
        percentiles=percentiles,
        on_time_probability=on_time,
        deadline=deadline,
    )
