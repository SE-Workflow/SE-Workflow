"""Version-bound human actions for the six-stage workflow."""

from .approval import spec_digest, spec_integrity_errors
from .artifacts import invalidate, latest, publish, require_current
from .clarification import record_clarification_answers
from .design import build_design, design_errors
from .config import Settings
from .data_assets import mark_pending_as_skipped, record_data_choices
from .issue_ledger import accept_feedback, blocked, observe
from .loop_budget import REOPEN, reopen
from .evaluation import BLOCKING_SEVERITIES, passed_current_review
from .schemas import (
    AgendaItem, CoreRequirementsDraft, DesignDraft, DesignDraftV2, DesignModuleDraft, DesignSpecV2,
    HumanDecision, SolutionDraft, Stage, Topic,
)
from .state_machine import move, stage_group
from .spec_v2 import contract_inputs, set_status

GATES = {
    Stage.WAITING_FOR_USER: "idea", Stage.HUMAN_ESCALATION: "discussion", Stage.PROPOSAL_APPROVAL: "proposal",
    Stage.REVIEW_APPROVAL: "review", Stage.HUMAN_APPROVAL: "requirements", Stage.DESIGN_APPROVAL: "design",
    Stage.COMPLETED: "design",
}


def gate(state) -> dict | None:
    kind = GATES.get(state.stage)
    item = latest(state, kind) if kind else None
    if item is None:
        return None
    return {"artifact_id": item.artifact_id, "kind": kind, "version": item.version, "revision": state.revision,
            "validation_result": item.validation_result}


def actions(state) -> tuple[str, ...]:
    if state.readonly or (state.change and state.stage == Stage.COMPLETED and not state.specs):
        return ()
    limit = Settings.for_run(state.configuration).workflow.max_human_reopens
    approvals = {"approve-proposal": "proposal", "approve-review": "review",
                 "approve": "requirements", "approve-design": "design"}
    return tuple(action for action in _gate_actions(state)
                 if (action not in REOPEN or state.loop_usage.human.get(REOPEN[action], 0) < limit)
                 and (action not in approvals or not blocked(state, approvals[action])))


def _gate_actions(state) -> tuple[str, ...]:
    if state.stage == Stage.WAITING_FOR_USER:
        return ("clarify", "accept-idea", "cancel")
    if state.stage == Stage.HUMAN_ESCALATION:
        item = state.agenda_item
        critical = state.round_open_questions or any(
            turn.agenda_item == item.agenda_id and turn.position in {"block", "needs_information"}
            and turn.utterance_id not in state.resolved_objections for turn in state.meeting.transcript
        )
        return ("decide", "cancel") if critical else ("decide", "defer", "cancel")
    if state.stage == Stage.PROPOSAL_APPROVAL:
        return ("approve-proposal", "edit-artifact", "reject-proposal", "return-discussion", "return-idea", "cancel")
    if state.stage == Stage.REVIEW_APPROVAL:
        card = state.scorecards[-1]
        if any(issue.change_request or issue.arbitration_reason for issue in card.open_review_issues):
            return ("return-discussion", "return-idea", "cancel")
        approve = ("approve-review",) if passed_current_review(state) else ()
        return (*approve, "reject-review", "return-discussion", "return-idea", "cancel")
    if state.stage == Stage.HUMAN_APPROVAL:
        check = latest(state, "requirements_review")
        approve = ("approve",) if check and not check.validation_result else ()
        return (*approve, "edit-artifact", "reject-spec", "reject-solution", "cancel")
    if state.stage == Stage.DESIGN_APPROVAL:
        item = latest(state, "design")
        assert item is not None
        review = state.design_reviews.get(item.digest)
        checked = state.schema_version == 1 or (review is not None and not review.findings)
        approve = ("approve-design",) if checked and not item.validation_result else ()
        return (*approve, "edit-artifact", "reject-design", "revise-spec", "cancel")
    if state.stage == Stage.COMPLETED:
        return ("revise-design", "revise-spec")
    return () if state.stage == Stage.CANCELLED else ("cancel",)


def editable(kind: str, data: dict) -> dict | None:
    if data.get("archived_export"):
        return None
    if kind == "proposal":
        return {key: data[key] for key in SolutionDraft.model_fields}
    if kind == "requirements":
        return {key: data[key] for key in CoreRequirementsDraft.model_fields if key != "requirements"} | {
            "requirements": [entry["details"] for entry in data["requirements"]],
        }
    if kind == "design":
        if data.get("schema_version") == 2:
            design = DesignSpecV2.model_validate(data)
            return design.model_dump(mode="json", include=set(DesignDraft.model_fields) - {"modules"}) | {
                "modules": [row.model_dump(mode="json", include=set(DesignModuleDraft.model_fields))
                            for row in design.modules],
                "contracts": {key: value.model_dump(mode="json") for key, value in contract_inputs(design).items()},
            }
        return {key: data[key] for key in DesignDraft.model_fields if key != "modules"} | {
            "modules": [{key: val for key, val in entry.items() if key != "design_id"} for entry in data["modules"]],
        }
    return None


def check_edit_structure(before, after):
    if isinstance(before, dict):
        if not isinstance(after, dict) or before.keys() != after.keys():
            raise ValueError("v2 编辑必须保留原有字段和章节")
        for key in before:
            if key in {"key", "kind", "source_ids", "solution_sections", "requirement_ids"} and before[key] != after[key]:
                raise ValueError(f"v2 编辑不能更改结构标识 {key}")
            check_edit_structure(before[key], after[key])
    elif isinstance(before, list) and (any(isinstance(row, dict) for row in before)
                                      or isinstance(after, list) and any(isinstance(row, dict) for row in after)):
        if not isinstance(after, list) or len(before) != len(after):
            raise ValueError("v2 编辑不能增删结构化条目")
        for left, right in zip(before, after, strict=True):
            check_edit_structure(left, right)


def _rewind_discussion(state, decision_id: str | None, note: str) -> None:
    discussion = require_current(state, "discussion")
    active = {row.decision_id: row for row in state.meeting.active_decisions}
    if decision_id is not None and decision_id not in active:
        raise ValueError("请指定当前有效的决策编号")
    card = state.scorecards[-1] if state.stage == Stage.REVIEW_APPROVAL else None
    disputes = {key for issue in card.open_review_issues if issue.change_request
                for key in issue.change_request.source_ids if key in active} if card else set()
    if disputes and decision_id not in disputes:
        raise ValueError("请选择评审意见涉及的决策编号，或返回想法核对原文")
    item = None
    if decision_id:
        record = active[decision_id]
        record.status = "superseded"
        item = next(row for row in state.meeting.agenda if row.agenda_id == record.agenda_id)
        state.meeting.open_issues = [issue for issue in state.meeting.open_issues if issue.agenda_id != item.agenda_id]
    invalidate(state, discussion)
    agenda_id = f"AG-{len(state.meeting.agenda) + 1:03}"
    state.agenda_index = len(state.meeting.agenda)
    state.meeting.agenda.append(AgendaItem(agenda_id=agenda_id, topic=item.topic if item else Topic.SCOPE,
                                           title=f"复议 {item.title}" if item else "新增裁决事项", question=note,
                                           reopens=decision_id, specialists=list(item.specialists) if item else [],
                                           source_ids=list(item.source_ids) if item else []))
    # The full record and revision saved before the rewind preserve superseded decisions and issues.
    state.round_started = False
    state.round_notes = [note]
    state.round_constraints = []
    state.round_open_questions = []
    state.resolved_objections = []
    state.solution_reason = f"落实 {agenda_id} 的复议结果"


def respond(store, state, action, actor, note, version=None, *, artifact_id=None, revision=None,
            decision_id=None, content=None, answers: list[dict] | None = None,
            data_choices: list[dict] | None = None) -> HumanDecision:
    from . import core
    from .human import discussion_transcript, finish_agenda

    limits = Settings.for_run(state.configuration).workflow
    if action in REOPEN and state.loop_usage.human.get(REOPEN[action], 0) >= limits.max_human_reopens:
        raise ValueError("人工重开预算已用尽，请调整范围或配置")
    if action not in actions(state):
        raise ValueError(f"当前门不接受 {action}")
    previous = state.stage
    view = gate(state)
    item = None
    if action != "cancel":
        if (view is None or type(revision) is not int or revision != state.revision
                or type(version) is not int or version != view["version"] or artifact_id != view["artifact_id"]):
            raise ValueError("人工操作须绑定当前已查看的工件和修订版本，请刷新后核对")
        item = require_current(state, view["kind"], approved=False)
    record = HumanDecision(decision_id=f"HD-{len(state.human_decisions) + 1:03}", action=action,
                           actor=actor, note=note, target=item.artifact_id if item else state.stage.value,
                           spec_digest=item.digest if item else None,
                           subject_id=state.agenda_item.agenda_id if action in {"decide", "defer"} else None)

    original = record
    if action == "clarify":
        record_clarification_answers(state, record, answers)
        record_data_choices(state, record, data_choices, store.path.parent)
        state.idea_ruling = None
        target = Stage.IDEA_CLARIFICATION
    elif action == "accept-idea":
        mark_pending_as_skipped(state)
        state.idea_ruling = record
        state.brief.questions = {}
        state.brief.pending_items = [entry.model_copy(update={"blocking_reason": None})
                                     for entry in state.brief.pending_items]
        publish(state, "idea", status="approved", approval=record)
        target = Stage.DISCUSSION
    elif action in {"decide", "defer"}:
        agenda = state.agenda_item
        assert agenda is not None
        assert item is not None
        basis = [entry.utterance_id for entry in discussion_transcript(state, agenda) if entry.round == agenda.rounds]
        finish_agenda(state, agenda, "human" if action == "decide" else "deferred",
                      note if action == "decide" else None, basis, record)
        item.approval_info = record
        target = Stage.DISCUSSION
    elif action == "approve-proposal":
        assert item is not None
        item.status, item.approval_info = "approved", record
        state.proposal_feedback.clear()
        target = Stage.INDEPENDENT_REVIEW
    elif action == "approve-review":
        assert item is not None
        if not passed_current_review(state) or any(issue.severity in BLOCKING_SEVERITIES
                                                  for issue in state.scorecards[-1].open_review_issues):
            raise ValueError("未解决的阻断或重大问题禁止进入需求规格")
        item.status, item.approval_info = "approved", record
        state.spec_feedback = []
        state.accepted_feedback.append(record)
        target = Stage.REQUIREMENTS_GENERATION
    elif action == "approve":
        assert item is not None
        spec = state.specs[-1]
        check = require_current(state, "requirements_review", approved=False)
        if (check.validation_result or check.input_artifacts[0].artifact_id != item.artifact_id
                or spec.status != "draft" or spec_integrity_errors(spec) or spec_digest(spec) != item.digest
                or not passed_current_review(state)):
            raise ValueError("当前需求规格仍有错误，须重新校验")
        set_status(spec, "frozen")
        spec.approval_id = record.decision_id
        spec.human_decisions.append(record)
        item.status, item.approval_info = "approved", record
        check.status, check.approval_info = "approved", record
        item.source_revision = state.revision + 1
        state.design_feedback.clear()
        target = Stage.DESIGN_GENERATION
    elif action == "approve-design":
        assert item is not None
        if design_errors(state.designs[-1], state.specs[-1]):
            raise ValueError("当前设计规格仍有错误或需求变更待处理")
        item.status, item.approval_info = "approved", record
        state.human_decisions.append(record)
        publish(state, "handoff", status="approved", approval=record)
        target = Stage.COMPLETED
    elif action == "edit-artifact":
        assert item is not None
        if not isinstance(content, dict):
            raise ValueError("请提交可编辑的结构化内容对象")
        if state.schema_version == 2 and item.kind in {"requirements", "design"}:
            current = state.specs[-1] if item.kind == "requirements" else state.designs[-1]
            check_edit_structure(editable(item.kind, current.model_dump(mode="json")), content)
        if item.kind == "proposal":
            state.solution_reason = f"人工编辑 {item.artifact_id}"
            core.save_proposal(state, core.proposal_candidate(state, SolutionDraft.model_validate(content)))
            target = Stage.SOLUTION_VALIDATION
        elif item.kind == "requirements":
            state.spec_feedback = [note]
            core.save_requirements(state, CoreRequirementsDraft.model_validate(content))
            target = Stage.REQUIREMENTS_VALIDATION
        else:
            cls = DesignDraftV2 if state.schema_version == 2 else DesignDraft
            state.designs.append(build_design(state, cls.model_validate(content)))
            publish(state, "design")
            target = Stage.DESIGN_VALIDATION
    elif action == "return-discussion":
        _rewind_discussion(state, decision_id, note)
        state.proposal_feedback = [note]
        target = Stage.DISCUSSION
    elif action == "return-idea":
        invalidate(state, require_current(state, "idea"))
        for agenda in state.meeting.agenda:
            agenda.status = "superseded"
        for decision in state.meeting.active_decisions:
            decision.status = "superseded"
        state.meeting.open_issues.clear()
        state.human_decisions.append(record)
        clarification = record.model_copy(update={"action": "clarify", "decision_id": f"HD-{len(state.human_decisions) + 1:03}"})
        state.idea_ruling = None
        record = clarification
        state.proposal_feedback = [note]
        target = Stage.IDEA_CLARIFICATION
    elif action in {"reject-proposal", "reject-review", "reject-solution"}:
        assert item is not None
        invalidate(state, item, "rejected")
        if action == "reject-solution":
            invalidate(state, require_current(state, "proposal"), "rejected")
        state.proposal_feedback = [note]
        state.solution_reason = f"人工要求整改 {item.artifact_id}"
        target = Stage.SOLUTION_REVISION
    elif action in {"reject-spec", "revise-spec"}:
        requirements = latest(state, "requirements")
        assert requirements is not None
        invalidate(state, requirements, "rejected" if action == "reject-spec" else "stale")
        if action == "reject-spec":
            set_status(state.specs[-1], "rejected")
        state.spec_feedback = [note]
        target = Stage.REQUIREMENTS_GENERATION
    elif action in {"reject-design", "revise-design"}:
        assert item is not None
        invalidate(state, item, "rejected" if action == "reject-design" else "stale")
        state.design_feedback = [note]
        target = Stage.DESIGN_GENERATION
    else:
        target = Stage.CANCELLED
    if action != "cancel":
        assert item is not None
    if action != "approve-design":
        state.human_decisions.append(record)
    event = record.model_dump(mode="json") | {"from": previous}
    if action in REOPEN:
        event["reopen"] = reopen(state, limits, REOPEN[action], item, original)
    if action == "edit-artifact":
        assert item is not None
        observe(state, limits, item.kind, item, "human", record.decision_id, note,
                [record.decision_id], "non_blocking")
    if action in {"approve-proposal", "approve-review", "approve", "approve-design", "accept-idea", "decide"}:
        assert item is not None
        event["accepted_issue_ids"] = accept_feedback(state, item.kind, record)
    if action == "approve-proposal":
        # A return to the idea or discussion can complete without another manual gate there.
        for stage in ("idea", "discussion"):
            event["accepted_issue_ids"].extend(accept_feedback(state, stage, record))
    move(state, target)
    store.save(state, "human_decision", event)
    return record


def stage_view(state, busy: bool) -> list[dict]:
    from .state_machine import STAGE_GROUPS, TERMINAL, WAITING

    current = stage_group(state)
    result = []
    for kind in STAGE_GROUPS:
        item = latest(state, kind)
        status = "pending"
        if item:
            status = {"approved": "completed", "stale": "stale", "rejected": "stale"}.get(item.status, "pending")
        if kind == current:
            if state.stage in WAITING:
                status = "waiting_for_human"
            elif state.stage in TERMINAL:
                status = state.stage.value.lower()
            elif "VALIDATION" in state.stage:
                status = "validating"
            elif busy:
                status = "running"
        result.append({"kind": kind, "status": status, "active": kind == current,
                       "version": item.version if item else None, "artifact_status": item.status if item else None,
                       "error": state.error if kind == current else None,
                       "rework": bool(item and item.status in {"stale", "rejected"}) or
                       (kind == current and state.stage == Stage.SOLUTION_REVISION)})
    return result
