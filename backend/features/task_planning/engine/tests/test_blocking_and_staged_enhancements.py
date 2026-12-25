"""Tests for P0/P1/P2 anti-blocking, cancellation, WAL, defaults, quote normalization,
M1 shared readiness, service_busy 409 code, and staged module-by-module generation."""

from __future__ import annotations

import http.server
import json
import sqlite3
import sys
import threading
import time
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[5]
MODULE_ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(MODULE_ROOT), str(ROOT / "backend/features/design_spec/engine")]

from graph_fixture import REVIEW, graph, sample  # noqa: E402
from spec2plan.plugins.model_review.client import LLMError, chat_completion  # noqa: E402
from spec2plan.plugins.model_review.settings import (  # noqa: E402
    DEFAULT_PROVIDER_MAX_TOKENS,
    DEFAULT_PROVIDER_TIMEOUT_SECONDS,
    ModelSettingsStore,
)
from taskplan_service.api import create_app  # noqa: E402
from taskplan_service.graph_contract import repair_reference_line_detail  # noqa: E402
from taskplan_service.graph_store import Versions  # noqa: E402
from taskplan_service.graph_workflow import Workflow, initial  # noqa: E402
from taskplan_service.refinement_batches import max_refinement_requests  # noqa: E402


def _reply(payload, *, finish_reason="stop", usage=None):
    return {
        "request_id": "req-test",
        "content": json.dumps(payload, ensure_ascii=False),
        "model": "test-model",
        "finish_reason": finish_reason,
        "usage": usage or {"input_tokens": 100, "output_tokens": 200, "known": True},
        "latency_ms": 5.0,
    }


def _env_provider(monkeypatch, tmp_path):
    monkeypatch.setenv("SPEC2PLAN_SETTINGS_DIR", str(tmp_path))
    monkeypatch.setenv("LLM_BASE_URL", "http://127.0.0.1:9999/v1")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.setenv("LLM_API_KEY", "sk-test")
    monkeypatch.delenv("LLM_MOCK_MODE", raising=False)


def test_provider_defaults_raised_to_16384_and_300s(tmp_path):
    store = ModelSettingsStore(tmp_path)
    saved = store.save(
        {
            "revision": 0,
            "active_provider": "custom",
            "providers": [
                {
                    "id": "custom",
                    "name": "Custom",
                    "base_url": "http://127.0.0.1:11434/v1",
                    "model": "qwen2.5",
                }
            ],
        }
    )
    row = saved["providers"][0]
    assert row["max_tokens"] == DEFAULT_PROVIDER_MAX_TOKENS == 16384
    assert row["timeout_seconds"] == DEFAULT_PROVIDER_TIMEOUT_SECONDS == 300


def test_sqlite_wal_mode_enabled(tmp_path):
    repo = Versions(tmp_path)
    state = initial(None, {"action": "new", "input": sample()})
    repo.reserve(state)
    with sqlite3.connect(repo.path) as conn:
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
    assert mode.lower() == "wal"


def test_normalized_unique_quote_repairs_whitespace_and_punctuation():
    source = {
        "files": {
            "design.md": "# 软件设计规格 SDD-001\n\n### DES-001 订单创建\n- 验收：提交订单后，返回编号（200）。\n"
        }
    }
    ref = {
        "source_file": "design.md",
        "section": "DES-001 订单创建",
        "heading_path": ["软件设计规格 SDD-001", "DES-001 订单创建"],
        "line": 1,
        "quote": "验收: 提交订单后,  返回编号(200)",
        "source_type": "design",
    }
    line, method = repair_reference_line_detail(ref, source)
    assert line == 4
    assert method == "L1_normalized_quote"
    assert ref["quote"] == "验收：提交订单后，返回编号（200）"


def test_normalized_quote_skips_ambiguous_matches():
    source = {
        "files": {
            "design.md": "行一：返回状态码（200）\n行二：返回状态码（200）\n"
        }
    }
    ref = {
        "source_file": "design.md",
        "section": "design.md",
        "heading_path": ["design.md"],
        "line": 1,
        "quote": "返回状态码(200)",
        "source_type": "design",
    }
    line, method = repair_reference_line_detail(ref, source)
    assert line is None and method is None


def test_truncated_output_retries_once_and_recovers(monkeypatch, tmp_path):
    _env_provider(monkeypatch, tmp_path)
    g = graph()
    partial = _reply(g, finish_reason="length", usage={"output_tokens": 8100})
    responses = [_reply(REVIEW), partial, _reply(g), _reply(REVIEW)]
    with patch("taskplan_service.graph_model.chat_completion", side_effect=responses) as mock_call:
        state = Workflow(test=True).run(
            initial(None, {"action": "new", "input": sample()}),
            {"action": "new", "input": sample(), "generate": True},
        )
    assert state["status"] == "waiting_confirmation"
    assert mock_call.call_count == 4
    assert any("model_truncated" in a["error"] for a in state["attempts"])


def test_max_refinement_requests_configurable(monkeypatch):
    monkeypatch.delenv("M5_MAX_REFINE_REQUESTS", raising=False)
    assert max_refinement_requests() == 12
    monkeypatch.setenv("M5_MAX_REFINE_REQUESTS", "24")
    assert max_refinement_requests() == 24
    monkeypatch.setenv("M5_MAX_REFINE_REQUESTS", "999")
    assert max_refinement_requests() == 64


def test_service_busy_409_returns_explicit_code(tmp_path):
    app = create_app(testing=True, data_dir=tmp_path, settings_dir=tmp_path, concurrency_limit=1)
    slots = app.extensions["m5_graph"]["slots"]
    assert slots.acquire(blocking=False)
    try:
        with app.test_client() as client:
            res = client.post("/api/v1/task-plans/workflows", json=sample())
            assert res.status_code == 409
            body = res.get_json()
            assert body["ok"] is False
            assert body["data"]["code"] == "service_busy"
    finally:
        slots.release()


def test_chat_completion_aborts_immediately_on_cancel_event():
    """Setting cancel_event calls conn.close() immediately and raises model_cancelled without waiting."""
    entered = threading.Event()
    closed = threading.Event()

    class _FakeBlockingConn:
        def __init__(self):
            self.sock = None

        def request(self, method, path, body=None, headers=None):
            return None

        def getresponse(self):
            entered.set()
            if closed.wait(timeout=10.0):
                raise OSError("connection closed by cancel watcher")
            raise TimeoutError("timed out")

        def close(self):
            closed.set()

    cancel_event = threading.Event()

    def _trigger_cancel():
        if entered.wait(timeout=3.0):
            time.sleep(0.05)
            cancel_event.set()

    canceller = threading.Thread(target=_trigger_cancel, daemon=True)
    canceller.start()
    started = time.monotonic()
    try:
        with patch(
            "spec2plan.plugins.model_review.client._open_connection",
            return_value=_FakeBlockingConn(),
        ):
            with pytest.raises(LLMError) as exc_info:
                chat_completion(
                    {
                        "base_url": "http://127.0.0.1:9999/v1",
                        "model": "slow-model",
                        "api_key": "",
                        "timeout_seconds": 30,
                    },
                    [{"role": "user", "content": "hi"}],
                    cancel_event=cancel_event,
                )
        elapsed = time.monotonic() - started
        assert exc_info.value.code == "model_cancelled"
        assert closed.is_set()
        assert elapsed < 3.0
    finally:
        closed.set()
        canceller.join(timeout=1.0)


def test_staged_generation_end_to_end(monkeypatch, tmp_path):
    _env_provider(monkeypatch, tmp_path)
    full = graph()
    mod_id = full["modules"][0]["module_id"]
    skeleton = {
        "modules": full["modules"],
        "work_packages": full["work_packages"],
        "module_scopes": [
            {
                "module_id": mod_id,
                "requirement_ids": sorted(
                    {rid for t in full["tasks"] for rid in t["requirement_ids"]}
                ),
                "design_ids": sorted({did for t in full["tasks"] for did in t["design_ids"]}),
            }
        ],
    }
    module_slice = {
        "module_id": mod_id,
        "tasks": full["tasks"],
        "dependencies": full["dependencies"],
    }
    responses = [
        _reply(REVIEW),  # spec_semantic_review
        _reply(skeleton),  # staged skeleton
        _reply(module_slice),  # staged module_slice (single module -> skips cross_edges)
        _reply(REVIEW),  # task_graph_review
    ]
    payload = {**sample(), "staged_generation": True}
    with patch("taskplan_service.graph_model.chat_completion", side_effect=responses) as mock_call:
        state = Workflow(test=True).run(
            initial(None, {"action": "new", "input": payload}),
            {"action": "new", "input": payload, "generate": True},
        )
    assert state["status"] == "waiting_confirmation", state.get("problem")
    assert mock_call.call_count == 4
    assert state["stages"]["generate"]["validation_result"].get("staged_generation") is True
    assert len(state["graph"]["tasks"]) == len(full["tasks"])


def test_shared_spec_readiness_catches_vague_and_missing_acceptance():
    from backend.shared.spec_readiness import (
        check_design_module_readiness,
        check_requirement_readiness,
    )

    req_errors = check_requirement_readiness("FR-001", "处理订单 TBD", [])
    assert len(req_errors) == 2
    assert any("缺少验收条件" in msg for msg in req_errors)
    assert any("TBD" in msg for msg in req_errors)

    mod_errors = check_design_module_readiness("DES-001", ["具体行为待补充"], ["AC-FR-001-01：返回 200"])
    assert len(mod_errors) == 1
    assert "待补充" in mod_errors[0]
