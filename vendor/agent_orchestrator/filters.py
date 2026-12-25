"""Filter 阶段：Kubernetes 风格的可行性过滤链。

K8s 调度器在预选（Filter / Predicate）阶段会依次执行一组谓词，把不满足
硬性约束的节点剔除，再进入打分阶段。本模块采用同样的可组合结构：

- 可用性过滤（enabled、时间窗）；
- 技能准入过滤（匹配度不低于阈值）；
- 容量过滤（Agent 至少有一个并发槽）；
- 扩展点：宿主可追加自定义谓词。

全部被过滤时按配置决定是否 fail-open（选匹配度最高者放行并告警），
保证调度在任何输入下都能产出可执行结果。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional

from .models import AgentProfile, TaskSpec
from .ports import OrchestrationConfig
from .skills import skill_match

# 自定义谓词：返回 (是否通过, 拒绝原因)
Predicate = Callable[[TaskSpec, AgentProfile], tuple[bool, str]]


@dataclass
class FilterOutcome:
    """过滤结果。"""

    feasible: list[AgentProfile]
    rejections: dict[str, str]
    skill_scores: dict[str, float]
    relaxed: bool = False
    # 被硬约束（资源 / 容量 / 停用 / 效率）拒绝的 Agent；这些不允许 fail-open
    hard_rejections: dict[str, str] = field(default_factory=dict)


def _enabled_predicate(task: TaskSpec, agent: AgentProfile) -> tuple[bool, str]:
    if not agent.enabled:
        return False, "Agent 已停用"
    return True, ""


def _capacity_predicate(task: TaskSpec, agent: AgentProfile) -> tuple[bool, str]:
    if agent.capacity < 1:
        return False, "Agent 并发容量为 0"
    return True, ""


def _efficiency_predicate(task: TaskSpec, agent: AgentProfile) -> tuple[bool, str]:
    if agent.efficiency <= 0:
        return False, "Agent 执行效率系数非正，无法计算执行时长"
    return True, ""


def _resource_predicate(task: TaskSpec, agent: AgentProfile) -> tuple[bool, str]:
    """多维资源硬约束：每个需求维度 Agent 都须声明且容量足够。"""
    for name, request in task.resources.items():
        if name not in agent.resource_capacity:
            return False, f"Agent 不提供资源 {name}"
        if agent.resource_capacity[name] + 1e-9 < request:
            return False, (
                f"资源 {name} 容量 {agent.resource_capacity[name]} "
                f"< 需求 {request}"
            )
    return True, ""


def run_filters(
    task: TaskSpec,
    agents: list[AgentProfile],
    config: OrchestrationConfig,
    *,
    prior_agent: Optional[str] = None,
    extra_predicates: Optional[list[Predicate]] = None,
) -> FilterOutcome:
    """执行过滤链，返回可行 Agent 与拒绝原因。"""
    predicates = [
        _enabled_predicate,
        _capacity_predicate,
        _efficiency_predicate,
        _resource_predicate,
    ]
    predicates.extend(extra_predicates or [])

    feasible: list[AgentProfile] = []
    rejections: dict[str, str] = {}
    hard_rejections: dict[str, str] = {}
    skill_scores: dict[str, float] = {}

    for agent in agents:
        match = skill_match(task, agent, prior_agent=prior_agent)
        skill_scores[agent.id] = match.score

        # 先检查硬约束：即使技能不达标，资源/容量问题也必须记录为不可放宽
        hard_failed = False
        for predicate in predicates:
            ok, reason = predicate(task, agent)
            if not ok:
                rejections[agent.id] = reason
                hard_rejections[agent.id] = reason
                hard_failed = True
                break
        if hard_failed:
            continue

        if match.score < config.min_skill_score:
            rejections[agent.id] = (
                f"技能匹配度 {match.score:.2f} 低于阈值 {config.min_skill_score:.2f}"
            )
            # 仅技能不达标属于可放宽项
            continue
        feasible.append(agent)

    relaxed = False
    if not feasible and config.fail_open and agents:
        # fail-open 只放宽技能阈值，绝不绕过资源/容量/停用等硬约束：
        # 否则会在时间线阶段以一条误导性的“并发容量”异常整单失败。
        candidates = [
            a for a in agents
            if a.id not in hard_rejections
            and a.enabled
            and a.capacity >= 1
            and a.efficiency > 0
        ]
        if candidates:
            best = max(candidates, key=lambda a: skill_scores.get(a.id, 0.0))
            feasible = [best]
            relaxed = True

    return FilterOutcome(
        feasible=feasible,
        rejections=rejections,
        skill_scores=skill_scores,
        relaxed=relaxed,
        hard_rejections=hard_rejections,
    )
