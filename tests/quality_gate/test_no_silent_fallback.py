"""回归：模型未就绪时必须显式报错，不得静默降级成 Mock。

思路借鉴 Harnessless 的 no-silent-fallback 用例（仅借鉴设计，无代码拷贝）。
"""
import os
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
M5_ENGINE = REPO_ROOT / "backend" / "features" / "task_planning" / "engine"
if str(M5_ENGINE) not in sys.path:
    sys.path.insert(0, str(M5_ENGINE))

from idea2req.config import ModelSettings  # noqa: E402
from idea2req.model import make_openai_client  # noqa: E402
from taskplan_service.api import create_app  # noqa: E402

KEYS = ("MODEL_API_KEY", "OPENAI_API_KEY", "LLM_API_KEY")


def test_m1_missing_model_key_raises_instead_of_mock(monkeypatch):
    for name in KEYS:
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(ValueError, match="MODEL_API_KEY"):
        make_openai_client(ModelSettings())


def test_m5_missing_model_key_stops_instead_of_mock(tmp_path):
    app = create_app(testing=True, data_dir=tmp_path, settings_dir=tmp_path)
    fixture = M5_ENGINE / "tests" / "fixtures" / "sdd" / "design-v001.md"
    payload = {
        "spec_text": fixture.read_text(encoding="utf-8"),
        "source_name": "design-v001.md",
        "calendar": {"start_date": "2026-12-18", "holidays": ["2026-12-21"]},
    }
    with (
        patch.dict(os.environ, {"PATH": os.environ["PATH"]}, clear=True),
        app.test_client() as client,
    ):
        response = client.post("/api/v1/task-plans/workflows", json=payload)
    assert response.status_code == 422
    assert response.get_json()["data"]["problem"]["type"] == "model_not_configured"