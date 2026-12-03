from datetime import timedelta, timezone

from .discussion import is_objection
from .schemas import (
    AgendaItem, ConsensusRecord, Dissent, FlowState, HumanDecision, OpenIssue, Stage, Utterance,
)
from .state_machine import move
from .store import StateStore

LOCAL_TIME = timezone(timedelta(hours=8))


def discussion_transcript(state: FlowState, item: AgendaItem) -> list[Utterance]:
    return [turn for turn in state.meeting.transcript if turn.agenda_item == item.agenda_id]


def finish_agenda(state: FlowState, item: AgendaItem, mode: str, decision: str | None,
                  basis: list[str], response: HumanDecision | None = None) -> None:
    objections = [turn for turn in discussion_transcript(state, item) if is_objection(turn)]
    dissent_ids, issue_ids = [], []

    def add_issue(summary: str, source_ids: list[str], critical: bool, owner: str | None = None) -> None:
        issue_id = f"OI-{len(state.meeting.open_issues) + 1:03}"
        if response:
            source_ids = [*source_ids, response.decision_id]
        state.meeting.open_issues.append(OpenIssue(
            issue_id=issue_id, agenda_id=item.agenda_id, summary=summary, source_ids=source_ids,
            decision_owner=owner or (response.actor if response else "项目负责人（待确认）"),
            status="deferred" if mode == "deferred" else "open", critical=critical,
        ))
        issue_ids.append(issue_id)

    for turn in objections:
        addressed = turn.utterance_id in state.resolved_objections
        record = Dissent(
            dissent_id=f"DS-{turn.utterance_id}", source_id=turn.utterance_id, speaker=turn.speaker,
            summary=turn.claim,
            status="addressed" if addressed else ("open" if mode == "deferred" else "adjudicated"),
        )
        state.meeting.dissent.append(record)
        dissent_ids.append(record.dissent_id)
        if not addressed:
            add_issue(turn.proposed_change or turn.claim, [turn.utterance_id], turn.position == "block")

    for constraint in state.round_constraints:
        add_issue(constraint, basis, True)
    for question in state.round_open_questions:
        add_issue(question.summary, question.refs, False, question.decision_owner)
    if mode == "deferred":
        add_issue(response.note if response else item.question, [], False)

    if decision is not None:
        state.meeting.consensus.append(ConsensusRecord(
            decision_id=f"DEC-{item.agenda_id[3:]}", agenda_id=item.agenda_id, decision=decision,
            proposal_version=item.rounds, basis=basis, dissent_ids=dissent_ids,
            open_issue_ids=issue_ids, decided_by=mode, human_decision_id=response.decision_id if response else None,
        ))
    item.status = mode
    item.termination_reason = {
        "consensus": "规则验证通过", "vote": "达到加权投票门槛",
        "chair": "主持人裁决", "human": "人工裁决", "deferred": "人工决定延期",
    }[mode]
    if item.stop_reason:
        item.termination_reason += f"（升级原因：{item.stop_reason}）"
    state.agenda_index += 1
    state.round_started = False
    state.round_notes = []
    state.round_constraints = []
    state.round_open_questions = []
    state.resolved_objections = []
    state.escalation = None


def actions(state: FlowState) -> tuple[str, ...]:
    if state.stage == Stage.WAITING_FOR_USER:
        return ("clarify", "cancel")
    if state.stage == Stage.HUMAN_ESCALATION and state.escalation == "discussion":
        return ("decide", "defer", "cancel")
    if state.stage == Stage.HUMAN_ESCALATION and state.escalation == "review":
        return ("revise-review", "cancel")
    if state.stage == Stage.HUMAN_APPROVAL:
        return ("approve", "reject-spec", "reject-solution", "cancel")
    return () if state.stage in {Stage.COMPLETED, Stage.CANCELLED} else ("cancel",)


def respond(store: StateStore, state: FlowState, action: str, actor: str,
            note: str, version: int | None = None) -> HumanDecision:
    if action not in actions(state):
        raise ValueError(f"{state.stage} 不接受 {action}")
    previous = state.stage
    target = previous.value
    if action == "clarify":
        target = state.meeting.idea_id
    elif action in {"decide", "defer"}:
        target = state.agenda_item.agenda_id
    elif action == "revise-review":
        target = state.proposals[-1].proposal_id
    elif action in {"approve", "reject-spec", "reject-solution"}:
        spec = state.specs[-1]
        if version != spec.version:
            raise ValueError(f"请指定已查看的需求版本 --version {spec.version}")
        target = f"SRS-{version:03}"
        if (spec.status != "draft" or spec.validation_errors or spec.traceability.errors
                or spec.traceability.coverage != 1 or not state.scorecards[-1].passed
                or spec.proposal_version != state.scorecards[-1].proposal_version
                or spec.proposal_version != state.proposals[-1].version):
            raise ValueError("当前草案未通过要求的门禁")
    decision = HumanDecision(
        decision_id=f"HD-{len(state.human_decisions) + 1:03}", action=action,
        actor=actor, note=note, target=target,
    )
    state.human_decisions.append(decision)
    if action == "clarify":
        move(state, Stage.IDEA_CLARIFICATION)
    elif action in {"decide", "defer"}:
        item = state.agenda_item
        basis = [turn.utterance_id for turn in discussion_transcript(state, item) if turn.round == item.rounds]
        if action == "decide":
            finish_agenda(state, item, "human", decision.note, basis, decision)
        else:
            finish_agenda(state, item, "deferred", None, basis, decision)
        move(state, Stage.DISCUSSION)
    elif action == "revise-review":
        state.escalation = None
        state.mapping_revisions = 0
        state.solution_reason = f"人工要求重新整改 {decision.decision_id}"
        move(state, Stage.SOLUTION_REVISION)
    elif action == "approve":
        spec.status = "frozen"
        spec.approval_id = decision.decision_id
        spec.human_decisions.append(decision)
        move(state, Stage.COMPLETED)
    elif action in {"reject-spec", "reject-solution"}:
        spec.status = "rejected"
        spec.human_decisions.append(decision)
        state.spec_feedback = [decision.note]
        state.spec_revisions = 0
        if action == "reject-solution":
            state.mapping_revisions = 0
            state.solution_reason = f"人工退回建设方案 {decision.decision_id}"
            move(state, Stage.SOLUTION_REVISION)
        else:
            move(state, Stage.REQUIREMENTS_GENERATION)
    else:
        move(state, Stage.CANCELLED)
    store.save(state, "human_decision", decision.model_dump(mode="json") | {"from": previous})
    return decision
