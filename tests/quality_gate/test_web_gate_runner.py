"""网页端「运行全部测试」按钮的后端契约：触发、状态查询、并发互斥、归档与报告下载。"""
import json
import subprocess
import threading
import time

import pytest

import backend.app.main as main


@pytest.fixture(autouse=True)
def reset_gate_state():
    def reset():
        with main._GATE_RUN_LOCK:
            main._GATE_RUN_STATE.update(
                running=False,
                started_at=None,
                finished_at=None,
                exit_code=None,
                log="",
            )

    reset()
    yield
    reset()


@pytest.fixture()
def client():
    return main.app.test_client()


def _wait_idle(client, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = client.get("/api/testing/status").get_json()
        if not status["running"]:
            return status
        time.sleep(0.05)
    pytest.fail("门禁状态未在时限内结束")


def test_status_reports_idle_contract(client):
    status = client.get("/api/testing/status").get_json()
    assert status["running"] is False
    assert status["command"] == "python tests/quality_gate/run_all.py"


def test_run_endpoint_executes_gate_and_reports_log(client, monkeypatch):
    calls = []

    def fake_run(cmd, **_kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="门禁结果：全部通过", stderr="")

    monkeypatch.setattr(main.subprocess, "run", fake_run)

    started = client.post("/api/testing/run")
    assert started.status_code == 202
    assert started.get_json()["running"] is True

    status = _wait_idle(client)
    assert status["exit_code"] == 0
    assert "全部通过" in status["log_tail"]
    assert any("run_all.py" in str(part) for part in calls[0])


def test_web_run_archives_history(client, monkeypatch, tmp_path):
    history = tmp_path / "history"
    monkeypatch.setattr(main, "GATE_HISTORY_DIR", history)

    def fake_run(cmd, **_kwargs):
        return subprocess.CompletedProcess(cmd, 0, stdout="归档测试输出", stderr="")

    monkeypatch.setattr(main.subprocess, "run", fake_run)
    assert client.post("/api/testing/run").status_code == 202
    _wait_idle(client)

    logs = sorted(history.glob("gate-*.log"))
    records = sorted(history.glob("gate-*.json"))
    assert logs and records, "网页触发的运行必须归档日志与元数据"
    assert "归档测试输出" in logs[-1].read_text(encoding="utf-8")
    assert json.loads(records[-1].read_text(encoding="utf-8"))["exit_code"] == 0


def test_report_endpoint_returns_downloadable_markdown(client, monkeypatch, tmp_path):
    history = tmp_path / "history"
    history.mkdir()
    (history / "gate-20261222-093302.log").write_text("历史运行输出", encoding="utf-8")
    monkeypatch.setattr(main, "GATE_HISTORY_DIR", history)
    monkeypatch.setattr(
        main,
        "_quality_summary",
        lambda: {
            "available": True,
            "generated_at": "2026-12-22T09:33:02+08:00",
            "failed": False,
            "suites": [
                {
                    "name": "M6 测试模块",
                    "label": "M6 测试模块",
                    "collected": 739,
                    "passed": 734,
                    "failed": 0,
                    "skipped": 5,
                }
            ],
            "total_collected": 739,
            "total_passed": 734,
            "total_failed": 0,
            "total_skipped": 5,
        },
    )

    response = client.get("/api/testing/report")

    assert response.status_code == 200
    assert "attachment" in response.headers["Content-Disposition"]
    assert response.headers["Content-Disposition"].endswith('.md"')
    body = response.get_data(as_text=True)
    assert "质量门禁报告" in body
    assert "M6 测试模块" in body
    assert "全部通过" in body
    assert "历史运行输出" in body


def test_concurrent_run_is_rejected(client, monkeypatch):
    release = threading.Event()

    def blocking_run(cmd, **_kwargs):
        release.wait(5)
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(main.subprocess, "run", blocking_run)
    try:
        assert client.post("/api/testing/run").status_code == 202
        second = client.post("/api/testing/run")
        assert second.status_code == 409
        assert "正在运行" in second.get_json()["error"]
    finally:
        release.set()
    _wait_idle(client)