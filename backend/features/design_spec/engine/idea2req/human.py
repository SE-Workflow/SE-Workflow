from datetime import timedelta, timezone
from typing import Any, Literal, cast

from .approval import spec_digest, spec_integrity_errors
from .clarification import record_clarification_answers
from .config import Settings
from .discussion import is_objection
from .evaluation import passed_current_review
from .idea import effective_facts
from .schemas import (
    AgendaItem, ConsensusAssessment, ConsensusRecord, Dissent, FlowState, HumanDecision, OpenIssue, ReviewIssue,
    RequirementsSpec, Stage, Topic, Utterance,
)
from .state_machine import is_core, move
from .store import StateStore

LOCAL_TIME = timezone(timedelta(hours=8))


def discussion_transcript(state: FlowState, item: AgendaItem) -> list[Utterance]:
    return [turn for turn in state.meeting.transcript if turn.agenda_item == item.agenda_id]


def finish_agenda(
    state: FlowState,
    item: AgendaItem,
    mode: Literal["consensus", "vote", "chair", "human", "deferred"],
    decision: str | None,
                  basis: list[str], response: HumanDecision | None = None, *,
                  assessment: ConsensusAssessment | None = None) -> None:
    transcript = discussion_transcript(state, item)
    objections = [turn for turn in transcript if is_objection(turn)]
    core = is_core(state)
    human_resolved = mode == "human" and Settings.for_run(state.configuration).workflow.mode != "legacy"
    dissent_ids, issue_ids = [], []

    def add_issue(summary: str, source_ids: list[str], critical: bool, owner: str | None = None) -> None:
        issue_id = state.meeting.next_issue_id() if core else f"OI-{len(state.meeting.open_issues) + 1:03}"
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
        if not addressed and not human_resolved:
            add_issue(turn.proposed_change or turn.claim, [turn.utterance_id], turn.position == "block")

    if not human_resolved:
        for constraint in state.round_constraints:
            add_issue(constraint, basis, True)
    for question in state.round_open_questions:
        if not (human_resolved and question.critical):
            add_issue(question.summary, question.refs, question.critical, question.decision_owner)
    if mode == "deferred" and (response or not issue_ids):
        add_issue(response.note if response else item.question, [], False)

    if decision is not None:
        assert mode != "deferred"
        state.meeting.consensus.append(ConsensusRecord(
            decision_id=f"DEC-{item.agenda_id[3:]}", agenda_id=item.agenda_id, decision=decision,
            proposal_version=item.rounds, basis=basis, dissent_ids=dissent_ids,
            open_issue_ids=issue_ids, decided_by=mode, human_decision_id=response.decision_id if response else None,
            participants=list(dict.fromkeys(turn.speaker for turn in transcript if turn.utterance_id in basis)),
            rationale=(response.note if response else (assessment.rationale if assessment else None))
            or next((turn.rationale for turn in transcript if turn.utterance_id in basis), None),
            constraints=list(state.brief.confirmed_constraints) if state.brief else [],
            assumptions=assessment.assumptions if assessment else [],
            impacts=assessment.impacts if assessment else [],
        ))
    item.status = mode
    item.termination_reason = {
        "consensus": "规则验证通过", "vote": "达到加权投票门槛",
        "chair": "主持人裁决", "human": "人工裁决",
        "deferred": "人工决定延期" if response else "登记待确认事项",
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
    if is_core(state):
        from .core_human import actions as core_actions

        return core_actions(state)
    if state.stage == Stage.WAITING_FOR_USER:
        return ("clarify", "cancel")
    if state.stage == Stage.HUMAN_ESCALATION and state.escalation == "discussion":
        if Settings.for_run(state.configuration).workflow.mode == "lightweight":
            agenda = state.agenda_item
            assert agenda is not None
            critical = (state.round_constraints or any(question.critical for question in state.round_open_questions)
                        or any(is_objection(turn) and turn.utterance_id not in state.resolved_objections
                               for turn in discussion_transcript(state, agenda)))
            if critical:
                return ("decide", "cancel")
        return ("decide", "defer", "cancel")
    if state.stage == Stage.HUMAN_ESCALATION and state.escalation == "review":
        if review_change_requests(state):
            return ("decide-review", "revise-review", "cancel")
        return ("revise-review", "cancel")
    if state.stage == Stage.HUMAN_APPROVAL:
        return ("approve", "reject-spec", "reject-solution", "cancel")
    if state.stage == Stage.COMPLETED and state.specs and state.specs[-1].status == "frozen":
        return ("revise-spec",)
    return () if state.stage in {Stage.COMPLETED, Stage.CANCELLED} else ("cancel",)


def review_change_requests(state: FlowState) -> list[dict]:
    if not state.scorecards or state.stage != Stage.HUMAN_ESCALATION or state.escalation != "review":
        return []
    originals = {entry.decision_id: entry.decision for entry in state.meeting.active_decisions}
    originals.update({key: fact.quote for key, (_, fact) in effective_facts(state).items()})
    return [
        {
            "issue_id": issue.issue_id, "originals": {key: originals[key] for key in issue.change_request.source_ids},
            "suggested_fix": issue.suggested_fix, "reason": issue.description,
            "affected_sections": list(dict.fromkeys([issue.target_section, *issue.affected_sections])),
            "impact": issue.change_request.impact,
        }
        for issue in state.scorecards[-1].open_review_issues
        if issue.change_request and set(issue.change_request.source_ids) <= originals.keys()
    ]


def confirm_review_change(state: FlowState, response: HumanDecision, issue: ReviewIssue) -> None:
    assert issue.change_request is not None
    source_ids = list(dict.fromkeys(issue.change_request.source_ids))
    agenda_id = f"AG-{len(state.meeting.agenda) + 1:03}"
    state.meeting.agenda.append(AgendaItem(
        agenda_id=agenda_id, topic=Topic.SCOPE, title="已确认事项变更", question=issue.description,
        status="human", termination_reason=f"人工裁决 {response.decision_id}",
    ))
    for prior in state.meeting.active_decisions:
        if prior.decision_id in source_ids:
            prior.status = "superseded"
    state.meeting.consensus.append(ConsensusRecord(
        decision_id=f"DEC-{agenda_id[3:]}", agenda_id=agenda_id, decision=response.note, decided_by="human",
        proposal_version=state.proposals[-1].version, basis=[issue.issue_id, *source_ids], dissent_ids=[],
        open_issue_ids=[], human_decision_id=response.decision_id, participants=[response.actor],
        rationale=issue.description, impacts=[issue.change_request.impact, issue.target_section, *issue.affected_sections],
        supersedes=source_ids,
    ))
    state.agenda_index = len(state.meeting.agenda)


def respond(store: StateStore, state: FlowState, action: str, actor: str,
            note: str, version: int | None = None, *, issue_id: str | None = None,
            artifact_id: str | None = None, revision: int | None = None, decision_id: str | None = None,
            content: dict | None = None, answers: list[dict] | None = None,
            data_choices: list[dict] | None = None) -> HumanDecision:
    if is_core(state):
        from .core_human import respond as core_respond

        return core_respond(store, state, action, actor, note, version, artifact_id=artifact_id,
                            revision=revision, decision_id=decision_id, content=content, answers=answers,
                            data_choices=data_choices)
    if action not in actions(state):
        raise ValueError(f"{state.stage} 不接受 {action}")
    previous = state.stage
    target = previous.value
    digest = None
    spec: RequirementsSpec | None = None
    if action == "clarify":
        target = state.meeting.idea_id
    elif action in {"decide", "defer"}:
        agenda = state.agenda_item
        assert agenda is not None
        target = agenda.agenda_id
    elif action == "revise-review":
        target = state.proposals[-1].proposal_id
    elif action == "decide-review":
        if not issue_id or not any(entry["issue_id"] == issue_id for entry in review_change_requests(state)):
            raise ValueError("请选择当前待裁决的评审问题编号")
        target = issue_id
    elif action in {"approve", "reject-spec", "reject-solution", "revise-spec"}:
        spec = state.specs[-1]
        if type(version) is not int or version != spec.version:
            raise ValueError(f"请指定已查看的需求版本 --version {spec.version}")
        target = f"SRS-{version:03}"
        if action == "approve":
            digest = approved_draft_digest(store, state, spec)
    decision = HumanDecision(
        decision_id=f"HD-{len(state.human_decisions) + 1:03}", action=cast(Any, action),
        actor=actor, note=note, target=target, spec_digest=digest,
    )
    state.human_decisions.append(decision)
    if action == "clarify":
        record_clarification_answers(state, decision, answers)
        move(state, Stage.IDEA_CLARIFICATION)
    elif action in {"decide", "defer"}:
        item = state.agenda_item
        assert item is not None
        basis = [turn.utterance_id for turn in discussion_transcript(state, item) if turn.round == item.rounds]
        if action == "decide":
            finish_agenda(state, item, "human", decision.note, basis, decision)
        else:
            finish_agenda(state, item, "deferred", None, basis, decision)
        move(state, Stage.DISCUSSION)
    elif action in {"revise-review", "decide-review"}:
        state.escalation = None
        state.mapping_revisions = 0
        if Settings.for_run(state.configuration).workflow.mode == "lightweight":
            state.review_revisions = 0
        state.solution_reason = f"人工要求重新整改 {decision.decision_id}"
        if action == "decide-review":
            issue = next(item for item in state.scorecards[-1].open_review_issues if item.issue_id == issue_id)
            confirm_review_change(state, decision, issue)
            state.solution_reason = f"落实人工确认的变更 {decision.decision_id}"
        move(state, Stage.SOLUTION_REVISION)
    elif action == "approve":
        assert spec is not None
        spec.status = "frozen"
        spec.approval_id = decision.decision_id
        spec.run_id = state.run_id
        spec.validation_digest = digest
        spec.human_decisions.append(decision)
        move(state, Stage.COMPLETED)
    elif action == "revise-spec":
        state.spec_feedback = [decision.note]
        state.spec_revisions = 0
        move(state, Stage.REQUIREMENTS_GENERATION)
    elif action in {"reject-spec", "reject-solution"}:
        assert spec is not None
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


def approved_draft_digest(store: StateStore, state: FlowState, spec: RequirementsSpec) -> str:
    if (spec.status != "draft" or spec.validation_errors or spec_integrity_errors(spec)
            or not passed_current_review(state)
            or spec.proposal_version != state.proposals[-1].version or spec.run_mode != state.mode):
        raise ValueError("当前草案未通过审批门禁")
    if any(item.critical for item in state.meeting.open_issues):
        raise ValueError("仍有阻断交接的待确认事项")
    digest = spec_digest(spec)
    if spec.validation_digest == digest and spec.run_id == state.run_id:
        return digest
    # Old drafts can be approved when the original validated snapshot is still intact.
    if spec.validation_digest is None and spec.run_id is None:
        events = store.events(state.run_id, "transition")
        event = next((entry for entry in reversed(events) if entry["stage"] == Stage.HUMAN_APPROVAL
                      and entry["data"].get("version") == spec.version), None)
        if event:
            snapshot = store.load(state.run_id, event["revision"])
            if spec_digest(snapshot.specs[-1]) == digest:
                return spec_digest(spec.model_copy(update={"run_id": state.run_id}))
    raise ValueError("规格内容或版本已变更，须重新通过校验后再审批")
