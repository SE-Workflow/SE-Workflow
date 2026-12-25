"""Keep specification references distinct from task IDs in provider responses."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from graph_fixture import REVIEW, graph, sample
from test_task_refinement import model, replies
from taskplan_service import start_workflow


def finding(*nodes, severity="warning"):
    return dict(
        item_id="R1",
        type="logic_gap",
        severity=severity,
        nodes=list(nodes),
        message="请核对提交锁定与历史回滚时序",
    )


def test_semantic_paths_and_chinese_headings_survive():
    item = finding("design-contract/提交锁定门禁", "design4.md#决策 7", "设计/场景" * 20)
    spec = dict(REVIEW, items=[item], warnings=[item["message"]])
    with replies(spec, graph(), REVIEW) as calls:
        row = start_workflow(sample(), model=model(), test=True)
    assert row["status"] == "waiting_confirmation", row["problem"]
    assert row["semantic_review"]["items"][0]["nodes"] == item["nodes"]
    assert row["semantic_review"]["warnings"] == [item["message"]]
    assert "SemanticReviewItem" in calls.call_args_list[0].args[1][0]["content"]
    assert "SemanticReviewItem" not in calls.call_args_list[-1].args[1][0]["content"]


@pytest.mark.parametrize("field", ["items", "filtered_items"])
def test_provider_cannot_omit_structured_blocker_from_summary(field):
    item = finding("design-contract/提交锁定门禁", severity="blocker")
    with replies(dict(REVIEW, **{field: [item]})) as calls:
        row = start_workflow(sample(), model=model(), test=True)
    assert row["problem"]["stage_id"] == "semantics"
    assert item["message"] in row["problem"]["detail"]
    assert row["semantic_review"]["passed"] is False
    assert calls.call_count == 1


@pytest.mark.parametrize("bad", ["   ", None, 10, "a" * 5001])
def test_malformed_semantic_references_still_fail(bad):
    with replies(dict(REVIEW, items=[finding(bad)])):
        row = start_workflow(sample(), model=model(), test=True)
    assert row["problem"]["stage_id"] == "semantics"
    assert "items.0.nodes.0" in row["problem"]["detail"]


def test_task_graph_review_still_requires_task_ids():
    with replies(REVIEW, graph(), dict(REVIEW, items=[finding("design-contract/提交锁定门禁")])):
        row = start_workflow(sample(), model=model(), test=True)
    assert row["problem"]["stage_id"] == "review"
    assert "items.0.nodes.0" in row["problem"]["detail"]
