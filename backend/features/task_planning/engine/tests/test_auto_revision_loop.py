"""One provider revision per eligible workflow action, including rollback and replay."""

import json
import sys
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from graph_fixture import REVIEW, graph, sample
from test_task_refinement import model, replies, transition
from test_graph_diagnostics import connect, network
from test_review_convergence import decision, opinion, response
from taskplan_service import start_workflow
from taskplan_service import graph_workflow as workflow
from taskplan_service.graph_documents import verify
from taskplan_service.design_input import digest, prepare, validate_input

OVERLAP = response(
    opinion("responsibility_overlap", "T02", "T03", message="重复实现订单过滤，无唯一归属")
)


def run(*outputs, **options):
    payload = {**sample(), "auto_revise": True, **options}
    with replies(REVIEW, *outputs) as calls:
        row = start_workflow(payload, model=model(), test=True)
    return row, [json.loads(c.args[1][1]["content"]) for c in calls.call_args_list]


def application(n=6):
    g = network(n)
    for t in g["tasks"]:
        t.update(optimistic_effort=0.8, most_likely_effort=1, pessimistic_effort=1.2)
    return g


def add_step(g, tid, phase, parents, days=1):
    task = deepcopy(g["tasks"][0])
    role = "release-manager" if phase == "deployment_release" else "test-engineer"
    task.update(
        task_id=tid,
        task_name=tid + " 独立交付",
        task_phase=phase,
        task_inputs=["设计"],
        task_outputs=[tid + "记录"],
        deliverables=[tid + "记录"],
        owner_role=role,
        suggested_agent=role,
        estimated_effort_person_days=days,
        optimistic_effort=days,
        most_likely_effort=days,
        pessimistic_effort=days,
    )
    g["tasks"].append(task)
    for parent in parents:
        connect(g, parent, tid)


def released():
    g = application()
    add_step(g, "QA", "regression_testing", [t["task_id"] for t in g["tasks"]])
    add_step(g, "DEPLOY", "deployment_release", ["QA"])
    return g


def audit_of(row):
    (audit,) = row["history"][-1]["auto_revisions"]
    assert row["attempts"][-1] == audit
    (call,) = [c for c in row["calls"] if c["purpose"] == "task_graph_revision"]
    assert audit["request_id"] == call["request_id"]
    assert audit["after"] == digest(row["graph"]) == row["history"][-1]["after"]
    return audit


@pytest.mark.parametrize(
    "problem",
    [
        "MISSING_RELEASE_GATE",
        "MISSING_QA_CLOSURE",
        "INCOMPLETE_RELEASE_COVERAGE",
        "PREMATURE_RELEASE",
    ],
)
def test_release_evidence_full_recheck_and_publish(problem):
    g = application()
    if problem == "INCOMPLETE_RELEASE_COVERAGE":
        add_step(g, "QA", "regression_testing", ["T0"])
        add_step(g, "DEPLOY", "deployment_release", ["QA"])
    elif problem == "PREMATURE_RELEASE":
        add_step(g, "DEPLOY", "deployment_release", ["T0"])
        connect(g, "DEPLOY", "T1")
    elif problem == "MISSING_QA_CLOSURE":
        add_step(g, "DEPLOY", "deployment_release", [t["task_id"] for t in g["tasks"]])
    release_spec = sample()["spec_text"].replace(
        "**职责**", "**职责**\n\n- 完成最终发布门禁并部署到生产。"
    )
    with patch.object(workflow, "verify_graph_review", wraps=workflow.verify_graph_review) as check:
        row, requests = run(g, REVIEW, released(), REVIEW, spec_text=release_spec)
    assert row["status"] == "waiting_confirmation", row["problem"]
    assert len(requests) == 5 and check.call_count == 2
    audit = audit_of(row)
    assert audit["status"] == "passed" and problem in audit["reasons"]
    assert digest(requests[3]["prior"]) == audit["before"] != audit["after"]
    assert requests[3]["feedback"] == audit["evidence"]
    first = requests[2]["review_context"]["diagnostics"]["blockers"]
    assert first == audit["evidence"]["diagnostics"]["blockers"]
    assert all(i["fingerprint"] in audit["fingerprints"] for i in first)
    ctx = requests[4]["review_context"]
    assert ctx["review_mode"] == "incremental" and not ctx["diagnostics"]["blockers"]
    assert problem in {i["code"] for i in ctx["diagnostic_changes"]["resolved"]}
    for key in ("structure", "dag", "trace", "estimate", "stage_flow", "diagnostics", "review"):
        assert audit["revalidation"][key] is True
    assert len(row["matrix"]) == row["granularity_report"]["total_tasks"] == 8
    assert row["graph_hash"] == audit["after"]
    pending = transition(row, "confirm")
    assert pending["status"] == "awaiting_approval", pending["problem"]
    verify(pending["plan"])
    assert transition(pending, "approve")["status"] == "test_approved"


@pytest.mark.parametrize("kind", ["responsibility_overlap", "logic_gap", "missing_dependency"])
def test_review_evidence_and_incremental_verification(kind):
    g = graph()
    bad = response(opinion(kind, "T02", "T03"))
    if kind == "logic_gap":
        g["tasks"][1]["task_inputs"] = ["会话字段"]
        g["dependencies"][0]["successor_input"] = "会话字段"
        bad = response(opinion(kind, "T01", "T02", message="契约未提供会话字段"))
    fixed = graph()
    fixed["tasks"][1]["task_description"] += "，仅负责会话鉴权"
    if kind == "missing_dependency":
        connect(fixed, "T02", "T03")
    row, reqs = run(g, bad, fixed, REVIEW)
    assert row["status"] == "waiting_confirmation", row["problem"]
    audit = audit_of(row)
    assert audit["reasons"] == [kind]
    assert reqs[3]["feedback"]["review_items"][0]["verification_status"] == "confirmed"
    assert reqs[4]["review_context"]["previous_review"]["blockers"] == bad["blockers"]
    if kind == "logic_gap":
        assert audit["fingerprints"] and not row["diagnostics"]["warnings"]
        assert not any("HANDOFF_UNEXPLAINED" in w for w in row["warnings"])


def test_persistent_review_stops_and_can_be_adjudicated():
    row, reqs = run(graph(), OVERLAP, graph(), OVERLAP)
    assert len(reqs) == 5 and row["status"] == "blocked" and row["problem"]["stage_id"] == "review"
    assert audit_of(row)["status"] == "blocked" and row["review"]["blockers"]
    accepted = transition(row, "adjudicate", decisions=[decision()])
    assert accepted["status"] == "waiting_confirmation", accepted["problem"]


def test_persistent_release_blocker_cannot_be_waived_or_retried():
    row, reqs = run(graph(), OVERLAP, graph(), OVERLAP, release_required=True)
    assert len(reqs) == 5 and row["status"] == "blocked" and row["problem"]["stage_id"] == "dag"
    assert audit_of(row)["revalidation"]["diagnostic_blockers"][0]["code"] == "MISSING_RELEASE_GATE"
    with pytest.raises(ValueError, match="只能裁决"):
        transition(row, "adjudicate", decisions=[decision()])


@pytest.mark.parametrize("stage", ["structure", "dag", "trace", "estimate"])
def test_bad_candidate_never_replaces_original(stage):
    bad = graph()
    bad["tasks"][0]["task_description"] = "候选任务"
    if stage == "structure":
        bad.pop("tasks")
    elif stage == "dag":
        bad["dependencies"].pop()
    elif stage == "trace":
        for t in bad["tasks"]:
            t["acceptance_ids"].remove("AC-006")
    else:
        bad["tasks"][1]["owner_role"] = "unknown"
    row, reqs = run(graph(), OVERLAP, bad, granularity_mode="auto")
    assert len(reqs) == 4 and row["status"] == "blocked" and row["problem"]["stage_id"] == stage
    audit = audit_of(row)
    assert audit["status"] == "rolled_back" and audit["failed_stage"] == stage
    assert audit["before"] == audit["after"] and audit["error"]
    assert row["graph"] == reqs[3]["prior"] and row["review"]["blockers"] == OVERLAP["blockers"]
    assert "保留修订前任务图" in row["problem"]["detail"]


def test_qa_ratio_without_coverage_triggers_once_and_remains_advisory():
    g = application()
    row, reqs = run(g, REVIEW, g, REVIEW)
    assert row["status"] == "waiting_confirmation" and len(reqs) == 5
    assert audit_of(row)["reasons"] == ["LOW_QA_EFFORT_RATIO"]
    assert reqs[4]["review_context"]["qa_evidence"]["uncovered"]
    assert "LOW_QA_EFFORT_RATIO" in {i["code"] for i in row["diagnostics"]["warnings"]}
    add_step(g, "QA", "regression_testing", ["T0"], days=0.5)
    row, reqs = run(g, REVIEW)
    assert row["status"] == "waiting_confirmation" and len(reqs) == 3
    assert reqs[2]["review_context"]["qa_evidence"]["covered"]


def test_fan_in_redundancy_and_optimization_do_not_trigger():
    g = application()
    for i in range(5):
        connect(g, f"T{i}", "T5")
    connect(g, "T0", "T1")
    add_step(g, "QA", "regression_testing", ["T5"])
    # This transitive handoff is an actual output and must not be flagged as redundant.
    g["tasks"][0]["task_outputs"].append("附加数据")
    g["tasks"][5]["task_inputs"].remove("输出0")
    g["tasks"][5]["task_inputs"].append("附加数据")
    g["dependencies"][0]["successor_input"] = "附加数据"
    row, reqs = run(
        g, response(opinion("redundancy", "T0", "T5"), opinion("optimization", "T1", key="R2"))
    )
    assert row["status"] == "waiting_confirmation" and len(reqs) == 3
    assert {i["code"] for i in row["diagnostics"]["warnings"]} == {"HIGH_FAN_IN"}
    assert "具体输出" in row["review"]["items"][0]["verification_reason"]
    assert not row["attempts"] and "auto_revisions" not in row["history"][-1]

    # T1 transforms T0's deliverable into the precise input consumed by T5.
    g["dependencies"][0]["successor_input"] = "输出1"
    g["tasks"][5]["task_inputs"].remove("附加数据")
    row, reqs = run(g, REVIEW)
    assert row["status"] == "waiting_confirmation" and len(reqs) == 3
    assert {i["code"] for i in row["diagnostics"]["warnings"]} == {
        "HIGH_FAN_IN",
        "HANDOFF_UNEXPLAINED",
        "REDUNDANT_TRANSITIVE_EDGE",
    }
    assert not row["attempts"] and "auto_revisions" not in row["history"][-1]


@pytest.mark.parametrize("action", ["edit", "regenerate", "rollback", "refine"])
def test_manual_actions_never_auto_revise(action):
    initial, _ = run(graph(), REVIEW)
    options = {"edit": {"graph": graph()}, "rollback": {"stage": "generate", "restore_sequence": 1}}
    with replies(OVERLAP) as calls:
        row = transition(initial, action, **options.get(action, {}))
    assert row["status"] == "blocked" and row["problem"]["stage_id"] == "review"
    assert calls.call_count == 1 and "auto_revisions" not in row["history"][-1]


def test_explicit_opt_in_only():
    with pytest.raises(ValueError, match="auto_revise"):
        prepare(dict(sample(), auto_revise="false"))
    row, reqs = run(graph(), OVERLAP, auto_revise=False)
    assert row["status"] == "blocked" and len(reqs) == 3


@pytest.mark.parametrize("action", ["generate", "validate", "revise"])
def test_eligible_actions_each_have_one_auto_revision(action):
    payload = dict(sample(), auto_revise=True)
    with replies(REVIEW):
        ready = start_workflow(payload, generate=False, model=model(), test=True)
    with replies(
        *([] if action == "generate" else [REVIEW]), graph(), OVERLAP, graph(), REVIEW
    ) as calls:
        row = transition(ready, action, generate=True)
    assert row["status"] == "waiting_confirmation", row["problem"]
    assert calls.call_count == (4 if action == "generate" else 5)
    (audit,) = row["history"][-1]["auto_revisions"]
    assert audit["status"] == "passed" and audit["revalidation"]["review_mode"] == "incremental"
    assert audit["revalidation"]["review_request_id"] == row["calls"][-1]["request_id"]
    assert audit["initial_review_request_id"] == row["calls"][-3]["request_id"]


@pytest.mark.parametrize(
    "item",
    [
        opinion("responsibility_overlap", "T01", "T99"),
        opinion("missing_dependency", "T01", "T99"),
        opinion("missing_dependency"),
    ],
)
def test_unverifiable_review_is_left_for_humans(item):
    row, reqs = run(graph(), response(item))
    assert len(reqs) == 3 and row["status"] == "blocked"
    assert row["problem"]["stage_id"] == "review" and not row["attempts"]


def test_micro_chain_only_piggybacks_and_qa_can_be_completed():
    g = graph()
    for t in g["tasks"]:
        t.update(
            estimated_effort_person_days=0.5,
            optimistic_effort=0.5,
            most_likely_effort=0.5,
            pessimistic_effort=0.5,
        )
    row, reqs = run(g, REVIEW)
    assert len(reqs) == 3 and row["status"] == "waiting_confirmation"
    row, reqs = run(g, OVERLAP, g, REVIEW)
    assert audit_of(row)["reasons"] == ["responsibility_overlap"]
    assert reqs[3]["feedback"]["diagnostics"]["warnings"][0]["code"] == "MICRO_TASK_CHAIN"
    assert row["status"] == "waiting_confirmation"
    row, reqs = run(application(), REVIEW, released(), REVIEW)
    assert row["status"] == "waiting_confirmation", row["problem"]
    audit = audit_of(row)
    assert audit["reasons"] == ["LOW_QA_EFFORT_RATIO"]
    assert not audit["revalidation"]["qa_evidence"]["uncovered"]
    assert not any("LOW_QA_EFFORT_RATIO" in w for w in row["warnings"])


def test_invalid_revision_json_stops_without_generation_retry():
    from test_graph_workflow import reply

    with patch(
        "taskplan_service.graph_model.chat_completion",
        side_effect=[reply(REVIEW), reply(graph()), reply(OVERLAP), reply('{"tasks":')],
    ) as calls:
        row = start_workflow(dict(sample(), auto_revise=True), model=model(), test=True)
    audit = audit_of(row)
    assert row["problem"]["type"] == "invalid_model_json" and calls.call_count == 4
    assert audit["status"] == "rolled_back" and audit["before"] == audit["after"]
    assert row["status"] == "blocked" and not row["plan"]


@pytest.mark.parametrize("options", [{}, {"auto_revise": False, "release_required": False}])
def test_disconnected_release_blocks_even_without_revision(options):
    g = application()
    add_step(g, "QA", "regression_testing", ["T0"])
    add_step(g, "DEPLOY", "deployment_release", ["QA"])
    with replies(REVIEW, g) as calls:
        row = start_workflow(dict(sample(), **options), model=model(), test=True)
    assert row["status"] == "blocked"
    assert calls.call_count == 2
    assert row["problem"]["type"] == "INCOMPLETE_RELEASE_COVERAGE"
    assert "T5" in row["diagnostics"]["blockers"][0]["nodes"]
    assert not row["history"][-1].get("auto_revisions")


@pytest.mark.parametrize(
    "scope,required",
    [
        ("生产发布环境与安全来源", True),
        ("访问生产站点", True),
        ("执行发布检查", True),
        ("验证发布回滚", True),
        ("生产发布 MUST 使用 HTTPS 静态托管", True),
        ("不包含生产发布环境、生产站点、发布检查和发布回滚", False),
        ("不要求最终发布", False),
        ("失败时执行数据库事务回滚", False),
    ],
)
def test_release_scope_without_auto_revision(scope, required):
    payload = sample()
    payload["spec_text"] = payload["spec_text"].replace(
        "**职责**", "**职责**\n\n- " + scope + "。"
    )
    source = prepare(payload)
    validate_input(source)
    assert bool(source["options"].get("release_required")) is required


def test_hosting_after_development_is_not_final_delivery():
    g = application()
    add_step(g, "QA", "regression_testing", [t["task_id"] for t in g["tasks"]])
    add_step(g, "HOST", "deployment_release", ["T0"])
    g["tasks"][-1]["task_name"] = "配置生产 HTTPS 静态托管与安全基线"
    with replies(REVIEW, g):
        row = start_workflow(dict(sample(), release_required=True), model=model(), test=True)
    assert row["problem"]["type"] == "MISSING_RELEASE_GATE"
    stages = {stage["stage_key"]: stage["task_ids"] for stage in row["stage_flow"]["stages"]}
    assert stages["env_infrastructure"] == ["HOST"]
    assert not stages["deployment_release"]
    # Older snapshots have a catalog but no inferred option. Remapping the hosting
    # task must not allow a missing release gate to disappear from diagnostics.
    source = deepcopy(row["source"])
    source["options"].pop("release_required")
    source["requirements"]["FR-001"]["statement"] = "生产发布 MUST 使用 HTTPS 静态托管。"
    report = workflow.diagnose_graph(g, source=source)
    assert {item["code"] for item in report["blockers"]} == {"MISSING_RELEASE_GATE"}
    assert "release_required" not in source["options"]


def test_semantic_warnings_reach_generation_and_revision_only_as_data():
    warning = "打印字号尚未冻结，需验收前确认"
    semantic = dict(REVIEW, warnings=[warning])
    with replies(semantic, graph(), OVERLAP, graph(), REVIEW) as calls:
        row = start_workflow(dict(sample(), auto_revise=True), model=model(), test=True)
    assert row["status"] == "waiting_confirmation", row["problem"]
    assert calls.call_count == 5
    for i, call in enumerate(calls.call_args_list):
        system, body = call.args[1]
        data = json.loads(body["content"])
        if i in (1, 3):
            assert data["semantic_review"] == {"warnings": [warning]}
            assert "assumptions" in system["content"] and warning not in system["content"]
        else:
            assert "semantic_review" not in data
