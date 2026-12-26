"""只安装 M5 包即可运行的独立回归；不得导入仓库根 taskplan_m5/engine/app。"""

from __future__ import annotations

import tempfile
from pathlib import Path

from taskplan_service.api import create_app
from taskplan_service.graph_contract import schema


def test_standalone_api_exposes_only_m5_v2() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        app = create_app(
            testing=True,
            data_dir=Path(tmp) / "data",
            settings_dir=Path(tmp) / "settings",
        )
        client = app.test_client()
        health = client.get("/api/v1/health")
        assert health.status_code == 200
        assert health.get_json()["data"]["engine"] == "spec2plan-m5-v2"
        assert client.get("/api/v1/task-plans/schema").get_json() == schema()
        assert client.post("/api/v1/task-plans/from-spec", json={}).status_code == 404
        assert client.post("/api/v1/task-plans/generate", json={}).status_code == 404


def test_standalone_workflow_input_gate_without_studio() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        app = create_app(
            testing=True,
            data_dir=Path(tmp) / "data",
            settings_dir=Path(tmp) / "settings",
        )
        response = app.test_client().post(
            "/api/v1/task-plans/workflows",
            json={"spec_text": "# Demo\n## 需求\n- FR-001 必须记录请求。\n验收：返回编号。"},
        )
        assert response.status_code == 422
        assert response.get_json()["data"]["problem"]["stage_id"] == "input"