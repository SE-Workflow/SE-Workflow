"""多目标优化：工期-成本权衡与 Pareto 非支配前沿。

单目标 HEFT 只给一个方案，但真实调度常在工期（makespan）与成本（cost）
之间权衡。本模块用一组不同偏好的权重分别求解，再做非支配排序：

- 一个方案若在工期和成本上都不优于另一个、且至少一项更差，则被支配；
- 所有非支配方案构成 Pareto 前沿，决策者可在前沿上按偏好取舍。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .models import AgentProfile, TaskSpec
from .ports import OrchestrationConfig, WeightProfile
from .service import OrchestrationService


@dataclass
class ObjectivePoint:
    """工期-成本目标空间中的一个方案点。"""

    label: str
    makespan: float
    cost: float
    weights: dict[str, float] = field(default_factory=dict)
    plan: object = None

    def to_dict(self) -> dict:
        """序列化目标点（不含完整 plan，避免嵌套膨胀）。"""
        return {
            "label": self.label,
            "makespan": round(self.makespan, 2),
            "cost": round(self.cost, 2),
            "weights": self.weights,
            "is_pareto": False,
        }


def pareto_front(points: list[ObjectivePoint]) -> list[ObjectivePoint]:
    """返回 Pareto 非支配解（按工期、成本升序）。"""
    front: list[ObjectivePoint] = []
    for index, point in enumerate(points):
        dominated = False
        for other_index, other in enumerate(points):
            if index == other_index:
                continue
            if (
                other.makespan <= point.makespan
                and other.cost <= point.cost
                and (
                    other.makespan < point.makespan
                    or other.cost < point.cost
                )
            ):
                dominated = True
                break
        if not dominated:
            front.append(point)
    return sorted(front, key=lambda p: (p.makespan, p.cost))


# 预设偏好谱：从纯工期导向逐步过渡到成本导向
def _default_profiles() -> list[tuple[str, WeightProfile]]:
    return [
        ("工期优先", WeightProfile(
            eft=0.7, skill=0.1, locality=0.1, balance=0.1, cost=0.0)),
        ("均衡", WeightProfile(
            eft=0.4, skill=0.15, locality=0.1, balance=0.15, cost=0.2)),
        ("成本优先", WeightProfile(
            eft=0.15, skill=0.1, locality=0.1, balance=0.15, cost=0.5)),
    ]


def explore_tradeoffs(
    requirement: str,
    tasks: list[TaskSpec],
    agents: list[AgentProfile],
    *,
    base_config: OrchestrationConfig | None = None,
    profiles: list[tuple[str, WeightProfile]] | None = None,
) -> tuple[list[ObjectivePoint], list[ObjectivePoint]]:
    """用不同权重求解，返回 (全部方案, Pareto 前沿)。"""
    base_config = base_config or OrchestrationConfig()
    profiles = profiles or _default_profiles()

    points: list[ObjectivePoint] = []
    for label, weights in profiles:
        config = OrchestrationConfig(
            weights=weights,
            min_skill_score=base_config.min_skill_score,
            communication_cost=base_config.communication_cost,
            network=base_config.network,
            suggestion_tolerance=base_config.suggestion_tolerance,
            honor_suggestion=False,
            fail_open=base_config.fail_open,
            enforce_deadline=base_config.enforce_deadline,
            reduce_edges=base_config.reduce_edges,
            stage_name_prefix=base_config.stage_name_prefix,
        )
        plan = OrchestrationService(config).orchestrate(
            requirement, tasks, agents
        )
        points.append(
            ObjectivePoint(
                label=label,
                makespan=plan.metrics["makespan"],
                cost=plan.metrics["cost"]["total"],
                weights=weights.normalized(),
                plan=plan,
            )
        )
    return points, pareto_front(points)
