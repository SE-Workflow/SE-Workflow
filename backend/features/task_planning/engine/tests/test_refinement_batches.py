"""Model protocol, controlled repairs, scheduling and backwards compatibility."""

import sys
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from graph_fixture import DESIGN, graph, split_csv, sample, REVIEW
from test_task_refinement import replies, model, transition
from taskplan_service import start_workflow
from taskplan_service.graph_contract import dag, trace
from taskplan_service.graph_workflow import Workflow, initial
from taskplan_service.design_input import prepare, validate_input
from taskplan_service.task_refinement import repair_exact
from taskplan_service.graph_schedule import schedule, directory
from taskplan_service.graph_documents import verify
from taskplan_service.refinement_batches import batches
from taskplan_service.granularity import inspect_tasks
from spec2plan.plugins.model_review.client import LLMError


def drafts():
    data = split_csv()
    csv = dict(data["splits"][0], internal_dependencies=[data["dependencies"][1]])
    contract = deepcopy(csv)
    contract.update(original_task_id="T01")
    a, b = contract["tasks"]
    a.update(task_id="T01A", task_name="起草契约", task_inputs=["设计规格"], deliverables=["草稿"])
    b.update(
        task_id="T01B", task_name="确认契约", task_inputs=["草稿"], deliverables=["下载接口契约"]
    )
    contract["internal_dependencies"][0].update(
        source_task_id="T01A",
        target_task_id="T01B",
        predecessor_deliverable="草稿",
        successor_input="草稿",
    )
    return contract, csv


def two():
    g = graph()
    g["tasks"][0].update(estimated_effort_person_days=3, pessimistic_effort=4)
    return g


def workflow(g, *data, level="fine"):
    import json

    with replies(REVIEW, g, *data) as calls:
        row = start_workflow(
            dict(sample(), auto_refine=True, granularity=level), model=model(), test=True
        )
    return row, [json.loads(c.args[1][1]["content"]) for c in calls.call_args_list]


def test_budget_and_limit():
    g = two()
    r = inspect_tasks(g, dict(granularity="fine"))
    assert list(batches(g, r, 8192)) == [["T01", "T03"]]
    assert list(batches(g, r, 4096)) == [["T01"], ["T03"]]
    g["tasks"] *= 2
    assert max(map(len, batches(g, r, 16384))) == 2


def test_selective_retry_and_inheritance():
    one, two_rows = drafts()
    invalid = deepcopy(one)
    invalid["tasks"][0]["source_refs"][0]["quote"] = "无效的引用"
    two_rows["tasks"][1]["deliverables"] = ["实现说明"]
    two_rows["tasks"][1]["task_outputs"] = ["编码器"]
    row, calls = workflow(two(), dict(splits=[invalid, two_rows]), dict(splits=[one]), REVIEW)
    assert row["status"] == "waiting_confirmation", row["problem"]
    assert [list(d["refinement"]["targets"]) for d in calls if "refinement" in d] == [
        ["T01", "T03"],
        ["T01"],
    ]
    assert "引用" in calls[3]["feedback"]
    assert all(t["task_id"] == "T01" for t in calls[3]["refinement"]["tasks"])
    changes = row["granularity_report"]["rounds"][0]["changes"]
    assert changes[0]["inherited"][0]["item"] == "编码器"
    assert len(row["graph"]["tasks"]) == 6
    assert ("T01B", "T03A") in [
        (e["source_task_id"], e["target_task_id"]) for e in row["graph"]["dependencies"]
    ]
    frozen = transition(transition(row, "confirm"), "approve")
    assert verify(frozen["plan"])["tasks"] == 6


def test_multiple_handoffs_one_predecessor_and_exact_fixes_only_when_enabled():
    g = graph()
    g["tasks"][0]["deliverables"].append("接口样例")
    g["tasks"][1]["task_inputs"].append("接口样例")
    g["tasks"][3]["requirement_ids"].remove("NFR-001")
    row, calls = workflow(g, REVIEW, level="medium")
    assert len(calls) == 3 and row["status"] == "waiting_confirmation", row.get("problem")
    fixes = row["granularity_report"]["repairs"]
    assert sum("L1 全文唯一" in f for f in fixes) == 8
    assert sum("补齐" in f for f in fixes) == 2
    assert dag(row["graph"])[1]["T02"] == ["T01"]
    assert verify(transition(row, "confirm")["plan"])["dependencies"] == 5
    with replies(REVIEW, g):
        disabled = start_workflow(sample(), model=model())
    assert disabled["problem"]["stage_id"] == "dag"


@pytest.mark.parametrize("mode", ["unrelated", "lost_valid", "no_mapping"])
def test_local_repair_protects_only_designs_valid_for_original_requirements(mode):
    payload = sample()
    source = prepare(payload)
    validate_input(source)
    source.update(
        designs=["DES-001", "DES-002", "DES-005"],
        design_links={"FR-001": ["DES-001", "DES-002"], "NFR-001": ["DES-001", "DES-005"]},
    )
    g = graph()
    task = g["tasks"][0]
    task["requirement_ids"] = ["FR-001"]
    task["acceptance_ids"].remove("AC-003")
    task["design_ids"] = ["DES-001", "DES-002", "DES-005"]
    replacement = deepcopy(task)
    replacement["design_ids"].remove("DES-005")
    if mode == "lost_valid":
        replacement["design_ids"].remove("DES-002")
        # Unrelated designs alone no longer trigger a model call.
        task["source_refs"][0]["quote"] = "不存在的引文"
    if mode == "no_mapping":
        source["design_links"] = {}
        task["source_refs"][0]["quote"] = "不存在的引文"
    wf = Workflow(model=model())
    wf.state = initial(None, dict(action="new", input=payload))
    wf.state.update(source=source, agents=directory())
    with replies(replacement) as calls:
        if mode == "unrelated":
            fixed, fixes = wf.repair_generated(g, [])
            calls.assert_not_called()
            assert fixed["tasks"][0]["design_ids"] == ["DES-001", "DES-002"]
            assert "DES-005" in fixes[0]
            assert "DES-005" in task["design_ids"]
        else:
            missing = "DES-002" if mode == "lost_valid" else "DES-005"
            with pytest.raises(ValueError, match=f"不得丢失有效的 design_ids.*{missing}"):
                wf.repair_generated(g, [])


def test_generated_edge_quote_requires_unique_match_under_full_path():
    source = prepare(sample())
    validate_input(source)
    source["files"][DESIGN] += "\n# 设计\n## 流程\n- DES-005\n## 打印\n- DES-005\n"
    g = graph()
    ref = g["dependencies"][0]["source_refs"][0]
    ref.update(quote="DES-005", line=1, section="流程", heading_path=["设计", "流程"])
    with pytest.raises(ValueError, match="无法唯一定位"):
        trace(deepcopy(g), source)
    fixed, fixes = repair_exact(g, source)
    assert sum("L1 完整标题" in f for f in fixes) == 1 and ref["line"] == 1
    trace(fixed, source)
    source["files"][DESIGN] += "## 流程\n- DES-005\n"
    ambiguous, fixes = repair_exact(g, source)
    assert all("L1 全文唯一" in f for f in fixes)
    with pytest.raises(ValueError, match="无法唯一定位"):
        trace(ambiguous, source)


def test_before_split_only_offending_task_is_sent():
    g = graph()
    g["tasks"][1]["owner_role"] = "nonexistent"
    changed = graph()["tasks"][1]
    changed["task_description"] = "禁止随意替换描述"
    row, calls = workflow(g, changed, REVIEW, level="medium")
    assert calls[2]["repair_task"]["task_id"] == "T02"
    assert "prior" not in calls[2] and "graph" not in calls[2]
    assert row["graph"]["tasks"][1]["task_description"] == g["tasks"][1]["task_description"]
    assert row["status"] == "waiting_confirmation"


@pytest.mark.parametrize("failure", ["model_truncated", "invalid_model_json", "model_http"])
def test_truncated_batch_bisected_billing_error_never_retried(failure):
    a, b = drafts()
    with replies(REVIEW, two(), dict(splits=[a]), dict(splits=[b]), REVIEW) as calls:
        values = list(calls.side_effect)
        values.insert(
            2, LLMError(failure, "HTTP 402：余额不足" if failure == "model_http" else "截断")
        )
        calls.side_effect = values
        row = start_workflow(
            dict(sample(), auto_refine=True, granularity="fine"), model=model(), test=True
        )
    if failure == "model_http":
        assert calls.call_count == 3 and row["status"] == "blocked"
        assert "402" in row["problem"]["detail"]
    else:
        assert row["status"] == "waiting_confirmation", row["problem"]
        assert [x["targets"] for x in row["granularity_report"]["requests"]] == [
            ["T01", "T03"],
            ["T01"],
            ["T03"],
        ]


def test_failed_retry_does_not_commit_a_partial_round():
    a, b = drafts()
    b["tasks"][0]["task_id"] = "T04"
    row, calls = workflow(two(), dict(splits=[a, b]), dict(splits=[b]))
    assert row["status"] == "blocked" and len(calls) == 4
    assert row["granularity_report"]["rounds"] == []
    assert [t["task_id"] for t in row["graph"]["tasks"]] == ["T01", "T02", "T03", "T04"]
    assert len(row["matrix"]) == 4 and row["plan"] is None


def test_request_cap_and_ambiguous_delivery():
    _, b = drafts()
    b["internal_dependencies"] = []
    b["tasks"][1].update(task_inputs=["外部输入"], deliverables=["记录"], task_outputs=["记录"])
    with patch("taskplan_service.refinement_batches.MAX_REQUESTS", 1):
        row, calls = workflow(graph(), dict(splits=[b]))
    assert len(calls) == 3 and row["status"] == "blocked"
    assert "上限" in row["problem"]["detail"] and "归属不明确" in row["attempts"][0]["error"]


def test_no_split_request_when_budget_blocks_first_batch():
    with patch("taskplan_service.refinement_batches.MAX_REQUESTS", 0):
        row, calls = workflow(graph())
    report = row["granularity_report"]
    assert row["status"] == "blocked" and len(calls) == 2
    assert report["execution_status"] == "skipped" and report["skip_reason"] == "not_started"
    assert not report["requests"] and report["eligible_count"] == 1


def test_idle_slot_and_exclusive_constraints():
    g = graph()
    # T01 releases T02 at 1. T03 can run at 0 on the same agent as T02.
    g["dependencies"].pop(1)
    g["tasks"][2].update(task_inputs=["设计规格"], estimated_effort_person_days=0.75)
    g["tasks"][1].update(owner_role="core-engineer", suggested_agent="core-engineer")
    catalog = directory()

    def calc(opt):
        return schedule(g, catalog, sample()["calendar"], optimize=opt)[0]

    assert calc(False)["makespan"] == 4.75
    assert calc(True)["makespan"] == 4
    for t in g["tasks"]:
        t["resource_requirements"].append("exclusive:设备")
    t = calc(True)
    assert t["makespan"] == 4.75 and not t["parallel"]


def test_exact_task_quote_and_design_repairs_leave_edits_untouched():
    payload = dict(sample(), granularity_mode="auto")
    payload["spec_text"] += "\n## 附录\n### 流程\n共同引文\n### 打印\n共同引文\n"
    source = prepare(payload)
    source["design_links"] = {"FR-001": ["DES-001", "DES-002"], "NFR-001": ["DES-003"]}
    source["designs"] = ["DES-001", "DES-002", "DES-003", "DES-005"]
    validate_input(source)
    g = graph()
    for t in g["tasks"]:
        t["design_ids"] = ["DES-001", "DES-003"]
    task = g["tasks"][0]
    task["design_ids"] = ["DES-001", "DES-005", "DES-002"]
    task["source_refs"][0].update(
        quote="共同引文",
        line=1,
        section="流程",
        heading_path=["软件设计规格 SDD-001", "附录", "流程"],
    )
    before = deepcopy(g)
    fixed, fixes = repair_exact(g, source)
    assert g == before and len([f for f in fixes if "L1 全文唯一" not in f]) == 3
    assert fixed["tasks"][0]["design_ids"] == ["DES-001", "DES-002", "DES-003"]
    assert fixed["tasks"][0]["source_refs"][0]["line"] > 1
    trace(fixed, source)
    with (
        patch("taskplan_service.graph_workflow.prepare", return_value=source),
        replies(REVIEW, g, REVIEW) as calls,
    ):
        row = start_workflow(payload, model=model())
        assert row["graph"] == fixed and row["status"] == "waiting_confirmation"
        edited = transition(row, "edit", graph=g)
    assert calls.call_count == 3 and edited["problem"]["stage_id"] == "trace"
    assert edited["graph"]["tasks"][0]["design_ids"] == task["design_ids"]
    assert edited["graph"]["tasks"][0]["source_refs"][0]["line"] == 1
    task["design_ids"] = ["DES-005"]
    ambiguous, _ = repair_exact(g, source)
    assert ambiguous["tasks"][0]["design_ids"] == ["DES-003"]
    with pytest.raises(ValueError, match="无法追溯"):
        trace(ambiguous, source)
