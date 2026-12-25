import asyncio

import pytest

from idea2req.config import Settings
from idea2req.issue_ledger import blocked, close, observe, record_checks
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
