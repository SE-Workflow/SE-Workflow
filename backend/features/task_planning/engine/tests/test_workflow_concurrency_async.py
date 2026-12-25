"""Phase 1 & Phase 2 tests: slot isolation, lease heartbeat, startup recovery, async 202 and cooperative cancel."""

from __future__ import annotations

import copy
import sys
import threading
import time
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[5]
MODULE_ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(MODULE_ROOT), str(ROOT / "backend/features/design_spec/engine")]

from graph_fixture import REVIEW, graph, provider, sample  # noqa: E402
from taskplan_service.api import create_app  # noqa: E402
from taskplan_service.graph_store import Conflict, Versions  # noqa: E402
from taskplan_service.graph_workflow import (  # noqa: E402
    ACTIONS,
    LOCAL_ACTIONS,
    MODEL_ACTIONS,
    Workflow,
    initial,
)
from taskplan_service import graph_api, service  # noqa: E402

BASE = "/api/v1/task-plans/workflows"
HUMAN = dict(actor="回归测试", reason="核对并确认", confirmed=True)


def _wait_done(client, pid, *, timeout=10.0):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        res = client.get(f"{BASE}/{pid}")
        assert res.status_code == 200, res.get_data(as_text=True)
        last = res.get_json()["data"]
        if last["status"] != "running":
            return last
        time.sleep(0.03)
    raise AssertionError(f"workflow {pid} did not finish within {timeout}s; last={last}")


def test_action_classification_and_contract_metadata(tmp_path):
    assert LOCAL_ACTIONS == frozenset(
        {"confirm", "approve", "adjudicate", "cancel", "repair_cancel"}
    )
    assert LOCAL_ACTIONS | MODEL_ACTIONS == ACTIONS
    assert LOCAL_ACTIONS.isdisjoint(MODEL_ACTIONS)

    app = create_app(testing=True, data_dir=tmp_path, settings_dir=tmp_path)
    with app.test_client() as client:
        res = client.get(f"{BASE}/contract")
        assert res.status_code == 200
        data = res.get_json()["data"]
        assert set(data["local_actions"]) == set(LOCAL_ACTIONS)
        assert data["async_supported"] is True


def test_local_actions_bypass_busy_slots_and_invalid_request_returns_400(tmp_path):
    app = create_app(
        testing=True,
        data_dir=tmp_path,
        settings_dir=tmp_path,
        concurrency_limit=1,
    )
    with provider(tmp_path), app.test_client() as client:
        # Prepare a workflow in waiting_confirmation state
        r = client.post(BASE, json=sample()).get_json()["data"]
        pid = r["id"]
        r = client.post(f"{BASE}/{pid}", json={"action": "generate", "sequence": 1}).get_json()[
            "data"
        ]
        assert r["status"] == "waiting_confirmation"

        # Prepare a second workflow in blocked-review state for adjudicate
        bad_review = lambda _g: {
            "passed": False,
            "summary": "发现职责重叠",
            "blockers": ["T01 与 T02 职责重叠"],
            "warnings": [],
            "items": [
                {
                    "item_id": "R1",
                    "type": "responsibility_overlap",
                    "severity": "blocker",
                    "nodes": ["T01", "T02"],
                    "message": "T01 与 T02 职责重叠",
                    "fix_suggestion": "明确职责边界",
                }
            ],
            "filtered_items": [],
        }
    with provider(tmp_path, graph_review=bad_review), app.test_client() as client:
        r2 = client.post(BASE, json=sample()).get_json()["data"]
        pid2 = r2["id"]
        res_blocked = client.post(f"{BASE}/{pid2}", json={"action": "generate", "sequence": 1})
        assert res_blocked.status_code == 422
        r2 = res_blocked.get_json()["data"]
        assert r2["status"] == "blocked"

        # Prepare a third workflow in awaiting_repair_input for repair_cancel
        db = Versions(tmp_path)
        r3_state = copy.deepcopy(db.get(pid2))
        r3_state["id"] = "p" + "3" * 32
        r3_state["sequence"] = 1
        r3_state["status"] = "awaiting_repair_input"
        r3_state["problem"] = None
        r3_state["repair"] = {
            "id": "r" + "a" * 32,
            "status": "needs_human",
            "stage_id": "review",
            "stage_name": "独立模型审查",
            "target": "graph",
            "problem": copy.deepcopy(r2["problem"]),
            "summary": "需要确认",
            "content": None,
            "questions": ["请确认边界"],
            "attempts": 1,
            "answers": [],
            "rejections": [],
        }
        db.reserve(r3_state)
        db.save(r3_state)

        # Occupy the sole generation slot completely
        slots = app.extensions["m5_graph"]["slots"]
        assert slots.acquire(blocking=False)
        try:
            # Another model action gets 409 busy
            busy = client.post(BASE, json=sample())
            assert busy.status_code == 409
            assert "忙" in busy.get_json()["error"]

            # Malformed request gets 400 before checking slots
            bad_confirm = client.post(
                f"{BASE}/{pid}",
                json={"action": "confirm", "sequence": 2, "actor": "", "reason": ""},
            )
            assert bad_confirm.status_code == 400

            # All 5 local actions succeed despite full model slots:
            # 1. confirm
            confirmed = client.post(
                f"{BASE}/{pid}", json={"action": "confirm", "sequence": 2, **HUMAN}
            )
            assert confirmed.status_code == 200, confirmed.get_data(as_text=True)
            assert confirmed.get_json()["data"]["status"] == "awaiting_approval"

            # 2. approve
            approved = client.post(
                f"{BASE}/{pid}", json={"action": "approve", "sequence": 3, **HUMAN}
            )
            assert approved.status_code == 200, approved.get_data(as_text=True)
            assert approved.get_json()["data"]["status"] == "test_approved"

            # 3. adjudicate
            adj = client.post(
                f"{BASE}/{pid2}",
                json={
                    "action": "adjudicate",
                    "sequence": 2,
                    **HUMAN,
                    "decisions": [
                        {
                            "item_id": "R1",
                            "disposition": "accept_risk",
                            "rationale": "边界已在接口契约明确",
                        }
                    ],
                },
            )
            assert adj.status_code == 200, adj.get_data(as_text=True)
            assert adj.get_json()["data"]["status"] == "waiting_confirmation"

            # 4. cancel
            cancelled = client.post(
                f"{BASE}/{pid2}", json={"action": "cancel", "sequence": 3, **HUMAN}
            )
            assert cancelled.status_code == 200, cancelled.get_data(as_text=True)
            assert cancelled.get_json()["data"]["status"] == "cancelled"

            # 5. repair_cancel
            rc = client.post(
                f"{BASE}/{r3_state['id']}",
                json={"action": "repair_cancel", "sequence": 1, "actor": "回归测试"},
            )
            assert rc.status_code == 422  # restored original blocked problem
            assert rc.get_json()["data"]["status"] == "blocked"
            assert rc.get_json()["data"]["repair"] is None
        finally:
            slots.release()


def test_heartbeat_preserves_lease_past_ttl_and_unrenewed_lease_expires(tmp_path):
    app = create_app(testing=True, data_dir=tmp_path, settings_dir=tmp_path)
    app.extensions["m5_graph"]["lease_seconds"] = 0.25
    app.extensions["m5_graph"]["heartbeat_interval"] = 0.05

    started = threading.Event()
    release_llm = threading.Event()
    orig_advance = service.advance_workflow

    def slow_advance(state, req, base=None, **ctx):
        started.set()
        release_llm.wait(timeout=5.0)
        return orig_advance(state, req, base, **ctx)

    with provider(tmp_path), patch.object(
        service, "advance_workflow", side_effect=slow_advance
    ), app.test_client() as client:
        res = client.post(f"{BASE}?async=1", json=sample())
        assert res.status_code == 202
        pid = res.get_json()["data"]["id"]
        assert started.wait(timeout=3.0)

        # Sleep past lease_seconds (0.25s) while heartbeat refreshes stamp every 0.05s
        time.sleep(0.45)
        db = Versions(tmp_path, lease_seconds=0.25)
        assert not db.is_lease_expired(pid, 1)
        next_state = initial(db.get(pid), {"action": "validate", "actor": "u", "reason": "r"})
        with pytest.raises(Conflict):
            db.reserve(next_state)

        release_llm.set()
        done = _wait_done(client, pid)
        assert done["status"] == "ready"

    # Without heartbeat, lease expires after lease_seconds and can be superseded
    db_exp = Versions(tmp_path / "exp", lease_seconds=0.12)
    row = initial(None, {"action": "new", "input": sample()})
    db_exp.reserve(row)
    assert not db_exp.is_lease_expired(row["id"], 1)
    time.sleep(0.18)
    assert db_exp.is_lease_expired(row["id"], 1)
    row2 = initial(row, {"action": "cancel", **HUMAN})
    db_exp.reserve(row2)
    row2["status"] = "cancelled"
    db_exp.save(row2)
    assert db_exp.get(row["id"])["status"] == "cancelled"


def test_startup_recovery_marks_stale_running_as_interrupted_or_cancelled(tmp_path):
    db = Versions(tmp_path)

    # Workflow A: orphaned running during 'generate' after semantics already passed
    with provider(tmp_path):
        ready_state = Workflow(test=True).run(
            initial(None, {"action": "new", "input": sample()}),
            {"action": "new", "input": sample()},
        )
    assert ready_state["status"] == "ready"
    db.reserve(ready_state)
    db.save(ready_state)

    gen_running = initial(ready_state, {"action": "generate"})
    gen_running["stages"]["generate"]["status"] = "running"
    gen_running["calls"].append(
        {
            "request_id": "req-in-flight",
            "purpose": "task_graph_generation",
            "provider": "env",
            "model": "m",
            "latency_ms": 0,
            "revision": 1,
            "status": "running",
            "provider_request_id": "",
            "error": "",
        }
    )
    db.reserve(gen_running)

    # Workflow B: orphaned running WITH persisted cancel intent
    cancel_running = initial(None, {"action": "new", "input": sample()})
    cancel_running["stages"]["semantics"]["status"] = "running"
    db.reserve(cancel_running)
    db.request_cancel(
        cancel_running["id"],
        1,
        {"actor": "alice", "reason": "服务重启前已点取消", "at": "2026-12-25T10:00:00.000+00:00"},
    )

    # Starting a fresh app triggers startup stale recovery
    app = create_app(testing=True, data_dir=tmp_path, settings_dir=tmp_path)
    with provider(tmp_path), app.test_client() as client:
        # Workflow A -> interrupted (NOT blocked!)
        state_a = client.get(f"{BASE}/{ready_state['id']}").get_json()["data"]
        assert state_a["status"] == "interrupted"
        assert state_a["problem"] is None
        assert state_a["interrupted"]["stage_id"] == "generate"
        assert state_a["stages"]["generate"]["status"] == "interrupted"
        assert state_a["calls"][-1]["status"] == "interrupted"

        # Cannot call blocking repair on interrupted state
        bad_repair = client.post(
            f"{BASE}/{ready_state['id']}", json={"action": "repair", "sequence": 2}
        )
        assert bad_repair.status_code == 400

        # Can resume 'generate' directly without re-running semantics!
        resumed = client.post(
            f"{BASE}/{ready_state['id']}", json={"action": "generate", "sequence": 2}
        )
        assert resumed.status_code == 200, resumed.get_data(as_text=True)
        assert resumed.get_json()["data"]["status"] == "waiting_confirmation"

        # Workflow B -> cancelled (honored persisted cancel intent, NOT blocked!)
        state_b = client.get(f"{BASE}/{cancel_running['id']}").get_json()["data"]
        assert state_b["status"] == "cancelled"
        assert state_b["problem"] is None
        assert "cancel_requested" not in state_b
        assert state_b["stages"]["semantics"]["status"] == "rolled_back"
        assert state_b["history"][-1]["action"] == "cancel"
        assert state_b["history"][-1]["actor"] == "alice"


def test_async_create_and_generate_returns_202_without_polluting_input(tmp_path):
    app = create_app(
        testing=True,
        data_dir=tmp_path,
        settings_dir=tmp_path,
        concurrency_limit=1,
    )
    with provider(tmp_path) as calls, app.test_client() as client:
        res = client.post(f"{BASE}?async=1&generate=1", json=sample())
        assert res.status_code == 202, res.get_data(as_text=True)
        payload = res.get_json()
        assert payload["ok"] is True
        accepted = payload["data"]
        assert accepted["status"] == "running"
        assert accepted["sequence"] == 1
        assert "async" not in accepted["input"]
        assert "generate" not in accepted["input"]

        done = _wait_done(client, accepted["id"])
        assert done["status"] == "waiting_confirmation"
        assert done["graph"] and len(done["graph"]["tasks"]) == 4
        assert done["review"]["passed"] is True
        assert [c[1] for c in calls] == [
            "spec_semantic_review",
            "task_graph_generation",
            "task_graph_review",
        ]

        # Slot is released after background task finishes; sync mode remains 200
        sync_res = client.post(BASE, json=sample())
        assert sync_res.status_code == 200
        assert sync_res.get_json()["data"]["status"] == "ready"


def test_async_in_flight_cancel_records_intent_and_stops_subsequent_stages(tmp_path):
    app = create_app(
        testing=True,
        data_dir=tmp_path,
        settings_dir=tmp_path,
        concurrency_limit=1,
    )
    llm_entered = threading.Event()
    llm_release = threading.Event()
    observed_purposes: list[str] = []

    from spec2plan.plugins.model_review import client as llm_client

    orig_chat = llm_client.chat_completion

    def gated_chat(prov, messages, **kwargs):
        purpose = messages[0]["content"].split()[1].split("。")[0]
        observed_purposes.append(purpose)
        if len(observed_purposes) == 1:
            llm_entered.set()
            llm_release.wait(timeout=5.0)
        return orig_chat(prov, messages, **kwargs)

    with provider(tmp_path), patch(
        "taskplan_service.graph_model.chat_completion", side_effect=gated_chat
    ), app.test_client() as client:
        res = client.post(f"{BASE}?async=1&generate=1", json=sample())
        assert res.status_code == 202
        pid = res.get_json()["data"]["id"]
        assert llm_entered.wait(timeout=3.0)

        # Register cancel intent while workflow is running
        cancel_res = client.post(
            f"{BASE}/{pid}",
            json={
                "action": "cancel",
                "sequence": 1,
                "actor": "tester",
                "reason": "运行中取消测试",
                "confirmed": True,
            },
        )
        assert cancel_res.status_code == 202, cancel_res.get_data(as_text=True)
        cancel_data = cancel_res.get_json()["data"]
        assert cancel_data["status"] == "running"
        assert cancel_data["cancel_requested"]["actor"] == "tester"
        assert cancel_data["cancel_requested"]["reason"] == "运行中取消测试"

        # Let the in-flight LLM call return; worker must abort immediately before generation
        llm_release.set()
        done = _wait_done(client, pid)
        assert done["status"] == "cancelled"
        assert done["problem"] is None
        assert "cancel_requested" not in done
        assert observed_purposes == ["spec_semantic_review"]
        assert done["calls"][0]["status"] == "cancelled"
        assert done["history"][-1]["action"] == "cancel"
        assert done["history"][-1]["in_flight"] is True

        # Slot must be freed cleanly
        assert app.extensions["m5_graph"]["slots"].acquire(blocking=False)
        app.extensions["m5_graph"]["slots"].release()


def test_async_worker_unexpected_exception_marks_failed_not_blocked(tmp_path):
    app = create_app(
        testing=True,
        data_dir=tmp_path,
        settings_dir=tmp_path,
        concurrency_limit=1,
    )
    with patch.object(
        service, "advance_workflow", side_effect=RuntimeError("unexpected crash")
    ), app.test_client() as client:
        res = client.post(f"{BASE}?async=1", json=sample())
        assert res.status_code == 202
        pid = res.get_json()["data"]["id"]

        done = _wait_done(client, pid)
        assert done["status"] == "failed"
        assert done["problem"] is None
        assert "RuntimeError" in done["interrupted"]["reason"]

        # Slot released even after unexpected worker exception
        assert app.extensions["m5_graph"]["slots"].acquire(blocking=False)
        app.extensions["m5_graph"]["slots"].release()
