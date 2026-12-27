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

def test_staged_delivery_requires_integration_and_final_runtime_evidence(tmp_path):
    from backend.features.task_execution.engine.execution_runtime import ExecutionManager

    def verify(ids, command):
        return [
            ("run_command", {"command": command, "acceptance_ids": ids}),
            ("submit_verification", {"passed": True, "summary": "checked", "checks": [
                {"acceptance_id": key, "passed": True, "evidence": "assertions passed"}
                for key in ids
            ]}),
        ]

    edge = {"source_task_id": "T1", "target_task_id": "T2",
            "predecessor_deliverable": "entry.txt", "successor_input": "输入"}
    plan = {"tasks": [
        dict(TASK["m5"], task_type="implementation", task_id="T1"),
        dict(task_id="T2", task_type="integration", acceptance_criteria=["读取输入"]),
    ], "dependencies": [edge]}
    command = """python -c "assert open('entry.txt').read() == 'ok'" """.strip()
    final_ids = [f"delivery:{i:02d}" for i in range(1, 5)]
    model = Replay([WRITE, DONE] + verify(["local:T1:01"], command) + [
        ("write_file", {"path": "README.md", "content": "Read entry.txt"}),
        DONE,
    ] + verify(["local:T2:01"], command) + verify(["integration:T2:01"], command) + verify(
        final_ids, """python -c "assert open('README.md').read() and open('entry.txt').read() == 'ok'" """.strip()
    ))
    runner = AgentTaskExecutor(SimpleNamespace(workspace_root=tmp_path), plan=plan, llm_factory=lambda _: model)
    first = runner.execute(TASK, CTX)
    assert first["verified"] and set(first["verification"]["stages"]) == {"task"}
    second = runner.execute({"id": "T2", "m5": dict(plan["tasks"][1], handoffs=[edge])},
                            dict(CTX, upstream_results={"T1": first}))
    assert second["verified"] and second["verification"]["stages"]["integration"]["passed"]
    session = dict(CTX, order=["T1", "T2"], requirement="read entry.txt", events=[], tasks={
        key: dict(id=key, status="completed", result=result)
        for key, result in [("T1", first), ("T2", second)]
    })
    manager = ExecutionManager()
    manager._session_executors["test"] = runner
    integration = second["checks"].pop()
    calls = len(model.requests)
    manager._finalize(session)
    assert session["status"] == "failed" and not session["delivery"]["passed"]
    assert len(model.requests) == calls
    second["checks"].append(integration)
    manager._finalize(session)
    assert session["status"] == "completed", session["delivery"]
    assert len(session["delivery"]["checks"]) == 4
    model.steps = iter(verify(final_ids, """python -c "assert False" """.strip()))
    manager._finalize(session)
    assert session["status"] == "failed" and not session["delivery"]["passed"]

def test_failed_integration_preserves_task_evidence_and_blocks_checkpoint(tmp_path):
    edge = {"source_task_id": "A", "target_task_id": "B",
            "predecessor_deliverable": "input.txt", "successor_input": "输入"}
    plan = {"tasks": [{"task_id": "A", "task_type": "implementation"},
                      {"task_id": "B", "task_type": "test"}], "dependencies": [edge]}
    model = Replay([
        DONE,
        ("run_command", {"command": """python -c "assert open('input.txt').read() == 'ok'" """.strip(),
                         "acceptance_ids": ["local:B:01"]}),
        ("submit_verification", {"passed": True, "summary": "任务通过", "checks": [
            {"acceptance_id": "local:B:01", "passed": True, "evidence": "file read"}]}),
        ("run_command", {"command": """python -c "assert False" """.strip(),
                         "acceptance_ids": ["integration:B:01"]}),
        ("submit_verification", {"passed": False, "summary": "接入失败", "checks": [
            {"acceptance_id": "integration:B:01", "passed": False, "error": "failed"}]}),
    ])
    runner = AgentTaskExecutor(SimpleNamespace(workspace_root=tmp_path), plan=plan, llm_factory=lambda _: model)
    runner._workspace(**CTX).write_file("input.txt", "ok")
    result = runner.execute({"id": "B", "m5": {"acceptance_criteria": ["可读"], "handoffs": [edge]}},
                            dict(CTX, upstream_results={"A": {"verified": True, "artifacts": ["input.txt"]}}))
    assert result["verification"]["stages"]["task"]["passed"]
    assert not result["verification"]["stages"]["integration"]["passed"]
    assert result["checks"][1]["tool_evidence"][0]["exit_code"] == 1
    assert not result["verified"] and not result["checkpoint"]
    assert result["usage"]["total_tokens"] == 50


def test_repeated_failed_ids_without_file_progress_pauses(tmp_path):
    failure = ("submit_verification", {"passed": False, "summary": "missing", "checks": [
        {"acceptance_id": "local:T1:01", "passed": False, "error": "missing"}
    ]})
    model = Replay([WRITE, DONE, failure, DONE, failure])
    runner = executor(tmp_path, model)
    first = runner.execute(TASK, CTX)
    assert not first["needs_human"]
    second = runner.execute(dict(TASK, last_feedback={"result": first}), CTX)
    assert second["needs_human"] and not second["verified"]
    assert "连续两轮" in second["error"]


def test_verification_transport_error_rechecks_without_rewriting(tmp_path):
    from backend.shared.engine.llm_client import LLMError

    class Disconnect(Replay):
        def chat(self, messages, **kwargs):
            if len(self.requests) == 2:
                raise LLMError("connection interrupted")
            return super().chat(messages, **kwargs)

    failed = executor(tmp_path, Disconnect([WRITE, DONE])).execute(TASK, CTX)
    assert failed["needs_human"] and failed["recheck_files"]
    model = Replay([
        ("run_command", {"command": """python -c "assert open('entry.txt').read() == 'ok'" """.strip(),
                         "acceptance_ids": ["local:T1:01"]}),
        ("submit_verification", {"passed": True, "summary": "ok", "checks": [
            {"acceptance_id": "local:T1:01", "passed": True, "evidence": "read ok"}]}),
    ])
    result = executor(tmp_path, model).execute(dict(TASK, last_feedback={"result": failed}), CTX)
    assert result["verified"] and result["recheck_only"] and len(model.requests) == 2
