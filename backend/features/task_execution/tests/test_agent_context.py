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
