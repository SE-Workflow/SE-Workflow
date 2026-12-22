"""Task context is a prompt optimization, never verification evidence."""
import json

import pytest

from backend.features.task_execution.engine.agent_workspace import AgentWorkspace
from backend.features.task_execution.engine.coding_agent import (
    CodingAgent, _compact_history, normalize_verification,
)


@pytest.mark.parametrize("mode", ["execute", "verify"])
def test_task_context_retains_contract_and_can_fetch_omitted_text(tmp_path, mode):
    agent = CodingAgent(AgentWorkspace(tmp_path, initialize_git=False), None, mode=mode)
    design = "\n".join([
        "## 需求条目", "- FR-001 当前", "  - 验收：必须保留",
        "- FR-002 其他", "  - 验收：无关条件",
        "| DES-002 | 其他模块 | " + "x" * 15000 + " |",
        "| DES-001 | 本模块 | 关键设计 |", "## 约束", "不可联网",
    ])
    task = dict(id="B", requirement_ids=["FR-001"], design_ids=["DES-001"],
                acceptance="验收原文", verification_commands=["python test.py"],
                acceptance_checks=[dict(id="AC", text="验收原文", requires_command=True)])
    plan = [dict(id="A", name="上游"), dict(id="B", depends_on=["A"]),
            dict(id="C", name="下游", depends_on=["B"]), dict(id="D", name="无关任务")]
    msg = agent._build_messages(task, dict(design_context=design, plan=plan), feedback=[])[1]["content"]
    for value in ("上游", "下游", "验收原文", "python test.py", "必须保留", "关键设计", "不可联网"):
        assert value in msg
    assert "无关任务" not in msg and "无关条件" not in msg
    result, _ = agent._dispatch("read_context", {"offset": 200}, 1)
    assert result["content"] == design[200:4200]
    assert not agent._dispatch("read_context", {"offset": -1}, 2)[0]["ok"]
    report = dict(passed=True, checks=[dict(acceptance_id="AC", passed=True, evidence="read")])
    assert not normalize_verification(report, task["acceptance_checks"], agent.tool_events)["passed"]


@pytest.mark.parametrize("native", [True, False])
def test_history_only_shortens_older_successful_reads(native):
    def read(ok):
        data = {"ok": ok, "content": "x" * 5000, "path": "a.txt"}
        return dict(role="tool" if native else "user",
                    content=json.dumps(data if native else {"tool_result": data}))
    old, failure, latest = read(True), read(False), read(True)
    messages = [dict(role="assistant"), old, failure, dict(role="assistant"), latest]
    _compact_history(messages)
    assert len(old["content"]) < 2000
    assert "a.txt" in old["content"]
    assert failure == read(False) and latest == read(True)


@pytest.mark.parametrize("native", [True, False])
def test_execution_window_retains_full_recent_batches_and_task(native):
    from backend.features.task_execution.engine.coding_agent import _execution_window

    messages = [dict(role="system", content="rules"), dict(role="user", content="AC-1")]
    events = []
    for turn in range(1, 9):
        calls = [{"id": str(turn) + suffix} for suffix in ("a", "b")]
        messages.append(dict(role="assistant", content="call", tool_calls=calls if native else []))
        if native:
            messages.extend(dict(role="tool", tool_call_id=c["id"], content="x" * 2500) for c in calls)
        else:
            messages.append(dict(role="user", content="y" * 5000))
        events.append(dict(turn=turn, tool="run_command", args={"command": "check"},
                           ok=turn != 3, result={"error": "bad-check"}))
    window = _execution_window(messages, events)
    assert window[0] == messages[0]
    assert window[1]["content"].startswith("AC-1")
    assert "bad-check" in window[1]["content"]
    assert messages[1]["content"] == "AC-1"
    assert window[2]["role"] == "assistant"
    assert window[2:] == messages[-(len(window)-2):]
    assert len(window) < len(messages) and len(events) == 8


def test_varying_ranges_detect_repeated_lines_but_not_edits(tmp_path):
    agent = CodingAgent(AgentWorkspace(tmp_path, initialize_git=False), None)
    path = tmp_path / "notes.txt"
    path.write_text("one\ntwo\nthree", encoding="utf8")
    for turn, start in enumerate((1, 2, 3), 1):
        result, _ = agent._dispatch("read_file", {"path": path.name, "start_line": start}, turn)
    assert result["hint"] and agent._redundant_reads == 2
    path.write_text("one\nchanged\nthree", encoding="utf8")
    agent._dispatch("read_file", {"path": path.name}, 4)
    assert agent._redundant_reads == 0


@pytest.mark.parametrize("mode", ["execute", "verify"])
def test_rotating_commands_reset_on_progress_and_never_stop_verifier(tmp_path, mode):
    agent = CodingAgent(AgentWorkspace(tmp_path, initialize_git=False), None, mode=mode)

    def repeat():
        for cmd in ["a", "b"] * 3:
            agent._track_progress("run_command", dict(ok=True, command=cmd, output="ok"))

    repeat()
    assert agent._redundant_commands == (4 if mode == "execute" else 0)
    agent._track_progress("run_command", dict(ok=True, command="a", output="changed"))
    assert agent._redundant_commands == 0
    for name, ok in [("write_file", True), ("run_command", False)]:
        repeat()
        agent._track_progress(name, dict(ok=ok))
        assert not agent._command_results and agent._redundant_commands == 0
