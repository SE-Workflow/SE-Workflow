"""M5 V2 内置执行路径离线回放。"""
import json
from types import SimpleNamespace

from backend.features.task_execution.engine.agent_task_executor import AgentTaskExecutor
from backend.shared.engine.llm_client import ChatResult


class Replay:
    settings = SimpleNamespace(model="offline", temperature=0)

    def __init__(self, steps):
        self.steps = iter(steps)
        self.requests = []

    def chat(self, messages, **kwargs):
        self.requests.append(str(messages))
        name, args = next(self.steps)
        return ChatResult(content="", model="offline", usage={"total_tokens": 10}, tool_calls=[{
            "id": str(len(self.requests)), "type": "function",
            "function": {"name": name, "arguments": json.dumps(args)},
        }])


TASK = {"id": "T1", "name": "创建入口", "m5": {
    "deliverables": ["entry.txt"], "acceptance_criteria": ["内容正确"]}}
CTX = {"plan_id": "test", "run_id": "retry"}
WRITE = ("write_file", {"path": "entry.txt", "content": "ok"})
DONE = ("submit_task", {"summary": "已写入"})


def executor(root, model):
    return AgentTaskExecutor(SimpleNamespace(workspace_root=root),
                             plan={"source": {"files": {"design.md": "demo" * 500}}},
                             llm_factory=lambda _: model)


def test_idle_then_recover_with_real_command(tmp_path):
    model = Replay([("read_context", {"offset": i * 100}) for i in range(6)] + [
        WRITE, DONE,
        ("run_command", {"command": """python -c "assert open('entry.txt').read() == 'ok'" """.strip(),
                         "acceptance_ids": ["local:T1:01"]}),
        ("submit_verification", {"passed": True, "summary": "checked", "checks": [
            {"acceptance_id": "local:T1:01", "passed": True, "evidence": "command passed"}]}),
    ])
    first = executor(tmp_path, model).execute(TASK, CTX)
    assert not first["verified"] and len(model.requests) == 6
    assert first["usage"]["total_tokens"] == 60
    assert "read_context" in first["failure_reason"]
    second = executor(tmp_path, model).execute(dict(TASK, last_feedback={
        "result": first, "note": "保留接口"}), CTX)
    assert all(s in model.requests[6] for s in ("循环保护", "先落盘", "保留接口"))
    assert second["verified"] and second["checks"][0]["tool_evidence"]


def test_verifier_loop_preserves_error_and_git_baseline(tmp_path):
    model = Replay([WRITE, DONE] + [("run_command", {
        "command": """python -c "assert False, 'boot_error'" """.strip()})] * 5)
    runner = executor(tmp_path, model)
    ws = runner._workspace(**CTX)
    head = ws._git("rev-parse", "HEAD").stdout
    result = runner.execute(TASK, CTX)
    assert not result["verified"] and not result["checkpoint"]
    assert "循环" in result["failure_reason"] and "boot_error" in result["failure_reason"]
    assert result["usage"]["total_tokens"] == 70
    assert not result["checks"][0]["tool_evidence"]
    (ws.root / "__pycache__").mkdir(exist_ok=True)
    (ws.root / "__pycache__/test.pyc").write_bytes(b"x")
    reopened = executor(tmp_path, model)._workspace(**CTX)
    assert reopened._git("rev-parse", "HEAD").stdout == head
    assert reopened.changed_files() == ["entry.txt"]
    assert reopened._git("diff", "--cached", "--quiet").returncode == 0


def test_timeout_returns_with_output(tmp_path):
    ws = executor(tmp_path, Replay([]))._workspace(**CTX)
    result = ws.run_command("""python -u -c "import time; print('started'); time.sleep(15)" """.strip(), timeout=2)
    assert result["timed_out"] and result["exit_code"] != 0
    assert "started" in result["output"] and result["duration_ms"] < 12000
