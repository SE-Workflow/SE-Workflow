"""Formal M5 local refinement, including failure isolation and frozen revisions."""

import json
import sys
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from graph_fixture import REVIEW, graph, sample, split_csv
from taskplan_service import start_workflow
from taskplan_service.granularity import inspect_tasks, PRESETS
from taskplan_service.graph_contract import dag
from taskplan_service.graph_documents import verify
from taskplan_service.graph_model import GraphModel
from taskplan_service.graph_workflow import Workflow, initial
from taskplan_service.design_input import prepare, validate_input
from taskplan_service.task_refinement import local_context, merge


def replies(*responses):
    return patch(
        "taskplan_service.graph_model.chat_completion",
        side_effect=[
            dict(
                model="local",
                provider_request_id="test",
                finish_reason="stop",
                content=json.dumps(r, ensure_ascii=False),
            )
            for r in responses
        ],
    )


def model():
    routing = Mock()
    routing.resolve.return_value = {"id": "test", "model": "test"}
    return GraphModel(routing)


def run(*responses, **options):
    with replies(REVIEW, graph(), *responses) as calls:
        row = start_workflow(
            dict(sample(), granularity="fine", auto_refine=True, **options),
            model=model(),
            test=True,
        )
    return row, [json.loads(c.args[1][1]["content"]) for c in calls.call_args_list]


def transition(row, action, **kwargs):
    request = dict(action=action, actor="测试", reason="检查拆分", confirmed=True, **kwargs)
    return Workflow(model=model()).run(initial(row, request, row), request, row)


@pytest.mark.parametrize("level", PRESETS)
def test_advisory_boundaries(level):
    g = graph()
    rule = PRESETS[level]
    t = g["tasks"][0]
    g["tasks"] = [t]
    t["requirement_ids"] = list(map(str, range(rule["requirements"])))

    def check(days):
        t["estimated_effort_person_days"] = days
        return inspect_tasks(g, {"granularity": level})["findings"]

    assert not check(rule["minimum"]) and not check(rule["maximum"])
    assert not check(rule["minimum"] - 0.1)[0]["eligible"]
    assert check(rule["maximum"] + 0.1)[0]["eligible"]
    t["requirement_ids"].append("extra")
    assert check(rule["minimum"])[0]["eligible"]
    g["tasks"].append(dict(t, parent_task_id="T01", task_id="T05"))
    assert not check(rule["minimum"])[0]["eligible"]


@pytest.mark.parametrize(
    "bad",
    [
        {"granularity": "unknown"},
        {"granularity": []},
        {"auto_refine": "true"},
        {"auto_refine": 1},
        {"granularity_mode": "manual"},
        {"granularity_mode": []},
        {"granularity_mode": None},
    ],
)
def test_bad_options(bad):
    with pytest.raises(ValueError):
        prepare(dict(sample(), **bad))


def test_check_only_no_extra_request():
    with replies(REVIEW, graph(), REVIEW) as calls:
        row = start_workflow(dict(sample(), granularity="fine"), model=model())
    assert calls.call_count == 3 and row["status"] == "waiting_confirmation"
    assert "T03" in row["warnings"][0] and row["stages"]["estimate"]["status"] == "warning"
    assert row["granularity_report"]["rounds"] == []
    assert len(row["graph"]["tasks"]) == 4


def test_split_to_frozen_plan_and_restore():
    row, requests = run(split_csv(), REVIEW)
    assert row["status"] == "waiting_confirmation", row["problem"]
    assert len(requests) == 4 and "prior" not in requests[2]
    assert [t["task_id"] for t in requests[2]["refinement"]["tasks"]] == ["T03"]
    assert requests[3]["graph"] == row["graph"]
    assert len(row["graph"]["dependencies"]) == 5
    assert not row["granularity_report"]["findings"]
    assert [m["task_id"] for m in row["matrix"]] == ["T01", "T02", "T03A", "T03B", "T04"]
    assert row["matrix"][2]["requirement_ids"] == ["FR-001"]
    frozen = transition(transition(row, "confirm"), "approve")
    assert frozen["status"] == "test_approved", frozen["problem"]
    plan = frozen["plan"]
    assert verify(plan)["tasks"] == 5
    assert plan["schedule"]["total_person_days"] == 7
    assert "T03" not in plan["schedule"]["order"]
    assert plan["lifecycle"]["history"][0]["refinements"][0]["changes"][0]["child_ids"] == [
        "T03A",
        "T03B",
    ]
    snapshot = deepcopy(frozen)
    for action, extra in [
        ("rollback", dict(stage="generate", restore_sequence=frozen["sequence"])),
        ("edit", dict(graph=graph())),
        ("regenerate", {}),
    ]:
        with replies(REVIEW) as calls:
            updated = transition(frozen, action, **extra)
        assert calls.call_count == 1 and updated["status"] == "waiting_confirmation"
        assert updated["plan"] is None and not updated["granularity_report"]["automatic"]
        report = updated["granularity_report"]
        assert report["configured_auto_refine"] and report["execution_status"] == "skipped"
        assert report["skip_reason"] == ("manual_edit" if action == "edit" else action)
        assert frozen == snapshot


@pytest.mark.parametrize(
    "fault,expected",
    [
        ("lost", "acceptance_ids"),
        ("copy", "照搬"),
        ("duplicate", "编号冲突"),
        ("package", "work_package_id"),
        ("handoff", "交接"),
        ("cycle", "依赖环"),
        ("role", "角色"),
        ("quote", "引用"),
        ("unknown", "无关依赖"),
    ],
)
def test_reject_bad_patch_without_overwriting_original(fault, expected):
    data = split_csv()
    a, b = data["splits"][0]["tasks"]
    edges = data["dependencies"]
    if fault == "lost":
        a["acceptance_ids"].pop()
    if fault == "copy":
        for t in (a, b):
            t.update(
                acceptance_ids=graph()["tasks"][2]["acceptance_ids"],
                requirement_ids=["FR-001", "NFR-001"],
            )
    if fault == "duplicate":
        a["task_id"] = "T01"
    if fault == "package":
        a["work_package_id"] = "WP2"
    if fault == "handoff":
        edges.pop()
    if fault == "cycle":
        edges.append(dict(edges[1], source_task_id="T03B", target_task_id="T03A"))
    if fault == "role":
        a["owner_role"] = "unknown"
    if fault == "quote":
        a["source_refs"][0]["quote"] = "无效逐字引文"
    if fault == "unknown":
        edges.append(graph()["dependencies"][0])
    row, _ = run(data)
    assert row["status"] == "blocked" and expected in row["problem"]["detail"], row["problem"]
    assert row["plan"] is None and not row["review"]
    assert [t["task_id"] for t in row["graph"]["tasks"]] == ["T01", "T02", "T03", "T04"]
    assert row["granularity_report"]["rounds"] == []


def test_round_limit_and_independent_review():
    first = split_csv()
    a = first["splits"][0]["tasks"][0]
    a.update(estimated_effort_person_days=3, pessimistic_effort=4)
    incoming, internal, _ = first["dependencies"]
    second = dict(
        splits=[
            dict(
                original_task_id="T03A",
                reason="字段转换独立验证",
                tasks=[
                    dict(a, task_id="T03C", task_name="转换字段", acceptance_ids=["AC-001"]),
                    dict(
                        a,
                        task_id="T03D",
                        task_name="验证字段",
                        acceptance_ids=["AC-002", "AC-004"],
                        task_inputs=["字段规范"],
                        deliverables=["检查结果"],
                    ),
                ],
            )
        ],
        dependencies=[dict(incoming, target_task_id="T03C"), dict(internal, source_task_id="T03C")],
    )
    row, requests = run(first, second, REVIEW)
    assert row["status"] == "waiting_confirmation", row["problem"]
    assert len(requests) == 5 and len(row["granularity_report"]["rounds"]) == 2
    assert "上限" in row["warnings"][-1]
    assert "T03" in requests[3]["refinement"]["reserved_ids"]
    assert len(requests[-1]["graph"]["tasks"]) == 6
    row, _ = run(first, second, dict(REVIEW, passed=False, blockers=["交接不合理"]))
    assert row["status"] == "blocked" and row["problem"]["stage_id"] == "review"


def test_unaffected_tasks_and_edges_unchanged():
    g = graph()
    report = inspect_tasks(g, {"granularity": "fine"})
    ctx = local_context(g, report, {t["task_id"] for t in g["tasks"]})
    before = deepcopy(g)
    candidate, _ = merge(g, ctx, split_csv())
    assert g == before
    for t in candidate["tasks"][:2]:
        assert t["task_name"] == g["tasks"][int(t["task_id"][1:]) - 1]["task_name"]
    assert [(e["source_task_id"], e["target_task_id"]) for e in candidate["dependencies"][:2]] == [
        ("T01", "T02"),
        ("T02", "T04"),
    ]


def test_adjacent_splits_reconnect_and_keep_exclusive_resource():
    g = graph()
    old = g["tasks"][0]
    old.update(
        estimated_effort_person_days=3,
        pessimistic_effort=4,
        resource_requirements=["exclusive:订单测试环境"],
    )
    data = split_csv()
    a, b = deepcopy(data["splits"][0]["tasks"])
    a.update(
        task_id="T01A",
        task_name="起草契约",
        task_inputs=old["task_inputs"],
        deliverables=["契约草稿"],
        task_outputs=["契约草稿"],
    )
    b.update(
        task_id="T01B",
        task_name="核对并交付契约",
        task_inputs=["契约草稿"],
        deliverables=old["deliverables"],
        task_outputs=old["task_outputs"],
    )
    data["splits"].append(dict(original_task_id="T01", reason="分别起草及核对", tasks=[a, b]))
    data["dependencies"][0]["source_task_id"] = "T01B"
    data["dependencies"].extend(
        [
            dict(g["dependencies"][0], source_task_id="T01B"),
            dict(
                g["dependencies"][0],
                source_task_id="T01A",
                target_task_id="T01B",
                predecessor_deliverable="契约草稿",
                successor_input="契约草稿",
            ),
        ]
    )
    ctx = local_context(
        g, inspect_tasks(g, {"granularity": "fine"}), {t["task_id"] for t in g["tasks"]}
    )
    with pytest.raises(ValueError, match="独占资源"):
        merge(g, ctx, data)
    b["resource_requirements"] = old["resource_requirements"]
    with replies(REVIEW, g, data, REVIEW):
        row = start_workflow(dict(sample(), granularity="fine", auto_refine=True), model=model())
    assert row["status"] == "waiting_confirmation", row["problem"]
    assert row["stages"]["structure"]["validation_result"]["tasks"] == 6
    assert row["stages"]["trace"]["validation_result"]["bindings"] == 6
    assert row["stages"]["dag"]["validation_result"]["edges"] == 6
    assert len(row["granularity_report"]["rounds"][0]["changes"]) == 2
    assert transition(row, "confirm")["plan"]["schedule"]["total_person_days"] == 9


def test_second_failure_keeps_first_valid_split_and_fresh_matrix():
    data = split_csv()
    a = data["splits"][0]["tasks"][0]
    a.update(estimated_effort_person_days=3, pessimistic_effort=4)
    row, _ = run(data, {"splits": []})
    assert row["status"] == "blocked"
    assert len(row["granularity_report"]["rounds"]) == 1
    assert [t["task_id"] for t in row["matrix"]] == [t["task_id"] for t in row["graph"]["tasks"]]
    assert row["history"][-1]["refinements"][0]["after"] == row["history"][-1]["after"]
    assert not row["plan"]


def test_enabled_with_no_oversize_does_not_request_revision():
    with replies(REVIEW, graph(), REVIEW) as calls:
        row = start_workflow(dict(sample(), auto_refine=True), model=model())
    assert calls.call_count == 3 and row["status"] == "waiting_confirmation"
    assert row["granularity_report"]["rounds"] == []
    assert row["granularity_report"]["execution_status"] == "not_needed"


@pytest.mark.parametrize(
    "level,guidance",
    [("coarse", "按模块与主要功能"), ("medium", "按功能与独立交付物"), ("fine", "独立、可验证")],
)
def test_generation_and_revision_prompts(level, guidance):
    source = prepare(dict(sample(), granularity=level))
    validate_input(source)
    state = dict(source=source, calls=[], revision=1, agents={})
    rule = PRESETS[level]
    with replies(graph(), graph()) as calls:
        for purpose in ("task_graph_generation", "task_graph_revision"):
            model().request(state, purpose)
            prompt = calls.call_args.args[1][0]["content"]
            assert f"{rule['minimum']}～{rule['maximum']} 人日" in prompt
            assert f"最多关联 {rule['requirements']} 条需求" in prompt
            assert guidance in prompt and "model_truncated" in prompt
            if level == "fine":
                assert "优先分解为少量内聚、可验收的任务" not in prompt
                for phrase in (
                    "多个具体任务",
                    "技术职责",
                    "综合测试",
                    "并行",
                    "压低估算",
                    "删除需求关联",
                ):
                    assert phrase in prompt


def oversized_chain():
    """Six linked deliveries, nine requirements and nineteen distinct scenarios."""
    payload = dict(sample(), granularity="fine", auto_refine=False)
    cases = {}
    responsibilities = []
    acceptance_rows = []
    requirement_rows = []
    for i in range(1, 10):
        rid = f"FR-{i:03d}"
        cases[rid] = []
        requirement_rows.append(f"- {rid}")
        responsibilities.append(f"- 导出字段 {i}。[{rid}]")
        if i == 1:
            responsibilities.append("- GET /orders.csv 先验证会话。[FR-001]")
        for j in range(3 if i == 9 else 2):
            aid = f"AC-{2 * i - 1 + j:03d}"
            cases[rid].append(aid)
            acceptance_rows.append(f"- {aid} 样本 {j} 导出字段 {i}。[{rid}]")
    payload["spec_text"] = (
        "# 软件设计规格 SDD-001\n\n依据 SRS-001\n\n## 模块划分\n\n### DES-001 导出模块\n\n"
        "**职责**\n\n" + "\n".join(responsibilities) + "\n\n"
        "**接口**\n\n- 导出订单字段。\n\n**依赖模块**\n\n- 无\n\n"
        "**关联需求**\n\n" + "\n".join(requirement_rows) + "\n\n"
        "**验收**\n\n" + "\n".join(acceptance_rows) + "\n"
    )
    g = graph()
    task, edge = g["tasks"][2], g["dependencies"][0]
    g.update(tasks=[], dependencies=[])
    splits = []

    def link(a, b, name):
        return dict(
            edge,
            source_task_id=a,
            target_task_id=b,
            predecessor_deliverable=name,
            successor_input=name,
        )

    ids = list(cases)
    for i, reqs in enumerate([ids[:2], ids[2:4], ids[4:6], ids[6:7], ids[7:8], ids[8:]]):
        tid = f"T{i}"
        inputs, output, draft = [f"交付{i - 1}"] if i else ["规格"], f"交付{i}", f"草稿{i}"
        aids = [a for rid in reqs for a in cases[rid]]
        parent = dict(
            task,
            task_id=tid,
            task_name=f"导出{i}",
            requirement_ids=reqs,
            acceptance_ids=aids,
            task_inputs=inputs,
            deliverables=[output],
            task_outputs=[output],
        )
        g["tasks"].append(parent)
        if i:
            g["dependencies"].append(link(f"T{i - 1}", tid, inputs[0]))
        children = []
        for suffix, rid, selected, incoming, outgoing in [
            ("A", reqs[0], aids[: len(aids) // 2], inputs, draft),
            ("B", reqs[-1], aids[len(aids) // 2 :], [draft], output),
        ]:
            children.append(
                dict(
                    parent,
                    task_id=tid + suffix,
                    task_name=tid + suffix,
                    requirement_ids=[rid],
                    acceptance_ids=selected,
                    task_inputs=incoming,
                    deliverables=[outgoing],
                    task_outputs=[outgoing],
                    estimated_effort_person_days=1.5,
                    optimistic_effort=1,
                    most_likely_effort=1.5,
                    pessimistic_effort=2,
                )
            )
        splits.append(
            dict(
                original_task_id=tid,
                tasks=children,
                reason="起草与核验",
                internal_dependencies=[link(tid + "A", tid + "B", draft)],
            )
        )
    return payload, g, [dict(splits=splits[i : i + 2]) for i in range(0, 6, 2)]


def test_refine_frozen_chain_without_regeneration():
    payload, original, batches = oversized_chain()
    with replies(REVIEW, original, REVIEW):
        row = start_workflow(payload, model=model(), test=True)
    assert row["granularity_report"]["eligible_count"] == 6
    assert row["granularity_report"]["skip_reason"] == "auto_refine_disabled"
    frozen = transition(transition(row, "confirm"), "approve")
    assert frozen["plan"]["lifecycle"]["frozen"]
    before = deepcopy(frozen)
    with replies(*batches, REVIEW) as calls:
        updated = transition(frozen, "refine")
    assert updated["status"] == "waiting_confirmation", updated["problem"]
    assert updated["revision"] == frozen["revision"] + 1
    assert updated["sequence"] == frozen["sequence"] + 1
    assert updated["plan"] is None and updated["stages"]["schedule"]["status"] == "pending"
    assert calls.call_count == 4
    assert all(
        "refinement" in json.loads(c.args[1][1]["content"]) for c in calls.call_args_list[:-1]
    )
    report = updated["granularity_report"]
    assert report["automatic"] and not report["configured_auto_refine"]
    assert report["execution_status"] == "executed" and not report["remaining_oversized"]
    assert report["total_tasks"] == 12 and len(report["requests"]) == 3
    result = updated["graph"]
    tasks = result["tasks"]
    assert {rid for t in tasks for rid in t["requirement_ids"]} == {
        f"FR-{i:03}" for i in range(1, 10)
    }
    assert {aid for t in tasks for aid in t["acceptance_ids"]} == {
        f"AC-{i:03}" for i in range(1, 20)
    }
    assert len({t["task_id"] for t in tasks}) == 12
    assert dag(result)[0] == [f"T{i}{k}" for i in range(6) for k in "AB"]
    assert {e["predecessor_deliverable"] for e in original["dependencies"]} <= {
        e["predecessor_deliverable"] for e in result["dependencies"]
    }
    broken = deepcopy(batches[-1]["splits"][-1])
    broken["tasks"][0]["task_id"] = "T0A"
    with replies(
        REVIEW, *batches[:2], dict(splits=[batches[-1]["splits"][0], broken]), dict(splits=[broken])
    ):
        failed = transition(frozen, "refine")
    assert failed["status"] == "blocked" and failed["graph"] == before["graph"]
    assert frozen == before
    with pytest.raises(ValueError, match="已取消"):
        transition(dict(row, status="cancelled"), "refine")
    with pytest.raises(ValueError, match="没有已生成"):
        transition(dict(row, generated=False), "refine")
