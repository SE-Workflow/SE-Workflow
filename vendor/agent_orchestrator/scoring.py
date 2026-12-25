"""Score 阶段：Kubernetes 风格的多维打分与 EFT 决策。

在 Filter 得到可行 Agent 后，对每个候选计算四个归一化维度：

- ``eft_score``   ：最早完成时间（HEFT 主导项，越早越高）；
- ``skill_score`` ：技能匹配度；
- ``locality_score``：数据本地性 / 交接亲和（前驱同 Agent、建议 Agent、同模块）；
- ``balance_score``：负载均衡（已分配工作量越少越高）。

加权得到总分，选最高分绑定。每个候选都保留完整 :class:`ScoreBreakdown`，
让每一次指派都可解释、可审计。
"""

from __future__ import annotations

from dataclasses import dataclass

from .dag import DAG
from .exceptions import OrchestratorError
from .models import AgentProfile, ScoreBreakdown, TaskAssignment, TaskSpec
from .ports import OrchestrationConfig
from .skills import skill_match
from .timeline import AgentTimeline


@dataclass
class Candidate:
    """单个「任务 × Agent」候选的评估结果。"""

    agent: AgentProfile
    ready_time: float
    duration: float
    est: float
    eft: float
    breakdown: ScoreBreakdown
    # 前置交付就绪时间（不含 release / 资源等待），用于解释等待原因
    data_ready: float = 0.0
    # 该 Agent 时间线上最早可用的时间（可能为 available_from）
    agent_ready_at: float = 0.0
    # 时间线最近一次阻塞原因（并发槽 / 多维资源）
    wait_reason: str = ""
    wait_kind: str = ""


def _data_arrival_time(
    task: TaskSpec,
    agent: AgentProfile,
    dag: DAG,
    scheduled: dict[str, TaskAssignment],
    network,
) -> float:
    """数据到达时间 DAT：各前驱产出加跨 Agent 通信延迟后的最大值。

    前驱与当前任务同 Agent 时通信为 0；异 Agent 加网络链路延迟，
    这正是经典 HEFT 在 EFT 中计入通信成本的方式。
    """
    arrivals: list[float] = []
    for predecessor in dag.predecessors(task.id):
        if predecessor not in scheduled:
            continue
        pred_assignment = scheduled[predecessor]
        comm = network.latency(pred_assignment.agent_id, agent.id)
        arrivals.append(pred_assignment.finish + comm)
    return max(arrivals, default=0.0)


def _locality_score(
    task: TaskSpec,
    agent: AgentProfile,
    dag: DAG,
    scheduled: dict[str, TaskAssignment],
    *,
    prior_agent: str | None = None,
    task_map: dict[str, TaskSpec] | None = None,
) -> tuple[float, list[str]]:
    """数据本地性 / 交接亲和评分。"""
    score = 0.0
    reasons: list[str] = []
    predecessors = dag.predecessors(task.id)
    if predecessors:
        co_located = [p for p in predecessors if p in scheduled and scheduled[p].agent_id == agent.id]
        ratio = len(co_located) / len(predecessors)
        score += 0.6 * ratio
        if co_located:
            reasons.append(f"{len(co_located)}/{len(predecessors)} 个前置同 Agent，省去交接")

    if prior_agent and prior_agent == agent.id:
        score += 0.25
        reasons.append("符合业务先验 Agent（LLM 偏好或任务分解建议）")

    # 同模块已有任务落在该 Agent，形成模块内聚。
    # 必须真的按 module 比较：旧实现把「该 Agent 上任意任务」都算作同模块，
    # 会让所有已被使用的 Agent 都拿到固定亲和分，评分解释是假的。
    if task_map:
        same_module = [
            task_id for task_id, assignment in scheduled.items()
            if assignment.agent_id == agent.id
            and task_id != task.id
            and task_id in task_map
            and task_map[task_id].module == task.module
        ]
        if same_module:
            score += 0.15
            reasons.append(f"同模块「{task.module}」已有 {len(same_module)} 个任务在该 Agent")
    return min(score, 1.0), reasons


def evaluate_candidate(
    task: TaskSpec,
    agent: AgentProfile,
    dag: DAG,
    scheduled: dict[str, TaskAssignment],
    timelines: dict[str, AgentTimeline],
    config: OrchestrationConfig,
    *,
    prior_agent: str | None = None,
    task_map: dict[str, TaskSpec] | None = None,
) -> Candidate:
    """评估单个候选的时间参数与除 EFT/balance 外的维度。"""
    network = config.effective_network()
    data_ready = _data_arrival_time(
        task, agent, dag, scheduled, network
    )
    # 同时受任务到达（release）时间窗约束
    ready = max(data_ready, task.release_time)
    if agent.efficiency <= 0:
        # 正常情况下 Filter 已拦截该 Agent；走到这里说明数据异常，
        # 明确报错而不是用钳制产生一个超长工期把问题悄悄掩盖。
        raise OrchestratorError(
            f"Agent {agent.id} 的执行效率系数非正，无法评估任务 {task.id}"
        )
    duration = float(task.effort) / agent.efficiency
    timeline = timelines[agent.id]
    est = timeline.earliest_slot(
        ready, duration, available_from=agent.available_from,
        resources=task.resources,
    )
    eft = est + duration
    # 执行成本 = 执行时长 × Agent 单位成本权重
    execution_cost = duration * agent.cost_weight

    match = skill_match(task, agent, prior_agent=prior_agent)
    locality, locality_reasons = _locality_score(
        task, agent, dag, scheduled, prior_agent=prior_agent,
        task_map=task_map,
    )

    breakdown = ScoreBreakdown(
        agent_id=agent.id,
        est=round(est, 2),
        eft=round(eft, 2),
        skill_score=match.score,
        locality_score=round(locality, 3),
        cost=round(execution_cost, 3),
        reasons=locality_reasons,
    )
    return Candidate(
        agent=agent,
        ready_time=ready,
        duration=duration,
        est=est,
        eft=eft,
        breakdown=breakdown,
        data_ready=data_ready,
        # 该字段用于审计“实际开始时间相对就绪时间的空档”；
        # available_from 只是时间窗起点，不包含已有排期占用，不能冒充
        # Agent 时间线上真正的最早可用时间。
        agent_ready_at=est,
        wait_reason=timeline.last_block_reason,
        wait_kind=timeline.last_block_kind,
    )


def _linear_normalize(values: list[float], value: float, *, invert: bool) -> float:
    """线性归一到 [0,1]；invert=True 时越小越好。"""
    if not values:
        return 0.0
    low, high = min(values), max(values)
    if high == low:
        return 1.0
    normalized = (value - low) / (high - low)
    return round(1.0 - normalized if invert else normalized, 3)


def score_candidates(
    candidates: list[Candidate],
    all_timelines: dict[str, AgentTimeline],
    config: OrchestrationConfig,
) -> list[Candidate]:
    """对候选集合归一化 EFT / balance 并计算加权总分。"""
    eft_values = [c.eft for c in candidates]
    load_values = [all_timelines[c.agent.id].allocated_effort() for c in candidates]
    cost_values = [c.breakdown.cost for c in candidates]
    weights = config.weights.normalized()

    for candidate in candidates:
        load = all_timelines[candidate.agent.id].allocated_effort()
        candidate.breakdown.eft_score = _linear_normalize(
            eft_values, candidate.eft, invert=True
        )
        candidate.breakdown.balance_score = _linear_normalize(
            load_values, load, invert=True
        )
        candidate.breakdown.cost_score = _linear_normalize(
            cost_values, candidate.breakdown.cost, invert=True
        )
        b = candidate.breakdown
        total = (
            weights["eft"] * b.eft_score
            + weights["skill"] * b.skill_score
            + weights["locality"] * b.locality_score
            + weights["balance"] * b.balance_score
            + weights["cost"] * b.cost_score
        )
        candidate.breakdown.total_score = round(total, 4)
    candidates.sort(key=lambda c: (-c.breakdown.total_score, c.eft, c.agent.id))
    return candidates
