"""调度器：HEFT 列表调度主循环。

把 DAG、任务、Agent 画像串成完整的静态调度过程：

1. 计算 HEFT upward rank，得到融合业务优先级的调度顺序；
2. 依次对每个任务执行 Filter（可行性）→ Score（多维打分）；
3. 应用建议 Agent 容忍策略（EFT 接近时尊重业务先验，保持模块内聚）；
4. 绑定 Agent、更新时间线，输出带完整决策依据的指派列表。

同时支持 ``CRITICAL_PATH`` / ``ROUND_ROBIN`` 策略作为对照基线，以及
LLM 偏好注入（``preferences``），对应工业界 "规则兜底 + 智能增强" 的
典型调度器形态。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from .critical import schedule_critical_chain
from .dag import DAG
from .exceptions import NoFeasibleAgentError
from .filters import run_filters
from .models import (
    AgentProfile,
    SchedulingPolicy,
    TaskAssignment,
    TaskSpec,
)
from .ports import OrchestrationConfig
from .ranks import RankResult, compute_ranks, critical_path, scheduling_order
from .scoring import Candidate, evaluate_candidate, score_candidates
from .timeline import AgentTimeline

LOGGER = logging.getLogger(__name__)


@dataclass
class SchedulingResult:
    """调度器的中间产物，交给阶段划分与指标计算。"""

    assignments: list[TaskAssignment]
    timelines: dict[str, AgentTimeline]
    warnings: list[str]
    order: list[str]
    ranks: RankResult
    critical_path: list[str]
    critical_length: float
    scheduled: dict = field(default_factory=dict)
    critical_links: list[dict] = field(default_factory=list)


class Scheduler:
    """封装单次编排的调度过程（无状态可复用，状态保存在每次 run 内）。"""

    def __init__(self, config: OrchestrationConfig) -> None:
        self.config = config

    # ------------------------------------------------------------------
    def run(
        self,
        tasks: list[TaskSpec],
        agents: list[AgentProfile],
        dag: DAG,
        policy: SchedulingPolicy = SchedulingPolicy.HEFT,
        *,
        preferences: dict[str, str] | None = None,
    ) -> SchedulingResult:
        task_map = {task.id: task for task in tasks}
        preferences = preferences or {}
        warnings: list[str] = []

        LOGGER.info(
            "开始调度：任务 %d 个 / Agent %d 个 / 策略 %s",
            len(tasks), len(agents), policy.value,
        )

        timelines = {
            agent.id: AgentTimeline(
                agent_id=agent.id, capacity=agent.capacity,
                resource_capacity=dict(agent.resource_capacity),
            )
            for agent in agents
        }

        network = self.config.effective_network()
        rank_result = compute_ranks(
            dag, task_map, agents, network=network,
        )
        cp_nodes, cp_length = critical_path(dag, task_map)

        if policy == SchedulingPolicy.ROUND_ROBIN:
            order = [task.id for task in tasks]
        elif policy == SchedulingPolicy.CRITICAL_PATH:
            # 关键路径上的任务优先，其余按 upward rank
            cp_set = set(cp_nodes)
            rest = [t for t in rank_result.order if t not in cp_set]
            order = list(cp_nodes) + rest
        else:
            order = scheduling_order(rank_result, task_map)

        scheduled: dict[str, TaskAssignment] = {}
        self._rr_cursor = 0

        for task_id in order:
            task = task_map[task_id]
            prior_agent = preferences.get(task_id) or task.suggested_agent or None
            outcome = run_filters(
                task, agents, self.config, prior_agent=prior_agent
            )
            if outcome.relaxed:
                message = (
                    f"任务 {task_id} 无 Agent 满足准入阈值，已放宽到匹配度最高的 "
                    f"{outcome.feasible[0].id}（技能分 {outcome.skill_scores[outcome.feasible[0].id]:.2f}）。"
                )
                warnings.append(message)
                LOGGER.warning(message)

            if not outcome.feasible:
                # fail_open=False 且全部 Agent 被过滤：明确报错，
                # 不再让后续 candidates[0] 崩成含义不明的 IndexError。
                raise NoFeasibleAgentError(
                    task_id,
                    list(outcome.rejections.values()) or ["未配置任何可用 Agent"],
                )

            if policy == SchedulingPolicy.ROUND_ROBIN:
                chosen, source = self._round_robin_choice(
                    task, outcome.feasible, dag, scheduled, timelines, prior_agent,
                    task_map=task_map,
                )
            else:
                chosen, source = self._best_choice(
                    task, outcome.feasible, dag, scheduled, timelines,
                    preferences.get(task_id), prior_agent,
                    task_map=task_map,
                )

            timeline = timelines[chosen.agent.id]
            wait_reason, wait_kind = self._wait_reason(task, chosen)
            timeline.add(
                task_id, chosen.est, chosen.eft,
                resources=task.resources,
                data_ready=chosen.data_ready,
                wait_reason=wait_reason,
                wait_kind=wait_kind,
            )
            assignment = self._build_assignment(
                task, chosen, source,
                preferred_agent=preferences.get(task_id),
                wait_reason=wait_reason,
                wait_kind=wait_kind,
            )
            scheduled[task_id] = assignment

            if task.deadline is not None and chosen.eft > task.deadline + 1e-9:
                message = (
                    f"任务 {task_id} 最早完成 {chosen.eft:.1f} 晚于截止期 "
                    f"{task.deadline:.1f}，存在逾期风险。"
                )
                warnings.append(message)
                LOGGER.warning(message)

        assignments = [scheduled[task_id] for task_id in order]
        # 实际排期关键链：考虑效率、交接、并发槽与资源等待，长度等于 makespan
        chain, chain_length, chain_links = schedule_critical_chain(
            assignments, dag, task_map, network
        )
        LOGGER.info(
            "调度完成：已分配 %d 个任务，关键链长度 %.2f，告警 %d 条",
            len(assignments), chain_length, len(warnings),
        )
        return SchedulingResult(
            assignments=assignments,
            timelines=timelines,
            warnings=warnings,
            order=order,
            ranks=rank_result,
            critical_path=chain,
            critical_length=chain_length,
            scheduled=scheduled,
            critical_links=chain_links,
        )

    # ------------------------------------------------------------------
    def _best_choice(
        self,
        task: TaskSpec,
        feasible: list[AgentProfile],
        dag: DAG,
        scheduled: dict,
        timelines: dict[str, AgentTimeline],
        preferred_agent: str | None,
        prior_agent: str | None,
        *,
        task_map: dict[str, TaskSpec] | None = None,
    ) -> tuple[Candidate, str]:
        """Filter → Score 后应用建议 / 偏好容忍策略。"""
        candidates = [
            evaluate_candidate(
                task, agent, dag, scheduled, timelines, self.config,
                prior_agent=prior_agent,
                task_map=task_map,
            )
            for agent in feasible
        ]
        candidates = score_candidates(candidates, timelines, self.config)
        # 硬截止期：仅当存在合规候选时排除超期项；全部超期则保留并由主循环告警
        if task.deadline is not None and self.config.enforce_deadline:
            on_time = [
                c for c in candidates if c.eft <= task.deadline + 1e-9
            ]
            if on_time:
                candidates = on_time
        best = candidates[0]

        # 业务先验：任务分解建议或 LLM 偏好的 Agent
        # honor_suggestion=False 时跳过强制沿用，让多维加权总分完全主导
        source = "llm" if preferred_agent and best.agent.id == preferred_agent else "heft"
        if prior_agent and self.config.honor_suggestion:
            prior = next(
                (c for c in candidates if c.agent.id == prior_agent), None
            )
            if prior and prior.eft <= best.eft * (1 + self.config.suggestion_tolerance):
                return prior, ("llm" if preferred_agent == prior.agent.id else "heft")
        return best, source

    # ------------------------------------------------------------------
    def _round_robin_choice(
        self,
        task: TaskSpec,
        feasible: list[AgentProfile],
        dag: DAG,
        scheduled: dict,
        timelines: dict[str, AgentTimeline],
        prior_agent: str | None,
        *,
        task_map: dict[str, TaskSpec] | None = None,
    ) -> tuple[Candidate, str]:
        """轮询策略：在可行 Agent 间轮转，时间仍由时间线精确计算。"""
        agent = feasible[self._rr_cursor % len(feasible)]
        self._rr_cursor += 1
        candidate = evaluate_candidate(
            task, agent, dag, scheduled, timelines, self.config,
            prior_agent=prior_agent,
            task_map=task_map,
        )
        return candidate, "round_robin"

    # ------------------------------------------------------------------
    @staticmethod
    def _wait_reason(task: TaskSpec, candidate: Candidate) -> tuple[str, str]:
        """把“数据就绪 → 实际开始”之间的空档翻译成可审计原因。"""
        eps = 1e-6
        if candidate.est > candidate.ready_time + eps:
            # 时间线明确给出了并发槽 / 资源阻塞原因
            if candidate.wait_reason:
                return candidate.wait_reason, candidate.wait_kind or "resource"
            return "等待 Agent 可用时间窗", "availability"
        if candidate.ready_time > candidate.data_ready + eps:
            if task.release_time >= candidate.ready_time - eps:
                return (
                    f"任务到达时间为第 {task.release_time:.1f} 天",
                    "release",
                )
            return "等待前置任务交付与跨 Agent 交接", "dependency"
        return "", ""

    def _build_assignment(
        self,
        task: TaskSpec,
        candidate: Candidate,
        source: str,
        *,
        preferred_agent: str | None,
        wait_reason: str = "",
        wait_kind: str = "",
    ) -> TaskAssignment:
        chosen_agent = candidate.agent.id
        requested_agent = preferred_agent or task.suggested_agent
        overridden = bool(requested_agent) and requested_agent != chosen_agent
        reason = ""
        if overridden:
            if preferred_agent and preferred_agent != chosen_agent:
                reason = (
                    f"LLM 偏好 Agent {preferred_agent} 的最早完成时间更差或不满足准入，"
                    f"改派 {chosen_agent} 以压缩工期 / 保证可执行。"
                )
            else:
                reason = (
                    f"建议 Agent {task.suggested_agent} 的最早完成时间更差或不满足准入，"
                    f"改派 {chosen_agent} 以压缩工期 / 保证可执行。"
                )
        return TaskAssignment(
            task_id=task.id,
            agent_id=chosen_agent,
            start=candidate.est,
            finish=candidate.eft,
            score=candidate.breakdown,
            source=source,
            overridden=overridden,
            override_reason=reason,
            data_ready=candidate.data_ready,
            agent_ready_at=candidate.est,
            duration=candidate.duration,
            wait_reason=wait_reason,
            wait_kind=wait_kind,
            owner_role=str(task.extra.get("owner_role") or ""),
            requirement_ids=list(task.requirement_ids),
            acceptance_ids=list(task.acceptance_ids),
        )
