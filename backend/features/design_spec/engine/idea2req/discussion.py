import asyncio
import json
from collections import deque
from collections.abc import Callable, Sequence
from contextlib import suppress
from dataclasses import dataclass
from time import monotonic
from typing import Any, Literal, cast, get_args

from autogen_agentchat.agents import BaseChatAgent
from autogen_agentchat.base import Response
from autogen_agentchat.conditions import StopMessageTermination
from autogen_agentchat.messages import BaseChatMessage, StopMessage, TextMessage
from autogen_agentchat.teams import SelectorGroupChat
from autogen_core import CancellationToken

from .config import WorkflowSettings
from .model import DiscussionLimit, ModelFailure, ModelGateway
from .schemas import (
    DISCUSSANTS, AgendaItem, ChallengeStance, ConsensusAssessment, ProposalStance, Speech, Utterance,
)

ROLES = {
    "chair": "主持人", "proposer": "提案人", "critic": "批判性评审",
    "domain_expert": "领域专家", "user_advocate": "用户代表",
}
Phase = Literal["open", "propose", "revise", "challenge", "synthesize"]


def is_objection(turn: Utterance) -> bool:
    return turn.stance == "object" or turn.position in {"block", "accept_with_change"}


class AgendaBudget:
    def __init__(self, item: AgendaItem, limits: WorkflowSettings):
        self.item = item
        self.limits = limits
        time_limit = item.time_limit_seconds or limits.max_agenda_seconds
        self.deadline = monotonic() + time_limit - item.active_seconds

    def remaining(self) -> float:
        remaining = self.deadline - monotonic()
        if remaining <= 0:
            raise DiscussionLimit("议题运行时间达到上限")
        if self.item.tokens >= self.limits.max_agenda_tokens:
            raise DiscussionLimit("议题 Token 消耗达到上限")
        return remaining


def check_speech(body: Speech, phase: Phase, proposal_id: str | None, allowed_ref_ids: list[str],
                 respondable_ids: list[str], confirmable_ids: list[str]) -> None:
    allowed = {
        "open": ("clarify",), "propose": get_args(ProposalStance), "revise": get_args(ProposalStance),
        "challenge": get_args(ChallengeStance), "synthesize": ("synthesize",),
    }[phase]
    if body.stance not in allowed:
        raise ValueError(f"{phase} 阶段 stance 只能是 {', '.join(sorted(allowed))}")
    if phase == "open" and not allowed_ref_ids:
        # No earlier utterance or decision can be referenced during this opening.
        body.refs = []
    if set(body.refs).difference(allowed_ref_ids):
        raise ValueError("请将 refs 改为 data.allowed_ref_ids 中的编号。没有可引用的编号时填写 []。")
    if phase in {"open", "synthesize"}:
        if body.position is not None:
            raise ValueError("主持人的 position 应为 null")
    elif phase in {"propose", "revise"}:
        if body.position != "accept":
            raise ValueError("提案人须为本轮提案给出 accept")
    else:
        if proposal_id is None:
            raise ValueError("质询需要本轮提案")
        if proposal_id not in body.refs or body.position is None:
            raise ValueError(f"应在 refs 引用 {proposal_id} 并明确本轮 position")
        if body.position == "accept_with_change" and body.proposed_change is None:
            raise ValueError("accept_with_change 须给出 proposed_change")
        if body.position == "needs_information" and body.stance != "question":
            raise ValueError("needs_information 须使用 question 并说明缺少的必要信息")
        if ((body.stance == "object" and body.position == "accept")
                or (body.position == "block" and body.stance != "object")):
            raise ValueError("object、block 和 position 需一致")
    if body.responses:
        body.responses = {ref: change for ref, change in body.responses.items() if ref in respondable_ids}
    if body.confirmed_objections:
        # Unverified confirmations cannot close an objection or invalidate the speaker's position.
        body.confirmed_objections = [
            ref for ref in confirmable_ids if body.position == "accept" and ref in body.confirmed_objections
        ]


class DiscussionMember(BaseChatAgent):
    """把当前议题的话轮交给独立的 AssistantAgent，并先校验再广播。"""

    def __init__(self, name: str, turns: list[tuple[int, Phase]], prior: list[Utterance],
                 payload: dict, ask: Callable, on_stop: Callable[[Exception], None]):
        super().__init__(name, ROLES[name])
        self.planned = deque(turns)
        self.transcript = list(prior)
        self.payload = payload
        self.ask = ask
        self.on_stop = on_stop

    @property
    def produced_message_types(self) -> Sequence[type[BaseChatMessage]]:
        return [TextMessage, StopMessage]

    async def on_messages(self, messages: Sequence[BaseChatMessage],
                          cancellation_token: CancellationToken) -> Response:
        self.transcript.extend(
            Utterance.model_validate_json(message.content)
            for message in messages if isinstance(message, TextMessage) and message.source in ROLES
        )
        index, phase = self.planned.popleft()
        item = self.payload["agenda"]
        current_round = item["rounds"]
        allowed_ref_ids = [turn.utterance_id for turn in self.transcript] + self.payload["decision_ids"]
        pending = self.payload["pending_objections"]
        proposal = next((turn for turn in reversed(self.transcript)
                         if turn.speaker == "proposer" and turn.round == current_round
                         and turn.proposal_version == current_round), None)
        proposal_id = proposal.utterance_id if proposal is not None else None
        respondable_ids = pending if phase == "revise" else []
        confirmable_ids = []
        if phase == "challenge" and proposal is not None:
            confirmable_ids = [turn.utterance_id for turn in self.transcript
                               if turn.speaker == self.name and turn.utterance_id in pending
                               and turn.utterance_id in proposal.responses]
        try:
            body = await self.ask(
                self.name, "discussion_turn",
                self.payload | {
                    "phase": phase, "proposal_version": current_round,
                    "transcript": [turn.model_dump(mode="json") for turn in self.transcript],
                    "allowed_ref_ids": allowed_ref_ids,
                    "proposal_utterance_id": proposal_id,
                    "respondable_objection_ids": respondable_ids,
                    "confirmable_objection_ids": confirmable_ids,
                }, Speech, cancellation_token=cancellation_token,
                check=lambda body: check_speech(
                    body, phase, proposal_id, allowed_ref_ids, respondable_ids, confirmable_ids,
                ),
            )
        except (DiscussionLimit, ModelFailure) as exc:
            self.on_stop(exc)
            return Response(chat_message=StopMessage(source=self.name, content=str(exc)))
        turn = Utterance(
            utterance_id=f"UT-{item['agenda_id'][3:]}-{current_round:02d}-{index:02d}",
            agenda_item=item["agenda_id"], round=current_round, speaker=self.name, role=ROLES[self.name],
            phase=phase, proposal_version=current_round, **body.model_dump(),
        )
        self.transcript.append(turn)
        return Response(chat_message=TextMessage(source=self.name, content=turn.model_dump_json()))

    async def on_reset(self, cancellation_token: CancellationToken) -> None:
        # 团队属于单轮，续跑时用持久化记录构建新的团队。
        self.transcript.clear()


async def run_round(
    gateway: ModelGateway,
    item: AgendaItem,
    history: list[Utterance],
    payload: dict,
    ask: Callable,
    on_turn: Callable[[Utterance], None],
    on_team_state: Callable[[dict], None],
    limits: WorkflowSettings,
) -> str | None:
    """恢复同一轮时，只调度尚未写入快照的发言。"""
    legacy = limits.mode == "legacy"
    open_turn: list[tuple[str, Phase]] = [("chair", "open")] if legacy and item.rounds == 1 else []
    proposal_phase: Phase = "propose" if item.rounds == 1 else "revise"
    pending = set(payload["pending_objections"])
    objectors = {turn.speaker for turn in history if turn.utterance_id in pending}
    challengers = sorted(DISCUSSANTS[1:], key=lambda name: name not in objectors)
    schedule: list[tuple[str, Phase]] = [
        *open_turn, ("proposer", proposal_phase), *((name, "challenge") for name in challengers),
        *([("chair", "synthesize")] if legacy else []),
    ]
    existing = sum(turn.round == item.rounds for turn in history)
    allowed_count = limits.max_agenda_messages - item.message_count
    selected = list(enumerate(schedule, 1))[existing:existing + max(0, allowed_count)]
    if not selected:
        return "议题消息数量达到上限" if existing < len(schedule) else None

    errors: list[Exception] = []
    participants = [
        DiscussionMember(name, [(i, phase) for i, (role, phase) in selected if role == name],
                         history, payload, ask, errors.append)
        for name in ROLES
    ]

    def select(messages) -> str:
        offset = sum(isinstance(msg, TextMessage) and msg.source in ROLES for msg in messages)
        return selected[offset][1][0]

    team = SelectorGroupChat(
        cast(Any, participants), model_client=gateway.client, selector_func=select,
        termination_condition=StopMessageTermination(), max_turns=len(selected),
    )
    cancellation = CancellationToken()

    async def receive() -> None:
        stream = team.run_stream(task=json.dumps(payload, ensure_ascii=False), cancellation_token=cancellation)
        try:
            async for message in stream:
                if isinstance(message, TextMessage) and message.source in ROLES:
                    on_turn(Utterance.model_validate_json(message.content))
        except BaseException:
            cancellation.cancel()
            # AutoGen can raise cancellation again when closing an interrupted team.
            with suppress(asyncio.CancelledError):
                await stream.aclose()
            raise

    receiver = asyncio.create_task(receive())
    try:
        await asyncio.shield(receiver)
    except asyncio.CancelledError:
        cancellation.cancel()
        await asyncio.gather(receiver, return_exceptions=True)
        raise
    on_team_state(dict(await team.save_state()))
    if errors:
        error = errors[0]
        if isinstance(error, DiscussionLimit):
            return str(error)
        raise error
    return "议题消息数量达到上限" if existing + len(selected) < len(schedule) else None


@dataclass(frozen=True)
class ConsensusCheck:
    mode: Literal["consensus", "vote", "chair"] | None
    decision: str | None
    resolved: set[str]
    pending: list[Utterance]
    notes: list[str]


def resolution_candidates(round_number: int, turns: list[Utterance]) -> set[str]:
    current = [turn for turn in turns if turn.round == round_number]
    prior_objectors = {turn.utterance_id: turn.speaker for turn in turns
                       if turn.round < round_number and is_objection(turn)}
    addressed = next((set(t.responses) for t in current if t.speaker == "proposer"), set())
    return {
        oid for turn in current if turn.position == "accept"
        for oid in turn.confirmed_objections if oid in addressed and prior_objectors.get(oid) == turn.speaker
    }


def check_consensus(item: AgendaItem, turns: list[Utterance], assessment: ConsensusAssessment,
                    resolved: set[str], limits: WorkflowSettings, final_round: bool) -> ConsensusCheck:
    lightweight = limits.mode == "lightweight"
    resolved = resolved | (resolution_candidates(item.rounds, turns) & set(assessment.validated_resolutions))
    pending = [turn for turn in turns if is_objection(turn) and turn.utterance_id not in resolved]
    current = {turn.speaker: turn for turn in turns if turn.round == turn.proposal_version == item.rounds
               and turn.speaker in DISCUSSANTS and turn.position is not None}
    synthesized = any(turn.phase == "synthesize" and turn.speaker == "chair"
                      and turn.proposal_version == item.rounds for turn in turns)
    missing = set(DISCUSSANTS) - current.keys()
    block = {name for name, turn in current.items() if turn.position == "block"}
    needs_change = {name for name, turn in current.items() if turn.position == "accept_with_change"}
    notes = list(assessment.remaining_constraints)
    if missing:
        notes.append(f"尚未收集表态：{', '.join(sorted(missing))}")
    if block | needs_change:
        notes.append(f"当前版本存在阻断或修改条件：{', '.join(sorted(block | needs_change))}")
    if pending:
        notes.append(f"未解决意见：{', '.join(t.utterance_id for t in pending)}")
    if assessment.unverified_positions:
        notes.append(f"依据不足的表态：{', '.join(assessment.unverified_positions)}")
    unknown = any(turn.position == "needs_information" for turn in current.values())
    if unknown or any(question.critical for question in assessment.open_questions):
        notes.append("缺少形成决策的必要信息")
    if (not lightweight and not synthesized) or not assessment.basis:
        notes.append("当前版本缺少可核对的决策内容与依据")
    elif not assessment.decision and not notes and not (lightweight and assessment.open_questions):
        notes.append("独立复核尚未确认候选决策")
    if not notes and assessment.decision:
        return ConsensusCheck("consensus", assessment.decision, resolved, pending, notes)
    if lightweight:
        return ConsensusCheck(None, None, resolved, pending, notes)

    veto = (item.topic in limits.expert_veto_topics
            and any(turn.speaker == "domain_expert" and turn.position == "block" for turn in pending))
    eligible = (final_round and synthesized and bool(assessment.decision) and bool(assessment.basis)
                and not missing and not veto and not assessment.remaining_constraints
                and not assessment.unverified_positions and not unknown
                and not any(question.critical for question in assessment.open_questions))
    if eligible and limits.decision_mode == "vote":
        yes = sum(limits.vote_weights[name] for name in DISCUSSANTS if current[name].position == "accept")
        if yes / sum(limits.vote_weights.values()) >= limits.vote_threshold:
            return ConsensusCheck("vote", assessment.decision, resolved, pending, notes)
    if eligible and limits.decision_mode == "chair":
        return ConsensusCheck("chair", assessment.decision, resolved, pending, notes)
    if veto:
        notes.append("触发领域专家否决权")
    return ConsensusCheck(None, None, resolved, pending, notes)


def ground_assessment(assessment: ConsensusAssessment, current_turns: list[Utterance],
                      required_basis: list[str], candidates: set[str], *, lightweight: bool = False) -> None:
    """Record provenance from the transcript and retain unresolved findings."""
    current_ids = {turn.utterance_id for turn in current_turns}
    position_ids = {turn.utterance_id for turn in current_turns if turn.position is not None}
    extra_basis = [ref for ref in assessment.basis if ref in current_ids]
    has_basis = bool(required_basis) if lightweight else len(required_basis) == 2
    assessment.basis = list(dict.fromkeys([*required_basis, *extra_basis])) if has_basis else []
    if set(assessment.unverified_positions) - position_ids:
        assessment.remaining_constraints.append("共识复核报告了无法定位的待核实表态")
    assessment.unverified_positions = list(dict.fromkeys(
        ref for ref in assessment.unverified_positions if ref in position_ids
    ))
    assessment.validated_resolutions = sorted(candidates.intersection(assessment.validated_resolutions))
    for question in assessment.open_questions:
        question.refs = list(dict.fromkeys(ref for ref in question.refs if ref in current_ids))
