"""Windows 子进程卫生：Node 启动所需的系统环境不能被调用方清空，临时树用后即删。

对应 2026-12-22 修复：M5 以最小 env 启动 Node，缺 SystemRoot 导致 CSPRNG 断言崩溃。
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
M5_ENGINE = REPO_ROOT / "backend" / "features" / "task_planning" / "engine"
if str(M5_ENGINE) not in sys.path:
    sys.path.insert(0, str(M5_ENGINE))

from taskplan_service import openspec_input  # noqa: E402

TREE = {"config.yaml": "schema: spec-driven\n"}


def _recording_run(calls):
    def run(cmd, **kwargs):
        calls.append({"cmd": cmd, **kwargs})
        stdout = "9.9.9" if "--version" in cmd else '{"valid": true}'
        return subprocess.CompletedProcess(cmd, 0, stdout=stdout, stderr="")

    return run


@pytest.mark.skipif(os.name != "nt", reason="Windows 专属的环境变量缺陷")
def test_node_env_survives_caller_clearing(monkeypatch):
    if shutil.which("node") is None:
        pytest.skip("本机未安装 Node")
    for key in openspec_input._NODE_SYSTEM_ENV:
        monkeypatch.delenv(key, raising=False)
    calls = []
    monkeypatch.setattr(openspec_input.subprocess, "run", _recording_run(calls))

    report = openspec_input._cli(TREE, "demo-change")

    assert report["cli"] == "9.9.9"
    env = calls[0]["env"]
    assert env.get("SystemRoot"), "SystemRoot 丢失会让 Node 在初始化阶段直接崩溃"
    assert env["PATH"]
    assert env["HOME"] == env["XDG_CONFIG_HOME"] == calls[0]["cwd"]
    assert env["OPENSPEC_TELEMETRY"] == "0"
    assert env["NO_COLOR"] == "1"
    assert env["CI"] == "1"


def test_each_call_uses_isolated_tree_and_cleans_up(monkeypatch):
    calls = []
    monkeypatch.setattr(openspec_input.subprocess, "run", _recording_run(calls))

    openspec_input._cli(TREE, "demo-change")
    openspec_input._cli(TREE, "demo-change")

    folders = {call["cwd"] for call in calls}
    assert len(folders) == 2, "两次调用必须使用相互独立的临时目录"
    assert all(not Path(folder).exists() for folder in folders), "临时树在返回前必须删除"


def test_cli_timeout_is_reported_not_swallowed(monkeypatch):
    if shutil.which("node") is None:
        pytest.skip("本机未安装 Node")

    def timeout_run(cmd, **_kwargs):
        raise subprocess.TimeoutExpired(cmd, 25)

    monkeypatch.setattr(openspec_input.subprocess, "run", timeout_run)
    with pytest.raises(ValueError, match="25 秒"):
        openspec_input._cli(TREE, "demo-change")