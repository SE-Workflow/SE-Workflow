from unittest.mock import patch

from backend.features.task_execution.engine.agent_workspace import (
    AgentWorkspace,
    core_command,
    windows_retry_commands,
)
from backend.features.task_execution.engine.coding_agent import normalize_verification

A, B = "python a.py", "python b.py"
CHAIN = f'{A}; echo "EXIT=$?"; {B}; echo "EXIT=$?"'


def check(events, identifier="AC"):
    return normalize_verification(
        {"passed": True, "checks": [{"acceptance_id": identifier, "passed": True, "evidence": "tested"}]},
        [{"id": identifier, "text": "check", "requires_command": True}], events,
    )["checks"][0]


def event(command, code=0, identifier="AC", **extra):
    return dict(tool="run_command", args=dict(command=command, acceptance_ids=[identifier]),
                ok=code == 0, result=dict(exit_code=code, **extra))


@patch("platform.system", return_value="Windows")
def test_split_requires_complete_later_success_per_id(system, tmp_path):
    workspace = AgentWorkspace(tmp_path, initialize_git=False)
    with patch("subprocess.run") as run:
        rejected = workspace.run_command(CHAIN)
        run.assert_not_called()
    assert rejected["retry_commands"] == [A, B]
    first = event(CHAIN, None)
    first["result"] = rejected
    partial = [event(B), first, event(A), event(B, identifier="OTHER")]
    assert not check(partial)["passed"]
    assert not check(partial + [event(B, 1), event("python unrelated.py")])["passed"]
    assert not check(partial + [event(B, timed_out=True)])["passed"]
    result = check(partial + [event(B)])
    assert result["passed"]
    assert [e["passed"] for e in result["tool_evidence"]] == [True, False, True, True]
    assert not check([event(CHAIN, 2, retry_commands=[A, B]), event(A), event(B)])["passed"]
    assert not check([event(CHAIN, None), event(A), event(B)])["passed"]
    assert not check([first, event(A), event(B), event(A, 1)])["passed"]
    assert not windows_retry_commands('python -c "import sys; print(sys.version)"')
    assert not windows_retry_commands('python a.py; echo unsafe; python b.py')


def test_retest_preserves_failure_and_other_checks():
    assert not check([event(A, 1), event(B)])["passed"]
    assert not check([event(A, 1), event(B, 1), event(A)])["passed"]
    result = check([event(A, 1), event(A)])
    assert result["passed"]
    assert len(result["tool_evidence"]) == 2
    with patch("platform.system", return_value="Linux"):
        assert not windows_retry_commands(CHAIN)


@patch("platform.system", return_value="Windows")
def test_windows_pipe_preflight_and_core_retest(system, tmp_path):
    workspace = AgentWorkspace(tmp_path, initialize_git=False)
    pipe = "python tools/verify_nfr001.py 2>&1 | tail -40"
    core = "python tools/verify_nfr001.py"
    with patch("subprocess.run") as run:
        rejected = workspace.run_command(pipe)
        run.assert_not_called()
    assert rejected["ok"] is False
    assert rejected["exit_code"] is None
    assert rejected["retry_commands"] == [core]
    assert core in rejected["error"]
    assert windows_retry_commands(pipe) == [core]
    assert core_command(pipe) == core

    preflight = event(pipe, None, turn=3)
    preflight["result"] = rejected
    result = check([preflight, event(core, 0, turn=4)])
    assert result["passed"]
    assert [e["passed"] for e in result["tool_evidence"]] == [False, True]
    assert not check([preflight])["passed"]
    assert "尚未逐条复测通过" in check([preflight])["error"]

    ps_pipe = "python tools/verify_nfr003.py 2>&1 | Select-Object -Last 60"
    assert windows_retry_commands(ps_pipe) == ["python tools/verify_nfr003.py"]
    with patch("platform.system", return_value="Linux"):
        assert not windows_retry_commands(pipe)
        assert core_command(pipe) == core


@patch("platform.system", return_value="Windows")
def test_shell_syntax_exit_255_superseded_by_later_core_success(system):
    pipe = "python tools/verify_nfr001.py 2>&1 | tail -40"
    core = "python tools/verify_nfr001.py"
    failed = event(
        pipe, 255,
        output="'tail' 不是内部或外部命令，也不是可运行的程序\r\n或批处理文件。",
    )
    failed["turn"] = 3
    success = event(core, 0)
    success["turn"] = 4
    result = check([failed, success])
    assert result["passed"]
    assert len(result["tool_evidence"]) == 2
    assert "壳层语法错误已由核心命令复测覆盖" in result["note"]

    # A workaround redirection running the same core script also supersedes the pipe error.
    workaround = event(
        f"{core} > out.txt 2>&1 & type out.txt | more +0", 0, output="[OK] PASS",
    )
    assert check([failed, workaround])["passed"]

    # A later failure of the core command is still binding.
    assert not check([failed, event(core, 1)])["passed"]
    # Real business failures (exit_code=1) are never superseded.
    business = event("python tools/verify_nfr001.py --strict", 1, output="AssertionError")
    business["turn"] = 3
    detail = check([business, success])
    assert not detail["passed"]
    assert "AssertionError" in detail["error"]
    assert "第 3 轮" in detail["error"]
    assert "exit_code=1" in detail["error"]
    assert detail["failed_tool"]["exit_code"] == 1


def test_inline_node_shell_quote_error_superseded_by_safe_probe_retest():
    broken = (
        'node -e "const fs=require(\'fs\');const h=fs.readFileSync(\'index.html\',\'utf8\');'
        'console.log(\'output#count tag:\',/<output id=\\"count\\"[^>]*>0<\\/output>/.test(h));'
        'console.log(\'buttons:\',(h.match(/<button id=\\"(increment|decrement|reset)\\" '
        'type=\\"button\\">/g)||[]).length);"'
    )
    safe = (
        'node -e "const fs=require(\'fs\');const h=fs.readFileSync(\'index.html\',\'utf8\');'
        'console.log(\'output-count-initial-zero:\',/<output id=.count.[^>]*>0<\\/output>/.test(h));'
        'console.log(\'native-buttons:\',(h.match(/<button id=.(increment|decrement|reset). '
        'type=.button.>/g)||[]).length);"'
    )
    failed = event(broken, 255, output="'decrement' 不是内部或外部命令，也不是可运行的程序")
    failed["turn"] = 5
    success = event(safe, 0, output="output-count-initial-zero: true\nnative-buttons: 3")
    success["turn"] = 6
    result = check([failed, success])
    assert result["passed"]
    assert len(result["tool_evidence"]) == 2
    assert "壳层语法错误已由核心命令复测覆盖" in result["note"]

    # An unrelated later success cannot cover a shell-broken inline probe.
    assert not check([failed, event('node -e "console.log(1)"', 0)])["passed"]
    # A real business failure of the inline probe stays binding.
    business = event(broken, 1, output="AssertionError")
    assert not check([business, success])["passed"]


def test_human_payload_exposes_failed_checks_and_blocked_downstream(tmp_path):
    from backend.features.task_execution.engine.agent_execution import (
        AgentExecutionManager,
        _downstream_tasks,
    )
    from backend.shared.config import Settings

    manager = AgentExecutionManager(settings=Settings(api_key="fixture"))
    session = {
        "run_id": "run-1",
        "plan_id": "plan-1",
        "workspace": str(tmp_path / "run-1"),
        "order": ["T09", "T12", "T16", "T17", "T20"],
        "predecessors": {
            "T09": [], "T12": [], "T16": ["T09", "T12"],
            "T17": ["T16"], "T20": ["T17"],
        },
        "tasks": {
            "T09": {"id": "T09", "name": "性能验收", "agent_name": "QA", "attempts": 9},
        },
        "stats": {},
        "events": [],
    }
    assert _downstream_tasks(session, "T09") == ["T16", "T17", "T20"]
    manager._sessions["plan-1"] = session

    pipe = "python tools/verify_nfr001.py 2>&1 | tail -40"
    core = "python tools/verify_nfr001.py"
    failed = event(pipe, 255, output="'tail' 不是内部或外部命令", identifier="local:T09:01")
    failed["turn"] = 3
    verification = normalize_verification(
        {"passed": True, "checks": [
            {"acceptance_id": "local:T09:01", "passed": True, "evidence": "tested"},
        ]},
        [{"id": "local:T09:01", "text": "Given/When/Then 原文", "requires_command": True}],
        [failed, event(core, 0, identifier="local:T09:01")],
    )
    assert verification["raw_passed"] is True
    assert verification["passed"] is True  # shell pipe error superseded by core rerun

    verifier_failure = normalize_verification(
        {"passed": True, "checks": [
            {"acceptance_id": "local:T09:01", "passed": True, "evidence": "tested"},
        ]},
        [{"id": "local:T09:01", "text": "Given/When/Then 原文", "requires_command": True}],
        [failed],
    )
    assert verifier_failure["raw_passed"] is True
    assert verifier_failure["passed"] is False
    manager._wait_for_human(
        "plan-1", "run-1", "T09", None, verifier_failure, 9, 2, evidence_breaker=True,
    )
    human = session["human"]
    assert human["headline"].startswith("独立验收已判定通过")
    assert human["category"] == "evidence_validation_breaker"
    assert human["raw_passed"] is True
    assert "exit_code=255" in human["problem"]
    assert human["failed_checks"][0]["acceptance_id"] == "local:T09:01"
    assert human["failed_checks"][0]["failed_tool"]["turn"] == 3
    assert human["blocked_downstream"] == ["T16", "T17", "T20"]
    assert "T16、T17、T20" in human["options"][1]["description"]

    manager._fail_task_as_human(
        "plan-1", "run-1", "T09", "执行 Agent 调用失败", "模型接口返回错误（HTTP 402）", attempt=9,
    )
    llm_human = session["human"]
    assert llm_human["category"] == "llm_error"
    assert "HTTP 402" in llm_human["headline"]
    assert llm_human["blocked_downstream"] == ["T16", "T17", "T20"]
