from unittest.mock import patch

from backend.features.task_execution.engine.agent_workspace import AgentWorkspace, windows_retry_commands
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
