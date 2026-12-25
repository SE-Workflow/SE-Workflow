"""Skill sharing must never relax role boundaries, locks, or snapshot replay."""

import json
import sys
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[5]
MODULE_ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(MODULE_ROOT)]
from backend.shared.config.agents import AGENTS
from graph_fixture import REVIEW, graph, sample
from test_task_refinement import model, replies, transition
from spec2plan.orchestrate import allocate_slots
from taskplan_service import start_workflow
from taskplan_service.graph_contract import (
    Graph,
    Slot,
    TaskPlan,
    estimates,
    schema,
    structure,
    eligible_assignments,
    resolve_project_agents,
)
from taskplan_service.graph_documents import render, verify
from taskplan_service.graph_schedule import directory, schedule, V24
from taskplan_service.design_input import prepare
from taskplan_service.stage_flow import CLOSING

CAL = sample()["calendar"]
OWNER, HELPER = "data-engineer", "api-engineer"


def overloaded():
    g = graph()
    for task in g["tasks"][1:3]:
        task.update(
            owner_role=OWNER,
            suggested_agent=OWNER,
            task_phase="feature_development",
            required_skills=["Schema"],
        )
    return g


def assignments(timing):
    return {s["task_id"]: s for s in timing["assignments"]}


def test_fixed_schedule_preserves_v23_and_schema_defaults():
    g = overloaded()
    old = schedule(g, directory(), CAL, strategy_mode="spec2plan-model/2.3.0")
    assert schedule(g, directory(), CAL) == old
    g["tasks"][1]["eligible_agents"] = []
    assert schedule(g, directory(), CAL) == old
    assert structure(g) == structure(overloaded())
    slot = Slot.model_validate(old[0]["assignments"][0])
    assert slot.owner_role is None and not slot.delegated
    for key, cls in (("graph", Graph), ("taskplan", TaskPlan)):
        path = MODULE_ROOT / f"schemas/{key}.v2.schema.json"
        assert json.loads(path.read_text(encoding="utf8")) == schema(cls)
    with pytest.raises(ValueError, match="enable_skill_sharing"):
        prepare(dict(sample(), enable_skill_sharing="false"))


@pytest.mark.parametrize("auto", [False, True])
def test_shared_schedule_and_verified_workflow(auto):
    g = overloaded()
    assert schedule(g, directory(), CAL)[0]["makespan"] == 7
    if not auto:
        for t in g["tasks"][1:3]:
            t["eligible_agents"] = [HELPER, OWNER]
    original = deepcopy(g)
    with replies(REVIEW, g, REVIEW):
        state = start_workflow(dict(sample(), enable_skill_sharing=auto), model=model(), test=True)
    assert state["status"] == "waiting_confirmation", state["problem"]
    confirmed = transition(state, "confirm")
    assert confirmed["status"] == "awaiting_approval", confirmed["problem"]
    plan = confirmed["plan"]
    assert verify(plan)["tasks"] == 4
    assert plan["source"]["options"].get("enable_skill_sharing", False) is auto
    timing = plan["schedule"]
    assert timing["makespan"] == 5 and timing["total_person_days"] == 7
    rows = assignments(timing)
    assert rows["T03"]["agent_id"] == OWNER and not rows["T03"]["delegated"]
    assert rows["T02"]["owner_role"] == OWNER and rows["T02"]["delegated"]
    assert rows["T02"]["agent_id"] == HELPER
    assert plan["tasks"][1]["owner_role"] == plan["tasks"][1]["suggested_agent"] == OWNER
    assert g == original
    doc = plan["documents"]["orchestration_md"]
    assert doc.count("\n## ") == 15
    section = doc.split("## 8. 任务工期与资源排期")[1].split("## 9.")[0]
    line = next(line for line in section.splitlines() if line.startswith("|T02|"))
    assert "主责 data-engineer · 实际执行 api-engineer（技能分担）" in line
    assert line.count("|") == 7
    rows["T02"]["delegated"] = False
    with pytest.raises(ValueError, match="排期"):
        verify(plan)


def test_candidates_preserved_in_trials_and_exclusive_locks():
    g = overloaded()
    catalog = directory(AGENTS)
    # An explicit list limits even a faster, matching agent in the automatic pool.
    catalog["data"]["efficiency"] = 8
    for t in g["tasks"][1:3]:
        t["eligible_agents"] = [OWNER, HELPER]
        t["resource_requirements"].append("exclusive:database")
    with patch("taskplan_service.graph_schedule.allocate_slots", wraps=allocate_slots) as calls:
        timing, _, resources = schedule(g, catalog, CAL, enable_skill_sharing=True)
    assert timing["makespan"] == 7
    assert not any(row["delegated"] for row in timing["assignments"])
    assert "data" not in resources["agents"]
    assert "exclusive:database" in assignments(timing)["T02"]["wait_for"]
    assert calls.call_count >= 6
    assert all(c.kwargs["eligible"]["T02"] == [OWNER, HELPER] for c in calls.call_args_list)
    assert resources["bottleneck_simulations"] == []


def test_extra_agent_skills_and_idle_candidate_replay():
    g = overloaded()
    catalog = directory(AGENTS)
    catalog[HELPER]["skills"] = []
    team = [OWNER, HELPER, "test-engineer", "data"]
    timing, _, resources = schedule(g, catalog, CAL, project_agents=team, enable_skill_sharing=True)
    assert assignments(timing)["T02"]["agent_id"] == "data"
    assert (
        schedule(g, resources["agents"], CAL, project_agents=team, enable_skill_sharing=True)[0]
        == timing
    )
    catalog["data"]["efficiency"] = 0.1
    timing, _, resources = schedule(g, catalog, CAL, project_agents=team, enable_skill_sharing=True)
    assert resources["utilization"]["data"] == 0
    assert timing["makespan"] == 7
    assert (
        schedule(g, resources["agents"], CAL, project_agents=team, enable_skill_sharing=True)[0]
        == timing
    )


@pytest.mark.parametrize(
    "ids,reason",
    [
        ([OWNER, "missing"], "未知 Agent"),
        ([OWNER, OWNER], "重复"),
        ([HELPER], "必须包含"),
        ([OWNER, "test-engineer"], "职责隔离"),
        ([OWNER, "security-engineer"], "职责隔离"),
        ([OWNER, "release-manager"], "职责隔离"),
    ],
)
def test_bad_candidates_rejected_by_both_gates(ids, reason):
    g = overloaded()
    g["tasks"][1]["eligible_agents"] = ids
    with pytest.raises(ValueError, match=reason):
        estimates(g, directory())
    with pytest.raises(ValueError, match=reason):
        schedule(g, directory(), CAL, enable_skill_sharing=True)


@pytest.mark.parametrize(
    "role", ["qa", "test-engineer", "security", "security-engineer", "release-manager", "devops"]
)
def test_independent_roles_never_delegated_to_developer(role):
    g = overloaded()
    # A speed advantage makes accidental assignment to the upstream developer observable.
    catalog = directory(AGENTS)
    catalog[OWNER]["efficiency"] = 5
    catalog[role]["skills"] = ["schema"]
    t = g["tasks"][-1]
    t.update(owner_role=role, suggested_agent=role, required_skills=["schema"])
    timing, _, resources = schedule(g, catalog, CAL, enable_skill_sharing=True)
    rows = assignments(timing)
    assert rows["T03"]["agent_id"] == OWNER
    assert rows["T04"]["agent_id"] == role and not rows["T04"]["delegated"]
    assert rows["T04"]["start"] >= rows["T03"]["finish"]
    assert resources["agents"][role]["skills"] == ["schema"]
    t["eligible_agents"] = [role, OWNER]
    with pytest.raises(ValueError, match="职责隔离"):
        estimates(g, catalog)
    with pytest.raises(ValueError, match="职责隔离"):
        schedule(g, catalog, CAL)


@pytest.mark.parametrize("stage", sorted(CLOSING | {"deployment_release"}))
def test_stage_protects_nonstandard_owner(stage):
    g = overloaded()
    t = g["tasks"][-1]
    t.update(
        owner_role="gate", suggested_agent="gate", task_phase=stage, required_skills=["schema"]
    )
    catalog = directory({"gate": dict(name="独立评审", role="评审", color="#abcdef")})
    catalog[OWNER]["efficiency"] = 5
    timing = schedule(g, catalog, CAL, enable_skill_sharing=True)[0]
    assert assignments(timing)["T04"]["agent_id"] == "gate"
    t["eligible_agents"] = ["gate", OWNER]
    with pytest.raises(ValueError, match="职责隔离"):
        estimates(g, catalog)


def test_qa_peers_require_explicit_qualification():
    g = overloaded()
    t = g["tasks"][-1]
    catalog = directory(AGENTS)
    catalog["qa"].update(efficiency=2, skills=t["required_skills"])
    timing = schedule(g, catalog, CAL, enable_skill_sharing=True)[0]
    assert assignments(timing)["T04"]["agent_id"] == "test-engineer"
    t["eligible_agents"] = ["test-engineer", "qa"]
    estimates(g, catalog)
    team = [OWNER, HELPER, "test-engineer", "qa"]
    timing = schedule(g, catalog, CAL, project_agents=team)[0]
    slot = assignments(timing)["T04"]
    assert slot["delegated"] and slot["agent_id"] == "qa" and slot["owner_role"] == "test-engineer"


def test_qa_peer_cannot_review_own_indirect_upstream_implementation():
    g = overloaded()
    g["tasks"][0].update(owner_role="qa", suggested_agent="qa", task_phase="feature_development")
    g["tasks"][-1]["eligible_agents"] = ["test-engineer", "qa"]
    with pytest.raises(ValueError, match="职责隔离"):
        estimates(g, directory(AGENTS))


def test_custom_gate_owner_cannot_take_upstream_implementation():
    g = overloaded()
    g["tasks"][-1].update(
        owner_role="gate", suggested_agent="gate", task_phase="project_acceptance"
    )
    catalog = directory(
        {"gate": dict(name="终验", role="验收", skills=["schema"], color="#abcdef")}
    )
    catalog["gate"]["efficiency"] = 10
    timing = schedule(g, catalog, CAL, enable_skill_sharing=True)[0]
    assert [s["task_id"] for s in timing["assignments"] if s["agent_id"] == "gate"] == ["T04"]
    g["tasks"][1]["eligible_agents"] = [OWNER, "gate"]
    with pytest.raises(ValueError, match="职责隔离"):
        estimates(g, catalog)


@pytest.mark.parametrize("strategy", ["bottom_level", "earliest_first", "slack_first"])
def test_preference_is_only_a_tie_breaker_in_all_strategies(strategy):
    from spec2plan.models import Task, Agent

    tasks = [Task(k, k, k, k, OWNER, 2) for k in ("A", "B")]
    agents = [Agent(k, k, k) for k in (HELPER, OWNER)]
    pinned = {t.id: OWNER for t in tasks}
    eligible = {t.id: [HELPER, OWNER] for t in tasks}

    def trial():
        return allocate_slots(
            tasks,
            agents,
            {"A": [], "B": []},
            [],
            pinned=pinned,
            eligible=eligible,
            strategy=strategy,
        )[0]

    rows = trial()
    assert rows["A"].agent_id == OWNER
    assert rows["B"].agent_id == HELPER
    assert rows["A"].finish == rows["B"].finish == 2
    agents[0].efficiency = 4
    assert trial()["A"].agent_id == HELPER


def test_six_role_boundary_and_external_declarations():
    g = overloaded()
    team = {
        "frontend",
        "core-engineer",
        OWNER,
        "test-engineer",
        "security-engineer",
        "release-manager",
    }
    first = g["tasks"][0]
    first.update(owner_role="frontend", suggested_agent="frontend", required_skills=["ui"])
    for role in ("core-engineer", "security-engineer", "release-manager"):
        g["tasks"].append(
            dict(
                first,
                task_id=role,
                task_name=role,
                suggested_agent=role,
                owner_role=role,
                deliverables=[role],
                task_outputs=[role],
            )
        )
    g["tasks"][1].update(eligible_agents=[OWNER, HELPER, "backend"], required_skills=["storage"])
    g["tasks"][2]["required_skills"] = ["schema"]
    catalog = directory(AGENTS)
    for key in (HELPER, "mobile", "backend"):
        catalog[key]["efficiency"] = 10
    assert resolve_project_agents(g, catalog) == team
    timing, _, resources = schedule(g, catalog, CAL, enable_skill_sharing=True)
    assert set(resources["agents"]) == set(resources["utilization"]) == team
    assert {row["agent_id"] for row in timing["assignments"]} <= team
    assert all(sim["agent_id"] in team for sim in resources["bottleneck_simulations"])


@pytest.mark.parametrize("value", [[], None, "frontend", [" "], [1], [OWNER, OWNER], ["unknown"]])
def test_project_agent_input_validation(value):
    with pytest.raises(ValueError, match="project_agents"):
        prepare(dict(sample(), project_agents=value), catalog=AGENTS)


def test_team_priority_partial_capacity_and_replay():
    g = overloaded()
    catalog = directory(AGENTS)
    owners = {HELPER, OWNER, "test-engineer"}
    old = sorted(owners | {"data"})
    explicit = sorted(owners | {"frontend"})
    partial = {OWNER: {"capacity": 2}}
    assert resolve_project_agents(g, catalog, resource_settings=partial) == owners
    assert resolve_project_agents(g, catalog, resource_settings=dict.fromkeys(old, {})) == set(old)
    assert resolve_project_agents(g, catalog, existing_team=old) == set(old)
    assert resolve_project_agents(g, catalog, configured_team=explicit, existing_team=old) == set(
        explicit
    )
    with pytest.raises(ValueError, match="suggested_agent"):
        schedule(g, catalog, CAL, project_agents=[OWNER])
    g["tasks"][1]["eligible_agents"] = [OWNER, "data"]
    payload = dict(
        sample(),
        resources=partial,
        metadata={"project_agents": old},
        options={"project_agents": explicit, "enable_skill_sharing": True},
    )
    with replies(REVIEW, g, REVIEW):
        state = start_workflow(payload, model=model(), extra_agents=AGENTS, test=True)
    plan = transition(state, "confirm")["plan"]
    assert verify(plan)["tasks"] == 4
    assert set(plan["resource_plan"]["agents"]) == set(explicit)
    assert plan["resource_plan"]["agents"][OWNER]["capacity"] == 2
    assert assignments(plan["schedule"])["T02"]["agent_id"] == OWNER


@pytest.mark.parametrize(
    "role,other,name,required,mandatory",
    [
        ("frontend", OWNER, "作答草稿保存与恢复 UI", ["storage"], []),
        ("frontend", OWNER, "草稿", ["ui", "storage"], []),
        (OWNER, "core-engineer", "数据库事务", ["implementation", "storage", "data"], []),
        (OWNER, "core-engineer", "开发", ["Implementation", "调试"], []),
        (OWNER, HELPER, "数据建模", ["schema"], ["Coding", "通用开发"]),
        (OWNER, HELPER, "数据建模", ["schema"], ["schema", "storage"]),
        ("mobile", "frontend", "移动端页面", ["ui"], []),
        ("ai", "backend", "大模型推理服务", ["service"], []),
    ],
)
def test_strict_skills_even_for_declared_teammates(role, other, name, required, mandatory):
    g = overloaded()
    t = g["tasks"][1]
    t.update(
        owner_role=role,
        suggested_agent=role,
        task_name=name,
        required_skills=required,
        mandatory_skills=mandatory,
    )
    team = sorted({v["suggested_agent"] for v in g["tasks"]} | {other})
    for declared in ([], [role, other]):
        t["eligible_agents"] = declared
        pools = eligible_assignments(
            g, directory(AGENTS), project_agents=team, enable_skill_sharing=True
        )
        assert pools.get("T02", [role]) == [role]


def test_preferred_skills_rank_only_qualified_teammates_and_save_time():
    g = overloaded()
    team = [OWNER, HELPER, "data", "test-engineer", "backend"]
    catalog = directory(AGENTS)
    catalog[HELPER]["skills"].append("storage")
    catalog["data"]["skills"].append("storage")
    for t in g["tasks"][1:3]:
        t.update(
            mandatory_skills=["Schema", "STORAGE", "implementation"],
            preferred_skills=["sql"],
            required_skills=["schema", "validation"],
        )
    pools = eligible_assignments(g, catalog, project_agents=team, enable_skill_sharing=True)
    assert pools["T02"] == [OWNER, "data", HELPER]
    timing = schedule(g, catalog, CAL, project_agents=team, enable_skill_sharing=True)[0]
    assert assignments(timing)["T03"]["agent_id"] == OWNER
    assert assignments(timing)["T02"]["agent_id"] == "data"
    assert timing["makespan"] == 5 < schedule(g, catalog, CAL)[0]["makespan"]


def test_verify_v24_replays_catalog_wide_sharing():
    g = overloaded()
    for t in g["tasks"][1:3]:
        t["required_skills"] = ["implementation", "storage"]
    with replies(REVIEW, g, REVIEW):
        state = start_workflow(dict(sample(), enable_skill_sharing=True), model=model(), test=True)
    plan = transition(state, "confirm")["plan"]
    assert verify(plan)["tasks"] == 4 and plan["schedule"]["makespan"] == 7
    plan["metadata"]["generator_version"] = V24
    plan["schedule"], plan["critical_path"], plan["resource_plan"] = schedule(
        g, directory(), CAL, strategy_mode=V24, enable_skill_sharing=True
    )
    assert plan["schedule"]["makespan"] == 5
    assert assignments(plan["schedule"])["T02"]["agent_id"] == "core-engineer"
    from taskplan_service.stage_flow import build_stage_flow
    from taskplan_service.graph_diagnostics import diagnose_graph

    plan["stage_flow"] = build_stage_flow(g, plan["schedule"])
    plan["diagnostics"] = diagnose_graph(
        g, stage_flow=plan["stage_flow"], schedule=plan["schedule"], source=plan["source"]
    )
    for key in ("tasks_md", "orchestration_md"):
        render(plan, key)
    assert verify(plan)["tasks"] == 4


def test_equal_finish_prefers_owner_even_if_helper_can_start_earlier():
    g = overloaded()
    catalog = directory()
    # T03 runs on the owner for three days. T02 takes 2 days there or 5 on the helper.
    catalog[HELPER]["efficiency"] = 0.4
    current = schedule(g, catalog, CAL, enable_skill_sharing=True)[0]
    old = schedule(g, catalog, CAL, strategy_mode=V24, enable_skill_sharing=True)[0]
    assert current["makespan"] == old["makespan"]
    assert assignments(old)["T02"]["agent_id"] == HELPER
    assert assignments(current)["T02"]["agent_id"] == OWNER
