"""Opt-in local evidence replay. Never use the live Versions writer or a live provider."""

import json
import sqlite3
import sys
from contextlib import closing
from copy import deepcopy
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[5]
MODULE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MODULE_ROOT))
from test_task_refinement import model, replies
from taskplan_service.graph_documents import verify
from taskplan_service.graph_schedule import directory
from taskplan_service.graph_workflow import Workflow, initial
from taskplan_service.review_verifier import review_context, verify_graph_review

DB = ROOT / "data/plans/graph-versions.sqlite3"
PID = "p01a7f93a4d6f462bb386a0ed186067eb"
STEM = "1219-01-任务图修订稿-p01a7f93a"
CHECK = "检查同一构建标识的生产构建产物和依赖清单，核对运行时模块加载记录，确认测试替身模块未被打包、未被加载，并保存检查证据。"


def snapshots():
    with closing(sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True)) as db:
        return [
            json.loads(body)
            for (body,) in db.execute(
                "SELECT body FROM snapshots WHERE id=? AND seq IN (6,7) ORDER BY seq", (PID,)
            )
        ]


def classify_recorded_feedback(v6):
    # Explicit human labels for the five recorded strings, never inferred by production code.
    mapping = [
        ("cycle", ["T-PRINT-01", "T-PRINT-02", "T-FLOW-01"]),
        ("redundancy", ["T-STORE-01", "T-FLOW-04"]),
        ("optimization", ["T-STORE-03"]),
        ("logic_gap", ["T-INTEG-02"]),
        ("missing_dependency", ["T-FLOW-03", "T-FLOW-04", "T-INTEG-04"]),
    ]
    r = deepcopy(v6["review"])
    r["items"] = []
    for n, ((kind, nodes), message) in enumerate(zip(mapping, r["blockers"], strict=True), 1):
        assert all(k in message for k in nodes)
        r["items"].append(
            dict(item_id=f"R{n}", type=kind, nodes=nodes, message=message, severity="blocker")
        )
    return r


def fix(graph):
    updated = deepcopy(graph)
    task = next(t for t in updated["tasks"] if t["task_id"] == "T-INTEG-02")
    task["verification_method"] = CHECK + task["verification_method"]
    return updated


def step(base, action, **extra):
    request = dict(action=action, actor="隔离回放", reason="审查收敛回归", confirmed=True, **extra)
    roles = {k: v for k, v in base["agents"].items() if k not in directory()}
    return Workflow(model=model(), test=True, extra_agents=roles).run(
        initial(base, request), request, base
    )


def publish_in_memory(row):
    assert row["status"] == "waiting_confirmation", row["problem"]
    pending = step(row, "confirm")
    assert pending["status"] == "awaiting_approval", pending["problem"]
    approved = step(pending, "approve")
    assert approved["status"] == "test_approved", approved["problem"]
    plan = approved["plan"]
    assert verify(plan) == dict(tasks=21, dependencies=42, documents=2)
    assert plan["documents"]["orchestration_md"].count("\n## ") == 15
    return plan


@pytest.mark.skipif(not DB.exists(), reason="本地 1219-01 审查快照未安装")
def test_1219_convergence():
    rows = snapshots()
    if not rows:
        pytest.skip("缺少本地 V5/V6 历史记录")
    before, v6 = rows
    assert [r["revision"] for r in rows] == [5, 6]
    g = v6["graph"]
    archived = ROOT / (STEM + "-v5.json")
    if archived.exists():
        assert json.loads(archived.read_text()) == g
    raw = classify_recorded_feedback(v6)
    ctx = review_context(before, g)
    assert len(ctx["graph_diff"]["added_edges"]) == 5
    result = verify_graph_review(raw, g, previous_context=ctx)
    assert result["blockers"] == [v6["review"]["blockers"][3]]
    filtered = {i["item_id"]: i for i in result["filtered_items"]}
    assert {k: i["verification_status"] for k, i in filtered.items()} == {
        "R1": "dismissed",
        "R2": "downgraded",
        "R3": "downgraded",
        "R5": "downgraded",
    }
    assert "必需边" in filtered["R2"]["verification_reason"]
    assert "反向修改" in filtered["R3"]["verification_reason"]
    assert "T-STORE-03" in filtered["R3"]["verification_reason"]
    assert (
        "T-FLOW-03 → T-FLOW-04 → T-GRADE-03 → T-INTEG-04" in filtered["R5"]["verification_reason"]
    )
    with replies(v6["semantic_review"], raw):
        blocked = step(before, "edit", graph=g)
    assert blocked["problem"]["stage_id"] == "review" and blocked["review"] == result
    assert blocked["graph"] == g
    fixed = fix(g)
    output = ROOT / (STEM + "-v6-fixed.json")
    if output.exists():
        assert json.loads(output.read_text()) == fixed
    # Simulate the reviewer recognizing the added check, leaving the other opinions unchanged.
    followup = deepcopy(raw)
    followup["items"].pop(3)
    followup["blockers"].pop(3)
    followup["summary"] = "生产构建隔离检查已补齐，复核其余四条历史意见"
    with replies(v6["semantic_review"], followup) as calls:
        revised = step(blocked, "edit", graph=fixed)
    request = json.loads(calls.call_args_list[-1].args[1][1]["content"])
    diff = request["review_context"]["graph_diff"]
    assert not any(
        diff[k] for k in ("added_tasks", "removed_tasks", "added_edges", "removed_edges")
    )
    assert [(t["task_id"], t["fields"]) for t in diff["modified_tasks"]] == [
        ("T-INTEG-02", ["verification_method"])
    ]
    assert revised["graph"] == fixed and revised["review"]["review_mode"] == "incremental"
    assert len(revised["review"]["warnings"]) == len(raw["warnings"]) + 3
    repaired = publish_in_memory(revised)
    accepted = step(
        blocked,
        "adjudicate",
        decisions=[
            dict(
                item_id="R4",
                disposition="accept_risk",
                rationale="仅模拟隔离回放，记录构建核查风险",
            )
        ],
    )
    assert accepted["graph"] == g
    audited = publish_in_memory(accepted)
    assert "仅模拟隔离回放" in audited["documents"]["orchestration_md"]
    assert audited["schedule"] == repaired["schedule"]
    assert snapshots() == rows
    print(
        filtered["R5"]["verification_reason"],
        "两条路径通过",
        repaired["schedule"]["total_person_days"],
        repaired["schedule"]["makespan"],
    )
