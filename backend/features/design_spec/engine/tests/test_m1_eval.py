import json
from types import SimpleNamespace

import pytest

from idea2req.config import ROOT, Settings, load_settings
from idea2req.reports import export
from idea2req.store import StateStore
from idea2req.workflow import create_run
from m1_eval import Case, load_cases, score
from m1_eval.scoring import evaluate_apis, evaluate_bdd, endpoints
from test_core_workflow import SIMPLE, reach


def test_public_layout_adapters_do_not_leak_or_run_oracles(tmp_path):
    project = tmp_path / "repo" / "inventory"
    tests = project / "tests"
    tests.mkdir(parents=True)
    (project / "README.md").write_text("# Inventory\n- GET " + chr(96) + "/items/{id}" + chr(96), encoding="utf8")
    (tests / "test_app.py").write_text("raise RuntimeError('oracle')\ndef test_item(): pass\n", encoding="utf8")
    java = project / "src/test/java"
    java.mkdir(parents=True)
    (java / "ItemTest.java").write_text("@Test public void createItem() {}", encoding="utf8")
    repo, = load_cases(tmp_path, "RepoGenesis")
    assert repo.apis == ["GET /items/{}"] and len(repo.tests) == 2
    assert "oracle" not in str(repo.request()) and "test_item" not in str(repo.request())
    assert endpoints("Path: /items\nMethod: POST\n\n| DELETE | /items/:id |") == ["DELETE /items/{}", "POST /items"]
    assert endpoints("Method: GET\nPath: /\n") == ["GET /"]
    folder = tmp_path / "E2EDev_data" / "item"
    folder.mkdir(parents=True)
    (folder / "requirment_with_tests.json").write_text(json.dumps({
        "summary": {"overview": "Inventory"}, "finegrained_rewith_test": {
            "1": {"requirement": {"description": "Add an item"}, "test_cases": [
                {"test_case": ["Given empty\nWhen adding\nThen saved"], "step_code": "raise RuntimeError()"}]},
        }}), encoding="utf8")
    e2e, = load_cases(tmp_path, "E2EDev")
    assert "Add an item" in e2e.request()["idea"]
    assert "Then saved" not in str(e2e.request()) and "RuntimeError" not in str(e2e.manifest())
    assert e2e.labels == {"1/1/1": "1"}


def test_api_and_bdd_require_per_contract_and_same_requirement():
    case = Case("RepoGenesis", "items", SIMPLE, {}, apis=["GET /items/{}", "POST /items"])
    interface = SimpleNamespace(kind="GET", name="/items/{item_id}", description="read", interface_id="API-1")
    metrics, links = evaluate_apis(case, SimpleNamespace(interfaces=[interface, interface]))
    assert metrics["interfaces"]["ratio"] == 0.5
    assert set(links["interfaces"]) == {"GET /items/{}"}
    case = Case("E2EDev", "items", SIMPLE, {}, requirements={"r": "Save new notes", "q": "Clear old files"},
                tests={"a": "Given notes\nWhen saving\nThen saved", "b": "Given notes\nWhen saving\nThen saved"},
                labels={"a": "r", "b": "q"})
    req = SimpleNamespace(requirement_id="FR-001", details=SimpleNamespace(kind="FR", name="Notes",
                          description="Save new notes"), tests=[SimpleNamespace(test_id="T1", criterion=case.tests["a"])])
    metrics, links = evaluate_bdd(case, SimpleNamespace(requirements=[req]))
    assert metrics["requirements"]["matched"] == 1 and links["bdd"] == {"a": "T1"}


def test_default_v2_export_evidence_and_runner_contract(tmp_path):
    settings = load_settings(ROOT / "config" / "settings.yaml")
    assert Settings.for_run({"workflow": {"mode": "core"}}).workflow.spec_schema_version == 1
    store = StateStore(tmp_path / "state.db")
    state = reach(store, create_run(store, SIMPLE, "mock", settings))
    assert state.schema_version == 2
    export(state, tmp_path, store)
    case = Case("RepoGenesis", "items", SIMPLE, {}, apis=["POST /items"], tests={"case1": "", "case2": ""})
    baseline = score(case, tmp_path)
    assert baseline["downstream"] is None and baseline["metrics"]["interfaces"]["matched"] == 0
    assert sum(r["calls"] for r in baseline["stages"].values()) == state.metrics.model_calls
    results = {"case_id": case.case_id, "dataset": case.dataset, "run_id": state.run_id,
               "design_digest": baseline["design_digest"], "passed_tests": ["case1"],
               "nodes": [{"design_ids": [m.design_id for m in state.designs[-1].modules]}],
               "evaluation": {"repo_name": "items", "pass_at_1": {"score": 0.5}, "dsr": {"success": True}}}
    measured = score(case, tmp_path, results)["downstream"]
    assert measured["requirements_scheduled"]["ratio"] == 1 and measured["delivery"]["ratio"] == 0.5
    assert measured["runner_metrics"]["pass_at_1"] == 0.5 and measured["runner_metrics"]["dsr"]
    with pytest.raises(ValueError, match="下游"):
        score(case, tmp_path, results | {"run_id": "other"})
    with pytest.raises(ValueError, match="样本"):
        score(Case("RepoGenesis", "other", "unknown", {}), tmp_path)
    (tmp_path / "design.json").write_bytes(b"{}")
    with pytest.raises(ValueError, match="指纹"):
        score(case, tmp_path)
