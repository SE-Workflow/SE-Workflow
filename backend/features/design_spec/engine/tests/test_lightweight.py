import json

import httpx
import pytest
from openai import InternalServerError
from pydantic import ValidationError

from idea2req.approval import frozen_spec_errors, spec_integrity_errors
from idea2req.config import ROOT, Settings, WorkflowSettings
from idea2req.discussion import check_consensus
from idea2req.evaluation import aggregate_issues, check_run_solution, review_material
from idea2req.human import respond, review_change_requests
from idea2req.idea import check_agenda
from idea2req.mock import MockModelClient, option
from idea2req.planning import mapping_batch_feedback, repair_mapping, run_mapping_requests, split_mapping_batch
from idea2req.reports import run_summary
from idea2req.schemas import (
    AgendaDraft, AgendaItem, ConsensusAssessment, DecisionLink, DISCUSSANTS, GateAssessment, IssueReviewResult,
    MappingRepairById, MappingValidationWork, Scorecard, SolutionDraft, SolutionProposal, SourceLink, Stage, Topic, Utterance,
    TopicDraft,
)
from idea2req.specification import (
    check_requirements_plan, requirements_context, requirements_outline_batches, requirements_outline_links,
    split_requirements_outline,
)
from idea2req.workflow import mapping_fingerprint, retry_failed
from test_workflow import EditedMock, advance, start, store


@pytest.mark.parametrize("count", [0, 2, 3, 5, 6])
def test_lightweight_agenda_is_variable(count):
    draft = AgendaDraft(
        items=[
            TopicDraft(topic=Topic.SCOPE, title=f"议题 {i}", question=f"取舍 {i}")
            for i in range(count)
        ],
        expansion_reason="不同部署场景有独立的上线条件" if count > 5 else None,
    )
    check_agenda(draft, WorkflowSettings())
    if count > 5:
        with pytest.raises(ValueError, match="原因"):
            check_agenda(draft.model_copy(update={"expansion_reason": None}))
        with pytest.raises(ValueError, match="合并"):
            check_agenda(draft, WorkflowSettings(allow_topic_expansion=False))


def test_lightweight_consensus_ends_in_first_round_only_with_explicit_positions():
    agenda = AgendaItem(agenda_id="AG-001", topic=Topic.SCOPE, title="同步", question="何时同步？", rounds=1)
    turns = [
        Utterance(utterance_id=f"UT-{index}", agenda_item=agenda.agenda_id, round=1, speaker=role,
                  role=role, phase="propose" if index == 0 else "challenge", proposal_version=1,
                  stance="propose" if index == 0 else "support", claim="保存后同步",
                  rationale="保持视图一致", position="accept", confidence=0.9)
        for index, role in enumerate(DISCUSSANTS)
    ]
    assessment = ConsensusAssessment(decision="保存后同步", basis=[turn.utterance_id for turn in turns])
    settings = WorkflowSettings()
    assert check_consensus(agenda, turns, assessment, set(), settings, False).mode == "consensus"
    assert check_consensus(agenda, turns[:-1], assessment, set(), settings, True).mode is None
    turns[-1].position = "needs_information"
    assert check_consensus(agenda, turns, assessment, set(), settings, False).mode is None


@pytest.fixture
def settings():
    result = Settings()
    result.model.retries = 0
    return result


@pytest.fixture
def demo(store, settings):
    return start(store, settings)


def test_default_single_proposal_and_issue_gate(demo):
    assert demo.stage == Stage.HUMAN_APPROVAL, demo.error
    first, latest = demo.proposals
    assert len(first.options) == len(latest.options) == 1
    assert latest.recommended_option_id == latest.options[0].option_id
    assert not check_run_solution(demo, latest)
    assert latest.revised_sections == ["A.risks"]
    assert {key for key, value in latest.sections().items() if value != first.sections()[key]} == {"A.risks"}
    with pytest.raises(ValidationError):
        SolutionDraft.model_validate(latest.model_dump(include=SolutionDraft.model_fields.keys()) | {"options": []})
    first_card, passed = demo.scorecards
    assert set(first_card.required_reviewers) == {"product", "technical"}
    assert not first_card.passed
    assert first_card.open_review_issues[0].severity == "blocking"
    assert passed.passed and passed.weighted_score is None
    assert all(isinstance(review, IssueReviewResult) for review in passed.reviews)
    assert all(review.reviewed_sections == ["A.risks"] and review.reused_from_version == first.version
               for review in passed.reviews)
    assert any(issue.status == "resolved" for review in passed.reviews for issue in review.issues)
    assert not aggregate_issues(passed.reviews[:1], latest, passed.required_reviewers, []).passed
    assert not aggregate_issues(passed.reviews, latest, passed.required_reviewers, ["缺失原文映射"]).passed
    invented = latest.model_copy(deep=True)
    invented.decision_links[0].implementation = "与目标章节无关的虚构文字"
    assert any("原文依据" in error for error in check_run_solution(demo, invented))
    assert demo.specs[-1].traceability.coverage == 1


def test_automatic_review_remediation_keeps_section_types_and_quotations(store, settings):
    settings.model.retries = 1
    settings.model.retry_delay_seconds = 0
    architecture_note = "课表和任务记录保存在设备本地，清空操作经用户确认后由应用服务执行。"
    process_note = "清空记录后取消对应的计划通知，并显示处理结果。"
    first_step = "录入课程或学习任务后校验冲突并保存，向用户显示校验结果。"

    def remediate(task, reply):
        data = task["data"]
        if task["job"] == "issue_review" and data["reviewer"] == "product" and data["proposal"]["version"] == 1:
            sections = data["proposal"]["sections"]
            reply["issues"] = [
                {"severity": "blocking", "description": "缺少经确认的本地数据清理流程",
                 "suggested_fix": "补充清理流程及通知取消行为", "affected_sections": ["A.process"],
                 "evidence_ids": list(sections["A.architecture"])},
                {"severity": "non_blocking", "description": "可以完善研发工时说明",
                 "suggested_fix": "补充工时登记方法", "evidence_ids": list(sections["A.cost_estimate"]["basis"])},
            ]
        if task["job"] == "solution_revision":
            assert data["revision_mode"] == "text_edits"
            assert data["sections"].keys() == {"A.architecture", "A.process", "A.risks"}
            assert {item["target_section"] for item in data["required_remediation"]} == {"A.architecture", "A.risks"}
            assert not data.keys() & {"brief", "meeting", "review_issues", "section_evidence"}
            if "correction" not in task:
                return reply | {"sections": {"A.process": "错误的流程类型"}}
            process_id, = data["sections"]["A.process"][0]
            reply["replacements"][process_id] = first_step
            reply["additions"] = [{"section_id": "A.architecture", "text": architecture_note},
                                  {"section_id": "A.process", "text": process_note}]
            reply["explanation"] = "记录本地清理责任、操作确认和通知取消。"
        return reply

    state = start(store, settings, client=EditedMock(remediate))
    assert state.stage == Stage.HUMAN_APPROVAL, state.error
    first, revised = state.proposals
    assert revised.options[0].process == [first_step, *first.options[0].process[1:], process_note]
    architecture = f"{first.options[0].architecture}\n{architecture_note}"
    assert revised.options[0].architecture == architecture
    for links in (revised.decision_links, revised.source_links):
        quotes = [link.implementation for link in links if link.section_id == "A.architecture"]
        assert quotes and set(quotes) == {architecture}
    assert any(link.section_id == "A.process" and first_step in link.implementation for link in revised.decision_links)
    assert not check_run_solution(state, revised)
    calls = [event["data"] for event in store.events(state.run_id, "model_call")
             if event["data"]["job"] == "solution_revision"]
    assert [call["outcome"] for call in calls] == ["invalid", "ok"]
    assert "sections (extra_forbidden)" in calls[0]["error"]


def test_solution_links_selects_whole_evidence_items_and_merges_duplicates(store, settings):
    extra = "列表包含课程名称。\n展开后显示课程时间。"

    def select_evidence(task, reply):
        data = task["data"]
        if task["job"] == "solution_option":
            reply["goals"].append(extra)
        if task["job"] == "solution_links":
            assert all(item["section_id"] != "A.name" for item in data["section_evidence"].values())
            for identifiers in reply["source_evidence"].values():
                identifiers.append(identifiers[0])
        return reply

    state = start(store, settings, client=EditedMock(select_evidence))
    assert state.stage == Stage.HUMAN_APPROVAL, state.error
    proposal = state.proposals[0]
    assert not check_run_solution(state, proposal)
    goals = [link for link in proposal.source_links if link.section_id == "A.goals"]
    assert goals and all(link.implementation == "\n".join(proposal.options[0].goals) for link in goals)


@pytest.mark.parametrize("bad_quote", [False, True])
def test_resume_revision_cleans_invalid_and_duplicate_links(demo, store, bad_quote):
    first = demo.proposals[0]
    expected_decisions = first.decision_links.copy()
    expected_sources = {(link.source_id, link.section_id): link.implementation for link in first.source_links}
    source = next(link for link in first.source_links if link.section_id == "A.goals")
    title = next(key for key in demo.brief.source_facts() if "/title/" in key)
    first.source_links.append(SourceLink(source_id=title, section_id="A.name", implementation=first.options[0].name))
    first.decision_links.append(first.decision_links[0].model_copy())
    if bad_quote:
        source.implementation = "不完整的章节摘要"
    first.validation_errors = check_run_solution(demo, first)
    assert len(first.validation_errors) == 2 + bad_quote

    demo.proposals = [first]
    demo.scorecards = []
    demo.stage, demo.failed_stage, demo.recoverable = Stage.FAILED, Stage.SOLUTION_REVISION, True
    store.save(demo, "test_failed_revision")
    retry_failed(store, demo)
    calls = []

    def revise(task, reply):
        calls.append(task["job"])
        evidence = task["data"]["section_evidence"]
        return {"source_evidence": {source.source_id: [key for key, item in evidence.items()
                                                       if item["section_id"] == source.section_id]},
                "explanation": "改引建设目标实际正文"}

    class ReachedValidation(Exception):
        pass

    def stop_at_validation(kind, event):
        if kind == "transition" and event["to"] == Stage.SOLUTION_VALIDATION:
            raise ReachedValidation

    with pytest.raises(ReachedValidation):
        advance(store, demo, EditedMock(revise), on_event=stop_at_validation)
    assert calls == (["solution_revision"] if bad_quote else [])
    repaired = store.load(demo.run_id).proposals[-1]
    assert repaired.version == 2 and not check_run_solution(demo, repaired)
    assert repaired.decision_links == expected_decisions
    assert {(link.source_id, link.section_id): link.implementation for link in repaired.source_links} == expected_sources


def test_mapping_timeout_keeps_feedback_and_resumes_for_mixed_repair(demo, store):
    state = demo
    original = state.proposals[-1]
    decision = state.meeting.active_decisions[0]
    decision.decision = "；".join([
        "课表应支持录入课程名称与地点，并能在保存后通过列表和日历查找该课程" * 2,
        "排课发生时间冲突时须提示相互重叠的课程，并保留用户能修正的录入内容" * 2,
        "验收时用固定测试档案演示保存、查找和冲突恢复，记录实际结果" * 2,
    ]) + "。"
    decision_id = decision.decision_id
    parent_id = f"{decision_id}/A"
    first_part = f"{parent_id}#1"
    source_id = next(link.source_id for link in original.source_links if "/target_users/" in link.source_id)
    decision_detail = "A.acceptance 缺少课表冲突恢复走查"
    source_detail = "映射需明确学生可访问的功能"
    decision_feedback = f"{parent_id}#3：{decision_detail}"
    source_feedback = f"{source_id}/A：{source_detail}"
    state.stage = Stage.SOLUTION_VALIDATION
    state.mapping_validation_work = None
    config = Settings.for_run(state.configuration)
    config.model.retries = 2
    config.model.retry_delay_seconds = 0
    state.configuration = config.model_dump(mode="json")
    store.save(state, "test_semantic_mapping")

    observed = []
    clauses = {}

    def interrupt_one_clause(task, reply):
        assert task["job"] == "solution_mapping"
        data = task["data"]
        for check in data["checks"]:
            for link in check.get("links", []):
                assert set(link) == {"section_id", "evidence_ids"}
                assert link["section_id"] in data["section_evidence"]
            if check["check_id"].startswith(parent_id + "#"):
                assert check["decision_context"] == decision.decision
                clauses[check["check_id"]] = check["decision"]
        batch = "、".join(check["check_id"] for check in data["checks"])
        observed.append(batch)
        if any(check["check_id"] in {parent_id, first_part} for check in data["checks"]):
            raise TimeoutError
        findings = []
        if batch == f"{parent_id}#3":
            findings.append({"check_id": batch, "kind": "missing_coverage", "detail": decision_detail})
        if any(check.get("source_id") == source_id for check in data["checks"]):
            findings.append({"check_id": f"{source_id}/A", "kind": "missing_coverage", "detail": source_detail})
        return {"findings": findings}

    advance(store, state, EditedMock(interrupt_one_clause))
    saved = store.load(state.run_id)
    assert saved.stage == Stage.FAILED and saved.recoverable
    assert "".join(clauses[key] for key in sorted(clauses)) == decision.decision
    assert observed.count(first_part) == 1 and observed.index(f"{parent_id}#3") > observed.index(first_part)
    progress = run_summary(saved)["mapping_validation"]
    assert progress["pending_batches"] == [first_part]
    assert set(progress["failed_batches"]) == {first_part}
    assert {error for item in progress["feedback"] for error in item["errors"]} == {decision_feedback, source_feedback}
    older_snapshot = saved.model_copy(deep=True)
    older_snapshot.mapping_validation_work.batch_ids = []
    assert run_summary(older_snapshot)["mapping_validation"] == progress

    def finish_and_repair(task, reply):
        data = task["data"]
        if task["job"] == "solution_mapping":
            assert [check["check_id"] for check in data["checks"]] == [first_part]
            return reply
        assert task["job"] == "solution_mapping_repair"
        assert [entry["decision_id"] for entry in data["decisions"]] == [decision_id]
        assert set(data["source_facts"]) == {source_id}
        assert data["repair_targets"] == {decision_id: "decision", source_id: "source"}
        reply["repairs"][decision_id]["additions"] = [{"section_id": "A.acceptance", "text": "验收课表冲突恢复。"}]
        reply["repairs"][source_id] = {
            "additions": [{"section_id": "A.architecture", "text": "学生可以在课程模块查询课程并录入作业。"}],
        }
        return reply

    class ReachedValidation(Exception):
        pass

    def stop_at_validation(kind, event):
        if kind == "transition" and event["to"] == Stage.SOLUTION_VALIDATION:
            raise ReachedValidation

    retry_failed(store, saved, model_timeout=180)
    with pytest.raises(ReachedValidation):
        advance(store, saved, EditedMock(finish_and_repair), on_event=stop_at_validation)
    revised = store.load(state.run_id).proposals[-1]
    assert revised.version == original.version + 1 and not check_run_solution(saved, revised)
    assert "验收课表冲突恢复。" in revised.options[0].acceptance
    original_sections = {link.section_id for link in original.source_links if link.source_id == source_id}
    assert {link.section_id for link in revised.source_links if link.source_id == source_id} == original_sections | {"A.architecture"}
    assert any(link.source_id != source_id and link.section_id == "A.architecture"
               and link.implementation == revised.options[0].architecture for link in revised.source_links)


@pytest.mark.parametrize("resume_old_failure", [False, True])
def test_mapping_splits_server_failed_batch_and_keeps_saved_feedback(demo, store, resume_old_failure):
    state = demo
    proposal = state.proposals[-1]
    requests = run_mapping_requests(state, proposal, set())
    failed_id, failed = next((key, request) for key, request in requests.items()
                             if len(request["checks"]) > 1 and "source_context" in request)
    children = split_mapping_batch(failed, split_decisions=True)
    saved_id = next(key for key in requests if key != failed_id)
    feedback = f"{state.meeting.active_decisions[0].decision_id} 的方案引用需要复核"
    settings = Settings.for_run(state.configuration)
    settings.model.retries = 2
    settings.model.retry_delay_seconds = 0
    state.configuration = settings.model_dump(mode="json")
    state.stage = Stage.SOLUTION_VALIDATION
    work = MappingValidationWork(fingerprint=mapping_fingerprint(settings, requests), proposal_version=proposal.version,
                                 batch_ids=list(requests), results={saved_id: GateAssessment(errors=[feedback])})
    state.mapping_validation_work = work
    if resume_old_failure:
        state.stage, state.failed_stage, state.recoverable = Stage.FAILED, Stage.SOLUTION_VALIDATION, True
        state.error = (f"语义复核批次 {failed_id}。technical_expert 的 solution_mapping 在 3 次尝试后失败。"
                       "模型请求失败 (InternalServerError)")
        work.failures[failed_id] = state.error
    store.save(state, "test_mapping_server_failure")
    if resume_old_failure:
        retry_failed(store, state)
        assert work.split_batches == {failed_id}
        assert work.results[saved_id].errors == [feedback] and failed_id not in work.failures

    attempted = []
    response = httpx.Response(503, request=httpx.Request("POST", "https://fixture.invalid/v1/chat/completions"))

    def check(task, reply):
        assert task["job"] == "solution_mapping"
        data = task["data"]
        batch_id = "、".join(item["check_id"] for item in data["checks"])
        attempted.append(batch_id)
        if batch_id == failed_id:
            raise InternalServerError("fixture server detail", response=response, body=None)
        if batch_id in children:
            original_context = children[batch_id].get("source_context")
            if original_context is None:
                assert "source_context" not in data
            else:
                assert data["source_context"]["decisions"] == original_context["decisions"]
                assert {key: fact["value"] for key, fact in data["source_context"]["facts"].items()} == {
                    key: fact["value"] for key, fact in original_context["facts"].items()
                }
        return reply

    class ReachedRepair(Exception):
        pass

    def stop(kind, event):
        if kind == "transition" and event["to"] == Stage.SOLUTION_REVISION:
            raise ReachedRepair

    with pytest.raises(ReachedRepair):
        advance(store, state, EditedMock(check), on_event=stop)
    saved = store.load(state.run_id)
    assert saved.proposals[-1].version == proposal.version
    assert saved.proposals[-1].validation_errors == [feedback]
    assert saved.mapping_validation_work.split_batches == {failed_id}
    assert children.keys() <= saved.mapping_validation_work.results.keys() and saved_id not in attempted
    assert attempted.count(failed_id) == (0 if resume_old_failure else 3)
    if not resume_old_failure:
        event, = store.events(state.run_id, "solution_mapping_split")
        assert event["data"]["reason"] == "server_error"
        failures = [entry["data"] for entry in store.events(state.run_id, "model_call")
                    if entry["data"].get("check_id") == failed_id and entry["data"]["outcome"] == "api_error"]
        assert [event["http_status"] for event in failures] == [503, 503, 503]
        assert all("fixture server detail" not in event["error"] for event in failures)


def test_mapping_feedback_uses_the_single_check_to_recover_a_missing_source_id():
    decision = {"kind": "decision", "decision_id": "DEC-003", "links": [{"section_id": "A.acceptance"}]}
    source = {"kind": "source", "source_id": "IDEA-001/constraints/1", "links": [{"section_id": "A.process"}]}
    feedback = ["A.acceptance 缺少验收口径", "A.process 缺少失败处理"]
    assert mapping_batch_feedback({"checks": [decision]}, feedback) == [f"DEC-003：{feedback[0]}", feedback[1]]
    assert mapping_batch_feedback({"checks": [source]}, feedback) == [feedback[0], f"IDEA-001/constraints/1：{feedback[1]}"]
    assert mapping_batch_feedback({"checks": [decision, source]}, feedback) == feedback


def test_retry_failed_source_repair_rechecks_only_batches_with_old_source_feedback(demo, store):
    state = demo
    proposal = state.proposals[-1]
    source_id = next(link.source_id for link in proposal.source_links if "/target_users/" in link.source_id)
    source = state.brief.source_facts()[source_id][1]
    source.quote = f"{source.value}、另一条独立确认的用户要求"
    feedback = f"{source_id}/A：用户范围需要复核"
    old_requests = run_mapping_requests(state, proposal, set(), include_source_context=False)
    failed_batch = next(key for key, request in old_requests.items()
                        if any(check.get("decision_id") == source_id for check in request["checks"]))
    settings = Settings.for_run(state.configuration)
    state.mapping_validation_work = MappingValidationWork(
        fingerprint=mapping_fingerprint(settings, old_requests), proposal_version=proposal.version,
        batch_ids=list(old_requests), results={key: GateAssessment(errors=[feedback] if key == failed_batch else [])
                                              for key in old_requests},
    )
    proposal.validation_errors = [feedback]
    state.mapping_repair_ids = [source_id]
    state.stage, state.failed_stage, state.recoverable = Stage.FAILED, Stage.SOLUTION_GENERATION, True
    store.save(state, "test_failed_source_repair")

    retry_failed(store, state)
    assert state.stage == Stage.SOLUTION_VALIDATION and not state.mapping_repair_ids
    assert run_summary(state)["mapping_validation"]["pending_batches"] == [failed_batch]
    source = state.brief.source_facts()[source_id][1]
    calls = []

    def verify_source_context(task, reply):
        assert task["job"] == "solution_mapping"
        data = task["data"]
        check = next(check for check in data["checks"] if check.get("source_id") == source_id)
        assert "decision_id" not in check
        assert check["requirement"] == source.value
        assert data["source_context"]["facts"][source_id] == {"value": source.value}
        calls.append("、".join(check["check_id"] for check in data["checks"]))
        return reply

    class ReachedReview(Exception):
        pass

    def stop_at_review(kind, event):
        if kind == "transition" and event["to"] == Stage.INDEPENDENT_REVIEW:
            raise ReachedReview

    with pytest.raises(ReachedReview):
        advance(store, state, EditedMock(verify_source_context), on_event=stop_at_review)
    assert calls == [failed_batch]
    assert store.load(state.run_id).proposals[-1].version == proposal.version


def test_mapping_retry_rechecks_old_findings_then_patches_existing_text(demo, store):
    state = demo
    proposal = state.proposals[-1]
    decision = next(link for link in proposal.decision_links if link.section_id == "A.architecture")
    decision_id = decision.decision_id
    supporting_id = next(link.decision_id for link in proposal.decision_links if link.decision_id != decision_id)
    original_text = proposal.options[0].architecture
    updated_text = f"{original_text}，校方接口待校方确认。"
    prior_requests = run_mapping_requests(state, proposal, set())
    failed, = [key for key, payload in prior_requests.items()
               if any(check.get("decision_id") == decision_id for check in payload["checks"])]
    passed_id, passed_check = next((key, check) for key, payload in prior_requests.items() if key != failed
                                   for check in payload["checks"] if check["kind"] == "source")
    source_id = passed_check["source_id"]
    section = passed_check["links"][0]["section_id"]
    feedback = f"{decision_id}/A：A.architecture 的方案正文需要检查"
    old_pass = f"{source_id}/A：{section} 已覆盖本条来源，未见遗漏或与相关决定冲突。"
    settings = Settings.for_run(state.configuration)
    state.mapping_revisions = settings.workflow.max_validation_revisions
    state.mapping_validation_work = MappingValidationWork(
        fingerprint=mapping_fingerprint(settings, prior_requests, previous_review=True), proposal_version=proposal.version,
        batch_ids=list(prior_requests),
        results={key: GateAssessment(errors=[feedback] if key == failed else [old_pass] if key == passed_id else [])
                 for key in prior_requests},
    )
    proposal.validation_errors = [feedback, old_pass]
    state.stage, state.failed_stage = Stage.FAILED, Stage.SOLUTION_VALIDATION
    state.error = "方案映射校验超过有限重写次数"
    store.save(state, "test_old_mapping_findings")
    retry_failed(store, state)
    assert state.stage == Stage.SOLUTION_VALIDATION
    assert set(run_summary(state)["mapping_validation"]["pending_batches"]) == {failed, passed_id}
    assert state.mapping_validation_work.repair_on_resume

    def check_and_patch(task, reply):
        data = task["data"]
        if task["job"] == "solution_mapping":
            for check in data["checks"]:
                if check.get("decision_id") == decision_id:
                    assert list(data["section_evidence"]["A.architecture"].values()) == [original_text]
                    return {"findings": [{"check_id": check["check_id"], "kind": "missing_coverage",
                                          "detail": f"A.architecture 缺少接口待确认条件，{supporting_id} 范围仍适用。"}]}
            return reply
        assert task["job"] == "solution_mapping_repair"
        assert data["repair_targets"] == {decision_id: "decision"}
        assert data["replaceable_sections"] == ["A.architecture"]
        evidence_id, = data["sections"]["A.architecture"]
        assert any(link["evidence_ids"] == [evidence_id] for link in data["decision_links"])
        return reply | {"replacements": {evidence_id: updated_text}}

    class Patched(Exception):
        pass

    def stop(kind, event):
        if kind == "transition" and event["to"] == Stage.SOLUTION_VALIDATION:
            raise Patched

    with pytest.raises(Patched):
        advance(store, state, EditedMock(check_and_patch), on_event=stop)
    saved = store.load(state.run_id)
    updated = saved.proposals[-1]
    assert updated.version == proposal.version + 1
    assert updated.revised_sections == ["A.architecture"]
    assert updated.options[0].architecture == updated_text and not check_run_solution(saved, updated)
    assert all(link.implementation == updated_text
               for link in updated.source_links if link.section_id == "A.architecture")
    catalog = review_material(proposal)[1]
    unchanged_ids = [key for key, item in catalog.items()
                     if any(item.section_id == link.section_id and item.quote == link.implementation
                            for link in proposal.decision_links if link.decision_id == decision_id)]
    noop = MappingRepairById.model_validate({"repairs": {decision_id: {"evidence_ids": unchanged_ids}}})
    with pytest.raises(ValueError, match="与待修版本相同"):
        repair_mapping(state, proposal, noop, [decision_id])


def test_split_decision_rechecks_removal_and_adds_existing_evidence_without_rewriting(demo, store):
    state = demo
    original = state.proposals[-1]
    option = original.options[0]
    decision = state.meeting.active_decisions[0]
    decision.decision = "；".join([
        "录入课程时按课表时间校验冲突，保存前让学生查看有冲突的项目。" * 3,
        "保存课程、作业和任务状态，重新进入移动端时核实最近修改已保留。" * 3,
        "保留独立的作业完成状态，在总览和列表中展示修改结果。" * 3,
    ])
    key = decision.decision_id
    original.decision_links = [link for link in original.decision_links if link.decision_id != key] + [
        DecisionLink(decision_id=key, section_id="A.process", implementation=option.process[0]),
        DecisionLink(decision_id=key, section_id="A.core_functions", implementation=option.core_functions[0]),
    ]
    state.stage = Stage.SOLUTION_VALIDATION
    state.mapping_validation_work = None
    store.save(state, "test_split_link_scope")
    relevance_checks = []
    body_edits = []

    def review(task, reply):
        data = task["data"]
        if task["job"] == "solution_mapping_link_relevance":
            assert data["decision"] == decision.decision
            assert {row["quote"] for row in data["evidence"].values()} == {option.process[0]}
            relevance_checks.append(data["check_id"])
            return {"irrelevant_evidence_ids": []}
        if task["job"] != "solution_mapping":
            body_edits.append(task["job"])
            return reply
        if data["proposal"]["version"] != original.version:
            return reply
        for check in data["checks"]:
            if check["check_id"] == f"{key}/A":
                raise TimeoutError
            if check["check_id"] == f"{key}/A#2":
                anchor = check["links"][0]["evidence_ids"][0]
                return {"findings": [{"check_id": check["check_id"], "kind": "irrelevant_evidence",
                                      "detail": "A.process 对本分项无关。", "evidence_ids": [anchor]}]}
            if check["check_id"] == f"{key}/A#3":
                evidence_id = next(iter(data["section_evidence"]["A.core_functions"][1]))
                return {"findings": [{"check_id": check["check_id"], "kind": "missing_link",
                                      "detail": "A.core_functions 已有作业状态条款，需补引。", "evidence_ids": [evidence_id]}]}
        return reply

    class Rechecked(Exception):
        pass

    def stop(kind, event):
        if kind == "transition" and event["to"] == Stage.INDEPENDENT_REVIEW:
            raise Rechecked

    with pytest.raises(Rechecked):
        advance(store, state, EditedMock(review), on_event=stop)
    saved = store.load(state.run_id)
    updated = saved.proposals[-1]
    assert relevance_checks == [f"{key}/A#2"] and not body_edits
    assert updated.version == original.version + 1 and updated.options == original.options
    assert next(link for link in updated.decision_links if link.decision_id == key and link.section_id == "A.process") == (
        original.decision_links[-2]
    )
    coverage = next(link for link in updated.decision_links if link.decision_id == key and link.section_id == "A.core_functions")
    assert coverage.implementation.splitlines() == option.core_functions[:2]
    assert updated.revised_sections == ["A.core_functions"] and not updated.validation_errors
    assert not check_run_solution(saved, updated)


def test_issue_limit_pauses_without_drafting_srs(store, settings):
    settings.workflow.max_review_revisions = 1

    def still_blocked(task, reply):
        if task["job"] == "issue_review" and task["data"]["reviewer"] == "technical" and reply["issue_checks"]:
            return reply | {"verdict": "pass", "issue_checks": dict.fromkeys(reply["issue_checks"], "open")}
        return reply

    state = start(store, settings, client=EditedMock(still_blocked))
    assert state.stage == Stage.HUMAN_ESCALATION
    assert state.escalation == "review" and not state.specs
    assert state.review_revisions == 1
    assert state.scorecards[-1].open_review_issues


def test_required_specialist_has_own_review(store, settings):
    def trigger(task, reply):
        if task["job"] == "issue_review" and task["data"]["reviewer"] == "product":
            reply["required_specialists"] = {"security": "需要核实设备端数据清理策略"}
        return reply

    state = start(store, settings, client=EditedMock(trigger))
    assert state.stage == Stage.HUMAN_APPROVAL, state.error
    assert state.scorecards[-1].required_reviewers == ["product", "technical", "security"]
    assert {review.reviewer for review in state.scorecards[-1].reviews} == set(state.scorecards[-1].required_reviewers)


def test_model_failure_resumes_only_missing_issue_review(store, settings):
    class InterruptedTechnicalReview(MockModelClient):
        async def answer(self, task):
            if task["job"] == "issue_review" and task["data"]["reviewer"] == "technical":
                raise ConnectionError("injected interruption")
            return await super().answer(task)

    state = start(store, settings, client=InterruptedTechnicalReview())
    assert state.stage == Stage.FAILED and state.failed_stage == Stage.INDEPENDENT_REVIEW
    assert [item.reviewer for item in state.pending_reviews] == ["product"]
    assert not state.scorecards and not state.specs
    first_revision = state.revision
    retry_failed(store, state)
    state = advance(store, store.load(state.run_id))
    assert state.stage == Stage.HUMAN_APPROVAL, state.error
    review_events = [event["data"] for event in store.events(state.run_id, "independent_review")
                     if event["revision"] > first_revision and event["data"]["proposal_version"] == 1]
    assert [data["reviewer"] for data in review_events] == ["technical"]


def test_review_evidence_repairs_only_pending_findings_and_derives_verdict(demo, store):
    state = demo
    proposal = state.proposals[-1]
    state.stage = Stage.INDEPENDENT_REVIEW
    state.scorecards = []
    state.specs = []
    store.save(state, "test_independent_review")
    evidence_calls = []

    def initial_review(task, reply):
        data = task["data"]
        if task["job"] == "issue_review" and data["reviewer"] == "product":
            sections = data["proposal"]["sections"]
            (goal,) = sections["A.goals"][0]
            risk = next(iter(sections["A.risks"][0]["description"]))
            stale = goal.replace(f"-v{proposal.version}-", f"-v{proposal.version - 1}-")
            assert stale != goal
            return {"verdict": "pass", "issues": [
                {"severity": "non_blocking", "description": "当前证据", "suggested_fix": "补示例",
                 "target_section": "A.risks", "evidence_ids": [goal]},
                {"severity": "blocking", "description": "跨章引用", "suggested_fix": "完善风险说明",
                 "evidence_ids": [risk, goal]},
                {"severity": "non_blocking", "description": "旧版本引用", "suggested_fix": "完善目标说明",
                 "affected_sections": ["A.goals"], "evidence_ids": [stale]},
            ]}
        if task["job"] == "issue_evidence":
            description = data["issue"]["description"]
            evidence_calls.append(description)
            if description == "跨章引用":
                assert set(data["evidence_options"]) == {"A.risks", "A.goals"}
                return {"evidence_ids": [next(iter(data["evidence_options"]["A.risks"]))]}
            assert set(data["evidence_options"]) == {"A.goals"}
        return reply

    advance(store, state, EditedMock(initial_review))
    saved = store.load(state.run_id)
    assert saved.stage == Stage.FAILED and saved.failed_stage == Stage.INDEPENDENT_REVIEW and saved.recoverable
    assert evidence_calls == ["跨章引用", "旧版本引用"]
    review_status = run_summary(saved)["independent_review"]
    assert review_status["completed_reviewers"] == ["technical"]
    assert review_status["pending_reviewers"] == ["product"]
    assert set(review_status["pending_evidence"]["product"]) == {3}

    def complete_missing_evidence(task, reply):
        data = task["data"]
        assert task["job"] == "issue_evidence" and data["issue"]["description"] == "旧版本引用"
        evidence_calls.append(data["issue"]["description"])
        return {"evidence_ids": [next(iter(data["evidence_options"]["A.goals"]))]}

    class ReachedAggregation(Exception):
        pass

    def stop_at_aggregation(kind, event):
        if kind == "transition" and event["to"] == Stage.REVIEW_AGGREGATION:
            raise ReachedAggregation

    retry_failed(store, saved)
    with pytest.raises(ReachedAggregation):
        advance(store, saved, EditedMock(complete_missing_evidence), on_event=stop_at_aggregation)
    persisted = store.load(state.run_id)
    assert persisted.stage == Stage.REVIEW_AGGREGATION and not persisted.issue_review_work
    assert evidence_calls == ["跨章引用", "旧版本引用", "旧版本引用"]
    product = next(review for review in persisted.pending_reviews if review.reviewer == "product")
    assert product.verdict == "needs_revision"
    assert [issue.target_section for issue in product.issues] == ["A.goals", "A.risks", "A.goals"]
    assert all(issue.evidence and all(item.section_id == issue.target_section for item in issue.evidence)
               for issue in product.issues)


def test_four_confirmed_fields_enter_discussion_without_other_questions(store, settings):
    def core_only(task, reply):
        if task["job"] == "idea":
            reply["fields"] = {key: reply["fields"][key] for key in task["data"]["required_core_fields"]}
            reply["questions"] = {"title": "项目名称是什么？", "stakeholders": "有哪些相关方？"}
        return reply

    settings.workflow.max_agenda_messages = 1
    state = start(store, settings, client=EditedMock(core_only))
    assert state.brief is not None
    assert state.brief.completeness == 0.4 and not state.brief.questions
    assert state.stage == Stage.HUMAN_ESCALATION and state.escalation == "discussion"


def test_clarification_only_asks_for_needed_constraint_and_keeps_answer(store, settings):
    gap = "必须支持的最低系统版本"
    answer = "最低支持 Android 14"

    def critical_gap(task, reply):
        if task["job"] != "idea":
            return reply
        if answer in task["data"]["supplements"]:
            reply["fields"]["constraints"].append({"value": answer, "quote": answer})
            reply["resolved_pending"] = {gap: answer}
        else:
            reply["pending_items"] = [{"field": "constraints", "summary": gap, "blocking_reason": "technical"}]
            reply["questions"] = {"constraints": "必须支持哪个最低系统版本？", "stakeholders": "谁维护？"}
        return reply

    client = EditedMock(critical_gap)
    settings.workflow.max_agenda_messages = 1
    state = start(store, settings, client=client)
    assert state.stage == Stage.WAITING_FOR_USER
    assert state.brief is not None
    assert list(state.brief.questions) == ["constraints"]
    respond(store, state, "clarify", "测试操作者", answer)
    state = advance(store, store.load(state.run_id), client)
    assert state.brief is not None
    assert state.stage != Stage.WAITING_FOR_USER
    assert not state.brief.pending_items and answer in state.brief.confirmed_constraints


def test_direct_sources_support_requirements_without_a_meeting(store, settings):
    def no_agenda(task, reply):
        return {"items": []} if task["job"] == "agenda" else reply

    state = start(store, settings, client=EditedMock(no_agenda))
    assert state.stage == Stage.HUMAN_APPROVAL, state.error
    assert not state.meeting.consensus
    assert all(row.input_source_ids and not row.decision_ids for row in state.specs[-1].traceability.rows)


def test_requirements_outline_splits_truncation_and_reuses_validated_links(demo, store):
    state = demo
    state.stage = Stage.REQUIREMENTS_GENERATION
    state.specs = []
    state.requirements_work = None
    config = Settings.for_run(state.configuration)
    config.model.retries = 1
    config.model.retry_delay_seconds = 0
    state.configuration = config.model_dump(mode="json")
    store.save(state, "test_outline_start")
    material, _ = requirements_context(state)
    links = requirements_outline_links(state, material)
    first = requirements_outline_batches(links)[0]
    left, right = split_requirements_outline(first, links)
    parent_id, left_id, right_id = ["、".join(keys) for keys in (first, left, right)]

    class InterruptedOutline(MockModelClient):
        def __init__(self):
            super().__init__()
            self.attempts = []

        async def create(self, messages, **kwargs):
            task = json.loads(messages[-1].content)
            assert task["job"] == "requirements_plan"
            batch = task["data"]["batch"]
            self.attempts.append(batch)
            if batch == right_id:
                raise ConnectionError
            reply = await super().create(messages, **kwargs)
            if batch == parent_id:
                return reply.model_copy(update={"finish_reason": "length", "content": '{"items":['})
            if batch == left_id and "correction" not in task:
                content = {"items": [{"kind": "FR", "name": "未映射条目", "intent": "核实范围", "link_ids": ["L9999"]}]}
                return reply.model_copy(update={"content": json.dumps(content)})
            return reply

    client = InterruptedOutline()
    advance(store, state, client)
    failed = store.load(state.run_id)
    assert failed.failed_stage == Stage.REQUIREMENTS_GENERATION and failed.recoverable
    assert failed.requirements_work.plan is None and not failed.specs
    progress = failed.requirements_work.outline
    assert parent_id in progress.split_batches and left_id in progress.batches and right_id not in progress.batches
    assert client.attempts.count(parent_id) == 1 and client.attempts.count(left_id) == 2
    previous = set(progress.batches)
    retried = []

    def continue_outline(task, reply):
        assert task["job"] == "requirements_plan"
        retried.append(task["data"]["batch"])
        return reply

    class OutlineSaved(Exception):
        pass

    def stop(kind, event):
        if kind == "requirements_plan_saved":
            raise OutlineSaved

    retry_failed(store, failed)
    with pytest.raises(OutlineSaved):
        advance(store, failed, EditedMock(continue_outline), on_event=stop)
    ready = store.load(state.run_id)
    assert right_id in retried and parent_id not in retried and previous.isdisjoint(retried)
    assert ready.requirements_work.outline is None
    plan = ready.requirements_work.plan
    check_requirements_plan(plan, material)
    assert all(item.name != "未映射条目" for item in plan.items)
    for item in plan.items:
        assert all(any(section in material["source_sections"][key] for section in item.solution_sections)
                   for key in item.source_ids)


def test_historical_versions_and_scores_are_readable():
    archived = ROOT / "examples" / "demo"
    proposal = SolutionProposal.model_validate_json((archived / "SolutionProposal-v002.json").read_text(encoding="utf-8"))
    card = Scorecard.model_validate_json((archived / "Scorecard-v002.json").read_text(encoding="utf-8"))
    assert len(proposal.options) == 2 and not proposal.alternative_reason
    assert len(card.reviews) == 5 and card.weighted_score == 4.25


def test_material_alternative_is_kept_with_reason_and_recommended_option(store, settings):
    reason = "第二种实现增加离线同步适配层，需要额外验证授权和冲突解决"

    def tradeoff(task, reply):
        if task["job"] == "solution_directions":
            alternative = option("B", False)
            reply["options"].append({"option_id": "B", "name": alternative["name"], "approach": alternative["architecture"]})
            reply.update(alternative_reason=reason, comparison=["A 独立本地运行，B 预留同步适配层"])
        return reply

    state = start(store, settings, client=EditedMock(tradeoff))
    assert state.stage == Stage.HUMAN_APPROVAL, state.error
    proposal = state.proposals[-1]
    assert [item.option_id for item in proposal.options] == ["A", "B"]
    assert proposal.recommended_option_id == "A" and proposal.alternative_reason == reason
    assert proposal.options[1] == state.proposals[0].options[1]


def test_scope_change_requires_human_and_updates_only_after_approval(store, settings):
    def needs_scope_change(task, reply):
        data = task["data"]
        if task["job"] == "issue_review" and data["reviewer"] == "product" and data["proposal"]["version"] == 1:
            old = next(item for item in data["consensus"] if item["agenda_id"] == "AG-001")
            example = data["proposal"]["sections"]["A.core_functions"][0]
            reply |= {"verdict": "needs_revision", "issues": [{
                "severity": "blocking", "target_section": "A.core_functions", "description": "首版课表需明确教室显示",
                "suggested_fix": "在课表增加教室字段的显示", "evidence_ids": list(example),
                "related_decisions": [old["decision_id"]],
                "change_request": {"source_ids": [old["decision_id"]], "impact": "首版课表界面与数据字段"},
            }]}
        if task["job"] == "solution_revision":
            approved = next(item for item in data["meeting"]["consensus"] if item["decided_by"] == "human")
            reply["sections"]["A.core_functions"] = [*data["sections"]["A.core_functions"], approved["decision"]]
            reply["decision_links"] = [
                link for link in data["decision_links"] if link["decision_id"] not in approved["supersedes"]
            ] + [{"decision_id": approved["decision_id"], "section_id": "A.core_functions",
                  "implementation": approved["decision"]}]
        return reply

    client = EditedMock(needs_scope_change)
    state = start(store, settings, client=client)
    assert state.stage == Stage.HUMAN_ESCALATION and len(state.proposals) == 1
    original = state.meeting.consensus[0].decision
    request, = review_change_requests(state)
    assert list(request["originals"].values()) == [original]
    with pytest.raises(ValueError, match="问题编号"):
        respond(store, state, "decide-review", "审批人", "首版课表显示教室", issue_id="UNKNOWN")
    accepted = respond(store, state, "decide-review", "审批人", "首版课表显示教室", issue_id=request["issue_id"])
    assert state.meeting.consensus[0].status == "superseded"
    assert state.meeting.consensus[0].decision == original
    changed = state.meeting.consensus[-1]
    assert changed.human_decision_id == accepted.decision_id and changed.supersedes == ["DEC-001"]
    state = advance(store, store.load(state.run_id), client)
    assert state.stage == Stage.HUMAN_APPROVAL, state.error
    assert "首版课表显示教室" in state.proposals[-1].options[0].core_functions
    assert changed.decision_id in state.specs[-1].traceability.reverse
    assert accepted.decision_id in state.specs[-1].traceability.reverse


def test_approval_binds_content_and_revised_version_requires_new_approval(demo, store):
    spec = demo.specs[-1]
    spec.overview.core_value += "未经再校验的修改"
    with pytest.raises(ValueError, match="变更"):
        respond(store, demo, "approve", "审批人", "确认", spec.version)
    demo = store.load(demo.run_id)
    spec = demo.specs[-1]
    approval = respond(store, demo, "approve", "审批人", "已查看第 1 版", spec.version)
    assert not frozen_spec_errors(spec, demo.run_id, allow_mock=True)
    edited = spec.model_copy(deep=True)
    edited.requirements[0].tests.clear()
    assert spec_integrity_errors(edited)
    assert frozen_spec_errors(edited, demo.run_id, allow_mock=True)
    respond(store, demo, "revise-spec", "审批人", "修订验收描述", version=1)
    revised = advance(store, store.load(demo.run_id))
    assert revised.stage == Stage.HUMAN_APPROVAL, revised.error
    assert revised.specs[0].approval_id == approval.decision_id
    assert revised.specs[-1].version == 2 and revised.specs[-1].approval_id is None
    assert frozen_spec_errors(revised.specs[-1], revised.run_id, allow_mock=True)
    with pytest.raises(ValueError, match="版本"):
        respond(store, revised, "approve", "审批人", "审批修订版", version=1)
    latest = respond(store, revised, "approve", "审批人", "已查看第 2 版", version=2)
    assert latest.spec_digest != approval.spec_digest
    assert not frozen_spec_errors(revised.specs[-1], revised.run_id, allow_mock=True)
