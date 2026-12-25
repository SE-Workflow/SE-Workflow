"""Graph-only diagnostics and end-to-end regression against isolated model responses."""

import json
import sys
from copy import deepcopy
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from graph_fixture import REVIEW, graph, sample
from test_task_refinement import model, replies, transition
from test_stage_flow import arithmetic as arithmetic
from taskplan_service import start_workflow
from taskplan_service.graph_contract import Edge, GraphDiagnostics, dag, parse, structure
from taskplan_service.graph_diagnostics import diagnose_graph
from taskplan_service.graph_documents import verify
from taskplan_service.graph_workflow import Workflow, initial
from taskplan_service.review_verifier import review_context, verify_graph_review
from taskplan_service.stage_flow import build_stage_flow, classify_task_stage


def connect(g, a, b, *, literal=True):
    tasks = {t["task_id"]: t for t in g["tasks"]}
    output = tasks[a]["deliverables"][0]
    item = output if literal else f"输入-{a}"
    tasks[b]["task_inputs"].append(item)
    g["dependencies"].append(
        dict(
            graph()["dependencies"][0],
            source_task_id=a,
            target_task_id=b,
            predecessor_deliverable=output,
            successor_input=item,
            source_refs=deepcopy(tasks[a]["source_refs"]),
        )
    )


def network(n=6):
    g = graph()
    task = g["tasks"][2]
    g.update(tasks=[], dependencies=[])
    for i in range(n):
        t = deepcopy(task)
        t.update(
            task_id=f"T{i}",
            task_name=f"实现能力{i}",
            task_phase="feature_development",
            task_inputs=["设计"],
            deliverables=[f"输出{i}"],
            estimated_effort_person_days=1.0,
        )
        g["tasks"].append(t)
    return g


def codes(report):
    return {i["code"] for i in report["blockers"] + report["warnings"]}


def test_handoff_levels_and_review_context():
    g = network(5)
    first, second = g["tasks"][:2]
    first.update(
        task_id="T-GEN-06",
        deliverables=["候选题生成器与题量校验模块及测试报告"],
        task_outputs=["候选题生成器", "题量校验模块", "单元测试", "出题表单参数模型"],
    )
    second["task_id"] = "T-HIS-08"
    connect(g, "T-GEN-06", "T-HIS-08", literal=False)
    second["task_inputs"][-1] = "出题表单参数模型"
    g["dependencies"][0].update(successor_input="出题表单参数模型", handoff_mapping="优先命中输出")
    connect(g, "T2", "T3")
    g["tasks"][2]["task_outputs"] = ["输出2"]
    connect(g, "T2", "T4", literal=False)
    g["dependencies"][-1]["handoff_mapping"] = "提取参数"
    connect(g, "T4", "T3", literal=False)
    g["dependencies"][-1]["handoff_mapping"] = "   见上   "
    g = structure(g)
    dag(g)
    report = diagnose_graph(g)
    assert report["passed"] and parse(GraphDiagnostics, report) == report
    for label in ("direct", "output_match", "mapped", "unexplained"):
        assert report["metrics"][f"handoff_{label}_count"] == 1
    warning = next(i for i in report["warnings"] if i["code"] == "HANDOFF_UNEXPLAINED")
    assert warning["type"] == "handoff" and warning["severity"] == "warning"
    assert warning["nodes"] == ["T4", "T3"] and warning["fingerprint"]
    assert "输出4 -> 输入-T4" in warning["evidence"]
    audit = review_context(None, g)["handoff_audit"]
    assert audit == report["handoff_audit"]
    (match,) = audit["output_match"]
    assert (match["source_task_id"], match["target_task_id"]) == ("T-GEN-06", "T-HIS-08")
    assert match["successor_input"] == "出题表单参数模型"
    assert audit["explicit_mapping"][0]["handoff_mapping"] == "提取参数"
    assert audit["unexplained"][0]["successor_input"] == "输入-T4"
    g["dependencies"].reverse()
    assert diagnose_graph(g) == report


def test_parallel_handoffs_have_independent_fingerprints_and_mapping_changes():
    g = graph()
    for item in ("会话字段", "授权范围"):
        g["tasks"][1]["task_inputs"].append(item)
        g["dependencies"].append(dict(g["dependencies"][0], successor_input=item))
    report = diagnose_graph(g)
    warnings = [i for i in report["warnings"] if i["code"] == "HANDOFF_UNEXPLAINED"]
    fingerprints = {i["fingerprint"] for i in warnings}
    assert report["passed"] and len(fingerprints) == 2
    assert report["metrics"]["handoff_direct_count"] == 4
    prior = dict(graph=deepcopy(g), revision=1, review=REVIEW, diagnostics=report)
    g["dependencies"].reverse()
    ctx = review_context(prior, g)
    assert not any(ctx["graph_diff"].values())
    assert ctx["diagnostic_changes"]["recurring"] == sorted(fingerprints)

    g["dependencies"][0]["handoff_mapping"] = "从接口契约提取授权范围"
    ctx = review_context(prior, g)
    assert len(ctx["graph_diff"]["modified_edges"]) == 1
    audit = ctx["handoff_audit"]
    assert [e["successor_input"] for e in audit["explicit_mapping"]] == ["授权范围"]
    assert [e["successor_input"] for e in audit["unexplained"]] == ["会话字段"]
    changes = ctx["diagnostic_changes"]
    (resolved,) = changes["resolved"]
    assert "授权范围" in resolved["evidence"]
    assert set(changes["recurring"]) == fingerprints - {resolved["fingerprint"]}


def test_legacy_handoff_and_incremental_mapping():
    g = graph()
    edge = g["dependencies"][0]
    assert "handoff_mapping" not in edge and Edge.model_validate(edge).handoff_mapping is None
    assert "handoff_mapping" not in structure(g)["dependencies"][0]
    g["tasks"][1]["task_inputs"] = ["会话字段"]
    edge["successor_input"] = "会话字段"
    prior = dict(graph=deepcopy(g), revision=1, review=REVIEW)
    edge["handoff_mapping"] = "从下载接口契约提取会话字段"
    ctx = review_context(prior, g)
    assert ctx["diagnostic_changes"]["resolved"][0]["code"] == "HANDOFF_UNEXPLAINED"
    assert (
        ctx["graph_diff"]["modified_edges"][0]["after"][0]["handoff_mapping"]
        == edge["handoff_mapping"]
    )
    assert ctx["handoff_audit"]["explicit_mapping"] and not ctx["handoff_audit"]["unexplained"]
    g["tasks"][0]["task_outputs"].append("会话字段")
    ctx = review_context(prior, g)
    assert (
        ctx["graph_diff"]["modified_tasks"][0]["changes"]["task_outputs"]["after"][-1] == "会话字段"
    )
    assert ctx["handoff_audit"]["output_match"] and not ctx["handoff_audit"]["explicit_mapping"]
    edge["successor_input"] = "不存在的输入"
    with pytest.raises(ValueError, match="交接错误"):
        dag(g)


@pytest.mark.parametrize(
    "title", ["托管配置", "部署准备与运行环境配置", "工程脚手架", "测试及验收设备与存储基线确认"]
)
def test_contextual_setup_and_release(title):
    setup = dict(task_name=title, owner_role="release-manager", task_phase="发布")
    for parents in ([], [dict(task_phase="技术架构设计")]):
        key, reason = classify_task_stage(setup, predecessors=parents, successors=["DEV"])
        assert key == "env_infrastructure" and "依赖" in reason
    key, reason = classify_task_stage(
        dict(task_name="生产打包", owner_role="devops"),
        predecessors=[dict(task_phase="项目整体验收")],
    )
    assert key == "deployment_release" and "验收" in reason


@pytest.mark.parametrize(
    "change,code",
    [
        (lambda g: g["tasks"][0].update(module_id="unknown"), "BROKEN_REFERENCE"),
        (lambda g: g["tasks"][0].update(work_package_id="unknown"), "BROKEN_REFERENCE"),
        (lambda g: g["dependencies"][0].update(source_task_id="ghost"), "BROKEN_REFERENCE"),
        (lambda g: g["dependencies"][0].update(successor_input="不存在"), "INVALID_HANDOFF"),
        (lambda g: g["dependencies"].pop(), "INVALID_HANDOFF"),
        (lambda g: connect(g, "T04", "T01"), "GRAPH_CYCLE"),
    ],
)
def test_hard_contracts(change, code):
    g = graph()
    change(g)
    report = diagnose_graph(g)
    assert parse(GraphDiagnostics, report) == report
    assert not report["passed"] and code in {i["code"] for i in report["blockers"]}


@pytest.mark.parametrize(
    "gate,target",
    [
        ("deployment_release", "feature_development"),
        ("project_acceptance", "feature_development"),
        ("deployment_release", "quality_release_review"),
        ("deployment_release", "project_acceptance"),
        ("project_acceptance", "regression_testing"),
    ],
)
def test_only_reverse_paths_are_reported_as_inversions(gate, target):
    g = network(4)
    g["tasks"][0]["task_phase"] = gate
    g["tasks"][1]["task_phase"] = "system_integration"
    g["tasks"][2]["task_phase"] = target
    connect(g, "T0", "T1")
    # A disconnected task is a coverage gap, not a reverse dependency.
    report = diagnose_graph(g)
    assert "PREMATURE_RELEASE" not in codes(report)
    if gate == "deployment_release":
        assert not report["passed"] and "INCOMPLETE_RELEASE_COVERAGE" in codes(report)
    else:
        assert report["passed"]
    connect(g, "T1", "T2")
    report = diagnose_graph(g)
    assert not report["passed"]
    inversion = next(i for i in report["blockers"] if i["code"] == "PREMATURE_RELEASE")
    assert "T0 → T1 → T2" in inversion["evidence"]
    for task in g["tasks"]:
        if task["task_phase"] == "feature_development":
            task["task_phase"] = "tech_architecture"
    report = diagnose_graph(g)
    assert "PREMATURE_RELEASE" not in codes(report)
    if gate == "deployment_release":
        assert "INCOMPLETE_RELEASE_COVERAGE" in codes(report)
    else:
        assert report["passed"]


@pytest.mark.parametrize(
    "n,small,warning", [(5, 5, False), (6, 3, False), (6, 4, True), (12, 4, False), (12, 5, True)]
)
def test_adaptive_micro_and_qa(n, small, warning):
    g = network(n)
    for t in g["tasks"][:small]:
        t["estimated_effort_person_days"] = 0.5
    connect(g, "T0", "T1")
    connect(g, "T1", "T2")
    report = diagnose_graph(g)
    assert report["passed"]
    assert ("MICRO_TASK_RATIO_HIGH" in codes(report)) == warning
    assert ("LOW_QA_EFFORT_RATIO" in codes(report)) == (n >= 6)
    assert report["metrics"]["micro_task_chain_count"] == 1
    assert report["metrics"]["micro_task_ratio"] == small / n
    assert any("T0 → T1 → T2" in i["evidence"] for i in report["warnings"])


@pytest.mark.parametrize(
    "key",
    [
        "system_integration",
        "functional_testing",
        "security_testing",
        "regression_testing",
        "quality_release_review",
        "project_acceptance",
        "deployment_release",
    ],
)
def test_join_exemptions(key):
    g = network()
    for i in range(5):
        connect(g, f"T{i}", "T5")
    assert diagnose_graph(g)["metrics"]["high_fan_in_count"] == 1
    g["tasks"][-1]["task_phase"] = key
    if key == "deployment_release":
        g["tasks"][4]["task_phase"] = "regression_testing"
    d = diagnose_graph(g)
    assert d["passed"] and not d["metrics"]["high_fan_in_count"]
    if key not in {"system_integration", "deployment_release"}:
        assert d["metrics"]["qa_effort_ratio"] == 1 / 6
        assert "LOW_QA_EFFORT_RATIO" not in codes(d)


def test_transitive_edge_fingerprint_and_review_reversal():
    g = graph()
    # The alternative via T02 consumes the contract and delivers exactly this input.
    g["dependencies"].append(
        dict(g["dependencies"][0], target_task_id="T04", successor_input="鉴权中间件")
    )
    dag(g)
    before = deepcopy(g)
    report = diagnose_graph(g)
    assert diagnose_graph(g, stage_flow=build_stage_flow(g)) == report
    assert g == before and report["passed"]
    assert codes(report) == {"HANDOFF_UNEXPLAINED", "REDUNDANT_TRANSITIVE_EDGE"}
    warning = next(i for i in report["warnings"] if i["code"] == "REDUNDANT_TRANSITIVE_EDGE")
    assert warning["code"] == "REDUNDANT_TRANSITIVE_EDGE"
    assert "T01 → T02 → T04" in warning["evidence"]
    g["tasks"].reverse()
    g["dependencies"].reverse()
    assert diagnose_graph(g) == report
    prior = dict(graph=before, revision=1, review=REVIEW, diagnostics=report)
    ctx = review_context(prior, g)
    assert ctx["diagnostics"]["metrics"] == report["metrics"]
    assert ctx["diagnostic_changes"]["recurring"] == sorted(
        i["fingerprint"] for i in report["warnings"]
    )
    cleaned = graph()
    ctx = review_context(prior, cleaned)
    item = dict(
        item_id="R1",
        nodes=["T01", "T04"],
        type="missing_dependency",
        severity="blocker",
        message="补回 T01 → T04",
    )
    review = verify_graph_review(dict(REVIEW, items=[item]), cleaned, previous_context=ctx)
    assert review["passed"] and warning["fingerprint"] in review["items"][0]["verification_reason"]
    connect(cleaned, "T01", "T04")
    dag(cleaned)
    assert not diagnose_graph(cleaned)["warnings"]


def test_workflow_stops_before_model_and_rebuilds_on_edit():
    bad = graph()
    bad["tasks"][0]["task_phase"] = "项目整体验收"
    with replies(REVIEW, bad) as calls:
        state = start_workflow(sample(), model=model(), test=True)
    assert calls.call_count == 2 and state["status"] == "blocked"
    assert state["problem"]["type"] == "PREMATURE_RELEASE" and not state["review"]
    assert not state["diagnostics"]["passed"]
    for code, change in [
        ("BROKEN_REFERENCE", lambda g: g["tasks"][0].update(module_id="unknown")),
        ("GRAPH_CYCLE", lambda g: connect(g, "T04", "T01")),
        ("INVALID_HANDOFF", lambda g: g["dependencies"].pop()),
    ]:
        invalid = graph()
        change(invalid)
        with replies(REVIEW):
            row = transition(state, "edit", graph=invalid)
        assert row["status"] == "blocked" and code in codes(row["diagnostics"])
    with replies(REVIEW, REVIEW):
        edited = transition(state, "edit", graph=graph())
    assert edited["status"] == "waiting_confirmation" and edited["diagnostics"]["passed"]


def finish(state):
    assert state["status"] == "waiting_confirmation", state["problem"]["detail"]
    pending = transition(state, "confirm")
    assert pending["status"] == "awaiting_approval", pending["problem"]
    approved = transition(pending, "approve")
    assert approved["status"] == "test_approved", approved["problem"]
    plan = approved["plan"]
    assert plan["diagnostics"] == state["diagnostics"] == diagnose_graph(plan)
    verify(plan)
    changed = deepcopy(plan)
    changed["diagnostics"]["metrics"]["micro_task_count"] += 1
    with pytest.raises(ValueError, match="图诊断"):
        verify(changed)
    return plan


def test_unexplained_handoff_review_and_legacy_report():
    g = graph()
    g["tasks"][1]["task_inputs"] = ["会话字段"]
    g["dependencies"][0]["successor_input"] = "会话字段"
    item = dict(
        item_id="R1",
        type="logic_gap",
        severity="blocker",
        nodes=["T01", "T02"],
        message="下载接口契约未定义会话字段",
    )
    with replies(REVIEW, g, dict(REVIEW, items=[item])) as calls:
        blocked = start_workflow(sample(), model=model(), test=True)
    assert blocked["status"] == "blocked" and blocked["problem"]["stage_id"] == "review"
    assert blocked["review"]["blockers"] == [item["message"]]
    assert "handoff_mapping" in calls.call_args_list[1].args[1][0]["content"]
    system, user = calls.call_args_list[-1].args[1]
    assert "responsibility_overlap" in system["content"] and "handoff_audit" in system["content"]
    audit = json.loads(user["content"])["review_context"]["handoff_audit"]
    assert audit["unexplained"][0]["successor_input"] == "会话字段"
    with replies(REVIEW, g, REVIEW):
        state = start_workflow(sample(), model=model(), test=True)
    historical = finish(state)
    report = historical["diagnostics"]
    del report["handoff_audit"]
    report["metrics"] = {k: v for k, v in report["metrics"].items() if not k.startswith("handoff_")}
    report["warnings"] = [i for i in report["warnings"] if i["code"] != "HANDOFF_UNEXPLAINED"]
    assert parse(GraphDiagnostics, report)["metrics"]["handoff_direct_count"] == 0
    verify(historical)
    assert review_context(None, g, diagnostics=report)["handoff_audit"] == audit
    with pytest.raises(ValueError, match="确定性诊断"):
        review_context(None, g, diagnostics=dict(report, passed=False))
    prior = dict(graph=deepcopy(g), revision=1, review=REVIEW, diagnostics=deepcopy(report))
    report["metrics"]["handoff_unexplained_count"] = 0
    with pytest.raises(ValueError, match="图诊断"):
        verify(historical)

    mapping = "从下载接口契约中提取会话字段"
    g["dependencies"][0]["handoff_mapping"] = mapping
    changes = review_context(prior, g)["diagnostic_changes"]
    assert changes["resolved"][0]["code"] == "HANDOFF_UNEXPLAINED"
    with replies(REVIEW, REVIEW):
        revised = transition(blocked, "edit", graph=g)
    plan = finish(revised)
    assert mapping in plan["documents"]["orchestration_md"]
    assert plan["diagnostics"]["metrics"]["handoff_mapped_count"] == 1


def test_library_has_no_artificial_gates():
    g = graph()
    for t in g["tasks"]:
        t.update(
            estimated_effort_person_days=0.5,
            optimistic_effort=0.4,
            most_likely_effort=0.5,
            pessimistic_effort=0.6,
        )
    with replies(REVIEW, g, REVIEW) as calls:
        state = start_workflow(sample(), model=model(), test=True)
    plan = finish(state)
    historical = deepcopy(plan)
    del historical["diagnostics"]
    historical["stage_flow"] = build_stage_flow(plan, plan["schedule"], contextual=False)
    verify(historical)
    assert len(plan["tasks"]) == 4 and len(plan["modules"]) == 1
    assert codes(plan["diagnostics"]) == {"MICRO_TASK_CHAIN"}
    assert all(not s["task_ids"] for s in plan["stage_flow"]["stages"][12:14])
    ctx = json.loads(calls.call_args_list[-1].args[1][1]["content"])["review_context"]
    assert ctx["diagnostics"]["warnings"] == plan["diagnostics"]["warnings"]
    assert any("MICRO_TASK_CHAIN" in m for m in state["warnings"])


def test_arithmetic_explicit_gates(arithmetic):
    payload, g = arithmetic
    # The portable 18-task fixture has no release scope. Extend this test's spec explicitly.
    original = list(g["tasks"])
    for tid, title, role in [
        ("ENV", "配置静态托管与存储基线", "release-manager"),
        ("QA", "质量报告与发布评审", "test-engineer"),
        ("ACCEPT", "项目整体验收", "test-engineer"),
        ("DEPLOY", "最终打包发布与上线门禁", "release-manager"),
    ]:
        task = deepcopy(original[0])
        payload["spec_text"] = payload["spec_text"].replace(
            "**关联需求**", "- " + title + "\n**关联需求**", 1
        )
        task["source_refs"][0].update(
            quote=title, line=payload["spec_text"].splitlines().index("- " + title) + 1
        )
        task.update(
            task_id=tid,
            task_name=title,
            task_description=title,
            task_phase="发布" if role == "release-manager" else "验收",
            task_type="work",
            owner_role=role,
            suggested_agent=role,
            task_inputs=["设计规格"],
            deliverables=[tid + "交付物"],
            task_outputs=[tid + "交付物"],
        )
        g["tasks"].append(task)
    for task in original:
        ref = task["source_refs"][0]
        line = "- " + task["requirement_ids"][0] + " " + task["task_name"]
        ref["line"] = payload["spec_text"].splitlines().index(line) + 1
        connect(g, "ENV", task["task_id"])
        connect(g, task["task_id"], "QA")
    connect(g, "QA", "ACCEPT")
    connect(g, "ACCEPT", "DEPLOY")
    extra = {"frontend": dict(name="Frontend", role="frontend", color="#345678")}
    redundant = deepcopy(g)
    redundant["dependencies"].append(
        dict(g["dependencies"][-2], source_task_id="ENV", predecessor_deliverable="ENV交付物")
    )
    with replies(REVIEW, redundant, REVIEW):
        state = start_workflow(payload, model=model(), test=True, extra_agents=extra)
    assert state["status"] == "waiting_confirmation", state["problem"]
    warning = next(
        i for i in state["diagnostics"]["warnings"] if i["code"] == "REDUNDANT_TRANSITIVE_EDGE"
    )
    request = dict(action="edit", actor="测试", reason="去除无独立交接的边", graph=g)
    item = dict(
        item_id="R1",
        type="missing_dependency",
        severity="blocker",
        nodes=["ENV", "ACCEPT"],
        message="补回 ENV → ACCEPT",
    )
    for revision in (2, 3):
        with replies(dict(REVIEW, items=[item])):
            state = Workflow(model=model(), test=True, extra_agents=extra).run(
                initial(state, request), request, state
            )
        assert state["status"] == "waiting_confirmation" and state["revision"] == revision
        assert state["review"]["items"][0]["verification_status"] == "downgraded"
        if revision == 2:
            assert warning["fingerprint"] in state["review"]["items"][0]["verification_reason"]
        assert state["diagnostics"]["metrics"]["redundant_transitive_edge_count"] == 0
        assert len(state["graph"]["dependencies"]) == len(g["dependencies"])
    plan = finish(state)
    stages = {s["stage_key"]: s["task_ids"] for s in plan["stage_flow"]["stages"]}
    assert stages["env_infrastructure"] == ["ENV"]
    assert stages["project_acceptance"] == ["ACCEPT"] and stages["deployment_release"] == ["DEPLOY"]
    order = plan["schedule"]["order"]
    assert (
        max(map(order.index, stages["feature_development"]))
        < order.index("QA")
        < order.index("ACCEPT")
        < order.index("DEPLOY")
    )
    assert not any(
        i["code"] == "HIGH_FAN_IN" and "QA" in i["nodes"] for i in plan["diagnostics"]["warnings"]
    )


def transfer_chain(hops):
    g = network(hops + 1)
    for i in range(hops):
        connect(g, f"T{i}", f"T{i + 1}")
    # The last task already receives this input from the final intermediary.
    g["dependencies"].append(
        dict(g["dependencies"][0], target_task_id=f"T{hops}", successor_input=f"输出{hops - 1}")
    )
    return g


@pytest.mark.parametrize("hops", [2, 3, 4, 8])
def test_redundancy_requires_a_short_product_route(hops):
    g = transfer_chain(hops)
    dag(g)
    report = diagnose_graph(g)
    warnings = [i for i in report["warnings"] if i["code"] == "REDUNDANT_TRANSITIVE_EDGE"]
    assert report["metrics"]["redundant_transitive_edge_count"] == len(warnings) == int(hops <= 3)
    if warnings:
        assert warnings[0]["severity"] == "warning"
        assert f"{hops} 跳" in warnings[0]["evidence"]
        assert " → ".join(f"T{i}" for i in range(hops + 1)) in warnings[0]["evidence"]


@pytest.mark.parametrize("level", ["direct", "output_match", "explicit_mapping"])
def test_protected_handoffs_are_never_redundant(level):
    g = transfer_chain(2)
    if level == "direct":
        # A second, literal handoff protects the entire pair.
        connect(g, "T0", "T2")
    elif level == "output_match":
        g["tasks"][0]["task_outputs"].append("输出1")
    else:
        g["dependencies"][-1]["handoff_mapping"] = "由原始报告提取汇总字段"
    dag(g)
    d = diagnose_graph(g)
    assert "REDUNDANT_TRANSITIVE_EDGE" not in codes(d)
    opinion = dict(
        item_id="R1", type="redundancy", nodes=["T0", "T2"], message="建议删除", severity="blocker"
    )
    review = verify_graph_review(dict(REVIEW, items=[opinion]), g)
    assert review["passed"] and "传递路径" not in review["items"][0]["verification_reason"]


@pytest.mark.parametrize("break_at", ["source", "middle", "target"])
def test_reachability_without_product_evidence_is_not_redundancy(break_at):
    g = transfer_chain(3)
    if break_at == "source":
        g["tasks"][0]["deliverables"].append("其它交付物")
        g["dependencies"][-1]["predecessor_deliverable"] = "其它交付物"
    elif break_at == "middle":
        g["tasks"][2]["task_inputs"] = ["无关联材料"]
        g["dependencies"][1]["successor_input"] = "无关联材料"
    else:
        g["tasks"][3]["task_inputs"].append("其它输入")
        g["dependencies"][-1]["successor_input"] = "其它输入"
    dag(g)
    assert "REDUNDANT_TRANSITIVE_EDGE" not in codes(diagnose_graph(g))
    if break_at == "middle":
        g["dependencies"][1]["handoff_mapping"] = "从中间报告提取所需材料"
        assert "REDUNDANT_TRANSITIVE_EDGE" in codes(diagnose_graph(g))


def test_check_every_shortest_path_but_do_not_fall_back_to_a_longer_path():
    g = transfer_chain(3)
    connect(g, "T0", "T2")
    # T0 -> T2 -> T3 is shorter, but its first leg carries a different product.
    g["tasks"][0]["deliverables"].append("其它交付物")
    g["tasks"][2]["task_inputs"][-1] = "其它交付物"
    g["dependencies"][-1].update(predecessor_deliverable="其它交付物", successor_input="其它交付物")
    dag(g)
    assert not any(
        i["code"] == "REDUNDANT_TRANSITIVE_EDGE" and i["nodes"] == ["T0", "T3"]
        for i in diagnose_graph(g)["warnings"]
    )
    # The lexicographically first two-hop route T0 -> T1 -> T3 is unrelated.
    connect(g, "T1", "T3")
    g["tasks"][2]["task_inputs"][-1] = "输出0"
    g["dependencies"][-2].update(predecessor_deliverable="输出0", successor_input="输出0")
    dag(g)
    report = diagnose_graph(g)
    (warning,) = [i for i in report["warnings"] if i["code"] == "REDUNDANT_TRANSITIVE_EDGE"]
    assert "T0 → T2 → T3" in warning["evidence"]
    g["dependencies"].reverse()
    assert diagnose_graph(g) == report


def test_embedded_reports_and_independent_effort_are_different_dimensions():
    g = network(46)
    for t in g["tasks"][:-1]:
        t["deliverables"] = [t["task_id"] + "模块及单元测试报告"]
    g["tasks"][-1].update(
        task_phase="functional_testing", task_name="执行批次验收", estimated_effort_person_days=2
    )
    report = diagnose_graph(g)
    assert parse(GraphDiagnostics, report) == report
    metrics = report["metrics"]
    assert metrics["independent_qa_effort_person_days"] == metrics["qa_effort_person_days"] == 2
    assert metrics["independent_qa_effort_ratio"] == metrics["qa_effort_ratio"] == 2 / 47
    assert metrics["dev_tasks_with_test_deliverable_ratio"] == 1
    assert metrics["acceptance_scenario_coverage"] is None
    assert not metrics["has_integration_testing"] and not metrics["has_regression_testing"]
    (warning,) = [i for i in report["warnings"] if i["code"] == "LOW_QA_EFFORT_RATIO"]
    assert all(
        term in warning["evidence"]
        for term in (
            "独立测试验收阶段占比 4.26%",
            "2/47 人日",
            "100.00%",
            "45/45",
            "端到端测试：无",
            "整体验收测试：无",
        )
    )
    g["tasks"][0].update(deliverables=["模块"], verification_method="对无效输入运行自动化测试")
    g["tasks"][1].update(deliverables=["模块"], verification_method="人工比对设计，无需单元测试")
    assert diagnose_graph(g)["metrics"]["dev_tasks_with_test_deliverable_ratio"] == 44 / 45


@pytest.mark.parametrize("phase", ["project_acceptance", "regression_testing"])
def test_scenario_denominator_and_independent_testing_are_source_aware(phase):
    g = network(5)
    for t in g["tasks"]:
        t.update(acceptance_ids=["AC-1"], verification_method="运行单元测试")
    g["tasks"][0].update(acceptance_ids=["AC-1", "AC-2", "unknown"])
    g["tasks"][1].update(acceptance_ids=["AC-3"], verification_method="   ")
    g["tasks"][2].update(acceptance_ids=["AC-4"], verification_method="待定")
    g["tasks"][3].update(task_phase="functional_testing", task_name="跨模块端到端测试")
    g["tasks"][4].update(task_phase=phase)
    source = {"requirements": {"FR-1": {"acceptance": {f"AC-{i}": "场景" for i in range(1, 6)}}}}
    report = diagnose_graph(g, source=source)
    assert report["metrics"]["acceptance_scenario_coverage"] == 2 / 5
    assert (
        report["metrics"]["has_integration_testing"] and report["metrics"]["has_regression_testing"]
    )
    assert diagnose_graph(dict(g, source=source)) == report
    ctx = review_context(None, g, source, diagnostics=diagnose_graph(g))
    assert ctx["diagnostics"]["metrics"] == report["metrics"]
    assert "LOW_QA_EFFORT_RATIO" not in codes(report)


def test_old_qa_and_redundancy_snapshots_still_verify():
    g = graph()
    connect(g, "T01", "T04", literal=False)
    g["tasks"][0]["task_outputs"].append("输入-T01")
    with replies(REVIEW, g, REVIEW):
        row = start_workflow(sample(), model=model(), test=True)
    plan = finish(row)
    assert plan["diagnostics"]["metrics"]["redundant_transitive_edge_count"] == 0
    plan["diagnostics"] = diagnose_graph(plan, _legacy_metrics=True)
    assert plan["diagnostics"]["metrics"]["redundant_transitive_edge_count"] == 1
    verify(plan)
    plan["diagnostics"]["warnings"][0]["evidence"] = "伪造旧证据"
    with pytest.raises(ValueError, match="图诊断"):
        verify(plan)


def test_dag_validate_reports_all_handoff_errors_with_deliverable_hints():
    g = graph()
    # Error 1: predecessor_deliverable only in task_outputs, not in deliverables
    g["tasks"][0]["task_outputs"].append("仅在输出中的简称")
    g["dependencies"][0]["predecessor_deliverable"] = "仅在输出中的简称"
    # Error 2: missing edge for matching deliverable -> task_input
    g["dependencies"].pop()
    with pytest.raises(ValueError) as exc_info:
        dag(g)
    msg = str(exc_info.value)
    assert "共 2 项依赖与交接错误" in msg
    assert "仅出现在 task_outputs" in msg
    assert "可选：" in msg
    assert "缺少前置交付物" in msg
