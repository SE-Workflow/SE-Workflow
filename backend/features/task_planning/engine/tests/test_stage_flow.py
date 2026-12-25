"""The lifecycle view must not change the reviewed DAG, effort or critical path."""

import json
import sys
from collections import Counter
from copy import deepcopy
from graphlib import TopologicalSorter
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from graph_fixture import REVIEW, graph, sample, split_csv
from test_task_refinement import model, replies, transition
from taskplan_service import start_workflow
from taskplan_service.graph_contract import (
    Graph,
    StageFlow,
    TaskPlan,
    parse,
    structure,
    dag,
    estimates,
    trace,
)
from taskplan_service.graph_documents import verify, render
from taskplan_service.graph_diagnostics import diagnose_graph
from taskplan_service.graph_schedule import schedule, directory
from taskplan_service.stage_flow import LIFECYCLE_STAGES, build_stage_flow, classify_task_stage
from taskplan_service.legacy_stage_flow import legacy_flow
from taskplan_service.design_input import digest

FIXTURES = Path(__file__).parent / "fixtures"


def check_dag(flow):
    ids = [n["id"] for n in flow["nodes"]]
    assert len(ids) == len(set(ids))
    pred = {k: [] for k in ids}
    for e in flow["edges"]:
        a, b = e["source"], e["target"]
        assert a != b and a in pred and b in pred and a not in pred[b]
        assert not (a.startswith("TASK:") and b.startswith("STAGE:"))
        pred[b].append(a)
    assert list(TopologicalSorter(pred).static_order()) == flow["topological_order"]


def test_template():
    keys = """requirements_planning product_ux_design tech_architecture env_infrastructure
          feature_development system_integration test_plan_design functional_testing
          security_testing defect_fixing regression_testing quality_release_review
          project_acceptance deployment_release operations_monitoring""".split()
    parents = [
        (),
        (1,),
        (1,),
        (3,),
        (2, 3, 4),
        (5,),
        (1, 3),
        (6, 7),
        (6, 7),
        (8, 9),
        (10,),
        (11,),
        (12,),
        (13,),
        (14,),
    ]
    assert [s.stage_key for s in LIFECYCLE_STAGES] == keys
    for i, s in enumerate(LIFECYCLE_STAGES):
        assert s.order == i + 1 and s.summary
        assert s.default_depends == tuple(keys[p - 1] for p in parents[i])
        assert classify_task_stage({"task_phase": s.label})[0] == s.stage_key
    result = build_stage_flow(graph())
    assert parse(StageFlow, result) == result
    check_dag(result)
    review, accept, deploy = result["stages"][11:14]
    assert accept["label"] == "项目整体验收" and accept["depends_on"] == [review["stage_key"]]
    assert deploy["depends_on"] == [accept["stage_key"]]
    for s in result["stages"]:
        if not s["task_count"]:
            assert s["status"] == "template_only" and s["total_effort_person_days"] == 0.0
        else:
            assert s["status"] == "covered"
        assert not s["is_critical"]
    assert set(Graph.model_fields) == {"modules", "work_packages", "tasks", "dependencies"}


ROLES = {
    "api-engineer": "feature_development",
    "core-engineer": "feature_development",
    "data-engineer": "feature_development",
    "cli-engineer": "feature_development",
    "security-engineer": "security_testing",
    "test-engineer": "functional_testing",
    "docs-engineer": "feature_development",
    "release-manager": "deployment_release",
    "pm": "requirements_planning",
    "ux": "product_ux_design",
    "architect": "tech_architecture",
    "backend": "feature_development",
    "frontend": "feature_development",
    "mobile": "feature_development",
    "data": "feature_development",
    "ai": "feature_development",
    "security": "security_testing",
    "qa": "functional_testing",
    "devops": "deployment_release",
    "ops": "operations_monitoring",
}


def test_roles_single_membership_and_effort():
    assert set(directory()) == set(list(ROLES)[:8])
    tasks = []
    for i, (role, key) in enumerate(ROLES.items()):
        task = dict(
            graph()["tasks"][2],
            task_id=f"T{i}",
            task_phase="验证" if role.startswith("security") else "交付",
            owner_role=role,
            suggested_agent=role,
            estimated_effort_person_days=i + 0.5,
        )
        mapped, reason = classify_task_stage(task)
        assert mapped == key and reason
        tasks.append(task)
    flow = build_stage_flow(dict(tasks=tasks, dependencies=[]))
    ids = [t for s in flow["stages"] for t in s["task_ids"]]
    assert sorted(ids) == sorted(t["task_id"] for t in tasks)
    assert (
        sum(s["total_effort_person_days"] for s in flow["stages"])
        == sum(t["estimated_effort_person_days"] for t in tasks)
        == flow["coverage_summary"]["total_effort_person_days"]
    )


@pytest.mark.parametrize(
    "signal,key",
    [
        (dict(task_description="上线后值守和告警"), "operations_monitoring"),
        (dict(deliverables=["回滚脚本"]), "deployment_release"),
        (dict(task_type="UAT", owner_role="pm"), "project_acceptance"),
        (dict(task_name="上线评审"), "quality_release_review"),
        (dict(task_phase="Regression Testing"), "regression_testing"),
        (dict(task_type="bug_fix"), "defect_fixing"),
        (dict(task_type="test", task_description="数据最小化与隐私合规"), "security_testing"),
        (
            dict(
                task_type="implementation",
                task_name="实现权限控制",
                owner_role="security",
                verification_method="单元测试",
            ),
            "feature_development",
        ),
        (dict(task_name="搭建测试框架", owner_role="qa"), "test_plan_design"),
        (dict(task_phase="验收"), "functional_testing"),
        (dict(verification_method="端到端验证"), "functional_testing"),
        (dict(task_phase="integration testing"), "functional_testing"),
        (dict(task_name="外部服务对接适配"), "system_integration"),
        (dict(task_name="搭建环境和 CI/CD", suggested_agent="devops"), "env_infrastructure"),
        (dict(task_name="搭建测试环境", owner_role="devops"), "env_infrastructure"),
        (dict(task_type="test environment setup"), "env_infrastructure"),
        (dict(task_name="执行漏洞扫描"), "security_testing"),
        (dict(task_type="api contract"), "tech_architecture"),
        (dict(task_phase="UX Design"), "product_ux_design"),
        (dict(task_phase="Planning"), "requirements_planning"),
        ({}, "feature_development"),
    ],
)
def test_signals(signal, key):
    actual, reason = classify_task_stage(signal)
    assert actual == key and reason


def test_reverse_edges_and_multiple_handoffs():
    g = graph()
    g["tasks"][0]["task_phase"] = "回归测试"
    g["tasks"][1].update(
        task_phase="开发", owner_role="core-engineer", suggested_agent="core-engineer"
    )
    g["tasks"][0]["deliverables"].append("接口样例")
    g["tasks"][1]["task_inputs"].append("接口样例")
    g["dependencies"].append(
        dict(g["dependencies"][0], predecessor_deliverable="接口样例", successor_input="接口样例")
    )
    g["tasks"].reverse()
    dag(g)
    before = deepcopy(g)
    flow = build_stage_flow(g)
    assert before == g and flow == build_stage_flow(deepcopy(g))
    check_dag(flow)
    assert len(flow["cross_stage_back_edges"]) == len(flow["warnings"]) == 2
    edge = flow["cross_stage_back_edges"][0]
    assert (edge["source"], edge["target"], edge["dependency_indices"]) == (
        "TASK:T01",
        "TASK:T02",
        [0, 4],
    )
    assert all(e["source"] != "TASK:T01" for e in flow["edges"])
    assert any(e["edge_type"] == "business_cross_stage" for e in flow["edges"])
    for target, reason in [("T02", "自环"), ("T01", "依赖环"), ("missing", "悬空")]:
        e = dict(g["dependencies"][0], source_task_id="T02", target_task_id=target)
        with pytest.raises(ValueError, match=reason):
            build_stage_flow(dict(g, dependencies=g["dependencies"] + [e]))
    with pytest.raises(ValueError, match="重复"):
        build_stage_flow(dict(g, tasks=g["tasks"] + [g["tasks"][0]]))


def test_historical_plans():
    plan = json.loads((FIXTURES / "legacy-taskplan-v2.json").read_text())
    assert "stage_flow" not in plan and parse(TaskPlan, plan)["stage_flow"] is None
    verify(plan)
    plan["stage_flow"] = None
    verify(plan)
    plan["stage_flow"] = legacy_flow(plan)
    render(plan, "orchestration_md")
    verify(plan)
    plan["stage_flow"]["edges"].pop()
    with pytest.raises(ValueError, match="研发阶段图"):
        verify(plan)


def test_revision_rebuilds_projection():
    with replies(REVIEW, graph(), REVIEW):
        start = start_workflow(dict(sample(), granularity="fine"), model=model(), test=True)
    edited = graph()
    # A non-gate back edge remains displayable. Premature acceptance is now a hard error.
    edited["tasks"][0]["task_phase"] = "回归测试"
    for action, kwargs, responses in [
        ("edit", dict(graph=edited), [REVIEW]),
        ("revise", {}, [REVIEW, edited, REVIEW]),
        ("rollback", dict(stage="generate", restore_sequence=start["sequence"]), [REVIEW]),
        ("refine", {}, [split_csv(), REVIEW]),
    ]:
        with replies(*responses):
            row = transition(start, action, **kwargs)
        assert row["status"] == "waiting_confirmation", row["problem"]
        assert row["stage_flow"] == build_stage_flow(row["graph"])
        assert row["diagnostics"] == diagnose_graph(row["graph"], source=row["source"])
        if action in ("edit", "revise"):
            assert row["stage_flow"]["cross_stage_back_edges"]
            assert transition(row, "confirm")["status"] == "awaiting_approval"
        if action == "refine":
            assert row["stage_flow"]["coverage_summary"]["mapped_tasks"] == 5


@pytest.fixture
def arithmetic():
    """Portable SDD with the sample's IDs, roles, estimates and 40 FS transfers."""
    data = json.loads((FIXTURES / "arithmetic-flow.json").read_text())
    g = graph()
    base, edge = g["tasks"][0], g["dependencies"][0]
    g["modules"][0]["name"] = "四则练习"
    g["work_packages"][0]["name"] = "生成、作答与打印"
    tasks = {}
    sections = ["# 软件设计规格 SDD-001", "依据 SRS-001", "## 模块划分"]
    for design in sorted({k for t in data["tasks"] for k in t["design_ids"]}):
        group = [t for t in data["tasks"] if design in t["design_ids"]]
        reqs = sorted({rid for t in group for rid in t["requirement_ids"]})
        sections += [f"### {design} 练习模块{design}", "**职责**"]
        sections += [f"- {t['requirement_ids'][0]} {t['task_name']}" for t in group]
        sections += ["**关联需求**", *["- " + rid for rid in reqs], "**验收**"]
        for aid in sorted({a for t in group for a in t["acceptance_ids"]}):
            sections.append(f"- {aid} 核对对应操作返回成功和输出内容一致")
    for row in data["tasks"]:
        t = deepcopy(base)
        t.update(row)
        tid = t["task_id"]
        days = t["estimated_effort_person_days"]
        t.update(
            task_description=t["task_name"],
            suggested_agent=t["owner_role"],
            optimistic_effort=days * 0.8,
            most_likely_effort=days,
            pessimistic_effort=days * 1.2,
            deliverables=[tid + " 交付物"],
            task_outputs=[tid + " 交付物"],
            task_inputs=["设计规格"],
            acceptance_criteria=["核对练习输出"],
            verification_method="按验收样例逐项核对",
            required_skills=["练习系统"],
            risks=[],
            estimate_basis="依据模块实现和样例测试工时",
        )
        line = sections.index(f"- {t['requirement_ids'][0]} {t['task_name']}") + 1
        t["source_refs"][0].update(source_file="design.md", quote=t["task_name"], line=line)
        tasks[tid] = t
    g.update(tasks=list(tasks.values()), dependencies=[])
    for a, b in data["dependencies"]:
        item = tasks[a]["deliverables"][0]
        tasks[b]["task_inputs"].append(item)
        g["dependencies"].append(
            dict(
                edge,
                source_task_id=a,
                target_task_id=b,
                predecessor_deliverable=item,
                successor_input=item,
                dependency_reason="依赖" + item,
                source_refs=tasks[a]["source_refs"],
            )
        )
    return dict(
        spec_text="\n".join(sections),
        source_name="design.md",
        granularity="fine",
        granularity_mode="strict",
        calendar={"start_date": "2026-12-18"},
    ), g


def test_arithmetic_end_to_end(arithmetic):
    payload, g = arithmetic
    baseline = structure(g)
    assert len(dag(baseline)[0]) == 18 and len(g["dependencies"]) == 40
    with replies(REVIEW, g, REVIEW) as calls:
        ready = start_workflow(
            payload,
            model=model(),
            test=True,
            generate=False,
            extra_agents={"frontend": dict(name="Frontend", role="frontend", color="#345678")},
        )
        assert ready["status"] == "ready" and ready["stage_flow"] is None
        state = transition(ready, "generate")
    assert state["status"] == "waiting_confirmation", state["problem"]
    assert calls.call_count == 3 and not state["granularity_report"]["findings"]
    assert state["source"]["designs"] == [f"DES-{i:03}" for i in range(1, 6)]
    assert set(state["source"]["requirements"]) == {"NFR-001", *[f"FR-{i:03}" for i in range(1, 9)]}
    matrix = trace(baseline, state["source"])
    estimates(baseline, state["agents"])
    timing, path, resources = schedule(baseline, state["agents"], payload["calendar"])
    assert state["graph"] == baseline and state["graph_hash"] == digest(baseline)
    assert len({a for t in matrix for a in t["acceptance_ids"]}) == 19
    assert not any(s["is_critical"] for s in state["stage_flow"]["stages"])
    pending = transition(state, "confirm")
    assert pending["status"] == "awaiting_approval", pending["problem"]
    frozen = transition(pending, "approve")
    assert frozen["status"] == "test_approved", frozen["problem"]
    plan = frozen["plan"]
    assert verify(plan) == dict(tasks=18, dependencies=40, documents=2)
    assert plan["traceability_matrix"] == matrix
    assert (plan["schedule"], plan["critical_path"], plan["resource_plan"]) == (
        timing,
        path,
        resources,
    )
    assert timing["total_person_days"] == 25 and timing["makespan"] == 10.5
    assert len(timing["assignments"]) == 18
    flow = plan["stage_flow"]
    assert flow == frozen["stage_flow"] == build_stage_flow(baseline, timing)
    assert len(flow["nodes"]) == 33
    check_dag(flow)
    assert flow["coverage_summary"] == dict(
        total_stages=15,
        covered_stages=3,
        template_only_stages=12,
        mapped_tasks=18,
        total_effort_person_days=25,
    )
    for s in flow["stages"]:
        assert s["is_critical"] == bool(set(s["task_ids"]) & set(path))
        assert s["task_ids"] == [t for t in timing["order"] if t in s["task_ids"]]
    assert Counter(e["edge_type"] for e in flow["edges"]) == dict(
        stage_template=20, stage_contains=18, business_internal=29, business_cross_stage=11
    )
    assert not flow["cross_stage_back_edges"]
    business = [e for e in flow["edges"] if e["edge_type"].startswith("business_")]
    for i, (edge, dep) in enumerate(zip(business, g["dependencies"], strict=True)):
        assert edge["source"] == "TASK:" + dep["source_task_id"]
        assert edge["target"] == "TASK:" + dep["target_task_id"]
        assert edge["dependency_indices"] == [i]
    doc = plan["documents"]["orchestration_md"]
    assert doc.count("\n## ") == 15 and doc.count("```mermaid") == 1
    assert "项目整体验收" in doc and "项目整体验收" not in plan["documents"]["tasks_md"]
    for key in ("edges", "nodes", "topological_order"):
        changed = deepcopy(plan)
        changed["stage_flow"][key].pop()
        with pytest.raises(ValueError, match="研发阶段图"):
            verify(changed)
