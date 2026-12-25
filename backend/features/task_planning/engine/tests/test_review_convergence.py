"""Server reconciliation, audit, and hard-gate regression tests."""

import io
import json
import sys
import zipfile
from copy import deepcopy
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from graph_fixture import graph, sample, REVIEW
from test_task_refinement import replies, model, transition
from taskplan_service import start_workflow
from taskplan_service.api import create_app
from taskplan_service.graph_contract import TaskPlan, parse, Review
from taskplan_service.graph_documents import verify
from taskplan_service.graph_workflow import initial
from taskplan_service.review_verifier import verify_graph_review, CYCLE_REASON, DIRECT_REASON


def opinion(kind, *nodes, key="R1", message="需复核"):
    return dict(item_id=key, type=kind, nodes=list(nodes), message=message, severity="blocker")


def response(*items):
    return dict(REVIEW, passed=False, items=list(items), blockers=[i["message"] for i in items])


def decision(key="R1", mode="dismiss"):
    return dict(item_id=key, disposition=mode, rationale="已核对验收记录和原文")


def generate(review):
    with replies(REVIEW, graph(), review):
        return start_workflow(sample(), model=model(), test=True)


def test_cycle_filtered_only_after_valid_dag():
    raw = response(opinion("cycle", "T01", "T04"))
    before = deepcopy(raw)
    row = generate(raw)
    assert raw == before and row["status"] == "waiting_confirmation"
    review = row["review"]
    assert review["passed"] and not review["items"] and not review["blockers"]
    filtered = review["filtered_items"][0]
    assert (
        filtered["verification_status"] == "dismissed"
        and filtered["verification_reason"] == CYCLE_REASON
    )
    bad = graph()
    bad["dependencies"][0]["target_task_id"] = "T01"
    with pytest.raises(ValueError, match="自依赖"):
        verify_graph_review(raw, bad)


@pytest.mark.parametrize("kind", ["optimization", "redundancy"])
@pytest.mark.parametrize("severity", ["blocker", "warning"])
def test_required_edge_is_preserved(kind, severity):
    item = dict(opinion(kind, "T01", "T03"), severity=severity)
    raw = dict(response(item), warnings=["旧提醒", item["message"]])
    result = verify_graph_review(raw, graph())
    assert result["passed"] and result["warnings"] == raw["warnings"]
    item = result["filtered_items"][0]
    assert item["severity"] == "warning" and item["verification_status"] == "downgraded"
    assert item["verification_reason"] == DIRECT_REASON


@pytest.mark.parametrize("severity", ["blocker", "warning"])
@pytest.mark.parametrize(
    "nodes,status",
    [
        (["T01", "T03"], "confirmed"),
        (["T01", "T99"], "unverified"),
        (["T01", "T01"], "unverified"),
    ],
)
def test_overlap_keeps_severity_independent_of_edges(nodes, status, severity):
    item = dict(opinion("responsibility_overlap", *nodes), severity=severity)
    result = verify_graph_review(response(item), graph())
    assert result["passed"] == (severity == "warning")
    assert not result["filtered_items"] and result[severity + "s"] == [item["message"]]
    (checked,) = result["items"]
    assert checked["verification_status"] == status and checked["severity"] == severity
    if "T99" in nodes:
        assert "T99" in checked["verification_reason"] and "核查" in checked["verification_reason"]


def test_overlap_blocks_while_redundancy_and_optimization_are_filtered():
    row = generate(
        response(
            opinion("responsibility_overlap", "T01", "T03", message="重复实现编码器且归属不明"),
            opinion("redundancy", "T01", "T03", key="R2", message="冗余边"),
            opinion("optimization", "T03", key="R3", message="建议调整名称"),
        )
    )
    assert row["status"] == "blocked" and row["problem"]["stage_id"] == "review"
    assert row["review"]["blockers"] == ["重复实现编码器且归属不明"]
    assert [i["item_id"] for i in row["review"]["filtered_items"]] == ["R2", "R3"]


@pytest.mark.parametrize(
    "nodes,text,passed",
    [
        (["T01", "T04"], "缺少前置", True),
        ([], "缺少 T01 → T04", True),
        (["T01", "T02", "T04"], "前置", True),
        (["T01", "T03", "T02"], "仅部分可达", False),
        (["T99", "T04"], "未知编号", False),
        ([], "无法判断", False),
        (["T02", "T03"], "并行任务", False),
        (["T04", "T01"], "反向", False),
    ],
)
def test_paths(nodes, text, passed):
    raw = response(opinion("missing_dependency", *nodes, message=text))
    result = verify_graph_review(raw, graph())
    assert result["passed"] == passed
    item = result["items"][0]
    if passed:
        assert item["verification_status"] == "downgraded"
        assert "T01 → T02 → T04" in item["verification_reason"]
    else:
        assert item["verification_status"] == "confirmed" and result["blockers"] == [text]


def test_business_blocker_and_untrusted_fields():
    item = dict(
        opinion("logic_gap", "T02"),
        verification_status="waived",
        verification_reason="模型试图放行",
    )
    result = verify_graph_review(
        dict(response(item), passed=True, blockers=[], filtered_items=[item]), graph()
    )
    assert not result["passed"] and not result["filtered_items"]
    assert result["items"][0]["verification_status"] == "confirmed"
    with pytest.raises(ValueError, match="编号重复"):
        verify_graph_review(response(item, item), graph())


@pytest.mark.parametrize("action", ["edit", "revise", "refine", "rollback"])
def test_incremental_request(action):
    previous = generate(response(opinion("logic_gap", "T01", message="增加验收检查")))
    assert previous["review"]["review_mode"] == "full"
    changed = deepcopy(previous["graph"])
    changed["tasks"][0]["verification_method"] += "，增加验收检查"
    reverse = response(opinion("logic_gap", "T01", message="删除新增检查"))
    options = {"edit": dict(graph=changed), "rollback": dict(stage="generate", restore_sequence=1)}
    with replies(*([REVIEW, changed] if action == "revise" else []), reverse) as calls:
        row = transition(previous, action, **options.get(action, {}))
    assert row["problem"]["stage_id"] == "review", row["problem"]
    assert row["review"]["review_mode"] == "incremental"
    system, user = calls.call_args_list[-1].args[1]
    assert "禁止要求回滚" in system["content"]
    ctx = json.loads(user["content"])["review_context"]
    assert ctx["previous_revision"] == 1 and ctx["review_mode"] == "incremental"
    assert len(ctx["verified_invariants"]) == 4 and ctx["previous_review"]["blockers"] == [
        "增加验收检查"
    ]
    diff = ctx["graph_diff"]
    if action in {"edit", "revise"}:
        mod = diff["modified_tasks"][0]
        assert mod["fields"] == ["verification_method"]
        assert mod["changes"]["verification_method"]["after"].endswith("增加验收检查")
        assert "反向修改" in row["review"]["items"][0]["verification_reason"]
    else:
        assert not any(diff.values())


def test_legacy_compatibility():
    assert not parse(Review, REVIEW)["items"]
    old = json.loads((Path(__file__).parent / "fixtures/legacy-taskplan-v2.json").read_text())
    parse(TaskPlan, old)
    verify(old)
    raw = dict(
        REVIEW,
        blockers=["循环依赖：T01 → T04", "FR-001 与匿名授权要求冲突", "未形成循环依赖，但回调缺失"],
    )
    row = generate(raw)
    assert row["review"]["blockers"] == raw["blockers"][1:]
    row = transition(row, "adjudicate", decisions=[decision("B1"), decision("B2", "accept_risk")])
    assert row["status"] == "waiting_confirmation"
    assert row["review"]["items"][0]["verification_status"] == "waived"
    assert row["review"]["filtered_items"][-1]["item_id"] == "B1"
    verify(transition(row, "confirm")["plan"])


@pytest.mark.parametrize("gate", ["design", "semantics", "structure", "dag", "trace", "estimate"])
def test_never_waive_hard_gates(gate):
    row = generate(response(opinion("logic_gap")))
    payload = dict(
        action="adjudicate",
        actor="复核人",
        reason="核对原文",
        confirmed=True,
        decisions=[decision()],
    )
    row["problem"]["stage_id"] = gate
    with pytest.raises(ValueError, match="只能裁决"):
        initial(row, payload)
    row["problem"]["stage_id"] = "review"
    task = row["graph"]["tasks"][0]
    if gate == "dag":
        row["graph"]["dependencies"][0]["target_task_id"] = "T01"
    elif gate == "trace":
        task["source_refs"][0]["quote"] = "不存在的引文"
    elif gate == "estimate":
        task["owner_role"] = "unknown"
    elif gate == "structure":
        task["extra"] = 42
    elif gate == "design":
        row["source"]["requirements"]["FR-001"]["acceptance"] = {}
    else:
        row["semantic_review"]["passed"] = False
    result = transition(row, "adjudicate", decisions=[decision()])
    assert result["status"] == "blocked" and result["problem"]["stage_id"] == gate, result[
        "problem"
    ]
    assert not result["review"]["adjudication"]


def test_http_adjudicate_and_archive(tmp_path):
    app = create_app(testing=True, data_dir=tmp_path, settings_dir=tmp_path)
    app.extensions["m5_graph"]["routing"] = model().routing
    client = app.test_client()
    root = "/api/v1/task-plans/workflows"
    assert "adjudicate" in client.get(root + "/contract").get_json()["data"]["actions"]
    raw = response(
        *(opinion("logic_gap", "T01", key=f"R{i}", message=f"依据不足{i}") for i in range(1, 4))
    )
    with replies(REVIEW, graph(), raw):
        created = client.post(root, json=sample()).get_json()["data"]
        res = client.post(
            root + "/" + created["id"],
            json=dict(action="generate", sequence=created["sequence"]),
        )
    assert res.status_code == 422
    blocked = res.get_json()["data"]
    url = root + "/" + blocked["id"]
    original = client.get(url + "?sequence=2").get_json()["data"]
    assert original["status"] == "blocked" and original["review"] == blocked["review"]
    human = dict(actor="负责人", reason="核对规格证据", confirmed=True)
    ds = [decision(), decision("R2", "accept_risk"), decision("R3", "downgrade_to_warning")]
    payload = dict(**human, sequence=2, action="adjudicate", decisions=ds)
    for invalid in [
        dict(confirmed=False),
        dict(actor=" "),
        dict(reason=""),
        dict(decisions=[]),
        dict(decisions=ds[:-1]),
        dict(decisions=ds + [ds[0]]),
        dict(decisions=[dict(ds[0], rationale=" "), *ds[1:]]),
        dict(decisions=[dict(ds[0], disposition="pass"), *ds[1:]]),
    ]:
        assert client.post(url, json={**payload, **invalid}).status_code == 400
    saved = client.post(url, json=payload)
    assert saved.status_code == 200, saved.get_json().get("error")
    row = saved.get_json()["data"]
    assert row["sequence"] == 3 and row["revision"] == 1 and row["status"] == "waiting_confirmation"
    assert row["problem"] is None and row["stages"]["review"]["status"] == "warning"
    assert row["stages"]["review"]["reviewer"] == human["actor"]
    assert row["stages"]["review"]["validation_result"] == row["review"]
    assert row["review"]["adjudication"]["decisions"] == ds
    assert [i["verification_status"] for i in row["review"]["items"]] == ["waived", "downgraded"]
    assert row["review"]["filtered_items"][0]["verification_status"] == "dismissed"
    assert sum("[人工裁决]" in w for w in row["warnings"]) == 2
    assert client.get(url + "?sequence=2").get_json()["data"] == original
    assert client.post(url, json=payload).status_code == 409
    for action in ("confirm", "approve"):
        result = client.post(url, json=dict(**human, action=action, sequence=row["sequence"]))
        assert result.status_code == 200, result.get_json().get("error")
        row = result.get_json()["data"]
    assert row["status"] == "test_approved"
    archive = zipfile.ZipFile(io.BytesIO(client.get(url + "/bundle").data))
    plan_name = next(n for n in archive.namelist() if n.endswith("/TaskPlan.json"))
    plan = json.loads(archive.read(plan_name))
    verify(plan)
    assert plan["review_result"]["adjudication"]["decisions"] == ds
    doc = plan["documents"]["orchestration_md"]
    assert doc.count("\n## ") == 15 and "人工审查裁决" in doc.split("## 13.")[1].split("## 14.")[0]
    plan["review_result"]["adjudication"]["decisions"][0]["rationale"] = "篡改依据"
    with pytest.raises(ValueError, match="裁决"):
        verify(plan)
