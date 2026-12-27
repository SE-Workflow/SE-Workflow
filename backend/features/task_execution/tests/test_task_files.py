"""M5 task ownership and handoff checks using a local workspace only."""
import pytest

from backend.features.task_execution.engine.agent_workspace import AgentWorkspace, WorkspaceError
from backend.features.task_execution.engine.task_executor import ExecutorError
from backend.features.task_execution.engine.task_files import TaskFiles, snapshot


def test_verified_alias_is_read_only_and_changes_block_handoff(tmp_path):
    ws = AgentWorkspace(tmp_path, initialize_git=False)
    ws.write_file("src/alias.js", "original")
    source = {"verified": True, "file_manifest": snapshot(ws)}
    context = {"upstream_results": {"A": source}}
    task = {"handoffs": [{"source_task_id": "A", "predecessor_deliverable": "domain-core 源码",
                          "successor_input": "查询接口"}]}
    files = TaskFiles({}, "B", task, context, ws)
    assert files.protected("src/alias.js")
    assert "查询接口" in files.inputs[0] and "src/alias.js" in files.inputs[0]
    with pytest.raises(WorkspaceError, match="越界"):
        with files.protect_command():
            ws.write_file("src/alias.js", "changed")
    assert snapshot(ws) == source["file_manifest"]
    assert files.check(snapshot(ws))
    ws.write_file("src/alias.js", "drift")
    with pytest.raises(ExecutorError, match="内容变化"):
        TaskFiles({}, "B", task, context, ws)


def test_explicit_handoff_cannot_use_unrelated_file_or_unverified_result(tmp_path):
    ws = AgentWorkspace(tmp_path, initialize_git=False)
    ws.write_file("notes.txt", "notes")
    result = {"verified": True, "file_manifest": snapshot(ws)}
    context = {"upstream_results": {"A": result}}
    task = {"handoffs": [{"source_task_id": "A", "predecessor_deliverable": "entry.html"}]}
    with pytest.raises(ExecutorError, match="entry.html"):
        TaskFiles({}, "B", task, context, ws)
    result["verified"] = False
    with pytest.raises(ExecutorError, match="尚未通过"):
        TaskFiles({}, "B", task, context, ws)


def test_shared_module_and_explicit_paths(tmp_path):
    ws = AgentWorkspace(tmp_path, initialize_git=False)
    plan = {"tasks": [{"task_id": "A", "deliverables": ["state-store 读取", "src/a.js"]}]}
    task = {"deliverables": ["state-store 写入", "index.html 入口"]}
    files = TaskFiles(plan, "B", task, {}, ws)
    assert not files.protected("src/state-store.js")
    assert files.protected("src/a.js")
    assert files.check({}) == ["缺少约定交付文件 index.html"]
    assert files.check({"index.html": "digest"}) == []
