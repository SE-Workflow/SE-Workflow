import asyncio
import json
from collections import Counter
from collections.abc import Callable
from typing import cast

import pytest
from pydantic import ValidationError

from idea2req.config import ROOT, Settings, load_settings
from idea2req.human import respond
from idea2req.idea import build_brief
from idea2req.mock import MockModelClient, TOPICS
from idea2req.model import ModelGateway
from idea2req.planning import mapping_validation_requests, split_mapping_batch
from idea2req.reports import export
from idea2req.schemas import (
    AgendaItem, IdeaDraft, IdeaField, IssuePlan, OpenIssue, Requirement, Stage, Topic, Utterance,
)
from idea2req.store import ConcurrentUpdate, StateStore
from idea2req.traceability import build_matrix, lookup
from idea2req.workflow import Workflow, create_run, retry_failed

EXAMPLE = (ROOT / "examples" / "course_idea.txt").read_text(encoding="utf-8")
RAW, SUPPLEMENT = EXAMPLE.split("\n\n", 1)


class EditedMock(MockModelClient):
    def __init__(self, change: Callable):
        super().__init__()
        self.change = change

    async def answer(self, task):
        return self.change(task, await super().answer(task))


@pytest.fixture
def store(tmp_path):
    return StateStore(tmp_path / "test.sqlite3")


@pytest.fixture
def settings():
    result = load_settings(ROOT / "config" / "settings.yaml")
    result.workflow.mode = "legacy"
    result.model.retries = 0
    result.model.retry_delay_seconds = 0
    return result


def advance(store, state, client=None, on_event=None):
    client = client or MockModelClient()

    async def run():
        workflow = Workflow(store, state, ModelGateway(client, Settings.model_validate(state.configuration).model),
                            on_event)
        return await workflow.run()

    return asyncio.run(run())


def start(store, settings, *, raw=EXAMPLE, client=None):
    return advance(store, create_run(store, raw, "mock", settings), client)


@pytest.fixture
def demo(store, settings):
    return start(store, settings)


def test_tc001_complete_idea_enters_discussion(store, settings):
    settings.workflow.max_agenda_messages = 1
    state = start(store, settings)
    assert state.brief is not None
    assert state.brief.completeness == 1.0
    assert len(state.meeting.agenda) == 8
    assert any(event["stage"] == Stage.DISCUSSION for event in store.events(state.run_id))


def test_tc002_missing_idea_pauses_and_user_can_clarify(store, settings):
    settings.workflow.max_agenda_messages = 1

    def invented_fact(task, reply):
        if task["job"] == "idea":
            reply["fields"].setdefault("success_criteria", [{"value": "使用率达到 99%", "quote": "大学生"}])
        return reply

    state = start(store, settings, raw=RAW, client=EditedMock(invented_fact))
    assert state.stage == Stage.WAITING_FOR_USER
    assert state.brief is not None
    assert "success_criteria" in state.brief.questions
    assert "success_criteria" not in state.brief.fields
    state = store.load(state.run_id)
    respond(store, state, "clarify", "测试操作者", SUPPLEMENT)
    advance(store, state)
    assert state.brief.completeness == 1
    assert state.stage == Stage.HUMAN_ESCALATION


def test_clarification_keeps_confirmed_fields_missing_from_new_extraction(store, settings):
    original = "我想做一个小学生四则运算题目生成器"
    supplement = "用于家庭练习"

    def extraction(task, reply):
        if task["job"] != "idea":
            return reply
        fields = {
            "title": [{"value": "小学生四则运算题目生成器", "quote": original}],
            "target_users": [{"value": "小学生", "quote": original}],
            "scope": [{"value": "四则运算题目生成", "quote": original}],
        }
        if not task["data"]["supplements"]:
            fields["goals"] = [{"value": "做一个小学生四则运算题目生成器", "quote": original}]
        else:
            assert "goals" in task["data"]["previous_fields"]
            fields["scenarios"] = [{"value": "家庭练习", "quote": supplement}]
        return {"fields": fields, "questions": {"goals": "这次要完成什么目标？"}}

    client = EditedMock(extraction)
    state = start(store, settings, raw=original, client=client)
    assert state.brief is not None
    assert state.stage == Stage.WAITING_FOR_USER and state.brief.completeness == 0.4
    prior_goal = state.brief.fields[IdeaField.GOALS]
    respond(store, state, "clarify", "测试操作者", supplement)
    state = advance(store, store.load(state.run_id), client)
    assert state.brief is not None
    assert state.stage == Stage.WAITING_FOR_USER and state.brief.completeness == 0.5
    assert state.brief.fields[IdeaField.GOALS] == prior_goal
    assert state.brief.fields[IdeaField.SCENARIOS][0].value == "家庭练习"
    assert "goals" not in state.brief.questions


def test_clarification_uses_a_new_grounded_value_for_an_existing_field():
    original = "工具只需离线运行"
    correction = "更改约束，工具需要联网运行"
    previous = build_brief(IdeaDraft.model_validate({
        "fields": {"constraints": [{"value": "离线运行", "quote": original}]},
    }), [original])
    revised = build_brief(IdeaDraft.model_validate({
        "fields": {"constraints": [{"value": "联网运行", "quote": correction}]},
        "corrections": [{"field": "constraints", "prior_value": "离线运行", "quote": correction}],
    }), [original, correction], previous=previous)
    assert revised.confirmed_constraints == ["联网运行"]


def test_opening_uses_empty_refs_and_later_invalid_refs_trigger_retry(store, settings):
    settings.model.retries = 1
    settings.workflow.max_agenda_messages = 3

    def invalid_refs(task, reply):
        if task["job"] != "discussion_turn":
            return reply
        data = task["data"]
        if data["phase"] == "open":
            assert data["allowed_ref_ids"] == []
            return reply | {"refs": [data["agenda"]["agenda_id"], data["brief"]["idea_id"]]}
        if task["role"] == "critic":
            assert data["allowed_ref_ids"] == ["UT-001-01-01", "UT-001-01-02"]
            if "correction" not in task:
                return reply | {"refs": [*reply["refs"], data["agenda"]["agenda_id"]]}
            assert "data.allowed_ref_ids" in task["correction"]
        return reply

    state = start(store, settings, client=EditedMock(invalid_refs))
    opening, proposal, challenge = state.meeting.transcript
    assert opening.phase == "open" and opening.refs == []
    assert challenge.refs == [proposal.utterance_id]
    attempts = [event["data"] for event in store.events(state.run_id, "model_call")
                if event["data"]["job"] == "discussion_turn"]
    assert [entry["outcome"] for entry in attempts] == ["ok", "ok", "invalid", "ok"]


def test_tc003_all_positions_and_basis_close_agenda(demo, store):
    item = demo.meeting.agenda[0]
    decision = demo.meeting.consensus[0]
    turns = [turn for turn in demo.meeting.transcript if turn.agenda_item == item.agenda_id]
    assert item.status == decision.decided_by == "consensus"
    assert {turn.speaker for turn in turns if turn.position == "accept"} == {
        "critic", "domain_expert", "proposer", "user_advocate",
    }
    assert decision.basis and set(decision.basis) <= {turn.utterance_id for turn in turns}
    assert len(store.events(demo.run_id, "team_snapshot")) == 9


@pytest.mark.parametrize("extra_basis", [None, ["AG-001", "IDEA-001", "UT-001-01-03"]])
def test_consensus_basis_uses_current_records_even_when_model_references_are_incomplete(store, settings, extra_basis):
    settings.workflow.max_agenda_messages = 6

    def assessment(task, reply):
        if task["job"] == "consensus" and task["data"]["agenda"]["agenda_id"] == "AG-001":
            data = task["data"]
            assert data["proposal_utterance_id"] == "UT-001-01-02"
            assert data["synthesis_utterance_id"] == "UT-001-01-06"
            assert data["position_utterance_ids"] == ["UT-001-01-02", "UT-001-01-03", "UT-001-01-04", "UT-001-01-05"]
            if extra_basis is None:
                reply.pop("basis")
            else:
                reply["basis"] = extra_basis
            reply["open_questions"] = [{"summary": "待确认附加目标", "decision_owner": "项目方", "refs": ["AG-001"]}]
        return reply

    state = start(store, settings, client=EditedMock(assessment))
    decision = state.meeting.consensus[0]
    assert decision.agenda_id == "AG-001"
    expected = ["UT-001-01-02", "UT-001-01-06"]
    if extra_basis:
        expected.append("UT-001-01-03")
    assert decision.basis == expected
    assert state.meeting.open_issues[0].source_ids == []
    assert state.metrics.invalid_outputs == 0


def test_explicit_objection_requires_revision_before_consensus_model_call(store, settings):
    settings.workflow.max_discussion_rounds = 1

    def object_to_goal(task, reply):
        if (task["job"] == "discussion_turn" and task["role"] == "domain_expert"
                and task["data"]["agenda"]["agenda_id"] == "AG-001"):
            return reply | {"stance": "object", "position": "block", "claim": "请先明确衡量口径。"}
        return reply

    state = start(store, settings, client=EditedMock(object_to_goal))
    assert state.stage == Stage.HUMAN_ESCALATION and not state.meeting.consensus
    assert "UT-001-01-04" in state.round_notes[-1]
    assert not any(call["data"]["job"] == "consensus" for call in store.events(state.run_id, "model_call"))
    event, = store.events(state.run_id, "consensus_requires_revision")
    assert event["data"]["utterance_ids"] == ["UT-001-01-04"]


def test_unverified_position_with_unknown_id_still_prevents_consensus(store, settings):
    settings.workflow.max_discussion_rounds = 1

    def unknown_position(task, reply):
        if task["job"] == "consensus":
            return reply | {"unverified_positions": ["AG-001"]}
        return reply

    state = start(store, settings, client=EditedMock(unknown_position))
    assert state.stage == Stage.HUMAN_ESCALATION and not state.meeting.consensus
    assert any("无法定位" in item for item in state.round_constraints)
    assert state.metrics.invalid_outputs == 0


def test_tc004_proposer_cannot_close_objection_without_original_speaker(store, settings):
    settings.workflow.max_discussion_rounds = 2

    def remove_confirmation(task, reply):
        if task["job"] == "discussion_turn" and task["role"] == "critic":
            reply.pop("confirmed_objections", None)
        return reply

    state = start(store, settings, client=EditedMock(remove_confirmation))
    assert state.stage == Stage.HUMAN_ESCALATION
    assert state.agenda_item is not None
    assert state.agenda_item.topic == Topic.RISKS
    assert state.agenda_item.rounds == 2
    assert not any(decision.agenda_id == state.agenda_item.agenda_id for decision in state.meeting.consensus)
    assert any("未解决意见" in note for note in state.round_notes)


@pytest.mark.parametrize("position", ["accept", "accept_with_change"])
def test_objection_confirmations_are_scoped_to_the_owner_and_accepting_position(store, settings, position):
    settings.workflow.max_discussion_rounds = 2
    critic_issue, expert_issue = "UT-007-01-03", "UT-007-01-04"

    def confirm_wrong_scope(task, reply):
        data, role = task["data"], task["role"]
        if task["job"] != "discussion_turn" or data["agenda"]["topic"] != Topic.RISKS:
            return reply
        if data["proposal_version"] == 1 and role == "domain_expert":
            return reply | {"stance": "object", "position": "block", "claim": "需要确认通知权限边界"}
        if data["proposal_version"] != 2:
            return reply
        if role == "proposer":
            assert data["respondable_objection_ids"] == [critic_issue, expert_issue]
            assert data["confirmable_objection_ids"] == []
            return reply | {"responses": reply["responses"] | {"AG-007": "无效引用"},
                            "confirmed_objections": [critic_issue, expert_issue]}
        if role == "critic":
            assert data["proposal_utterance_id"] == "UT-007-02-01"
            assert data["confirmable_objection_ids"] == [critic_issue]
            assert data["respondable_objection_ids"] == []
            result = reply | {"position": position, "confirmed_objections": [expert_issue, critic_issue, critic_issue],
                              "responses": {critic_issue: "评审者不能代替提案人修订"}}
            if position == "accept_with_change":
                result |= {"stance": "object", "proposed_change": "补充拒绝通知的复验步骤"}
            return result
        if role == "domain_expert":
            assert data["confirmable_objection_ids"] == [expert_issue]
            return reply | {"confirmed_objections": [expert_issue]}
        return reply

    state = start(store, settings, client=EditedMock(confirm_wrong_scope))
    turns = {turn.utterance_id: turn for turn in state.meeting.transcript if turn.agenda_item == "AG-007"}
    assert state.metrics.invalid_outputs == 0
    assert set(turns["UT-007-02-01"].responses) == {critic_issue, expert_issue}
    assert turns["UT-007-02-01"].confirmed_objections == []
    assert turns["UT-007-02-02"].responses == {}
    if position == "accept":
        assert state.stage == Stage.HUMAN_APPROVAL
        assert turns["UT-007-02-02"].confirmed_objections == [critic_issue]
        assert any(item.source_id == critic_issue and item.status == "addressed" for item in state.meeting.dissent)
    else:
        assert state.stage == Stage.HUMAN_ESCALATION
        assert turns["UT-007-02-02"].confirmed_objections == []
        assert state.resolved_objections == [expert_issue]
        assert any(critic_issue in note for note in state.round_notes)


def test_tc005_round_budget_escalates_and_deferral_keeps_issue(store, settings):
    settings.workflow.max_discussion_rounds = 1
    state = start(store, settings)
    assert state.stage == Stage.HUMAN_ESCALATION
    assert state.agenda_item is not None
    agenda_id = state.agenda_item.agenda_id
    assert state.agenda_item.stop_reason == "议题达到最大讨论轮数"
    respond(store, state, "defer", "测试操作者", "补做提醒实验后再决策")
    advance(store, store.load(state.run_id))
    state = store.load(state.run_id)
    assert state.stage == Stage.HUMAN_APPROVAL
    assert any(issue.agenda_id == agenda_id and issue.status == "deferred" for issue in state.specs[-1].open_issues)


def test_tc006_missing_decision_mapping_triggers_regeneration(store, settings):
    def remove_mapping(task, reply):
        if task["job"] == "solution_links" and task["data"]["proposal_version"] == 1:
            first = reply["decision_links"][0]["decision_id"]
            reply["decision_links"] = [item for item in reply["decision_links"]
                                       if item["decision_id"] != first]
        return reply

    state = start(store, settings, client=EditedMock(remove_mapping))
    assert state.stage == Stage.HUMAN_APPROVAL
    assert state.proposals[0].validation_errors
    assert not state.proposals[1].validation_errors
    assert state.scorecards[0].proposal_version == 2


@pytest.mark.parametrize("failed_job", ["solution_directions", "solution_option", "solution_links", "solution_issues"])
def test_solution_reuses_successful_steps_and_sends_issues_in_small_batches(store, settings, failed_job):
    state = create_run(store, EXAMPLE, "mock", settings)
    state.stage = Stage.SOLUTION_GENERATION
    state.brief = build_brief(IdeaDraft(fields={}), [EXAMPLE])
    state.meeting.agenda = [AgendaItem(agenda_id="AG-001", topic=Topic.GOALS, title="目标", question="范围如何确定？")]
    state.meeting.transcript = [Utterance(
        utterance_id="UT-001-01-01", agenda_item="AG-001", round=1, speaker="chair", role="主持人",
        stance="clarify", phase="open", claim="仅供回放的原始发言" * 3000,
        rationale="测试上下文裁剪", confidence=0.9, proposal_version=1,
    )]
    state.meeting.open_issues = [OpenIssue(
        issue_id=f"OI-{i:03}", agenda_id="AG-001", summary=f"第 {i} 项待决事项",
        status="open" if i % 2 else "deferred", source_ids=["UT-001-01-01"], decision_owner=f"负责人{i}",
    ) for i in range(1, 14)]
    store.save(state, "test_solution_ready")
    inputs = []

    def observe(task):
        job, data = task["job"], task["data"]
        ids = [issue["issue_id"] for issue in data.get("open_issues", [])]
        inputs.append((job, data.get("direction", {}).get("option_id")))
        assert "仅供回放的原始发言" not in json.dumps(data, ensure_ascii=False)
        if job in {"solution_advice", "solution_directions", "solution_option"}:
            assert len(data["meeting"]["open_issues"]) == 1
            assert data["meeting"]["open_issue_counts"]["AG-001"]["total"] == 13
        if job == "solution_issues":
            assert 1 <= len(ids) <= 6
        return ids

    def fail_one_step(task, reply):
        ids = observe(task)
        if task["job"] == failed_job:
            if failed_job == "solution_option" and task["data"]["direction"]["option_id"] == "A":
                return reply
            if failed_job != "solution_issues" or "OI-001" in ids:
                raise TimeoutError
        return reply

    advance(store, state, EditedMock(fail_one_step))
    saved = store.load(state.run_id)
    assert saved.stage == Stage.FAILED and saved.failed_stage == Stage.SOLUTION_GENERATION
    assert set(saved.solution_work.advice) == {"technical_expert", "business_expert"}
    if failed_job == "solution_issues":
        assert saved.solution_work.outline is not None
        already_planned = set(saved.solution_work.issue_plans)
        assert already_planned == {f"OI-{i:03}" for i in range(7, 13)}
    else:
        already_planned = set()
        assert saved.solution_work.outline is None
        if failed_job != "solution_directions":
            assert saved.solution_work.directions is not None
        if failed_job in {"solution_option", "solution_links"}:
            expected_options = {"A"} if failed_job == "solution_option" else {"A", "B"}
            assert set(saved.solution_work.options) == expected_options

    completed_options = set(saved.solution_work.options)

    class FinishedSolution(Exception):
        pass

    def stop_after_solution(kind, event):
        if kind == "transition" and event["to"] == Stage.SOLUTION_VALIDATION:
            raise FinishedSolution

    inputs.clear()
    retry_failed(store, saved, model_timeout=180)
    assert store.load(state.run_id).configuration["model"]["timeout_seconds"] == 180

    def recover(task, reply):
        assert not (set(observe(task)) & already_planned)
        return reply

    with pytest.raises(FinishedSolution):
        advance(store, saved, EditedMock(recover), on_event=stop_after_solution)
    resumed = store.load(state.run_id)
    jobs = [job for job, _ in inputs]
    assert "solution_advice" not in jobs
    assert ("solution_directions" in jobs) == (failed_job == "solution_directions")
    assert ("solution_links" in jobs) == (failed_job != "solution_issues")
    attempted_options = {option_id for job, option_id in inputs if job == "solution_option"}
    assert attempted_options == ({"A", "B"} - completed_options if failed_job != "solution_issues" else set())
    assert resumed.solution_work is None
    proposal, = resumed.proposals
    assert [(plan.issue_id, plan.status, plan.decision_owner) for plan in proposal.issue_plans] == [
        (item.issue_id, item.status, item.decision_owner) for item in state.meeting.open_issues
    ]
    assert resumed.meeting.transcript == state.meeting.transcript


def test_tc007_low_scores_trigger_review_rollback(store, settings):
    def low_scores(task, reply):
        if task["job"] == "review" and task["data"]["proposal"]["version"] == 1:
            return reply | {"score": 2, "blocker": False}
        return reply

    state = start(store, settings, client=EditedMock(low_scores))
    first, second = state.scorecards
    assert first.weighted_score == 2 and not first.passed
    assert first.remediation and not any(getattr(r, "blocker", False) for r in first.reviews)
    assert second.passed and second.proposal_version == 2


def test_tc008_high_score_with_blocker_cannot_pass(demo):
    first, second = demo.scorecards
    assert first.weighted_score == 4.25 >= first.threshold
    assert not first.passed
    assert [item.review_id for item in first.remediation] == ["RV-001-security"]
    assert second.passed
    assert demo.proposals[1].review_responses[0].review_id == "RV-001-security"


def test_tc009_review_revision_limit_requires_human(store, settings):
    settings.workflow.max_review_revisions = 1

    def keeps_blocking(task, reply):
        if task["job"] == "review" and task["data"]["dimension"] == "security":
            return reply | {"blocker": True}
        return reply

    state = start(store, settings, client=EditedMock(keeps_blocking))
    assert state.stage == Stage.HUMAN_ESCALATION and state.escalation == "review"
    assert len(state.proposals) == len(state.scorecards) == 2 and not state.specs
    respond(store, state, "revise-review", "测试操作者", "重做清理记录和取消通知的用例")
    advance(store, state)
    assert state.stage == Stage.HUMAN_APPROVAL and state.scorecards[-1].proposal_version == 3


def test_tc010_trace_gaps_block_approval_and_are_repaired(store, settings):
    class ReachedValidation(Exception):
        pass

    def stop(kind, event):
        if kind == "transition" and event["to"] == Stage.REQUIREMENTS_VALIDATION:
            raise ReachedValidation

    state = create_run(store, EXAMPLE, "mock", settings)
    with pytest.raises(ReachedValidation):
        advance(store, state, on_event=stop)
    first = state.specs[-1]
    first.requirements[0].details.source_ids = []
    first.traceability = build_matrix(state, cast(list[Requirement], first.requirements), first.version)
    store.save(state, "test_draft_with_missing_source")
    advance(store, state)
    first, second = state.specs
    assert first.status == "invalid" and first.traceability.coverage < 1
    assert any("FR-001 缺少共识" in error for error in first.validation_errors)
    assert second.status == "draft" and second.traceability.coverage == 1
    assert lookup(second, "DEC-001")["rows"][0]["requirement_id"] == "FR-001"
    assert lookup(second, "AC-FR-001-01")["rows"][0]["requirement_id"] == "FR-001"
    assert lookup(second, "RV-001-security")["remediations"][0]["addressed_in"] == "SP-002"


def test_semantic_revision_reuses_verified_outline(store, settings):
    state = create_run(store, EXAMPLE, "mock", settings)
    jobs = Counter()
    reviewed = set()
    issue = OpenIssue(issue_id="OI-099", agenda_id="AG-001", summary="试用目标待确认",
                      source_ids=[], decision_owner="试用负责人", status="deferred")
    state.meeting.open_issues.append(issue)
    error = "FR-001 须把依赖 OI-099 的指标写为待确认"

    def revise(task, reply):
        job, data = task["job"], task["data"]
        jobs[job] += 1
        if job == "requirements_chapter" and state.specs:
            assert "previous_chapter" in data
        if job == "requirements" and state.specs:
            previous = data["previous_requirement"]
            assert data["item"]["source_ids"] == previous["details"]["source_ids"]
            assert data["item"]["solution_sections"] == previous["details"]["solution_sections"]
            if previous["requirement_id"] == "FR-001":
                assert error in data["feedback"]
                assert any(item["issue_id"] == issue.issue_id and item["status"] == "deferred"
                           for item in data["open_issues"])
                reply["boundaries"].append("试用目标待 OI-099 确认")
            else:
                assert error not in data["feedback"]
        if job == "spec_validation" and data["part"] == "requirements":
            checked = [item for item in data["requirements"] if item["requirement_id"] == "FR-001"]
            if checked:
                reviewed.add(state.specs[-1].version)
                assert all(data["source_sections"][key] for key in checked[0]["details"]["source_ids"])
                if len(state.specs) == 1:
                    return {"errors": [error]}
                assert any(item["issue_id"] == issue.issue_id for item in data["open_issues"])
        return reply

    advance(store, state, EditedMock(revise))
    assert state.stage == Stage.HUMAN_APPROVAL and reviewed == {1, 2}
    assert jobs["requirements_plan"] == 1
    first, second = state.specs
    assert first.status == "invalid" and first.validation_errors == [error]
    assert second.status == "draft" and second.traceability.coverage == 1
    assert all(
        (old.requirement_id, old.details.source_ids, old.details.solution_sections)
        == (new.requirement_id, new.details.source_ids, new.details.solution_sections)
        for old, new in zip(first.requirements, second.requirements, strict=True)
    )
    assert store.events(state.run_id, "requirements_plan_saved")[-1]["data"]["reused_from"] == 1


def test_requirements_generation_and_validation_resume_after_timeouts(store, settings):
    settings.model.retries = 1
    state = create_run(store, EXAMPLE, "mock", settings)
    first_name = "录入并检测课程冲突"
    jobs = []
    detail_attempts = []

    def observe(task):
        job, data = task["job"], task["data"]
        jobs.append(job)
        if job in {"requirements_plan", "requirements_chapter", "requirements"}:
            assert "options" not in data["proposal"]
            assert "review_dissent" not in data
            assert all(key.startswith("A.") for key in data["sections"])
        if job == "requirements":
            assert "items" not in data
            name = data["item"]["name"]
            detail_attempts.append(name)
            return name
        return None

    def timeout_first_detail(task, reply):
        if observe(task) == first_name:
            raise TimeoutError
        return reply

    advance(store, state, EditedMock(timeout_first_detail))
    saved = store.load(state.run_id)
    assert saved.failed_stage == Stage.REQUIREMENTS_GENERATION and saved.recoverable
    assert not saved.specs and saved.scorecards[-1].passed
    work = saved.requirements_work
    assert work is not None and work.plan is not None and work.body.technical is not None
    assert work.requirements.keys() == {1}
    assert detail_attempts.count(first_name) == 2
    completed_names = {entry.name for entry in work.requirements.values()}

    def timeout_scope_review(task, reply):
        observe(task)
        if task["job"] == "spec_validation" and task["data"]["part"] == "scope":
            raise TimeoutError
        return reply

    jobs.clear()
    detail_attempts.clear()
    retry_failed(store, saved)
    advance(store, saved, EditedMock(timeout_scope_review))
    failed = store.load(state.run_id)
    assert failed.failed_stage == Stage.REQUIREMENTS_VALIDATION and failed.recoverable
    assert {"requirements_plan", "requirements_chapter"}.isdisjoint(jobs)
    assert first_name in detail_attempts and completed_names.isdisjoint(detail_attempts)
    assert failed.requirements_work is None and len(failed.specs) == 1
    assert failed.specs[-1].traceability.coverage == 1
    assert failed.specs[-1].status == "pending_validation"
    assert set(failed.spec_validation_work.results) == {"交互与技术"}

    review_parts = []

    def finish_review(task, reply):
        assert task["job"] == "spec_validation"
        review_parts.append(task["data"]["part"])
        return reply

    retry_failed(store, failed)
    advance(store, failed, EditedMock(finish_review))
    resumed = store.load(state.run_id)
    assert resumed.stage == Stage.HUMAN_APPROVAL
    assert resumed.specs == [failed.specs[-1].model_copy(update={"status": "draft"})]
    assert resumed.scorecards == saved.scorecards
    assert resumed.spec_validation_work is None and "scope" in review_parts and "design" not in review_parts
    assert resumed.specs[-1].open_issues == resumed.meeting.open_issues


def test_truncated_spec_body_keeps_the_saved_outline_and_first_section(store, settings):
    state = create_run(store, EXAMPLE, "mock", settings)

    class SavedOutline(Exception):
        pass

    def stop_at_outline(kind, event):
        if kind == "requirements_plan_saved":
            raise SavedOutline

    with pytest.raises(SavedOutline):
        advance(store, state, on_event=stop_at_outline)
    saved = store.load(state.run_id)
    outline = saved.requirements_work.plan
    first = outline.items[0]

    class TruncatingModel(MockModelClient):
        def __init__(self, job):
            super().__init__()
            self.job = job
            self.requests = []

        async def create(self, messages, **kwargs):
            task = json.loads(messages[-1].content)
            job = task["job"]
            name = task["data"]["item"]["name"] if job == "requirements" else task["data"].get("part")
            self.requests.append((job, name))
            result = await super().create(messages, **kwargs)
            if job == self.job and name == "background":
                return result.model_copy(update={"finish_reason": "length", "content": '{"incomplete":'})
            return result

    interrupted = TruncatingModel("requirements_chapter")
    advance(store, saved, interrupted)
    failed = store.load(state.run_id)
    assert failed.failed_stage == Stage.REQUIREMENTS_GENERATION and failed.recoverable
    assert failed.requirements_work.plan == outline
    overview = failed.requirements_work.body.overview
    assert overview is not None and failed.requirements_work.body.background is None and not failed.specs
    assert interrupted.requests == [("requirements_chapter", "overview"), ("requirements_chapter", "background")]
    assert "finish_reason=length" in failed.error

    chapter_formats = []

    def wrap_detail(task, reply):
        if task["job"] == "requirements_chapter":
            part = task["data"]["part"]
            response_format = task.get("response_format", "json")
            chapter_formats.append((part, response_format))
            if part == "background" and response_format == "json":
                return '{"context":'
            if response_format == "fields":
                return "\n".join(
                    f"{key}：{item}" for key, value in reply.items()
                    for item in (value if isinstance(value, list) else [value])
                )
            return reply
        if task["job"] != "requirements" or task["data"]["item"]["name"] != first.name:
            return reply
        reply.update(kind_note="附加说明", kind="NFR", name="模型改写的名称", source_ids=["DEC-999"])
        return "需求详情如下\n```json\n" + json.dumps(reply, ensure_ascii=False) + "\n```\n生成结束"

    config = Settings.for_run(failed.configuration)
    config.model.retries = 1
    failed.configuration = config.model_dump(mode="json")
    retry_failed(store, failed)
    advance(store, failed, EditedMock(wrap_detail))
    resumed = store.load(state.run_id)
    assert len(store.events(state.run_id, "requirements_plan_saved")) == 1
    assert [event["data"]["part"] for event in store.events(state.run_id, "requirements_sections_saved")].count("产品概述") == 1
    assert chapter_formats == [
        ("background", "json"), ("background", "fields"), ("constraints", "fields"), ("assumptions", "fields"),
        ("interaction", "json"), ("technical", "json"),
    ]
    assert resumed.stage == Stage.HUMAN_APPROVAL
    assert resumed.specs[-1].overview == overview and resumed.specs[-1].traceability.coverage == 1
    assert [item.details.name for item in resumed.specs[-1].requirements] == [item.name for item in outline.items]
    details = resumed.specs[-1].requirements[0].details
    assert details.kind == first.kind and details.source_ids == first.source_ids
    assert details.solution_sections == first.solution_sections
    assert "kind_note" not in details.model_dump()


def test_tc011_mid_round_interruption_preserves_accepted_utterance(store, settings):
    class Interrupted(RuntimeError):
        pass

    def stop_once(kind, data):
        if kind == "utterance" and data["utterance_id"] == "UT-001-01-02":
            raise Interrupted

    state = create_run(store, EXAMPLE, "mock", settings)
    with pytest.raises(Interrupted):
        advance(store, state, on_event=stop_once)
    saved = store.load(state.run_id)
    before = list(saved.meeting.transcript)
    assert saved.stage == Stage.DISCUSSION
    assert saved.round_started and saved.agenda_item.rounds == 1
    assert [turn.utterance_id for turn in before] == ["UT-001-01-01", "UT-001-01-02"]
    assert store.load(state.run_id, 0).stage == Stage.INITIALIZED
    advance(store, saved)
    assert saved.stage == Stage.HUMAN_APPROVAL
    assert before == saved.meeting.transcript[:len(before)]
    assert len({turn.utterance_id for turn in saved.meeting.transcript}) == len(saved.meeting.transcript)
    assert len(store.events(state.run_id, "utterance")) == len(saved.meeting.transcript)


def test_retry_extends_only_active_agenda_time_and_keeps_prior_utterances(store, settings):
    settings.workflow.max_agenda_messages = 3

    def failed_critic(task, reply):
        if task["job"] == "discussion_turn" and task["role"] == "critic":
            raise ConnectionError("测试中断")
        return reply

    state = start(store, settings, client=EditedMock(failed_critic))
    assert state.stage == Stage.FAILED and state.failed_stage == Stage.DISCUSSION
    prior_turns = list(state.meeting.transcript)
    assert state.agenda_item is not None
    state.agenda_item.active_seconds = settings.workflow.max_agenda_seconds
    store.save(state, "test_elapsed_time")
    retry_failed(store, state, agenda_time_limit=1800)
    resumed = store.load(state.run_id)
    assert resumed.agenda_item.active_seconds == settings.workflow.max_agenda_seconds
    assert resumed.agenda_item.time_limit_seconds == 1800
    assert all(item.time_limit_seconds is None for item in resumed.meeting.agenda[1:])
    advance(store, resumed)
    assert resumed.stage == Stage.HUMAN_ESCALATION and resumed.agenda_item.stop_reason == "议题消息数量达到上限"
    assert resumed.meeting.transcript[:len(prior_turns)] == prior_turns
    assert resumed.meeting.transcript[-1].speaker == "critic"


def test_tc012_human_can_reject_draft_without_freezing(demo, store):
    respond(store, demo, "reject-spec", "测试操作者", "整理计划失败时的用户提示", version=1)
    assert demo.specs[0].status == "rejected" and demo.specs[0].approval_id is None
    advance(store, store.load(demo.run_id))
    state = store.load(demo.run_id)
    assert [spec.status for spec in state.specs] == ["rejected", "draft"]
    with pytest.raises(ValueError, match="请指定已查看的需求版本"):
        respond(store, state, "approve", "测试操作者", "输入了旧版本", version=1)


def test_tc013_explicit_test_approval_freezes_viewed_version(demo, store, tmp_path):
    assert demo.stage == Stage.HUMAN_APPROVAL and not demo.human_decisions
    decision = respond(store, demo, "approve", "pytest 模拟操作者", "同意此测试草案", version=1)
    stored = store.load(demo.run_id)
    assert stored.stage == Stage.COMPLETED
    assert stored.specs[-1].status == "frozen" and stored.specs[-1].approval_id == decision.decision_id
    assert stored.human_decisions[-1].actor == "pytest 模拟操作者"
    export(stored, tmp_path / "export")
    assert "已冻结" in (tmp_path / "export" / "RequirementsSpec.md").read_text(encoding="utf-8")
    for name in ("RequirementsSpec.json", "TraceabilityMatrix.json", "TraceabilityMatrix.md", "OpenIssues.md"):
        assert (tmp_path / "export" / name).is_file()


def test_tc014_invalid_json_retries_within_bound(store, settings):
    settings.workflow.max_agenda_messages = 1
    settings.model.retries = 2

    def invalid_then_fix(task, reply):
        if task["job"] == "idea" and state.metrics.invalid_outputs < 2:
            return "{ malformed"
        return reply

    state = create_run(store, EXAMPLE, "mock", settings)
    advance(store, state, EditedMock(invalid_then_fix))
    assert state.metrics.invalid_outputs == 2 and state.stage == Stage.HUMAN_ESCALATION
    calls = [entry["data"] for entry in store.events(state.run_id, "model_call") if entry["data"]["job"] == "idea"]
    assert [entry["outcome"] for entry in calls] == ["invalid", "invalid", "ok"]


def test_timeout_keeps_last_validation_feedback_for_next_retry(store, settings):
    settings.workflow.max_agenda_messages = 1
    settings.model.retries = 2
    corrections = []

    def mixed_failures(task, reply):
        if task["job"] != "idea":
            return reply
        corrections.append(task.get("correction"))
        if len(corrections) == 1:
            return "{ malformed"
        if len(corrections) == 2:
            raise TimeoutError
        return reply

    state = start(store, settings, client=EditedMock(mixed_failures))
    assert corrections[0] is None and "json_invalid" in corrections[1]
    assert corrections[2] == corrections[1]
    assert state.stage == Stage.HUMAN_ESCALATION
    assert state.metrics.invalid_outputs == state.metrics.model_failures == 1


def test_tc015_request_failure_is_saved_and_recoverable_without_leaking_secret(store, settings):
    class Offline(MockModelClient):
        async def answer(self, task):
            raise ConnectionError("test-credential-never-log-this")

    settings.model.retries = 1
    settings.workflow.max_agenda_messages = 1
    state = start(store, settings, client=Offline())
    state = store.load(state.run_id)
    assert state.stage == Stage.FAILED and state.recoverable
    assert state.metrics.model_failures == 2
    assert "test-credential-never-log-this" not in state.model_dump_json()
    assert all("test-credential-never-log-this" not in str(row) for row in store.events(state.run_id))
    retry_failed(store, state)
    assert state.stage == Stage.IDEA_CLARIFICATION
    assert advance(store, state).stage == Stage.HUMAN_ESCALATION


def test_tc016_reviewers_overlap_and_receive_isolated_same_version_inputs(store, settings):
    class Isolated(MockModelClient):
        def __init__(self):
            super().__init__()
            self.arrivals = Counter()
            self.ready = {}

        async def answer(self, task):
            if task["job"] == "review":
                data = task["data"]
                assert set(data) == {"proposal", "consensus", "dimension"}
                assert "review_responses" not in data["proposal"]
                version = data["proposal"]["version"]
                self.arrivals[version] += 1
                ready = self.ready.setdefault(version, asyncio.Event())
                if self.arrivals[version] == 5:
                    ready.set()
                await asyncio.wait_for(ready.wait(), 2)
            elif task["job"] == "review_summary":
                assert self.arrivals[task["data"]["scorecard"]["proposal_version"]] == 5
            return await super().answer(task)

    client = Isolated()
    state = start(store, settings, client=client)
    assert state.stage == Stage.HUMAN_APPROVAL
    assert client.arrivals == {1: 5, 2: 5}


@pytest.mark.parametrize(("field", "value", "reason"), [
    ("max_agenda_messages", 2, "消息数量"),
    ("max_agenda_tokens", 1, "Token"),
    ("max_agenda_seconds", 0.000001, "运行时间"),
])
def test_agenda_budgets_cannot_produce_consensus(store, settings, field, value, reason):
    setattr(settings.workflow, field, value)
    state = start(store, settings)
    assert state.stage == Stage.HUMAN_ESCALATION and not state.meeting.consensus
    assert state.agenda_item is not None
    assert reason in state.agenda_item.stop_reason


@pytest.mark.parametrize("mode", ["vote", "chair"])
def test_non_unanimous_decisions_preserve_dissent(store, settings, mode):
    settings.workflow.decision_mode = mode
    settings.workflow.max_discussion_rounds = 1

    def concrete_candidate(task, reply):
        if task["job"] == "consensus" and task["data"]["agenda"]["topic"] == Topic.RISKS:
            reply["decision"] = TOPICS[Topic.RISKS][2]
        return reply

    state = start(store, settings, client=EditedMock(concrete_candidate))
    decision = next(decision for decision in state.meeting.consensus if decision.agenda_id == "AG-007")
    assert decision.decided_by == mode and decision.dissent_ids and decision.open_issue_ids
    assert state.stage == Stage.HUMAN_APPROVAL


def test_domain_expert_veto_and_manual_decision(store, settings):
    settings.workflow.decision_mode = "chair"
    settings.workflow.max_discussion_rounds = 1

    def expert_blocks(task, reply):
        data = task["data"]
        if (task["job"] == "discussion_turn" and data["agenda"]["topic"] == Topic.CONSTRAINTS
                and task["role"] == "domain_expert"):
            return reply | {"stance": "object", "position": "block", "claim": "数据清理范围尚未确定。"}
        return reply

    state = start(store, settings, client=EditedMock(expert_blocks))
    assert state.agenda_item is not None
    assert state.agenda_item.topic == Topic.CONSTRAINTS and state.stage == Stage.HUMAN_ESCALATION
    assert "触发领域专家否决权" in state.round_notes
    action = respond(store, state, "decide", "测试操作者", "首版明确清理课表、任务和计划通知")
    assert state.meeting.consensus[-1].decided_by == "human"
    assert state.meeting.consensus[-1].human_decision_id == action.decision_id


def test_failed_reviewer_resumes_only_missing_review(store, settings):
    class InterruptedSecurity(MockModelClient):
        async def answer(self, task):
            if task["job"] == "review" and task["role"] == "security_reviewer":
                raise ConnectionError("离线")
            return await super().answer(task)

    state = start(store, settings, client=InterruptedSecurity())
    assert state.stage == Stage.FAILED and len(state.pending_reviews) == 4
    retry_failed(store, state)
    calls = []

    def observe(task, reply):
        if task["job"] == "review" and task["data"]["proposal"]["version"] == 1:
            calls.append(task["role"])
        return reply

    assert advance(store, state, EditedMock(observe)).stage == Stage.HUMAN_APPROVAL
    assert calls == ["security_reviewer"]


@pytest.mark.parametrize("unlisted", [True, False])
def test_review_requires_a_known_evidence_id_relevant_to_the_recommendation(store, settings, unlisted):
    def unacceptable_evidence(task, reply):
        if task["job"] == "review" and task["role"] == "business_reviewer":
            alternative = task["data"]["proposal"]["sections"]["B.architecture"]
            reply["evidence_ids"] = ["E99999" if unlisted else next(iter(alternative))]
        return reply

    state = start(store, settings, client=EditedMock(unacceptable_evidence))
    assert state.stage == Stage.FAILED
    assert state.metrics.invalid_outputs == 1
    assert ("实际证据编号" if unlisted else "来自推荐方案、备选比较或推荐理由") in (state.error or "")
    assert not state.scorecards


def test_comparison_evidence_is_quoted_from_the_proposal_and_can_drive_remediation(store, settings):
    def cite_document_section(task, reply):
        if task["job"] != "review" or task["role"] != "cost_reviewer":
            return reply
        proposal = task["data"]["proposal"]
        if proposal["version"] == 1:
            identifier = next(iter(proposal["sections"]["comparison"][0]))
            return reply | {"evidence_ids": [identifier, identifier], "blocker": True,
                            "improvement_suggestion": "补充比较章节的维护投入"}
        identifier = next(iter(proposal["sections"]["recommendation_reason"]))
        return reply | {"evidence_ids": [identifier]}

    state = start(store, settings, client=EditedMock(cite_document_section))
    assert state.stage == Stage.HUMAN_APPROVAL
    first, second = state.scorecards
    initial_cost = next(item for item in first.reviews if item.reviewer == "cost_reviewer")
    assert [item.model_dump() for item in initial_cost.evidence] == [
        {"section_id": "comparison", "quote": state.proposals[0].comparison[0]},
    ]
    assert next(item for item in first.remediation if item.review_id == initial_cost.review_id).section_ids == ["comparison"]
    final_cost = next(item for item in second.reviews if item.reviewer == "cost_reviewer")
    assert final_cost.evidence[0].section_id == "recommendation_reason"
    assert final_cost.evidence[0].quote == state.proposals[1].recommendation_reason
    assert lookup(state.specs[-1], initial_cost.review_id)["remediations"][0]["section_ids"] == ["comparison"]


def test_security_remediation_may_change_sections_in_both_options(store, settings):
    def cite_both_options(task, reply):
        if task["job"] == "review" and task["role"] == "security_reviewer" and task["data"]["proposal"]["version"] == 1:
            sections = task["data"]["proposal"]["sections"]
            reply["evidence_ids"].extend(next(iter(sections[section][0])) for section in ("B.core_functions", "B.dependencies"))
        return reply

    state = start(store, settings, client=EditedMock(cite_both_options))
    assert state.stage == Stage.HUMAN_APPROVAL and len(state.proposals) == 2
    expected = ["A.risks", "B.core_functions", "B.dependencies"]
    response, = state.proposals[-1].review_responses
    assert response.section_ids == expected
    assert lookup(state.specs[-1], response.review_id)["remediations"][0]["section_ids"] == expected
    assert all(section.startswith("A.") for row in state.specs[-1].traceability.rows for section in row.section_ids)


def test_exhausted_mapping_names_nonexistent_remediation_section(store, settings):
    settings.workflow.max_validation_revisions = 0

    def invalid_section(task, reply):
        if task["job"] == "solution_links" and task["data"]["proposal_version"] == 2:
            reply["review_responses"][0]["section_ids"].append("B.unknown_section")
        return reply

    state = start(store, settings, client=EditedMock(invalid_section))
    assert state.stage == Stage.FAILED and state.failed_stage == Stage.SOLUTION_VALIDATION
    detail = "评审 RV-001-security 引用了不存在的整改章节 B.unknown_section"
    event = store.events(state.run_id, "transition")[-1]["data"]
    assert event["errors"] == [detail] and event["version"] == 2
    with pytest.raises(ValueError, match="B.unknown_section"):
        retry_failed(store, state)
    assert store.load(state.run_id).stage == Stage.FAILED


def test_retry_legacy_mapping_failure_rechecks_the_same_version_and_keeps_semantic_gate(store, settings):
    settings.workflow.max_validation_revisions = 0

    def semantic_issue(task, reply):
        if task["job"] == "solution_mapping" and task["data"]["proposal"]["version"] == 2:
            return {"errors": ["仍需复核方案章节是否落实本项决定"]}
        return reply

    client = EditedMock(semantic_issue)
    state = start(store, settings, client=client)
    assert state.failed_stage == Stage.SOLUTION_VALIDATION and not state.recoverable
    assert len(state.proposals) == 2
    retry_failed(store, state)
    assert store.events(state.run_id, "retry_failed")[-1]["data"]["recheck_proposal_version"] == 2
    advance(store, state, client)
    assert state.stage == Stage.FAILED and len(state.proposals) == 2

    class RevalidationComplete(Exception):
        pass

    def stop_after_validation(kind, event):
        if kind == "transition" and event["to"] == Stage.INDEPENDENT_REVIEW:
            raise RevalidationComplete

    retry_failed(store, state)
    with pytest.raises(RevalidationComplete):
        advance(store, state, on_event=stop_after_validation)
    assert state.stage == Stage.INDEPENDENT_REVIEW and len(state.proposals) == 2
    assert state.proposals[-1].validation_errors == []


def test_semantic_mapping_feedback_repairs_only_affected_decisions_and_sections(store, settings):
    calls = []
    validated_versions = []
    addition = "逐项演示离线记录课表、作业、考试和学习计划后分别检查保存结果。"

    def repair_missing_acceptance(task, reply):
        calls.append(task["job"])
        if task["job"] == "solution_mapping":
            data = task["data"]
            version = data["proposal"]["version"]
            validated_versions.append(version)
            for check in data["checks"]:
                if check["check_id"] == "DEC-001/A":
                    if version == 1:
                        return {"errors": ["DEC-001 的 A.acceptance 需补四项能力的验收场景"]}
                    acceptance, = [link for link in check["links"] if link["section_id"] == "A.acceptance"]
                    assert acceptance["source_quotes"] == [addition]
        if task["job"] == "solution_mapping_repair":
            assert [entry["decision_id"] for entry in task["data"]["decisions"]] == ["DEC-001"]
            reply["additions"] = [{"decision_id": "DEC-001", "section_id": "A.acceptance", "text": addition}]
        return reply

    class AtReview(Exception):
        pass

    def stop_at_review(kind, data):
        if kind == "transition" and data["to"] == Stage.INDEPENDENT_REVIEW:
            raise AtReview

    state = create_run(store, EXAMPLE, "mock", settings)
    with pytest.raises(AtReview):
        advance(store, state, EditedMock(repair_missing_acceptance), on_event=stop_at_review)
    first, repaired = store.load(state.run_id).proposals
    assert calls.count("solution_mapping_repair") == 1
    assert calls.count("solution_directions") == calls.count("solution_issues") == 1
    assert set(validated_versions) == {1, 2}
    assert repaired.options[0].acceptance == [*first.options[0].acceptance, addition]
    assert repaired.options[1] == first.options[1]
    assert repaired.issue_plans == first.issue_plans and repaired.review_responses == first.review_responses
    assert [link for link in repaired.decision_links if link.decision_id != "DEC-001"] == [
        link for link in first.decision_links if link.decision_id != "DEC-001"
    ]
    acceptance_link = next(link for link in repaired.decision_links
                           if link.decision_id == "DEC-001" and link.section_id == "A.acceptance")
    assert acceptance_link.implementation == addition


def test_mapping_retries_only_batches_without_saved_results(store, settings):
    state = create_run(store, EXAMPLE, "mock", settings)

    class ReachedStage(Exception):
        pass

    def stop_at(stage):
        def stop(kind, event):
            if kind == "transition" and event["to"] == stage:
                raise ReachedStage
        return stop

    with pytest.raises(ReachedStage):
        advance(store, state, on_event=stop_at(Stage.SOLUTION_VALIDATION))
    proposal = state.proposals[-1].model_copy(deep=True)
    requests = mapping_validation_requests(proposal, state.meeting)
    assert len(requests) > 1
    first, second, *_ = requests
    links = {(check["decision_id"], link["section_id"])
             for request in requests.values() for check in request["checks"]
             if check["kind"] == "decision" for link in check["links"]}
    assert links == {(link.decision_id, link.section_id) for link in proposal.decision_links}

    observed = []

    def check_payload(task):
        assert task["job"] == "solution_mapping"
        data = task["data"]
        batch_id = "、".join(check["check_id"] for check in data["checks"])
        assert data == requests[batch_id]
        assert "options" not in data["proposal"]
        observed.append(batch_id)
        return batch_id

    def unavailable_batch(task, reply):
        if check_payload(task) == first:
            raise ConnectionError
        return reply

    advance(store, state, EditedMock(unavailable_batch))
    saved = store.load(state.run_id)
    assert saved.stage == Stage.FAILED and saved.failed_stage == Stage.SOLUTION_VALIDATION
    assert saved.recoverable and first in saved.error and "ConnectionError" in saved.error
    assert observed == [first, second]
    assert set(saved.mapping_validation_work.results) == {second}
    assert not saved.mapping_validation_work.split_batches

    def observe_retry(task, reply):
        check_payload(task)
        return reply

    observed.clear()
    retry_failed(store, saved, model_timeout=180)
    with pytest.raises(ReachedStage):
        advance(store, saved, EditedMock(observe_retry), on_event=stop_at(Stage.INDEPENDENT_REVIEW))
    resumed = store.load(state.run_id)
    assert observed == [batch_id for batch_id in requests if batch_id != second]
    assert resumed.stage == Stage.INDEPENDENT_REVIEW
    assert resumed.mapping_validation_work is None
    assert resumed.proposals == [proposal]


@pytest.fixture
def mapping_with_issue_batches(demo, store):
    state = demo
    state.stage = Stage.SOLUTION_VALIDATION
    proposal = state.proposals[-1]
    owner = "项目验收人"
    agenda_ids = [agenda.agenda_id for agenda in state.meeting.agenda[:4] for _ in range(2)]
    for number, agenda_id in enumerate(agenda_ids, start=101):
        issue_id = f"OI-{number}"
        state.meeting.open_issues.append(OpenIssue(
            issue_id=issue_id, agenda_id=agenda_id, decision_owner=owner, status="open",
            summary=f"第 {number} 项待核对课程冲突验收口径", source_ids=[],
        ))
        proposal.issue_plans.append(IssuePlan(
            issue_id=issue_id, status="open", decision_owner=owner, section_id="A.acceptance",
            treatment="验收人用测试档案录入时间重叠的课程并登记处理结果。逐项检查已登记的边界和适用设备。" * 18,
            impact="待确认验收范围", risk="待确认目标设备",
        ))
    store.save(state, "test_mapping_ready")
    return state


def test_issue_review_timeout_splits_the_batch_and_resumes_from_saved_children(mapping_with_issue_batches, store):
    state = mapping_with_issue_batches
    proposal = state.proposals[-1]
    requests = mapping_validation_requests(proposal, state.meeting)
    batch_id, batch = next((key, payload) for key, payload in requests.items()
                           if all(check["kind"] == "issues" for check in payload["checks"])
                           and len(payload["checks"]) == 1 and len(payload["checks"][0]["issues"]) >= 2)
    children = split_mapping_batch(batch)
    first, second = children
    one_issue = next(iter(split_mapping_batch(children[first]) or {first: children[first]}))
    split_parents = {batch_id} if one_issue == first else {batch_id, first}
    settings = Settings.model_validate(state.configuration)
    settings.model.retries = 1
    state.configuration = settings.model_dump(mode="json")
    store.save(state, "test_mapping_ready")
    attempted = []

    def observe(task):
        assert task["job"] == "solution_mapping"
        checks = task["data"]["checks"]
        identifier = "、".join(check["check_id"] for check in checks)
        for check in checks:
            if check["kind"] == "issues":
                assert [issue["issue_id"] for issue in check["issues"]] == [plan["issue_id"] for plan in check["plans"]]
                assert set(check["sections"]) == {plan["section_id"] for plan in check["plans"]}
        attempted.append(identifier)
        return identifier

    def timeout_large_and_small(task, reply):
        if observe(task) in {batch_id, first, one_issue}:
            raise TimeoutError
        return reply

    advance(store, state, EditedMock(timeout_large_and_small))
    saved = store.load(state.run_id)
    assert saved.stage == Stage.FAILED and saved.recoverable
    work = saved.mapping_validation_work
    completed = set(work.results)
    assert work.split_batches == split_parents
    assert second in completed and one_issue not in completed
    assert all(attempted.count(parent) == 1 for parent in split_parents)
    assert attempted.count(one_issue) == 2

    class ReachedReview(Exception):
        pass

    def stop(kind, event):
        if kind == "transition" and event["to"] == Stage.INDEPENDENT_REVIEW:
            raise ReachedReview

    def complete(task, reply):
        observe(task)
        return reply

    attempted.clear()
    retry_failed(store, saved)
    with pytest.raises(ReachedReview):
        advance(store, saved, EditedMock(complete), on_event=stop)
    assert one_issue in attempted and (split_parents | completed).isdisjoint(attempted)
    assert store.load(state.run_id).mapping_validation_work is None


def test_resume_legacy_mapping_timeout_preserves_completed_feedback_for_scoped_repair(
    mapping_with_issue_batches, store,
):
    state = mapping_with_issue_batches
    proposal = state.proposals[-1]
    settings = Settings.model_validate(state.configuration)
    state.mapping_revisions = settings.workflow.max_validation_revisions
    requests = mapping_validation_requests(proposal, state.meeting)
    failed = next(key for key, payload in requests.items() if split_mapping_batch(payload)
                  and all(check["kind"] == "issues" for check in payload["checks"]))
    store.save(state, "test_mapping_ready")
    feedback = "DEC-001 的 A.acceptance 缺少逐项验收条款。"
    attempted = []

    def simulate_legacy_failure(task, reply):
        checks = task["data"]["checks"]
        identifier = "、".join(check["check_id"] for check in checks)
        attempted.append(identifier)
        if identifier == failed:
            raise ConnectionError
        if any(check["check_id"] == "DEC-001/A" for check in checks):
            return {"errors": [feedback]}
        return reply

    advance(store, state, EditedMock(simulate_legacy_failure))
    saved = store.load(state.run_id)
    assert saved.stage == Stage.FAILED
    completed = set(saved.mapping_validation_work.results)
    assert any(assessment.errors == [feedback] for assessment in saved.mapping_validation_work.results.values())
    saved.error = f"语义复核批次 {failed}。technical_expert 的 solution_mapping 在 3 次尝试后失败。模型请求失败 (TimeoutError)"
    store.save(saved, "test_legacy_timeout")

    class ReachedRepair(Exception):
        pass

    def stop(kind, event):
        if kind == "transition" and event["to"] == Stage.SOLUTION_REVISION:
            raise ReachedRepair

    def complete(task, reply):
        assert task["job"] == "solution_mapping"
        identifier = "、".join(check["check_id"] for check in task["data"]["checks"])
        attempted.append(identifier)
        return reply

    attempted.clear()
    retry_failed(store, saved)
    assert saved.mapping_validation_work.split_batches == {failed}
    with pytest.raises(ReachedRepair):
        advance(store, saved, EditedMock(complete), on_event=stop)
    assert completed.isdisjoint(attempted) and failed not in attempted
    assert set(split_mapping_batch(requests[failed])).issubset(attempted)
    resumed = store.load(state.run_id)
    assert resumed.mapping_repair_ids == ["DEC-001"]
    assert resumed.proposals[-1].validation_errors == [feedback]
    assert resumed.mapping_revisions == settings.workflow.max_validation_revisions


def test_exhausted_semantic_mapping_can_resume_for_a_bounded_patch(store, settings):
    settings.workflow.max_validation_revisions = 0

    def failed_mapping(task, reply):
        if task["job"] == "solution_mapping":
            return {"errors": ["DEC-001 的 A.goals 映射需要更正"]}
        return reply

    state = start(store, settings, client=EditedMock(failed_mapping))
    assert state.stage == Stage.FAILED and not state.recoverable
    retry_failed(store, state)
    assert state.stage == Stage.SOLUTION_GENERATION and state.mapping_repair_ids == ["DEC-001"]

    def invented_evidence(task, reply):
        if task["job"] == "solution_mapping_repair":
            return {"evidence": [{"decision_id": "DEC-001", "evidence_ids": ["E99999"]}]}
        return reply

    advance(store, state, EditedMock(invented_evidence))
    assert state.stage == Stage.FAILED and state.recoverable and len(state.proposals) == 1
    assert "已有的方案正文证据编号" in (state.error or "")
    assert state.mapping_repair_ids == ["DEC-001"]


@pytest.mark.parametrize("legacy_failed", [False, True])
def test_mapping_repairs_only_the_reported_issue_and_rechecks_it(mapping_with_issue_batches, store, legacy_failed):
    state = mapping_with_issue_batches
    config = Settings.model_validate(state.configuration)
    config.workflow.max_validation_revisions = 0 if legacy_failed else 1
    config.model.retries = 1
    state.configuration = config.model_dump(mode="json")
    store.save(state, "test_issue_repair_ready")
    original = state.proposals[-1].model_copy(deep=True)
    meeting = state.meeting.model_copy(deep=True)
    identifier = "OI-101"
    treatment = "按 A.acceptance 核对课程冲突结果，并由项目验收人登记未确认条件。"
    feedback = f"{identifier} 的 A.acceptance 处理建议与课程冲突验收口径不符，参照 DEC-001 和 OI-102。"
    attempts = []
    reviewed = []

    def respond_to_mapping(task, reply):
        data = task["data"]
        if task["job"] == "solution_mapping_repair":
            assert not data["decisions"] and not data["decision_links"]
            assert [issue["issue_id"] for issue in data["open_issues"]] == [identifier]
            assert data["validation_errors"] == [feedback]
            assert data["issue_sections"] == {"A.acceptance": original.options[0].acceptance}
            assert [plan["issue_id"] for plan in data["current_issue_plans"]] == [identifier]
            attempts.append(task.get("correction"))
            reply["issue_plans"][identifier]["treatment"] = treatment
            if len(attempts) == 1:
                reply["issue_plans"]["OI-102"] = reply["issue_plans"][identifier].copy()
            return reply

        assert task["job"] == "solution_mapping"
        version = data["proposal"]["version"]
        plans = [plan for check in data["checks"] if check["kind"] == "issues" for plan in check["plans"]]
        reviewed.append((version, [plan["issue_id"] for plan in plans]))
        if any(plan["issue_id"] == identifier and plan["treatment"] != treatment for plan in plans):
            return {"errors": [feedback]}
        return reply

    class ReachedReview(Exception):
        pass

    def stop_or_clear_legacy_cache(kind, event):
        if (legacy_failed and kind == "solution_mapping_checked" and event["version"] == original.version
                and event["completed"] == event["total"]):
            state.mapping_validation_work = None
        if kind == "transition" and event["to"] == Stage.INDEPENDENT_REVIEW:
            raise ReachedReview

    client = EditedMock(respond_to_mapping)
    if legacy_failed:
        advance(store, state, client, on_event=stop_or_clear_legacy_cache)
        state = store.load(state.run_id)
        assert state.stage == Stage.FAILED and state.mapping_validation_work is None
        retry_failed(store, state)
        assert state.stage == Stage.SOLUTION_GENERATION
        assert state.mapping_validation_work is not None
        assert state.mapping_repair_ids == [identifier] and state.mapping_validation_work.results

    with pytest.raises(ReachedReview):
        advance(store, state, client, on_event=stop_or_clear_legacy_cache)
    saved = store.load(state.run_id)
    old, revised = saved.proposals[-2:]
    assert old.validation_errors == [feedback]
    assert revised.revision_reason == f"局部修复 {original.proposal_id} 的未决事项建议"
    assert revised.validation_errors == [] and saved.meeting == meeting
    assert revised.options == original.options and revised.decision_links == original.decision_links
    assert revised.review_responses == original.review_responses
    assert revised.issue_plans == [
        plan.model_copy(update={"treatment": treatment}) if plan.issue_id == identifier else plan
        for plan in original.issue_plans
    ]
    rechecked = [ids for version, ids in reviewed if version == revised.version]
    assert len(rechecked) == 1 and identifier in rechecked[0]
    assert attempts[0] is None and "无需修复的未决事项 OI-102" in attempts[1]


def test_mapping_repair_sends_costs_and_risks_as_json(mapping_with_issue_batches, store):
    state = mapping_with_issue_batches
    proposal = state.proposals[-1]
    affected = {"OI-101": "A.cost_estimate", "OI-102": "A.risks"}
    proposal.issue_plans = [
        plan.model_copy(update={"section_id": affected[plan.issue_id]}) if plan.issue_id in affected else plan
        for plan in proposal.issue_plans
    ]
    proposal.validation_errors = ["DEC-001 的映射需核对。", "OI-101 的成本待核对。", "OI-102 的风险待核对。"]
    state.mapping_repair_ids = ["DEC-001", *affected]
    state.stage = Stage.SOLUTION_GENERATION
    store.save(state, "test_structured_mapping_repair")
    option = proposal.options[0]

    def check_request(task, reply):
        assert task["job"] == "solution_mapping_repair"
        assert [item["decision_id"] for item in task["data"]["decisions"]] == ["DEC-001"]
        assert task["data"]["issue_sections"] == {
            "A.cost_estimate": option.cost_estimate.model_dump(mode="json"),
            "A.risks": [risk.model_dump(mode="json") for risk in option.risks],
        }
        return reply

    class Patched(Exception):
        pass

    def stop_at_validation(kind, event):
        if kind == "transition" and event["to"] == Stage.SOLUTION_VALIDATION:
            raise Patched

    with pytest.raises(Patched):
        advance(store, store.load(state.run_id), EditedMock(check_request), on_event=stop_at_validation)
    saved = store.load(state.run_id)
    assert saved.stage == Stage.SOLUTION_VALIDATION and not saved.mapping_repair_ids
    assert saved.proposals[-1].version == proposal.version + 1
    assert saved.proposals[-1].options == proposal.options
    assert {plan.issue_id: plan.section_id for plan in saved.proposals[-1].issue_plans} == {
        plan.issue_id: plan.section_id for plan in proposal.issue_plans
    }


def test_invalid_weights_rejected_and_stale_writes_conflict(store, settings):
    invalid = settings.model_dump(mode="json")
    invalid["review"]["weights"]["business"] = 0.10
    with pytest.raises(ValidationError, match="100%"):
        Settings.model_validate(invalid)
    state = create_run(store, EXAMPLE, "mock", settings)
    stale = store.load(state.run_id)
    store.save(state, "checkpoint")
    with pytest.raises(ConcurrentUpdate):
        store.save(stale, "conflict")
    assert store.load(state.run_id).revision == 1


def test_major_review_disagreement_blocks_a_high_scoring_proposal(store, settings):
    def disagreement(task, reply):
        if task["job"] == "review" and task["data"]["proposal"]["version"] == 1:
            score = 1 if task["data"]["dimension"] == "security" else 5
            return reply | {"overall_score": score, "blocker": False}
        return reply

    state = start(store, settings, client=EditedMock(disagreement))
    first, second = state.scorecards
    assert first.weighted_score is not None and first.threshold is not None
    assert first.weighted_score >= first.threshold and not first.passed
    assert first.spread == 4 and "独立总体评分极差" in first.reasons[0]
    assert second.passed and state.stage == Stage.HUMAN_APPROVAL
