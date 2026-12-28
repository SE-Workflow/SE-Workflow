import asyncio
import json
from collections import Counter

import pytest

from idea2req.artifacts import content_digest, handoff_data, latest, require_current
from idea2req.clarification import clarification_answers, compact_supplement
from idea2req.config import ROOT, Settings
from idea2req.core_human import editable, gate
from idea2req.design import check_design_draft
from idea2req.human import actions, respond
from idea2req.idea import build_brief, complete
from idea2req.mock import MockModelClient
from idea2req.model import ModelGateway
from idea2req.reports import artifact_document, export
from idea2req.schemas import (
    ClarificationAnswer, DesignDraft, FlowState, HumanDecision, IdeaDraft, IdeaField,
    IssueReviewResult, ReviewEvidence, ReviewIssue, Stage,
)
from idea2req.state_machine import move
from idea2req.store import ConcurrentUpdate, StateStore
from idea2req.workflow import Workflow, create_run, retry_failed

COURSE = (ROOT / "examples" / "course_idea.txt").read_text(encoding="utf-8-sig")
SIMPLE = "名称：物品借还\n目标：追踪借还记录\n用户：社团成员\n范围：登记借用、确认归还\n验收：按姓名查询未归还物品"
COMPLEX = SIMPLE + "\n约束：不同小组的记录各自管理\n场景：多个活动同时发放设备"
APPROVALS = ("approve-proposal", "approve-review", "approve", "approve-design")


class EditedMock(MockModelClient):
    def __init__(self, adapt):
        super().__init__()
        self.adapt = adapt

    async def answer(self, task):
        return self.adapt(task, await super().answer(task))


@pytest.fixture
def test_store(tmp_path):
    return StateStore(tmp_path / "workflow.db")


@pytest.fixture
def settings():
    config = Settings()
    config.workflow.mode = "core"
    config.model.retry_delay_seconds = 0
    return config


def advance(store, state, client=None):
    async def run():
        cfg = Settings.for_run(state.configuration)
        model = client or MockModelClient()
        try:
            return await Workflow(store, store.load(state.run_id), ModelGateway(model, cfg.model)).run()
        finally:
            await model.close()

    return asyncio.run(run())


def decide(store, state, action, note="已确认", **kwargs):
    view = gate(state)
    assert view is not None
    return respond(store, state, action, "测试人员", note, view["version"], artifact_id=view["artifact_id"],
                   revision=view["revision"], **kwargs)


def need_latest(state, kind):
    item = latest(state, kind)
    assert item is not None
    return item


def grounded_draft(*, pending=None, questions=None):
    return IdeaDraft.model_validate({
        "fields": {
            "title": [{"value": "物品借还", "quote": "名称：物品借还"}],
            "goals": [{"value": "追踪借还记录", "quote": "目标：追踪借还记录"}],
            "target_users": [{"value": "社团成员", "quote": "用户：社团成员"}],
            "scope": [{"value": "登记借用、确认归还", "quote": "范围：登记借用、确认归还"}],
            "success_criteria": [{"value": "按姓名查询未归还物品", "quote": "验收：按姓名查询未归还物品"}],
        },
        "pending_items": pending or [],
        "questions": questions or {},
    })


def reach(store, state, target=Stage.COMPLETED, client=None):
    for _ in range(12):
        state = advance(store, state, client)
        if state.stage == target:
            return state
        op = next((action for action in APPROVALS if action in actions(state)), None)
        assert op, (state.stage, state.error, actions(state))
        decide(store, state, op)
    pytest.fail("工作流超过预期人工门次数")


@pytest.mark.parametrize("raw,count", [(SIMPLE, 3), (COMPLEX, 4), (COURSE, 3)])
def test_full_workflow_produces_frozen_chain(raw, count, test_store, settings, tmp_path):
    state = reach(test_store, create_run(test_store, raw, "mock", settings))
    assert len(state.meeting.agenda) == count
    assert all(item.status == "consensus" for item in state.meeting.agenda)
    assert {row.decision_id for row in state.meeting.active_decisions} == {f"DEC-{i:03}" for i in range(1, count + 1)}
    assert all(len(item.options) == 1 for item in state.proposals)
    assert sum(group.calls for group in state.metrics.stage_usage.values()) == state.metrics.model_calls
    spec, design = state.specs[-1], state.designs[-1]
    assert {item.details.kind for item in spec.requirements} == {"FR", "NFR"}
    assert spec.traceability.coverage == 1 and not spec.traceability.errors
    assert all(design.traceability.values())
    assert set(design.traceability) == {row.requirement_id for row in spec.requirements}
    assert require_current(state, "handoff").version == 1
    assert handoff_data(state).run_mode == "mock"
    folder = tmp_path / "export"
    export(state, folder, test_store)
    body = (folder / "design.md").read_text(encoding="utf-8")
    assert all(row["design_id"] in body and row["name"] in body for row in
               json.loads((folder / "design.json").read_text(encoding="utf-8"))["modules"])
    if raw == COURSE:
        assert state.scorecards[0].verdict == "rejected"
        review = state.scorecards[1].reviews[0]
        assert isinstance(review, IssueReviewResult)
        assert review.reused_from_version == 1
        assert need_latest(state, "proposal").version == 2


def test_clarification_carries_only_grounded_facts_and_can_be_ruled(test_store, settings):
    state = advance(test_store, create_run(test_store, "名称：记录工具\n目标：管理记录", "mock", settings))
    assert state.stage == Stage.WAITING_FOR_USER
    assert state.brief is not None
    assert set(state.brief.questions) == {"target_users", "scope", "success_criteria"}
    decide(test_store, state, "clarify", "用户：社团成员")
    state = advance(test_store, state)
    assert state.brief is not None
    assert "target_users" not in state.brief.questions
    decide(test_store, state, "accept-idea", "剩余验收口径作为待确认事项，进入讨论确定。")
    assert all(fact.value in fact.quote for _, fact in state.brief.source_facts().values())
    assert state.idea_ruling and state.stage == Stage.DISCUSSION
    assert need_latest(state, "idea").version == 3


def test_structured_answer_closes_pending_without_model_resolution(settings):
    pending = [{"field": "constraints", "summary": "部署环境", "blocking_reason": "technical"}]
    previous = build_brief(
        grounded_draft(pending=pending, questions={"constraints": "部署环境？"}),
        [SIMPLE], settings=settings.workflow,
    )
    assert previous.questions and not complete(previous, settings.workflow)
    answer = ClarificationAnswer(field=IdeaField.CONSTRAINTS, question="部署环境？", answer="最低支持 Windows")
    revised = build_brief(
        grounded_draft(pending=pending, questions={"constraints": "部署环境？"}),
        [SIMPLE, "约束：最低支持 Windows"], previous=previous, settings=settings.workflow,
        clarification_answers=[answer], clarification_rounds=1,
    )
    assert revised.pending_items == []
    assert revised.questions == {}
    assert complete(revised, settings.workflow)


def test_pending_blockers_and_questions_are_deduplicated(settings):
    pending = [
        {"field": "constraints", "summary": "部署环境", "blocking_reason": "technical"},
        {"field": "constraints", "summary": "部署环境。", "blocking_reason": "technical"},
        {"field": "constraints", "summary": "必须明确部署环境", "blocking_reason": "technical"},
    ]
    brief = build_brief(grounded_draft(pending=pending), [SIMPLE], settings=settings.workflow)
    blockers = [item for item in brief.pending_items if item.blocking_reason]
    assert [item.summary for item in blockers] == ["部署环境"]
    assert brief.questions == {IdeaField.CONSTRAINTS: "请确认部署环境"}
    repeated = build_brief(
        grounded_draft(pending=pending, questions={"constraints": "部署环境是什么？部署环境是什么？"}),
        [SIMPLE], settings=settings.workflow,
    )
    assert repeated.questions[IdeaField.CONSTRAINTS] == "部署环境是什么？"


def test_clarification_budget_converts_remaining_blockers(settings):
    settings.workflow.max_idea_clarification_rounds = 2
    brief = build_brief(
        grounded_draft(pending=[{"field": "constraints", "summary": "部署环境",
                                 "blocking_reason": "technical"}]),
        [SIMPLE], settings=settings.workflow, clarification_rounds=2,
    )
    assert brief.pending_items and not any(item.blocking_reason for item in brief.pending_items)
    assert brief.questions == {}
    assert complete(brief, settings.workflow)


def test_legacy_clarification_notes_are_parsed_and_compacted():
    note = "范围：登记借用\n范围第 1 条回答对应的提问（仅作上下文）：哪些范围？"
    state = FlowState(
        run_id="old", raw_idea="物品借还", mode="mock", configuration={}, libraries={},
        human_decisions=[HumanDecision(
            decision_id="HD-001", action="clarify", actor="测试人员", note=note, target="IDEA-001",
        )],
    )
    answers = clarification_answers(state)
    assert [(item.field, item.answer) for item in answers] == [(IdeaField.SCOPE, "登记借用")]
    assert compact_supplement(note) == "范围：登记借用"


def test_clarification_answer_closes_persistent_idea_blocker(test_store, settings):
    requests = []

    def block(task, reply):
        if task["job"] == "core_idea":
            requests.append(task)
            reply.pop("resolved_pending", None)
            reply["pending_items"] = [{"field": "constraints", "summary": "部署环境",
                                       "blocking_reason": "technical"}]
        return reply

    state = advance(test_store, create_run(test_store, SIMPLE, "mock", settings), EditedMock(block))
    assert state.stage == Stage.WAITING_FOR_USER
    assert state.brief is not None and list(state.brief.questions) == ["constraints"]
    decide(test_store, state, "clarify", "约束：最低支持 Windows",
           answers=[{"field": "constraints", "question": "部署环境？", "answer": "最低支持 Windows"}])
    state = advance(test_store, state, EditedMock(block))
    assert state.stage != Stage.WAITING_FOR_USER
    assert state.brief is not None and state.brief.questions == {}
    assert not [item for item in state.brief.pending_items if item.blocking_reason]
    assert len(requests) >= 2
    assert requests[-1]["data"]["clarification_answers"] == [{
        "field": "constraints", "question": "部署环境？", "answer": "最低支持 Windows", "decision_id": "HD-001",
    }]


def test_version_gate_edit_restore_and_no_early_handoff(test_store, settings):
    state = reach(test_store, create_run(test_store, SIMPLE, "mock", settings), Stage.HUMAN_APPROVAL)
    old = gate(state)
    assert old is not None
    with pytest.raises(ValueError):
        move(state, Stage.DESIGN_GENERATION)
    with pytest.raises(ValueError):
        handoff_data(state)
    original = need_latest(state, "requirements")
    content = editable("requirements", artifact_document(test_store, state, original)[0])
    assert content is not None
    content["business_rules"].append("按借用成员核对归还记录")
    decide(test_store, state, "edit-artifact", content=content)
    state = advance(test_store, state)
    assert state.stage == Stage.HUMAN_APPROVAL and need_latest(state, "requirements").version == 2
    with pytest.raises(ValueError, match="当前已查看"):
        respond(test_store, state, "approve", "测试", "已确认", old["version"], artifact_id=old["artifact_id"],
                revision=old["revision"])
    original_data = artifact_document(test_store, state, original)[0]
    decide(test_store, state, "edit-artifact", content=editable("requirements", original_data))
    state = reach(test_store, state)
    assert state.specs[-1].version == 3 and state.specs[-1].business_rules == original_data["business_rules"]
    assert {row.requirement_id for row in state.specs[0].requirements} == {row.requirement_id for row in state.specs[-1].requirements}
    old_design = need_latest(state, "design")
    decide(test_store, state, "revise-spec", "核对验收说明")
    assert old_design.status == "stale" and need_latest(state, "handoff").status == "stale"
    assert artifact_document(test_store, state, old_design)[0]["version"] == old_design.version



def test_challenge_uses_phase_schema_and_resumes_failed_speech(test_store, settings):
    requests = []
    invalid_stances = iter(("block", "propose", "synthesize"))

    def edit(task, reply):
        if task["job"] == "core_agenda":
            reply["items"][0]["specialists"] = ["test_expert"]
        elif task["job"] == "core_discussion" and task["role"] == "test_expert":
            if task["data"]["phase"] == "propose":
                return reply | {"claim": "需要先确定测试范围"}
            return reply | {"stance": next(invalid_stances, "support")}
        return reply

    class RecordingMock(EditedMock):
        async def create(self, messages, **kwargs):
            task = json.loads(messages[-1].content)
            if task["job"] == "core_discussion" and task["role"] == "test_expert":
                schema = json.loads(messages[0].content.rsplit("\n", 1)[-1])
                requests.append((task["data"]["phase"], schema, task.get("correction")))
            return await super().create(messages, **kwargs)

    state = create_run(test_store, SIMPLE, "mock", settings)
    failed = advance(test_store, state, RecordingMock(edit))
    assert failed.stage == Stage.FAILED and failed.recoverable
    assert [phase for phase, _, _ in requests] == ["propose", "challenge", "challenge", "challenge"]
    assert requests[0][1]["properties"]["stance"]["const"] == "propose"
    assert requests[1][2] is None and all("stance" in correction for _, _, correction in requests[2:])

    retry_failed(test_store, failed)
    resumed = advance(test_store, failed, RecordingMock(edit))
    assert resumed.stage == Stage.PROPOSAL_APPROVAL
    assert [phase for phase, _, _ in requests[4:]] == ["challenge"]
    for _, schema, _ in requests[1:]:
        assert set(schema["properties"]["stance"]["enum"]) == {"clarify", "object", "question", "support"}
        assert "position" in schema["required"]
    assert [(turn.phase, turn.stance) for turn in resumed.meeting.transcript if turn.speaker == "test_expert"] == [
        ("propose", "propose"), ("challenge", "support"),
    ]


def test_unsettled_topic_pauses_and_keeps_dissent(test_store, settings):
    settings.workflow.max_discussion_rounds = 2

    def conflict(task, reply):
        role, data = task["role"], task["data"]
        if task["job"] == "core_agenda":
            reply["items"][0]["specialists"] = ["test_expert"]
        if task["job"] == "core_discussion" and role == "test_expert" and data["agenda"]["agenda_id"] == "AG-001":
            if data["phase"] == "propose":
                return reply | {"claim": "需要先限定投入"}
            return reply | {"claim": "未说明如何验收不同成员的记录", "stance": "object", "position": "block"}
        return reply

    state = advance(test_store, create_run(test_store, SIMPLE, "mock", settings), EditedMock(conflict))
    assert state.stage == Stage.HUMAN_ESCALATION
    assert state.agenda_item is not None
    assert state.agenda_item.rounds == 2
    assert not state.meeting.active_decisions and "defer" not in actions(state)
    assert any(item.role == "测试专家" for item in state.meeting.transcript)
    decide(test_store, state, "decide", "按借用成员保存和核对记录。")
    state = advance(test_store, state)
    assert state.stage == Stage.PROPOSAL_APPROVAL
    assert state.meeting.active_decisions[0].decided_by == "human"


def test_core_review_repairs_cross_section_evidence_on_resume(test_store, settings):
    settings.model.retries = 0
    review_prompts = []
    repair_requests = []
    main_section, affected_section = "A.scope_out", "A.scope_in"

    def edit(task, reply):
        data = task["data"]
        if task["job"] == "core_review" and data["reviewer"] == "technical":
            sections = data["proposal"]["sections"]
            primary = next(iter(sections[main_section][0]))
            other = next(iter(sections[affected_section][0]))
            return {"issues": [{"severity": "suggestion", "description": "范围边界需要说明",
                                "suggested_fix": "说明两处条目的适用范围",
                                "evidence_ids": [primary, other], "affected_sections": [affected_section]}],
                    "issue_checks": {"REV-999-technical-01": "resolved"}}
        if task["job"] == "issue_evidence":
            repair_requests.append(data)
            if len(repair_requests) == 1:
                return {"evidence_ids": [data["issue"]["evidence_ids"][-1]]}
            return {"evidence_ids": [next(iter(data["evidence_options"][main_section]))]}
        return reply

    class RecordingMock(EditedMock):
        async def create(self, messages, **kwargs):
            task = json.loads(messages[-1].content)
            if task["job"] == "core_review":
                review_prompts.append(messages[0].content.rsplit("\n", 1)[0])
            return await super().create(messages, **kwargs)

    state = reach(test_store, create_run(test_store, SIMPLE, "mock", settings), Stage.PROPOSAL_APPROVAL)
    decide(test_store, state, "approve-proposal")
    failed = advance(test_store, state, RecordingMock(edit))
    assert failed.stage == Stage.FAILED and failed.failed_stage == Stage.INDEPENDENT_REVIEW
    assert failed.recoverable and [review.reviewer for review in failed.pending_reviews] == ["product"]
    assert set(failed.issue_review_work["technical"].pending_evidence) == {1}
    assert not failed.issue_review_work["technical"].submission.issue_checks
    assert len(review_prompts) == 2
    assert all("第一项为主证据" in prompt and "在 affected_sections 填写" in prompt for prompt in review_prompts)

    retry_failed(test_store, failed)
    resumed = advance(test_store, failed, RecordingMock(edit))
    assert resumed.stage == Stage.REVIEW_APPROVAL and not resumed.issue_review_work
    assert len(review_prompts) == 2 and len(repair_requests) == 2
    assert all(set(data["evidence_options"]) == {main_section} for data in repair_requests)
    review = next(result for result in resumed.scorecards[-1].reviews if result.reviewer == "technical")
    assert isinstance(review, IssueReviewResult)
    (issue,) = review.issues
    assert issue.target_section == main_section and issue.affected_sections == [affected_section]
    assert [evidence.section_id for evidence in issue.evidence] == [main_section]


def test_core_review_reselects_evidence_when_primary_section_is_empty(test_store, settings):
    repair_requests = []
    target_requests = []
    technical_reviews = []
    primary_section = "A.scope_out"
    referenced_section = "A.scope_in"
    affected_section = "A.acceptance"

    def edit(task, reply):
        data = task["data"]
        if task["job"] == "core_review" and data["reviewer"] == "technical":
            technical_reviews.append(data)
            sections = data["proposal"]["sections"]
            evidence_ids = [next(iter(sections[section][0])) for section in (primary_section, referenced_section)]
            return {"issues": [{"severity": "suggestion", "description": "首版边界与验收需要对照",
                                "suggested_fix": "补充相应的验收条目", "evidence_ids": evidence_ids,
                                "affected_sections": [affected_section],
                                "related_decisions": [data["decisions"][0]["decision_id"]]}]}
        if task["job"] == "issue_evidence_target":
            target_requests.append(task)
            return {"section_id": primary_section if len(target_requests) == 1 else affected_section}
        if task["job"] == "issue_evidence":
            repair_requests.append(task)
            if len(repair_requests) == 1:
                return {"evidence_ids": []}
            main = next(iter(data["evidence_options"][affected_section]))
            if len(repair_requests) == 2:
                return {"evidence_ids": [main, data["issue"]["evidence_ids"][1]]}
            return {"evidence_ids": [main]}
        return reply

    state = reach(test_store, create_run(test_store, SIMPLE, "mock", settings), Stage.PROPOSAL_APPROVAL)
    decide(test_store, state, "approve-proposal")
    reviewed = advance(test_store, state, EditedMock(edit))
    assert reviewed.stage == Stage.REVIEW_APPROVAL and not reviewed.issue_review_work
    assert len(technical_reviews) == 1
    first, selected, corrected = repair_requests
    first = first["data"]
    assert set(first["evidence_options"]) == {primary_section}
    assert set(first["context_sections"]) == {referenced_section, affected_section}
    decision = technical_reviews[0]["decisions"][0]
    assert first["related_decisions"] == {decision["decision_id"]: decision["decision"]}
    rejected_target, accepted_target = target_requests
    assert set(rejected_target["data"]["candidate_sections"]) == {referenced_section, affected_section}
    assert set(rejected_target["data"]["context_sections"]) == {primary_section}
    assert "candidate_sections" in accepted_target["correction"]
    for task in (selected, corrected):
        assert set(task["data"]["evidence_options"]) == {affected_section}
        assert set(task["data"]["context_sections"]) == {primary_section, referenced_section}
    assert f"须与主证据同属 {affected_section}" in corrected["correction"]
    review = next(result for result in reviewed.scorecards[-1].reviews if result.reviewer == "technical")
    assert isinstance(review, IssueReviewResult)
    (issue,) = review.issues
    assert issue.target_section == affected_section
    assert [item.section_id for item in issue.evidence] == [affected_section]


def test_major_issue_dedup_requires_return_to_discussion(test_store, settings):
    def review(task, reply):
        if task["job"] != "core_review":
            return reply
        data = task["data"]
        first = data["decisions"][0]["decision_id"]
        ref = next(iter(data["proposal"]["sections"]["A.core_functions"][0]))
        return {"issues": [{"severity": "major", "description": "需要重新确定首版范围。", "suggested_fix": "提请复议",
                           "evidence_ids": [ref], "related_decisions": [first],
                           "change_request": {"source_ids": [first], "impact": "影响验收范围"}}]}

    state = reach(test_store, create_run(test_store, SIMPLE, "mock", settings), Stage.REVIEW_APPROVAL, EditedMock(review))
    assert "approve-review" not in actions(state) and "reject-review" not in actions(state)
    data, _ = artifact_document(test_store, state, need_latest(state, "review"))
    assert len(data["issues"]) == 1 and set(data["issues"][0]["reviewers"]) == {"product", "technical"}
    prior = need_latest(state, "proposal")
    decide(test_store, state, "return-discussion", "重新确定首版验收范围。", decision_id="DEC-001")
    assert prior.status == "stale"
    assert state.agenda_item is not None
    assert state.agenda_item.reopens == "DEC-001"
    state = advance(test_store, state)
    assert state.stage == Stage.PROPOSAL_APPROVAL, state.error
    assert {row.decision_id for row in state.meeting.active_decisions} == {"DEC-002", "DEC-003", "DEC-004"}


def test_core_patch_disambiguates_chapter_and_evidence_keys(test_store, settings):
    requests = []
    architecture, acceptance = "A.architecture", "A.acceptance"
    extra_architecture = " 模块之间通过已定义的数据接口交换记录。"
    extra_acceptance = "核对借用和归还后的记录状态。"

    def adapt(task, reply):
        data = task["data"]
        if task["job"] == "core_review" and data["reviewer"] == "technical":
            primary = next(iter(data["proposal"]["sections"][architecture]))
            return {"issues": [{"severity": "major", "description": "模块之间的数据接口需要说明",
                                "suggested_fix": "补充数据接口及对应验收", "evidence_ids": [primary],
                                "affected_sections": [acceptance]}]}
        if task["job"] != "core_proposal_patch":
            return reply

        requests.append(task)
        sections = data["sections"]
        evidence_id = next(iter(data["section_evidence"][architecture]))
        original = sections[architecture]
        explanation = "补充数据接口和验收。"
        if len(requests) == 1:
            return {"explanation": explanation, "replacements": {acceptance: extra_acceptance}}
        if len(requests) == 2:
            return {"explanation": explanation,
                    "replacements": {architecture: original + extra_architecture, evidence_id: original + " 其他修改。"}}
        return {"explanation": explanation, "replacements": {architecture: original + extra_architecture},
                "sections": {acceptance: [*sections[acceptance], extra_acceptance]}}

    state = reach(test_store, create_run(test_store, SIMPLE, "mock", settings), Stage.PROPOSAL_APPROVAL)
    previous = state.proposals[-1].options[0]
    decide(test_store, state, "approve-proposal")
    revised = advance(test_store, state, EditedMock(adapt))
    assert revised.stage == Stage.PROPOSAL_APPROVAL
    assert [proposal.version for proposal in revised.proposals] == [1, 2]
    assert len(requests) == 3
    data = requests[0]["data"]
    assert {architecture, acceptance} <= set(data["editable_section_ids"])
    evidence_id = next(iter(data["section_evidence"][architecture]))
    assert data["replaceable_evidence"][evidence_id] == architecture
    acceptance_ref = next(iter(data["section_evidence"][acceptance][0]))
    assert data["replaceable_evidence"][acceptance_ref] == acceptance
    assert acceptance_ref in requests[1]["correction"] and "sections" in requests[1]["correction"]
    assert f"同一条正文 {evidence_id}" in requests[2]["correction"]
    option = revised.proposals[-1].options[0]
    assert option.architecture == previous.architecture + extra_architecture
    assert option.acceptance == [*previous.acceptance, extra_acceptance]


def test_core_patch_unwraps_indexed_whole_sections(test_store, settings):
    requests = []
    functions, process, architecture, risks = "A.core_functions", "A.process", "A.architecture", "A.risks"
    new_function = "显示当前借用状态。"
    new_step = "归还后复核显示状态。"

    def adapt(task, reply):
        data = task["data"]
        if task["job"] == "core_review" and data["reviewer"] == "technical":
            primary = next(iter(data["proposal"]["sections"][functions][0]))
            return {"issues": [{"severity": "major", "description": "借还流程需要体现当前状态",
                                "suggested_fix": "补充状态及其检查步骤", "evidence_ids": [primary],
                                "affected_sections": [process, architecture, risks]}]}
        if task["job"] != "core_proposal_patch":
            return reply

        requests.append(task)
        indexed = data["section_evidence"]
        explanation = "补充状态流程。"
        if len(requests) == 1:
            ref = next(iter(indexed[functions][0]))
            return {"explanation": explanation, "sections": {functions: data["sections"][functions]},
                    "replacements": {ref: new_function}}
        if len(requests) == 2:
            return {"explanation": explanation, "sections": {functions: [{"note": new_function}]}}
        return {"explanation": explanation, "sections": {
            functions: [*indexed[functions], {"E999": new_function}],
            process: [*indexed[process], {"E998": new_step}],
            architecture: indexed[architecture],
            risks: indexed[risks],
        }}

    state = reach(test_store, create_run(test_store, SIMPLE, "mock", settings), Stage.PROPOSAL_APPROVAL)
    previous = state.proposals[-1].options[0]
    decide(test_store, state, "approve-proposal")
    revised = advance(test_store, state, EditedMock(adapt))
    assert revised.stage == Stage.PROPOSAL_APPROVAL and len(revised.proposals) == 2
    assert len(requests) == 3
    data = requests[0]["data"]
    assert data["sections"][functions] == previous.core_functions
    assert data["sections"][process] == previous.process
    assert next(iter(data["section_evidence"][functions][0].values())) == previous.core_functions[0]
    assert f"冲突章节 {functions}" in requests[1]["correction"]
    assert f"sections 中 {functions}.0 应为字符串" in requests[2]["correction"]
    option = revised.proposals[-1].options[0]
    assert option.core_functions == [*previous.core_functions, new_function]
    assert option.process == [*previous.process, new_step]
    assert option.architecture == previous.architecture and option.risks == previous.risks


def test_core_patch_only_appends_text_to_text_sections(test_store, settings):
    requests = []
    risks, cost, acceptance, architecture = "A.risks", "A.cost_estimate", "A.acceptance", "A.architecture"
    new_risk = {"description": "借用记录可能被重复提交。", "mitigation": "按借用编号识别重复请求。"}
    acceptance_note = "重复提交时检查记录条数。"
    architecture_note = "记录服务使用借用编号判断重复请求。"

    def adapt(task, reply):
        data = task["data"]
        if task["job"] == "core_review" and data["reviewer"] == "technical":
            primary = next(iter(data["proposal"]["sections"][risks][0]["description"]))
            return {"issues": [{"severity": "major", "description": "重复请求的风险需要处理",
                                "suggested_fix": "补充风险、架构与验收措施", "evidence_ids": [primary],
                                "affected_sections": [cost, acceptance, architecture]}]}
        if task["job"] != "core_proposal_patch":
            return reply

        requests.append(task)
        explanation = "补充风险和验证。"
        if len(requests) <= 2:
            section = risks if len(requests) == 1 else cost
            return {"explanation": explanation, "additions": [{"section_id": section, "text": acceptance_note}]}
        return {
            "explanation": explanation,
            "sections": {risks: [*data["sections"][risks], new_risk]},
            "additions": [{"section_id": acceptance, "text": acceptance_note},
                          {"section_id": architecture, "text": architecture_note}],
        }

    state = reach(test_store, create_run(test_store, SIMPLE, "mock", settings), Stage.PROPOSAL_APPROVAL)
    previous = state.proposals[-1].options[0]
    decide(test_store, state, "approve-proposal")
    revised = advance(test_store, state, EditedMock(adapt))
    assert revised.stage == Stage.PROPOSAL_APPROVAL and len(revised.proposals) == 2
    assert len(requests) == 3
    data = requests[0]["data"]
    assert {risks, cost, acceptance, architecture} <= set(data["editable_section_ids"])
    assert {acceptance, architecture} <= set(data["appendable_sections"])
    assert not {risks, cost}.intersection(data["appendable_sections"])
    assert f"{risks} 是结构化章节" in requests[1]["correction"]
    assert f"{cost} 是结构化章节" in requests[2]["correction"]
    correction = requests[2]["correction"]
    assert "本轮可追加文本的章节为" in correction and acceptance in correction and architecture in correction
    option = revised.proposals[-1].options[0]
    assert len(option.risks) == len(previous.risks) + 1 and option.risks[-1].model_dump() == new_risk
    assert option.risks[:-1] == previous.risks and option.cost_estimate == previous.cost_estimate
    assert option.acceptance == [*previous.acceptance, acceptance_note]
    assert option.architecture == previous.architecture + "\n" + architecture_note


def test_core_patch_repairs_quotes_using_revised_section_evidence(test_store, settings):
    patch_requests, evidence_requests = [], []
    functions, acceptance = "A.core_functions", "A.acceptance"
    suffix = " 适用于已确认的流程。"

    def select(rows, key_name, sections):
        found = {}
        for row in rows:
            originals = {text + suffix for text in row["implementation"].splitlines()}
            found.setdefault(row[key_name], []).extend(
                key for item in sections[row["section_id"]] for key, quote in item.items() if quote in originals
            )
        return found

    def adapt(task, reply):
        data = task["data"]
        if task["job"] == "core_review" and data["reviewer"] == "technical":
            primary = next(iter(data["proposal"]["sections"][functions][0]))
            return {"issues": [{"severity": "major", "description": "需要明确功能和验收的适用范围",
                                "suggested_fix": "给出适用流程", "evidence_ids": [primary],
                                "affected_sections": [acceptance]}]}
        if task["job"] == "core_proposal_patch":
            patch_requests.append(data)
            return {"explanation": "明确功能和验收的适用范围。",
                    "sections": {section: [line + suffix for line in data["sections"][section]]
                                 for section in (functions, acceptance)}}
        if task["job"] == "core_proposal_evidence":
            evidence_requests.append(task)
            sections = data["section_evidence"]
            if len(evidence_requests) == 1:
                return {"decision_evidence": {data["decision_links"][0]["decision_id"]: ["E001"]}}
            if len(evidence_requests) == 2:
                wrong = next(iter(sections[acceptance][0]))
                return {"decision_evidence": {data["decision_links"][0]["decision_id"]: [wrong]}}
            return {"decision_evidence": select(data["decision_links"], "decision_id", sections),
                    "source_evidence": select(data["source_links"], "source_id", sections)}
        return reply

    state = reach(test_store, create_run(test_store, SIMPLE, "mock", settings), Stage.PROPOSAL_APPROVAL)
    original = state.proposals[-1]
    decide(test_store, state, "approve-proposal")
    revised = advance(test_store, state, EditedMock(adapt))
    assert revised.stage == Stage.PROPOSAL_APPROVAL and len(revised.proposals) == 2
    assert len(patch_requests) == 1 and len(evidence_requests) == 3
    assert patch_requests[0]["decision_links"] and patch_requests[0]["source_links"]
    assert "section_evidence" in evidence_requests[1]["correction"]
    assert f"→ {functions}" in evidence_requests[2]["correction"]
    updated = revised.proposals[-1]
    assert updated.options[0].core_functions == [line + suffix for line in original.options[0].core_functions]
    assert updated.options[0].acceptance == [line + suffix for line in original.options[0].acceptance]
    assert len(updated.decision_links) == len(original.decision_links)
    assert len(updated.source_links) == len(original.source_links)
    for link in [*updated.decision_links, *updated.source_links]:
        if link.section_id in {functions, acceptance}:
            assert link.implementation.endswith(suffix)


def test_automatic_rework_limit_keeps_blocker_open(test_store, settings):
    def adapt(task, reply):
        if task["job"] == "core_review" and task["data"]["reviewer"] == "technical" and task["data"]["recheck"]:
            return {"issues": [], "issue_checks": dict.fromkeys(task["data"]["recheck"], "open")}
        if task["job"] == "core_proposal_patch" and not reply["replacements"]:
            mitigation = task["data"]["section_evidence"]["A.risks"][-1]["mitigation"]
            key, value = next(iter(mitigation.items()))
            return reply | {"replacements": {key: value + " 验收时复查通知记录。"}}
        return reply

    state = reach(test_store, create_run(test_store, COURSE, "mock", settings), Stage.REVIEW_APPROVAL, EditedMock(adapt))
    assert state.review_revisions == 2 and len(state.proposals) == 3
    assert state.loop_usage.stalled == 2 and "无有效进展" in (state.loop_usage.stop_reason or "")
    assert state.issue_ledger[0].attempts == 2 and state.issue_ledger[0].status == "blocked"
    decide(test_store, state, "reject-review", "人工要求重新评审")
    restored = test_store.load(state.run_id)
    assert restored.review_revisions == 2 and restored.loop_usage.human == {"review": 1}
    assert restored.loop_usage.reopens[-1]["decision_id"] == restored.human_decisions[-1].decision_id
    assert restored.loop_usage.reopens[-1]["after"] == 0
    with pytest.raises(ValueError, match="重开预算"):
        respond(test_store, restored, "reject-review", "测试", "再次申请")
    assert state.scorecards[-1].verdict == "rejected" and "approve-review" not in actions(state)


def test_core_recheck_keeps_unverified_issues_open(test_store, settings):
    settings.workflow.max_review_revisions = 1
    acceptance, architecture = "A.acceptance", "A.architecture"
    resolved_id, unchanged_id, omitted_id = (f"REV-001-technical-{number:02}" for number in range(1, 4))
    requests = []

    def edit(task, reply):
        data = task["data"]
        if task["job"] == "core_proposal_patch":
            return {"additions": [{"section_id": acceptance, "text": "验收时核对查询结果所对应的借用记录。"}],
                    "explanation": "补充借用记录查询的验收依据。"}
        if task["job"] != "core_review" or data["reviewer"] != "technical":
            return reply
        if data["recheck"]:
            requests.append(data)
            return {"issues": [], "issue_checks": {
                resolved_id: "resolved", unchanged_id: "resolved", "REV-999-technical-01": "resolved",
            }}

        sections = data["proposal"]["sections"]
        acceptance_id = next(iter(sections[acceptance][0]))
        architecture_id = next(iter(sections[architecture]))
        return {"issues": [
            {"severity": "major", "description": "查询验收缺少可核对的借用记录。",
             "suggested_fix": "补充查询验收依据。", "evidence_ids": [acceptance_id],
             "affected_sections": [architecture]},
            {"severity": "minor", "description": "架构缺少数据存储失效的处理说明。",
             "suggested_fix": "说明存储异常时的处理。", "evidence_ids": [architecture_id]},
            {"severity": "major", "description": "验收缺少归还操作后的复核。",
             "suggested_fix": "补充归还操作验收。", "evidence_ids": [acceptance_id]},
        ]}

    state = reach(test_store, create_run(test_store, SIMPLE, "mock", settings), Stage.PROPOSAL_APPROVAL)
    decide(test_store, state, "approve-proposal")
    revised = advance(test_store, state, EditedMock(edit))
    assert revised.stage == Stage.PROPOSAL_APPROVAL
    assert architecture in revised.proposals[-1].revised_sections
    decide(test_store, revised, "approve-proposal")

    reviewed = advance(test_store, revised, EditedMock(edit))
    assert reviewed.stage == Stage.REVIEW_APPROVAL
    request, = requests
    assert architecture in request["scope"] and request["changed_sections"] == [acceptance]
    assert set(request["resolvable_issue_ids"]) == {resolved_id, omitted_id}
    scorecard = reviewed.scorecards[-1]
    technical = next(review for review in scorecard.reviews if review.reviewer == "technical")
    assert isinstance(technical, IssueReviewResult)
    assert {issue.issue_id: issue.status for issue in technical.issues} == {
        resolved_id: "resolved", unchanged_id: "open", omitted_id: "open",
    }
    assert not scorecard.passed and "approve-review" not in actions(reviewed)


def test_proposal_binds_original_evidence_and_drops_unknown_reviews(test_store, settings):
    link_requests = []
    criteria_id = "IDEA-001/success_criteria/1"
    architecture = "小组记录按组隔离。\n借还业务检查所属小组后写入记录。"
    acceptance = "按姓名查询时只显示该成员当前未归还的物品。"
    response = {"review_id": "CORRECTION-001", "section_ids": ["OPT-A.architecture"], "change": "修正引用。"}

    def edit(task, reply):
        if task["job"] == "core_proposal":
            reply["option"].update(option_id="OPT-A", architecture=architecture)
            reply["option"]["acceptance"].append(acceptance)
            return reply | {"review_responses": [response]}
        if task["job"] != "core_proposal_links":
            return reply
        link_requests.append(task)
        if len(link_requests) == 1:
            reply["source_evidence"][criteria_id] = ["改写后的验收说明"]
            return reply
        if len(link_requests) == 2:
            raise TimeoutError
        data = task["data"]
        assert not data["review_ids"]
        evidence = data["section_evidence"]
        architecture_id, = (key for key, item in evidence.items() if item["section_id"] == "OPT-A.architecture")
        acceptance_id, = (key for key, item in evidence.items() if item["quote"] == acceptance)
        reply["decision_evidence"]["DEC-004"] = [architecture_id]
        reply["source_evidence"][criteria_id] = [acceptance_id]
        reply["review_responses"].append(response)
        return reply

    state = create_run(test_store, COMPLEX, "mock", settings)
    approved = advance(test_store, state, EditedMock(edit))
    assert approved.stage == Stage.PROPOSAL_APPROVAL
    proposal, = approved.proposals
    assert proposal.recommended_option_id == "OPT-A"
    assert not proposal.review_responses and approved.core_proposal_draft is None
    decision, = (row for row in proposal.decision_links if row.decision_id == "DEC-004")
    assert (decision.section_id, decision.implementation) == ("OPT-A.architecture", architecture)
    source, = (row for row in proposal.source_links if row.source_id == criteria_id)
    assert (source.section_id, source.implementation) == ("OPT-A.acceptance", acceptance)
    assert "须使用 section_evidence 中的证据编号" in link_requests[1]["correction"]
    assert link_requests[2]["correction"] == link_requests[1]["correction"]
    calls = [row["data"] for row in test_store.events(state.run_id, kind="model_call")]
    assert [(call["job"], call["outcome"]) for call in calls if call["job"].startswith("core_proposal")] == [
        ("core_proposal", "ok"),
        ("core_proposal_links", "invalid"),
        ("core_proposal_links", "api_error"),
        ("core_proposal_links", "ok"),
    ]


def test_proposal_resumes_linking_after_exhausting_timeouts(test_store, settings):
    def edit(task, reply):
        if task["job"] == "core_proposal_links":
            raise TimeoutError
        return reply

    state = create_run(test_store, COMPLEX, "mock", settings)
    failed = advance(test_store, state, EditedMock(edit))
    assert failed.stage == Stage.FAILED and failed.failed_stage == Stage.SOLUTION_GENERATION
    assert failed.recoverable and not failed.proposals
    assert failed.core_proposal_draft == test_store.load(state.run_id).core_proposal_draft
    assert failed.core_proposal_draft is not None
    assert "core_proposal_links" in (failed.error or "")

    retry_failed(test_store, failed, model_timeout=180)
    resumed = advance(test_store, failed)
    assert resumed.stage == Stage.PROPOSAL_APPROVAL
    assert resumed.configuration["model"]["timeout_seconds"] == 180
    assert len(resumed.proposals) == 1 and resumed.core_proposal_draft is None
    calls = [row["data"] for row in test_store.events(state.run_id, kind="model_call")]
    assert [call["job"] for call in calls].count("core_proposal") == 1
    assert [call["outcome"] for call in calls if call["job"] == "core_proposal_links"] == [
        "api_error", "api_error", "api_error", "ok",
    ]


def test_proposal_linking_rejects_invalid_issue_section(test_store, settings):
    settings.model.retries = 0
    link_requests = []

    def edit(task, reply):
        if task["job"] == "core_idea":
            return reply | {"pending_items": [{"field": "success_criteria", "summary": "需要确认验收账号"}]}
        if task["job"] == "core_proposal_links":
            link_requests.append(task)
            if len(link_requests) == 1:
                reply["issue_plans"][0]["section_id"] = task["data"]["option_id"]
        return reply

    state = create_run(test_store, COMPLEX, "mock", settings)
    failed = advance(test_store, state, EditedMock(edit))
    assert failed.stage == Stage.FAILED and not failed.proposals
    assert failed.core_proposal_draft is None
    assert "issue_plans.0.section_id" in (failed.error or "")
    assert {"IDEA-001/goals/1", "IDEA-001/constraints/1"} <= set(link_requests[0]["data"]["required_source_ids"])

    retry_failed(test_store, failed)
    approved = advance(test_store, failed, EditedMock(edit))
    assert approved.stage == Stage.PROPOSAL_APPROVAL
    proposal, = approved.proposals
    assert set(plan.section_id for plan in proposal.issue_plans) <= proposal.sections().keys()
    calls = [row["data"] for row in test_store.events(state.run_id, kind="model_call")]
    assert [call["job"] for call in calls].count("core_proposal") == 2


def test_proposal_rebuild_requires_real_remediation_responses(test_store, settings):
    settings.review.partial_revision = False
    state = reach(test_store, create_run(test_store, COURSE, "mock", settings), Stage.PROPOSAL_APPROVAL)
    decide(test_store, state, "approve-proposal")
    reviewed = advance(test_store, state)
    assert reviewed.stage == Stage.REVIEW_APPROVAL
    decide(test_store, reviewed, "reject-review")
    link_requests = []
    recommendation = "保留本地存储，并验证清空数据时会取消计划通知。"

    def edit(task, reply):
        if task["job"] == "core_proposal":
            return reply | {"recommendation_reason": recommendation}
        if task["job"] != "core_proposal_links":
            return reply
        link_requests.append(task)
        real, = reply["review_responses"]
        assert real["review_id"] in task["data"]["review_ids"]
        assert task["data"]["document_sections"]["recommendation_reason"] == recommendation
        unknown = real | {"review_id": "CORRECTION-001"}
        reply["review_responses"] = [unknown] if len(link_requests) == 1 else [real, unknown]
        return reply

    rebuilt = advance(test_store, reviewed, EditedMock(edit))
    assert rebuilt.stage == Stage.PROPOSAL_APPROVAL and len(rebuilt.proposals) == 2
    assert "遗漏历次必需整改" in link_requests[1]["correction"]
    expected = {row.review_id for row in rebuilt.scorecards[-1].remediation}
    assert {row.review_id for row in rebuilt.proposals[-1].review_responses} == expected


def test_review_response_context_inherits_prior_and_requests_only_new():
    from types import SimpleNamespace

    from idea2req.core import merge_review_responses, review_response_context

    prior = SimpleNamespace(review_responses=[
        SimpleNamespace(review_id="RV-001", section_ids=["A.process"], change="旧整改"),
    ])
    remediation = {
        "RV-001": {"review_id": "RV-001"},
        "RV-002": {"review_id": "RV-002"},
        "RV-003": {"review_id": "RV-003"},
    }
    inherited, pending, new_remediation = review_response_context(prior, remediation, set(remediation))
    assert [row.review_id for row in inherited] == ["RV-001"]
    assert pending == {"RV-002", "RV-003"}
    assert {row["review_id"] for row in new_remediation} == {"RV-002", "RV-003"}

    replies = [
        SimpleNamespace(review_id="RV-001", section_ids=["A.process"], change="重复提交"),
        SimpleNamespace(review_id="RV-002", section_ids=["A.acceptance"], change="新增整改"),
        SimpleNamespace(review_id="RV-UNKNOWN", section_ids=["A.acceptance"], change="未知"),
    ]
    merged = {row.review_id: row for row in merge_review_responses(inherited, replies, pending)}
    assert set(merged) == {"RV-001", "RV-002"}
    assert merged["RV-001"].change == "旧整改"
    assert merged["RV-002"].change == "新增整改"


def test_requirements_reference_resolved_reviews_without_archived_text(test_store, settings):
    state = reach(test_store, create_run(test_store, SIMPLE, "mock", settings), Stage.REVIEW_APPROVAL)
    artifact = require_current(state, "review", approved=False)
    review = next(row for row in state.scorecards[-1].reviews if row.reviewer == "product")
    assert isinstance(review, IssueReviewResult)
    archive = ReviewEvidence(section_id="A.core_functions", quote="已归档的旧版证据。" * 3600)
    issues = [ReviewIssue(issue_id=f"REV-001-product-{index:02}", target_section="A.core_functions",
                          description=f"历史意见 {index}", suggested_fix="按已确认的方案落实。", severity="suggestion",
                          status="resolved", evidence=[archive], affected_sections=["A.acceptance", "OLD.technology"])
              for index in range(101, 119)]
    assert len(archive.quote) * len(issues) > settings.workflow.max_context_chars
    review.issues.extend(issues)
    artifact.digest = content_digest(state, artifact)
    artifact.source_revision = state.revision + 1
    test_store.save(state, "test_archived_review_history")
    decide(test_store, state, "approve-review")

    requests = []

    def inspect(task, reply):
        if task["job"] in {"core_srs_body", "core_srs_items"}:
            requests.append(task["data"])
        return reply

    generated = advance(test_store, state, EditedMock(inspect))
    assert generated.stage == Stage.HUMAN_APPROVAL and not generated.specs[-1].validation_errors
    assert len(requests) == 3
    expected = {issue.issue_id: ["A.acceptance", "A.core_functions"] for issue in issues}
    for data in requests:
        assert data["resolved_issues"] == expected
        assert data["proposal"] == state.proposals[-1].sections(mode="json")
    assert require_current(generated, "review").digest == artifact.digest


def test_model_timeout_restarts_only_missing_requirements_batch(test_store, settings):
    settings.model.retries = 0
    settings.model.timeout_seconds = .1

    class Slow(MockModelClient):
        async def answer(self, task):
            if task["job"] == "core_srs_items" and task["data"]["kind"] == "NFR":
                await asyncio.sleep(.3)
            return await super().answer(task)

    state = reach(test_store, create_run(test_store, SIMPLE, "mock", settings), Stage.REVIEW_APPROVAL)
    decide(test_store, state, "approve-review")
    failed = advance(test_store, state, Slow())
    assert failed.stage == Stage.FAILED and "Timeout" in (failed.error or "")
    assert failed.requirements_work is not None
    assert list(failed.requirements_work.core_batches) == ["FR"] and failed.requirements_work.core_body
    restarted = StateStore(test_store.path)
    with restarted.claim(failed.run_id), pytest.raises(ConcurrentUpdate):
        advance(restarted, failed)
    retry_failed(restarted, failed, model_timeout=2)
    state = advance(restarted, failed)
    assert state.stage == Stage.HUMAN_APPROVAL
    counts = Counter(row["data"]["job"] for row in restarted.events(state.run_id, kind="model_call"))
    assert counts["core_srs_body"] == 1 and counts["core_srs_items"] == 3


@pytest.mark.parametrize("malformed", ["bad json", {"requirements": []}, {"requirements": [{"kind": "FR"}]}])
def test_schema_repair_with_boundary_feedback(test_store, settings, malformed):
    attempts = []

    def edit(task, reply):
        if task["job"] == "core_srs_items" and task["data"]["kind"] == "FR":
            attempts.append(task.get("correction"))
            return malformed if len(attempts) == 1 else reply
        return reply

    state = reach(test_store, create_run(test_store, SIMPLE, "mock", settings), Stage.HUMAN_APPROVAL, EditedMock(edit))
    assert state.metrics.invalid_outputs == 1 and attempts[0] is None and attempts[1]


def test_core_srs_recovers_truncated_typed_batch_and_resumes_saved_items(test_store, settings):
    settings.model.retries = 1
    jobs, requests, plan_requests, planned_rows, formats = [], [], [], [], []
    scopes = ["登记借用", "确认归还"]

    class Interrupted(MockModelClient):
        def __init__(self, fail):
            super().__init__()
            self.fail = fail

        async def create(self, messages, **kwargs):
            task = json.loads(messages[-1].content)
            job, data = task["job"], task["data"]
            jobs.append(job)
            if job == "core_srs_items":
                schema = json.loads(messages[0].content.rsplit("\n", 1)[-1])
                item_ref = schema["properties"]["requirements"]["items"]["$ref"]
                definition = schema["$defs"][item_ref.rsplit("/", 1)[-1]]
                assert not {"kind", "source_ids", "solution_sections"} & definition["properties"].keys()
                assert "link_ids" in definition["required"]
                if data["kind"] == "FR":
                    assert "boundaries" in definition["required"] and "category" not in definition["properties"]
                else:
                    assert "category" in definition["required"] and "module" not in definition["properties"]
                requests.append(task)
            if job == "core_srs_plan":
                schema = json.loads(messages[0].content.rsplit("\n", 1)[-1])
                item_ref = schema["properties"]["items"]["items"]["$ref"]
                assert schema["$defs"][item_ref.rsplit("/", 1)[-1]]["properties"].keys() == {"name", "intent", "link_ids"}
                plan_requests.append(task)
            if job == "core_srs_item":
                name = data["item"]["name"]
                formats.append((name, task.get("response_format")))
                if self.fail and name == scopes[1]:
                    raise ConnectionError("test interruption after the first valid item")
                if "response_format" not in task:
                    schema = json.loads(messages[0].content.rsplit("\n", 1)[-1])
                    assert not {"kind", "name", "link_ids", "source_ids", "solution_sections"} & schema["properties"].keys()

            result = await super().create(messages, **kwargs)
            if job == "core_srs_items" and data["kind"] == "FR":
                if len(requests) == 1:
                    assert isinstance(result.content, str)
                    rows = json.loads(result.content)
                    rows["requirements"][0]["link_ids"] = ["L999"]
                    return result.model_copy(update={"content": json.dumps(rows)})
                return result.model_copy(update={"finish_reason": "length", "content": '{"requirements":['})
            if job == "core_srs_plan":
                assert isinstance(result.content, str)
                rows = json.loads(result.content)
                if len(plan_requests) == 1:
                    rows["items"][0]["kind"] = "NFR"
                    return result.model_copy(update={"content": json.dumps(rows)})
                planned_rows.extend(rows["items"])
            if job == "core_srs_item" and data["item"]["name"] == scopes[0] and "response_format" not in task:
                assert isinstance(result.content, str)
                item = json.loads(result.content)
                del item["boundaries"]
                return result.model_copy(update={"content": json.dumps(item)})
            return result

    state = reach(test_store, create_run(test_store, SIMPLE, "mock", settings), Stage.REVIEW_APPROVAL)
    decide(test_store, state, "approve-review")
    failed = advance(test_store, state, Interrupted(fail=True))
    assert failed.stage == Stage.FAILED and failed.failed_stage == Stage.REQUIREMENTS_GENERATION
    assert failed.requirements_work is not None
    assert failed.requirements_work.core_body and failed.recoverable
    assert [item.name for item in failed.requirements_work.core_plans["FR"]] == scopes
    first, = failed.requirements_work.core_batches["FR"]
    assert first.name == scopes[0] and getattr(first, "boundaries", None)
    assert "link_options" in requests[1]["correction"] and "L999" in requests[1]["correction"]
    assert len(plan_requests) == 2 and "items.0.kind (extra_forbidden)" in plan_requests[1]["correction"]
    approved = plan_requests[1]["data"]["link_options"]
    selected = [approved[key] for key in planned_rows[0]["link_ids"]]
    assert first.kind == "FR"
    assert first.source_ids == list(dict.fromkeys(link["source_id"] for link in selected))
    assert first.solution_sections == list(dict.fromkeys(link["section_id"] for link in selected))
    assert formats[:2] == [(scopes[0], None), (scopes[0], "fields")]

    before_resume = len(jobs)
    retry_failed(test_store, failed)
    resumed = advance(test_store, failed, Interrupted(fail=False))
    assert resumed.stage == Stage.HUMAN_APPROVAL and resumed.requirements_work is None
    assert jobs[before_resume:] == ["core_srs_item", "core_srs_items"]
    assert [task["data"]["kind"] for task in requests] == ["FR", "FR", "NFR"]
    assert [row.details for row in resumed.specs[-1].requirements if row.details.name == first.name] == [first]
    assert not resumed.specs[-1].validation_errors


def test_invalid_design_references_and_illegal_move(test_store, settings):
    # This fixture validates the v1 DesignDraft editing contract.
    settings.workflow.spec_schema_version = 1
    state = reach(test_store, create_run(test_store, SIMPLE, "mock", settings), Stage.DESIGN_APPROVAL)
    raw = editable("design", artifact_document(test_store, state, need_latest(state, "design"))[0])
    assert raw is not None
    raw["modules"][0]["requirement_ids"] = ["FR-999"]
    with pytest.raises(ValueError, match="未知需求"):
        check_design_draft(DesignDraft.model_validate(raw), state.specs[-1])
    with pytest.raises(ValueError):
        move(state, Stage.INITIALIZED)


@pytest.mark.parametrize("reason", ["由独立验收流程核对。", None])
def test_design_resumes_saved_modules_and_checks_exemptions_by_frozen_id(test_store, settings, reason):
    # This regression specifically interrupts core_design_plan and its v1 sections.
    settings.workflow.spec_schema_version = 1
    settings.model.retries = 1
    state = reach(test_store, create_run(test_store, SIMPLE, "mock", settings), Stage.HUMAN_APPROVAL)
    exempt_id = next(row.requirement_id for row in state.specs[-1].requirements
                     if row.details.kind == "NFR" and row.details.priority != "P0")
    decide(test_store, state, "approve")
    plans, exemptions, modules, chapters = [], [], [], []

    class Interrupted(MockModelClient):
        def __init__(self, fail):
            super().__init__()
            self.fail = fail

        async def create(self, messages, **kwargs):
            task = json.loads(messages[-1].content)
            job, data = task["job"], task["data"]
            if job == "core_design_section":
                chapters.append(data["section"])
                if self.fail and data["section"] == "logic":
                    raise ConnectionError("test interruption after the first chapter")

            result = await super().create(messages, **kwargs)
            if job == "core_design_plan":
                plans.append(task)
                assert isinstance(result.content, str)
                plan = json.loads(result.content)
                plan["section_ids"] = ["api"]
                if len(plans) == 1:
                    plan["exemptions"] = {"availability": "旧格式"}
                if len(plans) == 2:
                    assert exempt_id in data["exemption_candidates"]
                    plan["modules"] = [module for module in plan["modules"] if exempt_id not in module["requirement_ids"]]
                if len(plans) > 2:
                    assert exempt_id not in data["exemption_candidates"]
                return result.model_copy(update={"content": json.dumps(plan)})
            if job == "core_design_exemption":
                exemptions.append(data["requirement"]["requirement_id"])
                return result.model_copy(update={"content": json.dumps({"reason": reason})})
            if job == "core_design_module":
                modules.append((data["module"]["key"], task.get("response_format")))
                if len(modules) == 1:
                    return result.model_copy(update={"finish_reason": "length", "content": '{"responsibilities":['})
            return result

    failed = advance(test_store, state, Interrupted(fail=True))
    assert failed.stage == Stage.FAILED and failed.failed_stage == Stage.DESIGN_GENERATION and failed.recoverable
    assert not failed.designs and require_current(failed, "requirements").version == 1
    assert "exemptions (extra_forbidden)" in plans[1]["correction"]
    assert len(plans) == (2 if reason else 3) and exemptions == [exempt_id]
    assert modules[0][0] == modules[1][0] and modules[1][1] == "fields"
    work = failed.design_work
    assert work is not None
    assert work.plan is not None
    assert set(work.modules) == {module.key for module in work.plan.modules}
    assert set(work.sections) == {"process"}
    assert work.exemption_decisions[exempt_id].reason == reason

    counts = len(plans), len(exemptions), len(modules)
    before_resume = len(chapters)
    store = StateStore(test_store.path)
    retry_failed(store, store.load(failed.run_id))
    resumed = advance(store, failed, Interrupted(fail=False))
    assert resumed.stage == Stage.DESIGN_APPROVAL and resumed.design_work is None
    assert (len(plans), len(exemptions), len(modules)) == counts
    assert chapters[before_resume:] == ["logic", "errors", "testing", "api"]
    design = resumed.designs[-1]
    assert design.sections["process"] == work.sections["process"]
    assert design.exemptions == ({exempt_id: reason} if reason else {})
    assert bool(design.traceability[exempt_id]) == (reason is None)
    assert not need_latest(resumed, "design").validation_result


def test_a_coverage_gap_retries_fr_and_keeps_body_and_nfr(test_store, settings):
    counts = Counter()

    def remove_decision_once(task, reply):
        if task["job"] == "core_srs_body":
            counts["body"] += 1
        if task["job"] == "core_srs_items":
            kind = task["data"]["kind"]
            counts[kind] += 1
            if kind == "FR" and counts[kind] == 1:
                links = task["data"]["link_options"]
                key = next(key for key, link in links.items() if link["source_id"].startswith("IDEA-"))
                for item in reply["requirements"]:
                    item["link_ids"] = [key]
        return reply

    state = reach(test_store, create_run(test_store, SIMPLE, "mock", settings), Stage.HUMAN_APPROVAL,
                  EditedMock(remove_decision_once))
    assert state.specs[0].status == "invalid" and state.specs[-1].status == "draft"
    repaired = [row for row in state.issue_ledger if row.stage == "requirements"]
    assert repaired and all(row.status == "closed" and row.closure_evidence for row in repaired)
    assert state.spec_revisions == 1 and state.loop_usage.last_progress
    assert counts == {"body": 1, "FR": 2, "NFR": 1}


def test_rework_context_budget_and_resume(test_store, settings):
    from idea2req.reports import metrics

    state = reach(test_store, create_run(test_store, COURSE, "mock", settings), Stage.PROPOSAL_APPROVAL)
    decide(test_store, state, "approve-proposal")
    captured = []

    def inspect(task, reply):
        if task["job"] == "core_proposal_patch":
            captured.append(task["data"]["rework_context"])
        return reply

    state = advance(test_store, state, EditedMock(inspect))
    assert state.stage == Stage.PROPOSAL_APPROVAL and len(captured) == 1
    pack = captured[0]
    assert pack["raw_idea"] == state.raw_idea and pack["facts"] and pack["decisions"]
    assert pack["open_issues"][0]["attempts"] == 1 and pack["human_decisions"]
    assert pack["current"]["version"] == 1 and pack["budget"]["total_remaining"] == 5
    assert state.issue_ledger[0].status == "pending_verification"
    decide(test_store, state, "approve-proposal")
    state.configuration["workflow"]["max_context_chars"] = 4000
    test_store.save(state, "test_low_budget")
    calls = state.metrics.model_calls
    state = advance(test_store, state)
    assert state.stage == Stage.FAILED and state.recoverable and "返工上下文" in (state.error or "")
    assert state.metrics.model_calls == calls and state.review_revisions == 1
    retry_failed(test_store, state, max_context_chars=500000, max_output_tokens=24000)
    assert state.configuration["workflow"]["max_output_tokens"] == 24000
    state = advance(test_store, state)
    assert state.stage == Stage.REVIEW_APPROVAL and "approve-review" in actions(state)
    assert state.issue_ledger[0].closure_evidence and state.issue_ledger[0].closed_version == 2
    assert metrics(state)["loop_budget"]["total_remaining"] == 5


def test_rework_design_validation_and_human_reopen(test_store, settings, monkeypatch):
    from idea2req import core

    original = core.design_errors

    def validate(design, spec):
        return ["缺少接口说明"] if design.version == 1 else original(design, spec)

    monkeypatch.setattr(core, "design_errors", validate)
    state = reach(test_store, create_run(test_store, SIMPLE, "mock", settings), Stage.DESIGN_APPROVAL)
    assert len(state.designs) == 2 and state.loop_usage.automatic["design"] == 1
    assert state.issue_ledger[-1].status == "closed" and state.issue_ledger[-1].closed_version == 2
    decide(test_store, state, "reject-design", "补充恢复说明")
    state = advance(test_store, state)
    assert "reject-design" not in actions(state) and "approve-design" in actions(state)
    assert state.loop_usage.automatic["design"] == 1
    decide(test_store, state, "approve-design")
    assert state.issue_ledger[-1].human_override == state.human_decisions[-1].decision_id


def test_rework_semantic_verdict_alone_cannot_close_issue(test_store, settings):
    settings.workflow.requirements_semantic_review = True
    verdicts = iter([["未说明边界条件"], []])

    def review(task, reply):
        return {"errors": next(verdicts)} if task["job"] == "core_srs_check" else reply

    state = reach(test_store, create_run(test_store, SIMPLE, "mock", settings), Stage.HUMAN_APPROVAL,
                  EditedMock(review))
    assert "approve" not in actions(state)
    assert state.issue_ledger[-1].status == "blocked"
    assert state.specs[-1].validation_errors and state.spec_revisions == 1


def test_old_database_state_can_load_and_keep_legacy_semantics(test_store, settings):
    import sqlite3

    settings.workflow.mode = "legacy"
    state = create_run(test_store, COURSE, "mock", settings)
    raw = state.model_dump(mode="json", exclude_defaults=True)
    raw["configuration"]["workflow"].pop("mode")
    connection = sqlite3.connect(test_store.path)
    try:
        with connection:
            connection.execute("UPDATE runs SET state = ? WHERE run_id = ?", (json.dumps(raw), state.run_id))
    finally:
        connection.close()
    prior = StateStore(test_store.path).load(state.run_id)
    assert prior.artifacts == [] and prior.designs == []
    assert Settings.for_run(prior.configuration).workflow.mode == "legacy"


def test_v1_design_module_acceptance_is_aligned_to_frozen_srs(test_store, settings):
    settings.workflow.spec_schema_version = 1
    injected = []

    def adapt(task, result):
        if task["job"] == "core_design_module":
            test = task["data"]["requirements"][0]["tests"][0]
            injected.append((test["test_id"], test["criterion"]))
            result["acceptance"] = [
                *result["acceptance"],
                f"{test['test_id']}：模型改写的模块验收",
            ]
        return result

    state = reach(
        test_store,
        create_run(test_store, SIMPLE, "mock", settings),
        Stage.DESIGN_APPROVAL,
        EditedMock(adapt),
    )
    test_id, criterion = injected[0]
    module = next(
        module
        for module in state.designs[-1].modules
        if f"{test_id}（模块验收补充）：模型改写的模块验收" in module.acceptance
    )
    assert f"{test_id}：{criterion}" in module.acceptance
