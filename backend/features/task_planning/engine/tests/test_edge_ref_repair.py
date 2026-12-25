"""Reference repair uses exact evidence and never edits handoff contracts."""

import json
import sys
from copy import deepcopy
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from graph_fixture import DESIGN, REVIEW, graph, sample
from test_task_refinement import model, replies
from taskplan_service import start_workflow
from taskplan_service.graph_contract import (
    collect_reference_errors,
    repair_reference_line_detail,
    trace,
    structure,
)
from taskplan_service.graph_schedule import directory
from taskplan_service.graph_workflow import MAX_REQUESTS, Workflow, initial
from taskplan_service.design_input import prepare, validate_input
from taskplan_service.task_refinement import repair_exact


@pytest.fixture
def case():
    payload = sample()
    base = [
        "# 软件设计规格 SDD-001",
        "",
        "依据 SRS-001",
        "",
        "## 模块划分",
        "",
        "### DES-001 订单下载",
        "",
        "**职责**",
        "",
        "- GET /orders.csv 先验证会话。[FR-001]",
        "- 缺失会话返回空正文。[NFR-001]",
        "",
        "**接口**",
        "",
        "- GET /orders.csv",
        "",
        "**关联需求**",
        "",
        "- FR-001",
        "- NFR-001",
        "",
        "**验收**",
        "",
        "- AC-001 返回空列表。",
        "- AC-002 只返回本人订单。",
        "- AC-003 缺失会话返回空正文。[NFR-001]",
        "- AC-004 按编号升序输出。",
        "- AC-005 异常返回空正文。",
        "- AC-006 下载响应正确。",
    ]
    lines = [""] * 413
    lines[: len(base)] = base
    for number, value in {
        35: "## 附录",
        36: "# Design",
        37: "## Architecture",
        38: "### Grading",
        39: "按照答对题数计算得分",
        50: "### 会话",
        51: "广播不可用时拒绝旧写入",
        70: "### 接口",
        71: "广播不可用时拒绝旧写入",
        72: "改用事务复核",
        73: "校验旧写入标记",
        411: "## Requirements",
        412: "### Scenario",
        413: "按照答对题数计算得分",
    }.items():
        lines[number - 1] = value
    payload["spec_text"] = "\n".join(lines)
    source = prepare(payload)
    validate_input(source)
    g = structure(graph())
    trace(g, source)
    for i in [0, 1]:
        e = g["dependencies"][i]
        e["handoff_mapping"] = "此处保留原有交接内容"
        e["source_refs"].append(
            dict(
                e["source_refs"][0],
                quote="广播不可用时拒绝旧写入",
                heading_path=["Design", "Architecture"],
                section="Architecture",
                line=1,
            )
        )
    wf = Workflow(model=model())
    wf.state = initial(None, dict(action="new", input=payload))
    wf.state.update(source=source, agents=directory())
    return wf, g, source


def answer(g):
    return dict(
        edges=[
            dict(
                edge_index=i,
                source_task_id=e["source_task_id"],
                target_task_id=e["target_task_id"],
                source_refs=[
                    dict(
                        e["source_refs"][1],
                        line=71,
                        heading_path=["Design", "Architecture", "接口"],
                        section="接口",
                    )
                ],
            )
            for i, e in enumerate(g["dependencies"][:2])
        ]
    )


def test_deterministic_line_repairs_without_model(case):
    wf, g, source = case
    e, f = g["dependencies"][:2]
    e["source_refs"][1]["quote"] = "按照答对题数计算得分"
    f["source_refs"][1]["heading_path"] = ["Design", "接口"]
    task_ref = g["tasks"][0]["source_refs"][0]
    task_ref.update(
        quote="广播不可用时拒绝旧写入", heading_path=["missing"], section="会话", line=1
    )
    with replies() as calls:
        fixed, fixes = wf.repair_generated(g, [])
    calls.assert_not_called()
    assert [edge["source_refs"][1]["line"] for edge in fixed["dependencies"][:2]] == [39, 71]
    assert fixed["tasks"][0]["source_refs"][0]["line"] == 51
    assert sum("L2 标题路径" in x for x in fixes) == 2
    assert any("L2 章节" in x for x in fixes)
    ref = dict(task_ref, heading_path=["Design", "Architecture", "接口"], section="untrusted")
    assert repair_reference_line_detail(ref, source) == (71, "L1_full_heading_path")
    ref["line"] = 51
    assert repair_reference_line_detail(ref, source) == (None, None) and ref["line"] == 51


def test_ambiguous_batch_only_repairs_bad_refs(case):
    wf, g, source = case
    before = deepcopy(g)
    assert repair_exact(g, source)[1] == []
    errors = collect_reference_errors(g, source)
    assert not errors["tasks"] and len(errors["edges"]) == 2
    for i, error in enumerate(errors["edges"]):
        assert error["edge_index"] == i and error["ref_index"] == 1
        assert [c["line"] for c in error["candidates"]] == [51, 71]
        assert "校验旧写入标记" in error["candidates"][1]["excerpt"]
    requests = []
    with replies(answer(g)) as calls:
        fixed, fixes = wf.repair_generated(g, requests)
    assert len(requests) == calls.call_count == len(wf.state["attempts"]) == 1
    assert requests[0]["edge_indices"] == [0, 1] and requests[0]["request_id"]
    system, user = calls.call_args.args[1]
    assert "EdgeRefRepairBatch" in system["content"]
    data = json.loads(user["content"])
    assert list(data) == ["repair_edge_refs", "originals", "scope"]
    assert len(data["repair_edge_refs"]) == 2 and data["originals"]
    assert all(len(row["source_refs"]) == 1 for row in data["repair_edge_refs"])
    assert g == before and len(fixes) == 2
    trace(fixed, source)
    for i in (0, 1):
        ref = fixed["dependencies"][i]["source_refs"][1]
        assert ref["line"] == 71 and ref["section"] == "接口"
        before["dependencies"][i]["source_refs"][1] = ref
    assert fixed == before


@pytest.mark.parametrize(
    "fault",
    ["target", "handoff", "duplicate", "missing", "extra", "ambiguous", "unrelated", "budget"],
)
def test_reject_bad_patch_and_report_all_owners(case, fault):
    wf, g, source = case
    g["tasks"][2]["source_refs"][0]["quote"] = "不存在的逐字引文"
    before = deepcopy(g)
    response = answer(g)
    a, b = response["edges"]
    if fault == "target":
        b["target_task_id"] = "T04"
    elif fault == "handoff":
        a["predecessor_deliverable"] = "禁止篡改"
    elif fault == "duplicate":
        response["edges"] = [a, a]
    elif fault == "missing":
        response["edges"].pop()
    elif fault == "extra":
        response["edges"].append(a)
    elif fault == "ambiguous":
        a["source_refs"][0] = g["dependencies"][0]["source_refs"][1]
    elif fault == "unrelated":
        a["source_refs"][0] = g["dependencies"][0]["source_refs"][0]
    requests = [{}] * MAX_REQUESTS if fault == "budget" else []
    with replies(response) as calls, pytest.raises(ValueError) as exc:
        wf.repair_generated(g, requests)
    assert all(owner in str(exc.value) for owner in ["T01 → T02", "T01 → T03", "T03 无效逐字引用"])
    assert calls.call_count == (0 if fault == "budget" else 1) and g == before


def test_same_line_duplicates_are_not_unique(case):
    wf, g, source = case
    source["files"][DESIGN] += "\n## Repeated\n重复原句，重复原句\n"
    ref = g["dependencies"][0]["source_refs"][1]
    ref.update(heading_path=["Design", "Repeated"], section="Repeated", quote="重复原句", line=415)
    assert repair_reference_line_detail(ref, source) == (None, None)
    with pytest.raises(ValueError, match="无法唯一定位"):
        trace(g, source)


def test_advisory_generation_repairs_edges_and_still_reviews(case):
    wf, g, source = case
    with replies(REVIEW, g, answer(g), REVIEW) as calls:
        state = start_workflow(wf.state["input"], model=model(), test=True)
    assert state["status"] == "waiting_confirmation", state["problem"]
    assert calls.call_count == 4
    assert len(state["granularity_report"]["requests"]) == 1
    assert state["graph"]["dependencies"][1]["source_refs"][1]["line"] == 71


def test_previously_attempted_edge_is_never_submitted_again(case):
    wf, g, source = case
    requests = [dict(mode="repair_edge_refs", edge_indices=[0])]
    with replies({"edges": answer(g)["edges"][1:]}) as calls, pytest.raises(ValueError) as exc:
        wf.repair_generated(g, requests)
    assert calls.call_count == 1 and requests[-1]["edge_indices"] == [1]
    assert "T01 → T02" in str(exc.value) and "T01 → T03" not in str(exc.value)


def test_l3_uses_unique_context_and_keeps_single_task_repair(case):
    wf, g, source = case
    task = deepcopy(g["tasks"][2])
    g["tasks"][2]["source_refs"][0]["quote"] = "其他不存在的原文"
    response = answer(g)
    for edge in response["edges"]:
        edge["source_refs"][0].update(line=1, quote="改用事务复核")
    with replies(response, task) as calls:
        fixed, fixes = wf.repair_generated(g, [])
    assert calls.call_count == 2
    assert json.loads(calls.call_args.args[1][1]["content"])["repair_task"]["task_id"] == "T03"
    assert all(e["source_refs"][1]["line"] == 72 for e in fixed["dependencies"][:2])
    trace(fixed, source)


def test_dag_stage_is_marked_passed_when_trace_blocks_in_advisory_mode(case):
    wf, g, source = case
    broken = deepcopy(g)
    broken["tasks"][0]["acceptance_ids"].append("AC-FR-999-99")
    with replies(REVIEW, broken, answer(broken)) as _calls:
        state = start_workflow(wf.state["input"], model=model(), test=True)
    assert state["status"] == "blocked"
    assert state["problem"]["stage_id"] == "trace"
    assert state["stages"]["dag"]["status"] == "passed"
    assert state["stages"]["dag"]["completed_at"] is not None
    assert state["stages"]["trace"]["status"] == "blocked"
