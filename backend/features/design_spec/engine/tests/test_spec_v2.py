import json
import re

import pytest
from pydantic import ValidationError

from idea2req.approval import frozen_spec_errors
from idea2req.artifacts import handoff_data, latest, require_current
from idea2req.config import Settings
from idea2req.core_human import actions, editable
from idea2req.design import canonical_module_acceptance, design_errors
from idea2req.reports import artifact_document, design_markdown, export, srs_markdown
from idea2req.schemas import DesignHandoffV2, DesignSpecV2, FlowState, RequirementsSpecV2, Stage
from idea2req.store import StateStore
from idea2req.workflow import create_run, retry_failed
from test_core_workflow import SIMPLE, EditedMock, advance, decide, reach


@pytest.fixture
def run(tmp_path):
    store = StateStore(tmp_path / "spec.sqlite3")
    cfg = Settings()
    cfg.workflow.mode = "core"
    cfg.workflow.spec_schema_version = 2
    cfg.model.retry_delay_seconds = 0
    return store, create_run(store, SIMPLE, "mock", cfg)


def test_v2_snapshot_render_and_handoff(run, tmp_path):
    store, start = run
    state = reach(store, start)
    restored = store.load(state.run_id)
    spec, design = restored.specs[-1], restored.designs[-1]
    assert isinstance(spec, RequirementsSpecV2) and isinstance(design, DesignSpecV2)
    assert not frozen_spec_errors(spec, state.run_id, allow_mock=True)
    assert all(r.probe and r.status == "frozen" and r.evidence_required for r in spec.requirements)
    assert not design_errors(design, spec)
    assert design.data_models and design.interfaces and design.nonfunctional
    assert design.requirements_digest == spec.validation_digest
    assert set(design.sections) == {"process", "logic", "errors", "testing", "security"}
    assert {p.acceptance_id for p in design.verification_plan} == {t.test_id for r in spec.requirements for t in r.tests}
    doc = design_markdown(design, mode="mock")
    assert re.findall(r"^## (.+)$", doc, re.M) == [
        "1. 元数据", "2. 目标与范围", "3. 架构总览", "4. 模块契约", "5. 接口契约", "6. 数据模型",
        "7. 关键流程与业务规则", "8. 非功能要求", "9. 安全与权限", "10. 失败、恢复与回滚",
        "11. 测试与验证计划", "12. 设计决策记录", "13. 风险、假设与未决项", "14. 需求-设计-验证追溯",
        "15. 已有项目基线与影响", "16. 交接清单",
    ]
    assert "not_applicable" in doc and "新建项目" in doc
    assert doc == design_markdown(state.designs[-1], mode="mock")
    srs = srs_markdown(spec, restored.specs)
    assert "所需证据" in srs and spec.requirements[0].probe in srs
    handoff = handoff_data(restored)
    assert isinstance(handoff, DesignHandoffV2)
    assert handoff.schema_version == 2 and handoff.design_content == doc
    assert handoff.design_contracts == design and handoff.design_modules and handoff.acceptance_criteria
    assert handoff.requirements_approval_id == spec.approval_id
    requirements_record = latest(state, "requirements")
    design_record = latest(state, "design")
    assert requirements_record is not None and design_record is not None
    assert handoff.requirements_digest == requirements_record.digest
    assert handoff.design_digest == design_record.digest
    assert handoff.traceability == design.traceability and handoff.verification_plan == design.verification_plan
    assert set(handoff.requirement_acceptance) == set(handoff.evidence_refs) == set(handoff.requirement_ids)
    export(restored, tmp_path, store)
    assert json.loads((tmp_path / "handoff.json").read_text(encoding="utf-8")) == handoff.model_dump(mode="json")
    assert json.loads((tmp_path / "DesignReviews.json").read_text(encoding="utf-8"))[handoff.design_digest] == {"findings": []}
    restored.design_reviews.clear()
    with pytest.raises(ValueError):
        require_current(restored, "handoff")


def test_module_acceptance_uses_frozen_criterion_and_keeps_supplement():
    criteria = {"AC-FR-001-01": "按姓名查询时只显示当前未归还的物品。"}
    first = canonical_module_acceptance(
        ["AC-FR-001-01：模块一改写口径", "模块专属检查"],
        criteria,
    )
    second = canonical_module_acceptance(["AC-FR-001-01：模块二改写口径"], criteria)

    assert first[0] == second[0] == "AC-FR-001-01：按姓名查询时只显示当前未归还的物品。"
    assert "模块专属检查" in first
    assert "AC-FR-001-01（模块验收补充）：模块一改写口径" in first
    assert "AC-FR-001-01（模块验收补充）：模块二改写口径" in second
    assert first.count("AC-FR-001-01：按姓名查询时只显示当前未归还的物品。") == 1


def test_build_design_normalizes_module_acceptance(run):
    store, start = run
    injected = []

    def adapt(task, result):
        if task["job"] == "core_design_module":
            test = task["data"]["requirements"][0]["tests"][0]
            injected.append((test["test_id"], test["criterion"]))
            result["acceptance"] = [
                *result["acceptance"],
                f"{test['test_id']}：模型改写的模块验收口径",
            ]
        return result

    state = reach(store, start, Stage.DESIGN_APPROVAL, EditedMock(adapt))
    test_id, criterion = injected[0]
    module = next(
        module
        for module in state.designs[-1].modules
        if f"{test_id}（模块验收补充）：模型改写的模块验收口径" in module.acceptance
    )
    assert f"{test_id}：{criterion}" in module.acceptance


def test_v2_invalid_structure_and_mutated_references(run):
    store, start = run
    state = reach(store, start)
    spec, design = state.specs[-1], state.designs[-1]
    raw = spec.model_dump(mode="json")
    del raw["requirements"][0]["probe"]
    with pytest.raises(ValidationError):
        RequirementsSpecV2.model_validate(raw)
    with pytest.raises(ValidationError):
        DesignSpecV2.model_validate(design.model_dump() | {"section_ids": ["custom"]})
    with pytest.raises(ValidationError):
        FlowState.model_validate(state.model_dump() | {"schema_version": 1})
    for mutate in [
        lambda d: d.sections.pop("security"),
        lambda d: d.modules[0].interface_ids.append("API-999-01"),
        lambda d: d.verification_plan.pop(),
        lambda d: d.data_models[0].requirement_ids.append("FR-999"),
        lambda d: d.nonfunctional.clear(),
        lambda d: d.decisions.clear(),
        lambda d: d.modules[0].evidence_refs.clear(),
    ]:
        copy = design.model_copy(deep=True)
        mutate(copy)
        assert design_errors(copy, spec)
    spec.requirements[0].details.source_ids.append("DEC-999")
    assert frozen_spec_errors(spec, state.run_id, allow_mock=True)
    with pytest.raises(ValueError):
        handoff_data(state)


def test_v2_edits_rebuild_contracts_and_recheck(run):
    store, start = run
    state = reach(store, start, Stage.HUMAN_APPROVAL)
    raw = editable("requirements", artifact_document(store, state, latest(state, "requirements"))[0])
    assert raw is not None
    raw["requirements"].pop()
    with pytest.raises(ValueError, match="结构化条目"):
        decide(store, state, "edit-artifact", content=raw)
    state = reach(store, state, Stage.DESIGN_APPROVAL)
    raw = editable("design", artifact_document(store, state, latest(state, "design"))[0])
    assert raw is not None
    raw["sections"]["custom"] = ["非法章节"]
    with pytest.raises(ValueError, match="字段和章节"):
        decide(store, state, "edit-artifact", content=raw)
    del raw["sections"]["custom"]
    raw["sections"]["errors"] = ["撤销失败操作并恢复最近保存的版本"]
    decide(store, state, "edit-artifact", content=raw)
    state = advance(store, state)
    assert state.stage == Stage.DESIGN_APPROVAL and len(state.design_reviews) == 2
    assert state.designs[-1].version == 2 and state.designs[-1].sections["errors"] == raw["sections"]["errors"]


@pytest.mark.parametrize("kind", ["conflict", "repair"])
def test_v2_review_uses_evidence_and_bounded_rework(run, kind):
    store, start = run
    calls = []

    def review(task, result):
        if task["job"] == "core_design_review":
            calls.append(task)
            m = task["data"]["design"]["modules"][0]
            if len(calls) == 1:
                return {"findings": [{"kind": kind, "design_id": m["design_id"],
                                      "requirement_id": m["requirement_ids"][0],
                                      "description": "接口未明确重复提交结果", "evidence": m["responsibility"]}]}
        if task["job"] == "core_design_contract" and calls and result["interfaces"]:
            result["interfaces"][0]["idempotency"] = "重复请求返回已保存的首次操作结果和编号"
        return result

    state = reach(store, start, Stage.DESIGN_APPROVAL, EditedMock(review))
    issue = state.issue_ledger[-1]
    assert issue.stage == "design" and issue.origin == "semantic"
    assert any(ref.startswith("DesignReviews.json#") for ref in issue.evidence_refs)
    if kind == "conflict":
        assert "approve-design" not in actions(state) and len(calls) == 1 and issue.attempts == 0
    else:
        assert len(calls) == 2 and issue.attempts == 1 and issue.closure_evidence
        assert "approve-design" in actions(state)


def test_v2_contract_checkpoint_and_strict_plan(run):
    store, start = run
    seen = []

    def interrupt(task, result):
        if task["job"] == "core_design_fixed_plan" and "correction" not in task:
            return result | {"section_ids": ["api"]}
        if task["job"] == "core_design_contract":
            key = task["data"]["module"]["key"]
            seen.append(key)
            if key != seen[0]:
                raise ConnectionError("interrupt")
        return result

    state = reach(store, start, Stage.HUMAN_APPROVAL)
    decide(store, state, "approve")
    state = advance(store, state, EditedMock(interrupt))
    assert state.stage == Stage.FAILED and state.metrics.invalid_outputs == 1
    assert state.design_work is not None
    assert list(state.design_work.contracts) == [seen[0]]
    retry_failed(store, state)

    def resume(task, result):
        if task["job"] == "core_design_contract":
            seen.append(task["data"]["module"]["key"])
        return result

    assert advance(store, state, EditedMock(resume)).stage == Stage.DESIGN_APPROVAL
    assert seen.count(seen[0]) == 1
