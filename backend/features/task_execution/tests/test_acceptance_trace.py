from backend.features.task_execution.engine.acceptance_trace import (
    link_local_checks, source_checks, trace_delivery,
)
from backend.features.task_execution.engine.coding_agent import normalize_verification


def plan():
    return {
        "source": {"requirements": {"R": {"acceptance": {"A": "添加", "B": "删除"}}}},
        "tasks": [{"task_id": "T", "acceptance_ids": ["B", "A"]},
                  {"task_id": "U", "acceptance_ids": ["A"]}],
    }


def test_order_is_not_a_mapping_and_shared_ids_are_unique():
    sources = source_checks(plan())
    assert len(sources) == 2 and sources[0]["task_ids"] == ["T", "U"]
    local = [{"text": "添加"}, {"text": "支持增删"}]
    link_local_checks(local, sources, "T")
    assert local[0]["source_acceptance_ids"] == ["A"]
    assert not local[1]["source_acceptance_ids"]


def test_unknown_and_duplicate_sources_are_unresolved():
    data = plan()
    data["source"]["requirements"]["R2"] = {"acceptance": {"A": "other"}}
    data["tasks"][0]["acceptance_ids"].append("C")
    assert [row["id"] for row in source_checks(data) if not row["text"]] == ["A", "C"]


def test_grouped_execution_requires_individual_observations():
    sources = source_checks(plan())
    final = {"passed": True, "checks": [
        {"acceptance_id": key, "passed": True, "evidence": "checked"} for key in ("A", "B")
    ]}
    event = {"tool": "run_command", "ok": True,
             "args": {"command": "python verify.py", "acceptance_ids": ["A", "B"]},
             "result": {"exit_code": 0, "output": "A PASS\nB FAIL"}}
    report = normalize_verification(final, sources, [event])
    trace_delivery(report, sources)
    assert not report["passed"]
    assert [row["passed"] for row in report["checks"]] == [True, False]
    assert report["checks"][0]["requirement_ids"] == ["R"]
    event["result"]["output"] = "A PASS\nB PASS"
    report = normalize_verification(final, sources, [event])
    trace_delivery(report, sources)
    assert report["passed"]


def test_single_command_cannot_override_explicit_skip():
    sources = source_checks(plan())
    final = {"passed": True, "checks": [
        {"acceptance_id": "A", "passed": True, "evidence": "checked"}
    ]}
    event = {"tool": "run_command", "ok": True,
             "args": {"command": "python verify.py", "acceptance_ids": ["A"]},
             "result": {"exit_code": 0, "output": "A SKIP"}}
    report = normalize_verification(final, sources, [event])
    trace_delivery(report, sources)
    assert not report["checks"][0]["passed"]
    assert not report["checks"][1]["passed"]
