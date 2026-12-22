"""回归：模型/CLI 未就绪时必须显式报错，不得静默降级成 Mock 或跳过校验。

思路借鉴 Harnessless 的 no-silent-fallback 用例（仅借鉴设计，无代码拷贝）。
"""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
M5_ENGINE = REPO_ROOT / "backend" / "features" / "task_planning" / "engine"
if str(M5_ENGINE) not in sys.path:
    sys.path.insert(0, str(M5_ENGINE))

from idea2req.config import ModelSettings  # noqa: E402
from idea2req.model import make_openai_client  # noqa: E402
from taskplan_service import openspec_input  # noqa: E402

KEYS = ("MODEL_API_KEY", "OPENAI_API_KEY", "LLM_API_KEY")


def test_m1_missing_model_key_raises_instead_of_mock(monkeypatch):
    for name in KEYS:
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(ValueError, match="MODEL_API_KEY"):
        make_openai_client(ModelSettings())





def test_m5_missing_node_is_loud(monkeypatch):
    monkeypatch.setattr(openspec_input.shutil, "which", lambda _name: None)
    with pytest.raises(ValueError, match="npm ci"):
        openspec_input._cli({"config.yaml": "schema: spec-driven\n"}, "demo-change")


def test_m5_openspec_cli_failure_propagates_stderr(monkeypatch):
    if shutil.which("node") is None:
        pytest.skip("本机未安装 Node，跳过 CLI 失败路径")

    def failing_run(cmd, **_kwargs):
        return subprocess.CompletedProcess(cmd, 2, stdout="", stderr="模拟 Node 崩溃")

    monkeypatch.setattr(openspec_input.subprocess, "run", failing_run)
    with pytest.raises(ValueError) as raised:
        openspec_input._cli({"config.yaml": "schema: spec-driven\n"}, "demo-change")
    message = str(raised.value)
    assert "openspec validate" in message
    assert "模拟 Node 崩溃" in message