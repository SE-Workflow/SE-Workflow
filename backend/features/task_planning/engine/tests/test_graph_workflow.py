import copy
import io
import json
import os
import sys
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[5]
MODULE_ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(MODULE_ROOT), str(ROOT / "backend/features/design_spec/engine")]
from graph_fixture import DESIGN, REVIEW, graph, provider, sample
from spec2plan.models import Agent, Task
from spec2plan.orchestrate import allocate_slots
from spec2plan.plugins.model_review.client import LLMError
from taskplan_service import start_workflow
from taskplan_service.api import create_app
from taskplan_service.graph_contract import (
    dag,
    trace,
    structure,
    estimates,
    Graph,
    TaskPlan,
    schema,
)
from taskplan_service.graph_documents import render, verify
from taskplan_service.graph_schedule import directory, schedule
from taskplan_service.graph_store import Versions, Conflict
from taskplan_service.graph_workflow import Workflow, initial
from taskplan_service.design_input import prepare, validate_input, semantic_checks

BASE = "/api/v1/task-plans/workflows"
HUMAN = dict(actor="回归测试", reason="核对订单验收", confirmed=True)


@pytest.fixture(scope="module")
def spec():
    s = prepare(sample())
    result = validate_input(s)
    assert result["valid"]
    assert result["requirements"] == 2 and result["scenarios"] == 6
    return s


@pytest.mark.parametrize("mode", ["missing", "empty", "broken"])
def test_sdd_input_gates(mode):
    data = sample()
    if mode == "missing":
        data.pop("spec_text")
    elif mode == "empty":
        data["spec_text"] = " "
    else:
        data["spec_text"] = "not markdown"
    with pytest.raises(ValueError):
        prepare(data)


def test_directory_files_input_is_rejected():
    data = sample()
    data["files"] = {DESIGN: data.pop("spec_text")}
    with pytest.raises(ValueError, match="不再支持目录或多文件"):
        prepare(data)


def test_requirement_gates():
    payload = sample()
    without_acceptance = payload["spec_text"].replace("**验收**", "**备注**")
    with pytest.raises(ValueError, match="缺少验收条件"):
        prepare(dict(payload, spec_text=without_acceptance))
    vague = payload["spec_text"].replace("AC-001 空列表", "AC-001 TBD")
    source = prepare(dict(payload, spec_text=vague))
    with pytest.raises(ValueError, match="模糊"):
        semantic_checks(source)


def test_versions_and_unsafe_names():
    data = sample()
    with pytest.raises(ValueError, match="版本"):
        prepare(dict(data, source_version="v4"))
    with pytest.raises(ValueError, match="非法文件名"):
        prepare(dict(data, source_name="../outside.md"))
    with pytest.raises(ValueError, match="project_id"):
        prepare(dict(data, project_id="bad id"))


def test_sdd_design_v001_style_is_single_standard_input():
    data = sample()
    text = data["spec_text"]
    source = prepare({"source_name": "订单.md", "spec_text": text})
    result = validate_input(source)
    assert result["format"] == "module1-sdd"
    assert result["requirements"] == 2 and result["scenarios"] == 6
    assert list(source["files"]) == ["订单.md"]
    assert set(source) == {
        "project_id",
        "project_name",
        "source_version",
        "sha256",
        "metadata",
        "files",
        "design_links",
        "requirements",
        "designs",
        "options",
        "goal",
        "scope",
    }
    with pytest.raises(ValueError, match="请粘贴模块 1 SDD"):
        prepare({"spec_text": "# Design\n## Context\n"})


def test_sdd_adapter():
    text = (
        "# 软件设计规格 SDD-003\n\n依据 SRS-002\n\n## 模块划分\n### DES-001 校验\n"
        "**职责**\n- 匿名请求返回空正文\n**关联需求**\n- FR-001\n**验收**\n- 登录失效返回 401\n"
    )
    data = prepare({"source_name": "SDD-003.md", "spec_text": text})
    assert validate_input(data)["requirements"] == 1
    assert data["metadata"]["requirements_version"] == 2
    assert data["design_links"]["FR-001"] == ["DES-001"]
    assert data["files"] == {"SDD-003.md": text}


@pytest.mark.parametrize(
    "change",
    [
        lambda t: t.pop("estimated_effort_person_days"),
        lambda t: t.update(estimated_effort_person_days=-1),
        lambda t: t.update(optimistic_effort=9),
        lambda t: t.update(estimate_confidence=1.1),
        lambda t: t.update(estimated_effort_person_days=float("inf")),
        lambda t: t.update(task_id="T02"),
        lambda t: t.update(task_name="实现会话校验"),
        lambda t: t.update(parent_task_id="T01"),
        lambda t: t.update(owner_role="unknown"),
        lambda t: t.update(acceptance_criteria=[]),
        lambda t: t.update(requirement_ids=["FR-fake"]),
        lambda t: t.update(design_ids=["fake"]),
        lambda t: t.update(acceptance_ids=["AC-unknown"]),
        lambda t: t["source_refs"][0].update(quote="匿名请求全部放行"),
        lambda t: t.update(extra="forbidden"),
        lambda t: t.update(work_package_id="ghost"),
    ],
)
def test_bad_tasks_block(change, spec):
    g = graph()
    change(g["tasks"][0])
    with pytest.raises(ValueError):
        g = structure(g)
        estimates(g, directory())
        trace(g, spec)


@pytest.mark.parametrize(
    "change,reason",
    [
        (lambda edges: edges.append(edges[0]), "重复边"),
        (lambda edges: edges[0].update(target_task_id="T99"), "悬空"),
        (lambda edges: edges[0].update(target_task_id="T01"), "自依赖"),
        (
            lambda edges: edges.append(dict(edges[0], source_task_id="T04", target_task_id="T01")),
            "依赖环",
        ),
        (lambda edges: edges.pop(), "缺少前置"),
        (lambda edges: edges[0].update(successor_input="虚构输入"), "交接错误"),
        (lambda edges: edges[0].update(source_task_id="T02", target_task_id="T01"), "交接错误"),
    ],
)
def test_bad_dag(change, reason):
    g = graph()
    change(g["dependencies"])
    with pytest.raises(ValueError, match=reason):
        dag(g)


def test_grounding_and_coverage(spec):
    g = structure(graph())
    trace(g, spec)
    ref = g["tasks"][0]["source_refs"][0]
    assert ref["line"] != 888 and ref["section"] == "DES-001 订单下载"
    assert spec["files"][ref["source_file"]][ref["start"] : ref["end"]] == ref["quote"]
    g["dependencies"][0]["source_refs"][0]["quote"] = "GET /orders.csv   先验证会话"
    with pytest.raises(ValueError, match="引用"):
        trace(g, spec)
    g = graph()
    for task in g["tasks"]:
        task["acceptance_ids"].remove("AC-005")
    with pytest.raises(ValueError, match="覆盖"):
        trace(g, spec)


def test_scheduling_parallel_and_capacity():
    g = graph()

    def calc(cap=1):
        return schedule(
            g, directory(settings={"core-engineer": {"capacity": cap}}), sample()["calendar"]
        )

    timing, path, resources = calc()
    assert path == ["T01", "T03", "T04"]
    assert timing["parallel"] == [["T02", "T03"]]
    assert timing["total_person_days"] == 7 and timing["makespan"] == 5
    assert timing["completion_date"] == "2026-12-25" and timing["calendar_days"] == 8
    assert not resources["conflicts"]
    assert timing["scheduler_strategy"] == "bottom_level"
    assert resources["bottleneck_simulations"] == []
    g["tasks"][1].update(owner_role="core-engineer", suggested_agent="core-engineer")
    timing, path, resources = calc()
    assert timing["makespan"] == 7 and resources["conflicts"] and not timing["parallel"]
    assert calc(2)[0]["makespan"] == 5
    assert resources["agents"]["core-engineer"]["capacity"] == 1
    assert resources["bottleneck_simulations"] == [
        dict(
            agent_id="core-engineer",
            current_capacity=1,
            simulated_capacity=2,
            current_makespan=7,
            simulated_makespan=5,
            saved_workdays=2,
            assumption="仅假设该角色并发槽位 +1，其余依赖、独占资源锁与工期估算不变，未计入协作沟通开销。",
        )
    ]
    for t in g["tasks"]:
        t["resource_requirements"].append("exclusive:数据库")
    assert calc(2)[0]["makespan"] == 7
    assert calc()[2]["bottleneck_simulations"] == []


def branch_graph(rows):
    g = graph()
    base, edge = g["tasks"][0], g["dependencies"][0]
    g["tasks"], g["dependencies"] = [], []
    for tid, role, days, deps in rows:
        g["tasks"].append(
            dict(
                base,
                task_id=tid,
                owner_role=role,
                suggested_agent=role,
                estimated_effort_person_days=days,
                task_inputs=deps or ["设计规格"],
                deliverables=[tid],
                task_outputs=[tid],
            )
        )
        for dep in deps:
            g["dependencies"].append(
                dict(
                    edge,
                    source_task_id=dep,
                    target_task_id=tid,
                    predecessor_deliverable=dep,
                    successor_input=dep,
                )
            )
    return g


def test_slack_priority_wins_and_is_reproducible():
    # C → D → E has zero slack. A → B also uses Z, and F competes with E.
    rows = [
        ("A", "Z", 5, []),
        ("B", "Y", 1, ["A"]),
        ("C", "Z", 3, []),
        ("D", "Z", 1, ["C"]),
        ("E", "X", 5, ["D"]),
        ("F", "X", 1.25, []),
    ]
    tasks = [Task(k, k, k, k, role, days, depends_on=deps) for k, role, days, deps in rows]
    agents = [Agent(k, k, k, efficiency=1.25 if k == "X" else 1) for k in "XYZ"]
    pred = {t.id: t.depends_on for t in tasks}
    pinned = {t.id: t.role for t in tasks}

    def run(**options):
        result, _ = allocate_slots(tasks, agents, pred, [], pinned=pinned, **options)
        for tid, task in result.items():
            assert all(result[d].finish <= task.start for d in pred[tid])
        return result

    assert run() == run(strategy="bottom_level")
    assert run(earliest_first=True) == run(strategy="earliest_first")
    slack = run(strategy="slack_first")
    assert slack == run(strategy="slack_first")
    assert slack["D"].start == 3 and slack["E"].duration == 4
    assert max(a.finish for a in slack.values()) == 10
    assert all(
        max(a.finish for a in run(strategy=k).values()) > 10
        for k in ("bottom_level", "earliest_first")
    )
    catalog = {a.id: a.to_dict() for a in agents}
    result = schedule(branch_graph(rows), catalog, sample()["calendar"])
    assert result == schedule(branch_graph(rows), catalog, sample()["calendar"])
    assert result[0]["scheduler_strategy"] == "slack_first"
    assert result[0]["makespan"] == 10


def test_top_two_capacity_trials_are_independent():
    # Three successive joins. Each agent has two tasks that could run in parallel.
    rows = [
        ("A", "X", 1, []),
        ("B", "X", 1, []),
        ("C", "Y", 3, ["A", "B"]),
        ("D", "Y", 3, ["A", "B"]),
        ("E", "Z", 2, ["C", "D"]),
        ("F", "Z", 2, ["C", "D"]),
    ]
    catalog = {k: Agent(k, k, k).to_dict() for k in "XYZ"}
    with patch("taskplan_service.graph_schedule.allocate_slots", wraps=allocate_slots) as calls:
        timing, _, resources = schedule(branch_graph(rows), catalog, sample()["calendar"])
    assert timing["makespan"] == 12
    assert resources["bottlenecks"] == ["X", "Y", "Z"]
    assert [call.kwargs["strategy"] for call in calls.call_args_list] == [
        "bottom_level",
        "earliest_first",
        "slack_first",
    ] * 4
    assert [
        (s["agent_id"], s["simulated_makespan"]) for s in resources["bottleneck_simulations"]
    ] == [("Y", 9), ("Z", 10)]
    assert resources["combined_bottleneck_simulations"] == [
        dict(
            adjustments=[dict(agent_id=k, current_capacity=1, simulated_capacity=2) for k in "YZ"],
            current_makespan=12,
            simulated_makespan=7,
            saved_workdays=5,
            extra_saved_vs_best_single=2,
            assumption=(
                "仅假设这两个瓶颈角色同时并发槽位 +1，其余依赖、独占资源锁与工期估算不变，"
                "未计入协作沟通开销；若后续补齐测试或发布任务，需重新计算正式工期。"
            ),
        )
    ]
    assert all(agent["capacity"] == 1 for agent in catalog.values())
    assert all(agent["capacity"] == 1 for agent in resources["agents"].values())


@pytest.mark.parametrize("days_y", [1, 3])
def test_combined_capacity_on_parallel_branches(days_y):
    g = branch_graph(
        [
            ("A", "X", 3, []),
            ("B", "X", 3, []),
            ("C", "Y", days_y, []),
            ("D", "Y", days_y, []),
        ]
    )
    catalog = {k: Agent(k, k, k).to_dict() for k in "XY"}
    timing, _, resources = schedule(g, catalog, sample()["calendar"])
    assert timing["makespan"] == 6
    assert resources["bottlenecks"] == ["X", "Y"]
    singles = resources["bottleneck_simulations"]
    combined = resources["combined_bottleneck_simulations"]
    if days_y == 1:
        # X alone already reduces the makespan to the lower bound of three days.
        assert [(s["agent_id"], s["simulated_makespan"]) for s in singles] == [("X", 3)]
        assert combined == []
    else:
        # Both branches have to shrink before the project can finish sooner.
        assert singles == []
        assert len(combined) == 1
        assert combined[0]["simulated_makespan"] == combined[0]["extra_saved_vs_best_single"] == 3


def test_same_finish_prefers_less_wait_only_in_new_version():
    g = branch_graph(
        [
            ("A", "X", 1, []),
            ("B", "Y", 4, []),
            ("C", "Y", 4, []),
            ("D", "X", 2, ["C"]),
        ]
    )
    catalog = {k: Agent(k, k, k).to_dict() for k in "XY"}
    args = g, catalog, sample()["calendar"]
    old = schedule(*args, strategy_mode="spec2plan-model/2.1.0")[0]
    new = schedule(*args)[0]
    assert schedule(*args, strategy_mode="spec2plan-model/2.2.0")[0] == new
    assert new["makespan"] == old["makespan"] == 8
    assert sum(a["wait"] for a in old["assignments"]) == 10
    assert sum(a["wait"] for a in new["assignments"]) == 4
    assert new["scheduler_strategy"] == "earliest_first"


def test_verify_historical_strategy_modes():
    plan = json.loads((Path(__file__).parent / "fixtures/legacy-taskplan-v2.json").read_text())
    assert plan["metadata"]["generator_version"] == "spec2plan-model/2.0.0"
    assert "scheduler_strategy" not in plan["schedule"]
    assert "bottleneck_simulations" not in plan["resource_plan"]
    # Both historical strategies yield identical assignments on this graph.
    for version, expected in [
        ("2.0.0", ["bottom_level"]),
        ("2.1.0", ["bottom_level", "earliest_first"]),
    ]:
        if version == "2.1.0":
            plan["metadata"]["generator_version"] = "spec2plan-model/" + version
            for key in ("tasks_md", "orchestration_md"):
                render(plan, key)
        with patch("taskplan_service.graph_schedule.allocate_slots", wraps=allocate_slots) as calls:
            assert verify(plan)["tasks"] == 4
        assert [call.kwargs["strategy"] for call in calls.call_args_list] == expected


def test_combined_simulation_in_verified_orchestration_and_v22_replay():
    g = branch_graph(
        [
            ("A", "api-engineer", 1, []),
            ("B", "api-engineer", 1, []),
            ("C", "core-engineer", 1, ["A", "B"]),
            ("D", "core-engineer", 1, ["A", "B"]),
        ]
    )
    for task in g["tasks"]:
        task["task_name"] += task["task_id"]
    state, _ = fake([reply(REVIEW), reply(g), reply(REVIEW)])
    req = {"action": "confirm", **HUMAN}
    plan = Workflow(test=True).run(initial(state, req), req, state)["plan"]
    assert plan["metadata"]["generator_version"] == "spec2plan-model/2.5.0"
    assert verify(plan)["tasks"] == 4
    doc = plan["documents"]["orchestration_md"]
    assert doc.count("\n## ") == 15
    section = doc.split("## 11. 资源冲突与瓶颈")[1].split("## 12.")[0]
    (sim,) = plan["resource_plan"]["combined_bottleneck_simulations"]
    assert sim["current_makespan"] == 4 and sim["simulated_makespan"] == 2
    assert sim["saved_workdays"] == 2 and sim["extra_saved_vs_best_single"] == 1
    assert "双角色组合扩容（api-engineer 并发 1 → 2、core-engineer 并发 1 → 2）" in section
    assert "比最优单角色扩容多节省 1" in section and sim["assumption"] in section
    plan["metadata"]["generator_version"] = "spec2plan-model/2.3.0"
    for key in ("tasks_md", "orchestration_md"):
        render(plan, key)
    assert verify(plan)["tasks"] == 4
    sim["extra_saved_vs_best_single"] = 2
    with pytest.raises(ValueError, match="排期"):
        verify(plan)

    # 2.2 used the same baseline and two individual trials, with no combined field.
    del plan["resource_plan"]["combined_bottleneck_simulations"]
    plan["metadata"]["generator_version"] = "spec2plan-model/2.2.0"
    for key in ("tasks_md", "orchestration_md"):
        render(plan, key)
    assert "双角色组合扩容" not in plan["documents"]["orchestration_md"]
    with patch("taskplan_service.graph_schedule.allocate_slots", wraps=allocate_slots) as calls:
        assert verify(plan)["tasks"] == 4
    assert calls.call_count == 9


def test_simulation_in_verified_orchestration():
    g = graph()
    g["tasks"][1].update(owner_role="core-engineer", suggested_agent="core-engineer")
    state, _ = fake([reply(REVIEW), reply(g), reply(REVIEW)])
    req = {"action": "confirm", **HUMAN}
    plan = Workflow(test=True).run(initial(state, req), req, state)["plan"]
    verify(plan)
    doc = plan["documents"]["orchestration_md"]
    assert doc.count("\n## ") == 15
    section = doc.split("## 11. 资源冲突与瓶颈")[1].split("## 12.")[0]
    assert plan["schedule"]["scheduler_strategy"] in section
    assert "预计节省 2" in section and "未计入协作沟通开销" in section
    plan["resource_plan"]["bottleneck_simulations"][0]["saved_workdays"] = 1
    with pytest.raises(ValueError, match="排期"):
        verify(plan)


def reply(data):
    return {
        "model": "isolated-test",
        "request_id": "provider-id",
        "finish_reason": "stop",
        "content": json.dumps(data, ensure_ascii=False) if isinstance(data, dict) else data,
    }


def fake(values):
    from taskplan_service.graph_model import GraphModel
    from unittest.mock import Mock

    routing = Mock()
    routing.resolve.return_value = {"id": "test", "model": "test", "api_key": "never-log-this"}
    with patch("taskplan_service.graph_model.chat_completion", side_effect=values) as calls:
        result = start_workflow(sample(), model=GraphModel(routing), test=True)
    assert "never-log-this" not in str(result)
    return result, calls


@pytest.mark.parametrize(
    "fault",
    [
        LLMError("model_timeout", "超时"),
        LLMError("model_http", "HTTP 401：bad key"),
        LLMError("model_http", "HTTP 404：unknown"),
        LLMError("model_http", "HTTP 429：rate limit"),
    ],
)
def test_provider_blocked(fault):
    row, calls = fake([reply(REVIEW), fault])
    assert row["status"] == "blocked" and not row["plan"] and not row["graph"]
    assert calls.call_count == 2
    assert row["problem"]["stage_id"] == "generate"


@pytest.mark.parametrize("fault", [reply(""), reply("}bad{"), reply({"tasks": []})])
def test_bounded_repair(fault):
    row, calls = fake([reply(REVIEW), fault, fault, fault])
    assert row["status"] == "blocked" and len(row["attempts"]) == 2 and not row["plan"]
    assert calls.call_count == 4 and "纠正错误" in calls.call_args.args[1][1]["content"]


def test_package_errors_identify_unused_definitions_and_invalid_references():
    g = graph()
    g["work_packages"].append(dict(g["work_packages"][0], work_package_id="WP_PAGES"))
    with pytest.raises(ValueError, match="空工作包 WP_PAGES") as exc:
        structure(g)
    assert "未知" not in str(exc.value)
    g["tasks"][0]["work_package_id"] = "ghost"
    with pytest.raises(ValueError, match="空工作包 WP_PAGES.*未知 work_package_id T01 → ghost"):
        structure(g)
    g["work_packages"].pop()
    with pytest.raises(ValueError, match="未知 work_package_id T01 → ghost") as exc:
        structure(g)
    assert "空工作包" not in str(exc.value)


def test_package_error_reaches_model_retry():
    g = graph()
    g["work_packages"].append(dict(g["work_packages"][0], work_package_id="WP_PAGES"))
    row, calls = fake([reply(REVIEW), reply(g), reply(graph()), reply(REVIEW)])
    retry = json.loads(calls.call_args_list[2].args[1][1]["content"])
    assert "空工作包 WP_PAGES" in retry["feedback"]
    assert row["status"] == "waiting_confirmation"


@pytest.mark.parametrize("level", ["output_match", "explicit_mapping"])
def test_review_can_block_an_unsupported_handoff_after_field_validation(level):
    g = graph()
    g["tasks"][1]["task_inputs"] = ["生产环境令牌"]
    g["dependencies"][0]["successor_input"] = "生产环境令牌"
    if level == "output_match":
        g["tasks"][0]["task_outputs"].append("生产环境令牌")
    else:
        g["dependencies"][0]["handoff_mapping"] = "从下载接口契约提取生产环境令牌"
    item = dict(
        item_id="R1",
        type="logic_gap",
        severity="blocker",
        nodes=["T01", "T02"],
        message="T01 仅定义下载契约，无法向 T02 提供生产环境令牌",
    )
    review = dict(REVIEW, passed=False, items=[item], blockers=[item["message"]])
    row, calls = fake([reply(REVIEW), reply(g), reply(review)])
    assert row["diagnostics"]["passed"] and row["problem"]["stage_id"] == "review"
    assert row["status"] == "blocked" and row["review"]["blockers"] == [item["message"]]
    request = json.loads(calls.call_args_list[-1].args[1][1]["content"])
    audit = request["review_context"]["handoff_audit"]
    (entry,) = audit[level]
    assert entry["successor_input"] == "生产环境令牌" and not audit["unexplained"]
    assert entry["handoff_mapping"] == g["dependencies"][0].get("handoff_mapping")


def test_repair_prompt_and_model_origin():
    row, calls = fake([reply(REVIEW), reply({"tasks": []}), reply(graph()), reply(REVIEW)])
    assert row["status"] == "waiting_confirmation" and row["graph"]["tasks"][0]["task_id"] == "T01"
    assert row["calls"][2]["purpose"] == "task_graph_revision" and row["origin"] == "test"
    assert "work_packages" in calls.call_args_list[2].args[1][1]["content"]


@pytest.mark.parametrize("gate", ["semantics", "review"])
def test_review_blocker_not_ignored(gate):
    reply_bad = reply(dict(REVIEW, blockers=["FR-001 与匿名授权要求冲突"]))
    row, _ = fake(
        [reply_bad] if gate == "semantics" else [reply(REVIEW), reply(graph()), reply_bad]
    )
    assert row["status"] == "blocked" and row["problem"]["stage_id"] == gate and not row["plan"]


def test_version_store_cas(tmp_path):
    db = Versions(tmp_path)
    row = initial(None, {"action": "new", "input": sample()})
    db.reserve(row)
    with pytest.raises(Conflict):
        db.reserve(row)
    row.update(status="blocked")
    db.save(row)
    with pytest.raises(Conflict):
        db.save(row)


def test_taskplan_previews_invalidated():
    state, _ = fake([reply(REVIEW), reply(graph()), reply(REVIEW)])
    req = {"action": "confirm", **HUMAN}
    row = Workflow(test=True).run(initial(state, req), req, state)
    assert row["status"] == "awaiting_approval", row["problem"]
    plan = row["plan"]
    assert verify(plan)["tasks"] == 4
    for key in ("tasks_md", "orchestration_md"):
        changed = copy.deepcopy(plan)
        changed["documents"][key] = changed["documents"][key].replace("T01", "T99")
        with pytest.raises(ValueError):
            verify(changed)
    for key in ("critical_path", "traceability_matrix"):
        changed = copy.deepcopy(plan)
        changed[key].pop()
        with pytest.raises(ValueError):
            verify(changed)
    changed = copy.deepcopy(plan)
    changed["schedule"]["assignments"][1]["start"] = 0
    with pytest.raises(ValueError):
        verify(changed)


def test_http_approval_rollback_and_download(tmp_path):
    app = create_app(testing=True, data_dir=tmp_path, settings_dir=tmp_path)
    with provider(tmp_path) as calls, app.test_client() as client:

        def post(path, body, status=200):
            res = client.post(path, json=body)
            assert res.status_code == status, str(res.get_json())[-800:]
            return res.get_json()["data"]

        r = post(BASE, sample())
        path = BASE + "/" + r["id"]
        assert r["status"] == "ready"
        r = post(path, dict(action="generate", sequence=1))
        assert [c[1] for c in calls] == [
            "spec_semantic_review",
            "task_graph_generation",
            "task_graph_review",
        ]
        assert all(c[0] == "/v1/chat/completions" for c in calls)
        assert r["status"] == "waiting_confirmation" and not r["plan"]
        assert "local-test-only" not in str(r)
        post(path, dict(action="approve", sequence=2, **HUMAN), 400)
        post(path, dict(action="confirm", sequence=2, actor="a", reason="b"), 400)
        pending = post(path, dict(action="confirm", sequence=2, **HUMAN))
        assert pending["plan"]["schedule"]["makespan"] == 5
        post(path, dict(action="approve", sequence=2, **HUMAN), 409)
        published = post(path, dict(action="approve", sequence=3, **HUMAN))
        assert published["status"] == "test_approved" and published["plan"]["lifecycle"]["frozen"]
        archive = zipfile.ZipFile(io.BytesIO(client.get(path + "/bundle").data))
        prefix = f"task-plan/{published['id']}/"
        plan = json.loads(archive.read(prefix + "TaskPlan.json"))
        assert plan == published["plan"]
        assert archive.read(prefix + DESIGN).decode() == sample()["spec_text"]
        for key in ("tasks", "orchestration"):
            assert archive.read(prefix + key + ".md").decode() == plan["documents"][key + "_md"]
        g = copy.deepcopy(r["graph"])
        g["tasks"][0]["owner_role"] = "unknown"
        blocked = post(path, dict(action="edit", sequence=4, graph=g, **HUMAN), 422)
        assert blocked["problem"]["stage_id"] == "estimate" and not blocked["plan"]
        req = dict(action="rollback", sequence=5, stage="generate", restore_sequence=4, **HUMAN)
        post(path, dict(req, confirmed=False), 400)
        restored = post(path, req)
        assert restored["status"] == "waiting_confirmation" and restored["graph"] == r["graph"]
        assert restored["revision"] == 3 and restored["stages"]["schedule"]["status"] == "pending"
        assert restored["calls"][-1]["purpose"] == "task_graph_review"
        assert client.get(path + "?sequence=4").get_json()["data"] == published
        renewed = post(path, dict(action="confirm", sequence=6, **HUMAN))
        assert renewed["plan"]["metadata"]["plan_version"] == 3 and not renewed["plan"]["approval"]
        assert post(path, dict(action="cancel", sequence=7, **HUMAN))["status"] == "cancelled"


@pytest.mark.parametrize("configured,expected", [(8192, 8192), (32768, 32768), (65536, 65536), (131072, 65536)])
def test_graph_output_budget_reaches_http(tmp_path, monkeypatch, configured, expected):
    from taskplan_service.graph_model import GraphModel

    monkeypatch.setenv("LLM_MAX_TOKENS", str(configured))
    with provider(tmp_path) as calls:
        model = GraphModel()
        assert model.refinement_budget() == expected
        row = start_workflow(sample(), model=model, test=True)
        assert row["status"] == "waiting_confirmation", row["problem"]
        assert calls[1][1] == "task_graph_generation"
        assert calls[1][2]["max_tokens"] == expected


def test_production_routing_is_real_http(tmp_path):
    app = create_app(testing=False, data_dir=tmp_path, settings_dir=tmp_path)
    with provider(tmp_path) as calls, app.test_client() as client:
        created = client.post(BASE, json=sample()).get_json()["data"]
        row = client.post(
            BASE + "/" + created["id"],
            json=dict(action="generate", sequence=created["sequence"]),
        ).get_json()["data"]
        assert row["origin"] == "provider" and row["calls"][1]["provider_request_id"] == "local-2"
        assert len(calls) == 3 and row["graph"]["tasks"][1]["task_name"] == "实现会话校验"


def test_missing_key_stops(tmp_path):
    app = create_app(testing=True, data_dir=tmp_path, settings_dir=tmp_path)
    with (
        patch.dict(os.environ, {"PATH": os.environ["PATH"]}, clear=True),
        app.test_client() as client,
    ):
        res = client.post(BASE, json=sample())
        assert (
            res.status_code == 422
            and res.get_json()["data"]["problem"]["type"] == "model_not_configured"
        )


def test_schemas_are_current():
    for cls in [Graph, TaskPlan]:
        path = MODULE_ROOT / "schemas" / (cls.__name__.lower() + ".v2.schema.json")
        assert json.loads(path.read_text(encoding="utf-8")) == schema(cls)


def test_m1_approved_source_version_guard(tmp_path):
    """Exercise the actual M1 core approval chain and its immutable handoff."""
    import asyncio
    from idea2req.config import Settings
    from idea2req.core_human import gate
    from idea2req.human import actions, respond
    from idea2req.mock import MockModelClient
    from idea2req.model import ModelGateway
    from idea2req.store import StateStore
    from idea2req.workflow import Workflow as M1Workflow, create_run
    from backend.integrations.se_workflow_studio.source import workflow_source

    settings = Settings()
    settings.workflow.mode = "core"
    store = StateStore(tmp_path / "workflow.db")
    state = create_run(
        store,
        "名称：物品借还\n目标：追踪借还记录\n用户：社团成员\n范围：登记借用、确认归还\n验收：按姓名查询未归还物品",
        "mock",
        settings,
    )

    async def advance(state):
        client = MockModelClient()
        try:
            return await M1Workflow(
                store, store.load(state.run_id), ModelGateway(client, settings.model)
            ).run()
        finally:
            await client.close()

    with patch("backend.integrations.se_workflow_studio.source.store", return_value=store):
        data = dict(run_id=state.run_id, version="1", design_version="1")
        with pytest.raises(ValueError):
            workflow_source(data)
        for _ in range(10):
            state = asyncio.run(advance(state))
            if state.stage == "COMPLETED":
                break
            view = gate(state)
            action = next(
                a
                for a in ("approve-proposal", "approve-review", "approve", "approve-design")
                if a in actions(state)
            )
            respond(
                store,
                state,
                action,
                "测试",
                "核验",
                view["version"],
                artifact_id=view["artifact_id"],
                revision=view["revision"],
            )
        with pytest.raises(ValueError):
            workflow_source(dict(data, design_version="2"))
        payload = workflow_source(data)
        source = prepare(payload)
        validate_input(source)
        semantic_checks(source)
        assert source["metadata"]["design_approval_id"] == payload["handoff"]["design_approval_id"]
        for r in state.specs[-1].requirements:
            assert {case.test_id for case in r.tests} == set(
                source["requirements"][r.requirement_id]["acceptance"]
            )
        assert set(source["designs"]) == {m.design_id for m in state.designs[-1].modules}
        state.specs[-1].overview.core_value += "变更"
        store.save(state, "test_change")
        with pytest.raises(ValueError):
            workflow_source(data)


def test_design_v001_accepts_sdd_without_legacy_catalog_fields():
    current = schema(TaskPlan)
    source = current["$defs"]["Source"]["properties"]
    assert "source_version" in source and "files" in source
    assert "operation" not in current["$defs"]["Requirement"]["properties"]


@pytest.mark.parametrize("invalid", ["NaN", "Infinity", "1e400"])
def test_non_json_numbers_block(invalid):
    fault = reply(
        json.dumps(graph()).replace('"parent_task_id": null', '"parent_task_id": ' + invalid)
    )
    state, _ = fake([reply(REVIEW), fault, fault, fault])
    assert state["status"] == "blocked" and not state["generated"] and not state["plan"]


def test_recheck_before_generating_after_upstream_change():
    data = dict(sample(), run_id="a" * 32)
    with patch("taskplan_service.graph_workflow.Workflow.review"):
        row = start_workflow(data, generate=False, test=True, upstream=lambda _: sample())
    assert row["status"] == "ready"
    changed = sample()
    changed["spec_text"] += "\n已变更"
    req = {"action": "generate"}
    with patch("taskplan_service.graph_model.chat_completion") as service:
        result = Workflow(upstream=lambda _: changed).run(initial(row, req), req, row)
    assert (
        not service.called
        and result["status"] == "blocked"
        and "变更" in result["problem"]["detail"]
    )


def test_edit_audits_effort_and_role_and_keeps_provenance():
    state, _ = fake([reply(REVIEW), reply(graph()), reply(REVIEW)])
    data = copy.deepcopy(state["graph"])
    data["tasks"][0].update(
        owner_role="core-engineer",
        suggested_agent="core-engineer",
        estimated_effort_person_days=1.2,
    )
    req = dict(action="edit", graph=data, **HUMAN)
    from taskplan_service.graph_model import GraphModel
    from unittest.mock import Mock

    routing = Mock()
    routing.resolve.return_value = {"id": "test", "model": "test"}
    workflow = Workflow(model=GraphModel(routing), test=True)
    with patch("taskplan_service.graph_model.chat_completion", return_value=reply(REVIEW)):
        updated = workflow.run(initial(state, req), req, state)
    assert updated["status"] == "waiting_confirmation"
    record = updated["history"][-1]
    item = record["task_changes"][0]
    assert record["reason"] == HUMAN["reason"] and item["before"]["owner_role"] == "api-engineer"
    assert item["after"]["estimated_effort_person_days"] == 1.2 and item["task_id"] == "T01"
    req = dict(action="confirm", **HUMAN)
    plan = workflow.run(initial(updated, req), req, updated)["plan"]
    assert state["calls"][1] in plan["metadata"]["calls"]
    assert verify(json.loads(json.dumps(plan, sort_keys=True)))["tasks"] == 4


def test_formal_contract_and_legacy_isolation(tmp_path):
    app = create_app(testing=True, data_dir=tmp_path, settings_dir=tmp_path)
    with (
        app.test_client() as client,
        patch.dict(os.environ, {"PATH": os.environ["PATH"]}, clear=True),
    ):
        assert client.get("/api/v1/task-plans/schema").get_json() == schema()
        assert client.post("/api/v1/task-plans/from-spec", json=sample()).status_code == 404
        assert client.post("/api/v1/task-plans/generate", json=sample()).status_code == 404
        bad = sample()
        bad.pop("spec_text")
        for suffix in ("", "?mode=legacy-preview"):
            row = client.post(BASE + suffix, json=bad)
            assert (
                row.status_code == 422
                and row.get_json()["data"]["problem"]["stage_id"] == "input"
            )
        response = client.post(BASE, json=dict(sample(), api_key="not-for-storage"))
        assert response.status_code == 400 and "not-for-storage" not in response.get_data(
            as_text=True
        )
    assert not hasattr(__import__("taskplan_service"), "generate_from_spec")


def test_truncated_output_never_creates_a_graph():
    partial = dict(reply(graph()), finish_reason="length", usage={"output_tokens": 8100})
    state, calls = fake([reply(REVIEW), partial, partial])
    assert state["problem"]["type"] == "model_truncated" and calls.call_count == 3
    assert "max_tokens=65536" in state["problem"]["detail"]
    assert "8100" in state["problem"]["detail"]
    assert "重试当前阶段" in state["problem"]["suggestion"]
    assert not state["graph"] and not state["plan"]
    assert any("model_truncated" in a["error"] for a in state["attempts"])


def test_unstructured_legacy_input_is_never_a_formal_workflow(tmp_path):
    app = create_app(testing=True, data_dir=tmp_path, settings_dir=tmp_path)
    data = {"spec_text": "# Demo\n## 需求\n- FR-001 必须记录请求。\n验收：返回请求编号。"}
    with app.test_client() as client:
        assert client.post("/api/v1/task-plans/from-spec", json=data).status_code == 404
        for path in (BASE, BASE + "?mode=legacy-preview"):
            r = client.post(path, json=data)
            assert r.status_code == 422 and r.get_json()["data"]["graph"] is None


def test_sdd_shared_module_routes_acceptance_to_its_requirement():
    detail = "校验答案版本。" * 80
    text = (
        "# 软件设计规格 SDD-001\n## 模块划分\n### DES-001 判题\n"
        f"**职责**\n- 按标准答案判题。[FR-002]{detail}\n- 统计正确率。[NFR-002]\n"
        "**关联需求**\n- FR-002\n- NFR-002\n**验收**\n"
        "- AC-FR-002-02 / AC-NFR-002-03：空答判错并计入总题数。\n"
        "- 正确率不计空分母。[AC-NFR-002-02]\n"
        "- 待确认项：验收设备需在执行前签署。\n"
        "- AC-FR-002-03 至 AC-FR-002-04：分别覆盖重做独立记录、重复提交返回原汇总。\n"
    )
    data = prepare({"source_name": "design-v001.md", "spec_text": text})
    validate_input(data)
    semantic_checks(data)
    reqs = data["requirements"]
    cases = reqs["FR-002"]["acceptance"]
    assert set(cases) == {"AC-FR-002-02", "AC-FR-002-03", "AC-FR-002-04"}
    assert "重做独立记录" in cases["AC-FR-002-03"] and "重复提交" not in cases["AC-FR-002-03"]
    assert "重复提交返回原汇总" in cases["AC-FR-002-04"]
    assert "验收设备需在执行前签署" in data["files"]["design-v001.md"]
    assert set(reqs["NFR-002"]["acceptance"]) == {"AC-NFR-002-02", "AC-NFR-002-03"}
    assert detail in data["files"]["design-v001.md"]


def test_sdd_original_id_and_mismatched_version():
    text = (
        "# 软件设计规格 SDD-003\n\n依据 SRS-002\n\n## 模块划分\n### DES-001 校验\n"
        "**职责**\n- 匿名请求返回空正文\n**关联需求**\n- FR-001\n**验收**\n- AC-888 登录失效返回 401\n"
    )
    data = prepare({"source_name": "SDD-003.md", "spec_text": text})
    validate_input(data)
    assert "AC-888" in data["requirements"]["FR-001"]["acceptance"]
    with pytest.raises(ValueError, match="版本"):
        prepare({"spec_text": text, "source_version": "v4"})


def test_old_approved_requirements_accept_matching_design_only():
    from types import SimpleNamespace
    from backend.integrations.se_workflow_studio import source
    from test_standalone_api import HANDOFF_SPEC

    text = (
        "# 软件设计规格 SDD-003\n\n依据 SRS-001\n\n## 模块划分\n### DES-001 登记\n"
        "**职责**\n- 校验请假时间\n**关联需求**\n- FR-001\n**验收**\n- 时间冲突时拒绝提交\n"
    )
    proj = "a" * 32
    spec = SimpleNamespace(
        version=1,
        overview=SimpleNamespace(product_name="请假审批"),
        model_dump=lambda **_: dict(
            HANDOFF_SPEC, run_mode="model", status="frozen", approval_id="APPROVED"
        ),
    )
    with (
        patch.object(source, "store") as records,
        patch.object(source, "approved_spec", return_value=spec),
        patch.object(source, "modules") as modules,
    ):
        records.return_value.load.return_value.mode = "model"
        modules.return_value["state_machine"].is_core.return_value = False
        payload = {"run_id": proj, "version": 1, "source_name": "请假设计.md"}
        for missing in ["", text.replace("SRS-001", "SRS-002")]:
            with pytest.raises(ValueError):
                source.workflow_source(dict(payload, design_text=missing))
        result = prepare(source.workflow_source(dict(payload, design_text=text)))
    assert result["files"]["请假设计.md"] == text
    assert result["metadata"]["approval_id"] == "APPROVED"
    assert validate_input(result)["requirements"] == 1


@pytest.mark.parametrize("mode", ["auto", "strict"])
def test_refine_and_oversized_admission_http(tmp_path, mode):
    app = create_app(testing=True, data_dir=tmp_path, settings_dir=tmp_path)
    with provider(tmp_path) as calls, app.test_client() as client:
        contract = client.get(BASE + "/contract").get_json()["data"]
        assert contract["actions"]["refine"] == "继续拆分超限任务"
        assert mode in contract["granularity_modes"]
        payload = dict(sample(), granularity_mode=mode, granularity="fine", auto_refine=False)
        created = client.post(BASE, json=payload).get_json()["data"]
        path = BASE + "/" + created["id"]
        row = client.post(
            path, json=dict(action="generate", sequence=created["sequence"])
        ).get_json()["data"]
        assert row["granularity_report"]["execution_status"] == "executed"

        def post(action, seq, expected=200, **extra):
            response = client.post(path, json=dict(action=action, sequence=seq, **HUMAN, **extra))
            assert response.status_code == expected
            return response.get_json().get("data")

        edited = post("edit", 2, graph=graph())
        assert edited["granularity_report"]["remaining_oversized"] == 1
        post("confirm", 3, 400)
        if mode == "strict":
            for ids, reason in [
                ([], "理由"),
                (["T03"], "  "),
                (["T01"], "理由"),
                (["T03", "T03"], "理由"),
            ]:
                post(
                    "confirm",
                    3,
                    400,
                    waived_tasks=ids,
                    waiver_reason=reason,
                    oversized_confirmed=True,
                )
            decision = dict(waived_tasks=["T03"], waiver_reason="必须整体交付")
        else:
            post("confirm", 3, 400, oversized_confirmed=1)
            decision = dict(oversized_confirmed=True)
        pending = post("confirm", 3, **decision)
        assert pending["status"] == "awaiting_approval"
        for key, value in decision.items():
            assert pending["plan"]["confirmation"][key] == pending["history"][-1][key] == value
        frozen = post("approve", 4)
        verify(frozen["plan"])
        result = post("refine", 5)
        assert result["status"] == "waiting_confirmation" and result["plan"] is None
        assert result["granularity_report"]["eligible_count"] == 0
        assert client.get(path + "?sequence=5").get_json()["data"] == frozen
        assert [c[1] for c in calls].count("task_graph_generation") == 1


def test_reuse_semantic_review_on_unchanged_sdd():
    from unittest.mock import Mock
    from taskplan_service.graph_model import GraphModel

    routing = Mock()
    routing.resolve.return_value = {"id": "test", "model": "test", "api_key": "never-log-this"}
    warning_review = dict(REVIEW, warnings=["注意接口边界"])
    state, _ = fake([reply(warning_review), reply(graph()), reply(REVIEW)])
    assert state["stages"]["semantics"]["status"] == "warning"

    for action, extra in [
        ("edit", dict(graph=graph())),
        ("regenerate", {}),
        ("rollback", dict(stage="generate", restore_sequence=state["sequence"])),
        ("refine", {}),
    ]:
        req = dict(action=action, **HUMAN, **extra)
        with patch(
            "taskplan_service.graph_model.chat_completion",
            side_effect=[reply(REVIEW)],
        ) as calls:
            updated = Workflow(model=GraphModel(routing), test=True).run(
                initial(state, req, state if action == "rollback" else None),
                req,
                state,
            )
        assert updated["status"] == "waiting_confirmation", updated["problem"]
        assert calls.call_count == 1
        assert updated["semantic_review"] == state["semantic_review"]
        assert updated["stages"]["semantics"]["status"] == "warning"
        assert updated["stages"]["semantics"]["revision"] == updated["revision"]
        assert any(c["purpose"] == "spec_semantic_review" for c in updated["calls"])

    # Rolling back to semantics stage explicitly re-runs spec_semantic_review.
    rb_req = dict(action="rollback", stage="semantics", restore_sequence=state["sequence"], **HUMAN)
    with patch(
        "taskplan_service.graph_model.chat_completion",
        side_effect=[reply(REVIEW)],
    ) as calls:
        reran = Workflow(model=GraphModel(routing), test=True).run(
            initial(state, rb_req, state),
            rb_req,
            state,
        )
    assert reran["status"] == "ready", reran["problem"]
    assert calls.call_count == 1
    assert reran["stages"]["semantics"]["status"] == "passed"
