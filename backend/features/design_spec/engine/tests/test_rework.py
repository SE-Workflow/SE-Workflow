import asyncio
from types import SimpleNamespace

import pytest

from idea2req import issue_ledger as ledger
from idea2req.config import Settings
from idea2req.issue_ledger import blocked, close, observe, record_checks, record_review
from idea2req.loop_budget import assess, budget, schedule
from idea2req.mock import MockModelClient
from idea2req.model import ModelGateway
from idea2req.schemas import ArtifactRecord, FlowState, GateAssessment


@pytest.fixture
def state():
    return FlowState(run_id="test", mode="mock", raw_idea="test", configuration={}, libraries={})


def artifact(version):
    return ArtifactRecord(artifact_id=f"SRS-{version:03}", workflow_id="test", kind="requirements",
                          version=version, source_revision=version, status="active",
                          input_artifacts=[], digest=f"digest-{version}")


def test_rework_identity_and_evidence(state):
    limits = Settings().workflow
    record_checks(state, limits, "proposal", artifact(1), ["缺少来源", "缺少来源。", "缺少决策"])
    first, second = state.issue_ledger
    assert not close(state, first, 2, "", "自称通过")
    assert close(state, first, 2, "test-result-1", "检查通过")
    assert not close(state, second, 2, "test-result-1", "重复证据")
    assert blocked(state, "proposal")
    record_checks(state, limits, "proposal", artifact(2), ["检查被跳过或重命名"])
    assert second.status == "open"
    record_checks(state, limits, "proposal", artifact(3), [])
    assert not blocked(state, "proposal")


def test_review_closes_multiple_resolved_issues_with_distinct_evidence(state, monkeypatch):
    limits = Settings().workflow
    old_proposal, new_proposal = SimpleNamespace(), SimpleNamespace()
    old_item = SimpleNamespace(artifact_id="SP-001", version=1, digest="old")
    new_item = SimpleNamespace(artifact_id="SP-002", version=2, digest="new")
    first = observe(state, limits, "review", old_item, "review", "A.process", "问题一", ["REV-001"], "major")
    second = observe(state, limits, "review", old_item, "review", "A.process", "问题二", ["REV-002"], "major")
    state.proposals = [old_proposal, new_proposal]
    previous = {"A.process": "旧流程"}
    current = {"A.process": "新流程"}
    monkeypatch.setattr(ledger, "latest", lambda _state, _kind: new_item)
    monkeypatch.setattr(ledger, "proposal_sections",
                        lambda proposal: previous if proposal is old_proposal else current)
    resolved = [
        (SimpleNamespace(status="resolved", target_section="A.process", affected_sections=[], change_request=None),
         ["product"], ["REV-001"]),
        (SimpleNamespace(status="resolved", target_section="A.process", affected_sections=[], change_request=None),
         ["security"], ["REV-002"]),
    ]
    monkeypatch.setattr(ledger, "issue_groups", lambda _reviews: resolved)

    record_review(state, limits, SimpleNamespace(scorecard_id="SC-002", reviews=[]))

    assert first.status == second.status == "closed"
    assert first.closure_evidence and second.closure_evidence
    assert first.closure_evidence != second.closure_evidence


def test_requirements_rework_context_omits_duplicate_spec_versions(state):
    from types import SimpleNamespace

    from idea2req.context_pack import context_pack

    spec = SimpleNamespace(model_dump=lambda **_: {"requirement": "large"}, constraints=[], requirements=[])
    state.specs = [spec, spec]
    state.loop_usage.pending_stage = "requirements"

    pack = context_pack(state, "requirements", Settings().workflow)

    assert pack is not None
    assert pack["current"] == {} and pack["previous"] == {} and pack["changed_fields"] == []


def test_srs_validation_context_omits_stale_issue_ledger(state):
    from idea2req.context_pack import context_pack

    limits = Settings().workflow
    observe(state, limits, "requirements", artifact(1), "semantic", "requirements", "旧问题", ["SRS-001"], "blocker")
    closed = observe(state, limits, "requirements", artifact(1), "semantic", "requirements", "已关闭旧问题",
                     ["SRS-002"], "blocker")
    assert close(state, closed, 2, "test-proof-2", "已修复")
    state.loop_usage.pending_stage = "requirements"

    with_issues = context_pack(state, "requirements", limits)
    without_issues = context_pack(state, "requirements", limits, include_issues=False)

    assert with_issues is not None and without_issues is not None
    assert with_issues["open_issues"] and with_issues["closed_issues"]
    assert without_issues["open_issues"] == []
    assert without_issues["closed_issues"] == []
    assert without_issues["discussion_issues"] == []


def test_first_design_context_does_not_fall_back_to_srs(state):
    from types import SimpleNamespace

    from idea2req.context_pack import context_pack

    spec = SimpleNamespace(model_dump=lambda **_: {"requirement": "large"}, constraints=[], requirements=[])
    state.specs = [spec]
    state.loop_usage.reopens = [{"stage": "proposal"}]
    state.loop_usage.pending_stage = "design"

    pack = context_pack(state, "design", Settings().workflow)

    assert pack is not None
    assert pack["current"] == {} and pack["previous"] == {}


def test_design_context_omits_whole_design_versions(state):
    from types import SimpleNamespace

    from idea2req.context_pack import context_pack

    spec = SimpleNamespace(model_dump=lambda **_: {"requirement": "large"}, constraints=[], requirements=[])
    design = SimpleNamespace(model_dump=lambda **_: {"modules": ["large design"]})
    state.specs = [spec]
    state.designs = [design]
    state.loop_usage.pending_stage = "design"

    pack = context_pack(state, "design", Settings().workflow)

    assert pack is not None
    assert pack["current"] == {} and pack["previous"] == {}


@pytest.mark.parametrize("limit,reason", [
    ("max_issue_attempts", "单个问题"), ("max_auto_revisions", "全流程"),
    ("max_design_revisions", "design"), ("max_stalled_revisions", "无有效进展"),
])
def test_rework_caps(state, limit, reason):
    limits = Settings().workflow
    setattr(limits, limit, 1)
    row = observe(state, limits, "design", artifact(1), "host", "design", "设计缺失", ["source"])
    assert schedule(state, "design", limits, [row])
    saved = FlowState.model_validate_json(state.model_dump_json())
    assess(saved, "design", 1, 2)
    assert not schedule(saved, "design", limits, saved.issue_ledger)
    assert reason in saved.loop_usage.stop_reason
    assert saved.issue_ledger[0].attempts == 1
    assert budget(saved, limits)["total_remaining"] == limits.max_auto_revisions - 1


def test_rework_inherits_legacy_counters_and_cannot_hide_deleted_id(state):
    limits = Settings().workflow
    state.review_revisions = 2
    state.spec_revisions = 1
    assert budget(state, limits)["total_remaining"] == 3
    row = observe(state, limits, "proposal", artifact(1), "host", "proposal", "FR-002 缺失", ["ref"])
    record_checks(state, limits, "proposal", artifact(2), [])
    assert row.status == "blocked"


def test_rework_trims_only_optional_history():
    protected = {"decisions": ["DEC-001"], "constraints": ["保留"], "acceptance": {"FR-001": ["确定"]},
                 "open_issues": ["ISS-001"], "history_refs": ["UT-001"]}

    class Inspect(MockModelClient):
        async def answer(self, task):
            assert task["data"]["rework_context"] == protected
            return {"errors": []}

    async def run():
        client = Inspect()
        try:
            calls = []
            data = {"rework_context": protected | {"history": ["发言" * 10000]}}
            await ModelGateway(client, Settings().model).ask("requirements_validator", "core_srs_check",
                data, GateAssessment, context_limit=4000, on_call=calls.append)
            assert calls[0]["input_characters"] <= 4000 and "history" in data["rework_context"]
        finally:
            await client.close()

    asyncio.run(run())
