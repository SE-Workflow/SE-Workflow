"""M5 发布任务执行适配层测试：模拟推进、HTTP 上下文、人工干预与 Flask 接口。"""

from __future__ import annotations

import json
import tempfile
import time
import unittest
from collections import deque
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from backend.app.main import app
from backend.features.task_execution.engine.agent_task_executor import AgentTaskExecutor
from backend.features.task_planning.engine.taskplan_service.graph_store import Versions
from backend.integrations.se_workflow_studio import m5_execution
from backend.integrations.se_workflow_studio.m5_execution import ReleaseManager
from backend.shared.config import Settings
from backend.shared.engine.llm_client import ChatResult

PID = "p" + "a" * 32
SOURCE_HASH = "s" * 64
GRAPH_HASH = "g" * 64


def _m5_plan():
    return {
        "source": {
            "goal": "实现示例系统",
            "requirements": {
                "FR-001": {
                    "id": "FR-001",
                    "title": "接口与页面",
                    "acceptance": {"AC-001": "接口返回 200"},
                }
            },
            "metadata": {"run_mode": "provider"},
        },
        "resource_plan": {
            "agents": {
                "api-engineer": {"name": "API Engineer"},
                "frontend": {"name": "Frontend Agent"},
            }
        },
        "tasks": [
            {
                "task_id": "T1",
                "task_name": "接口实现",
                "priority": "P0",
                "task_description": "实现接口",
                "acceptance_criteria": ["接口返回 200"],
                "task_inputs": ["设计规格"],
                "deliverables": ["接口代码"],
                "verification_method": "自动化测试",
                "resource_requirements": {"agent": "api-engineer"},
                "requirement_ids": ["FR-001"],
                "acceptance_ids": ["AC-001"],
                "design_ids": ["DES-001"],
                "source_refs": [{"quote": "接口返回 200"}],
            },
            {
                "task_id": "T2",
                "task_name": "页面接入",
                "priority": "P1",
                "task_description": "接入接口",
                "acceptance_criteria": ["页面显示接口结果"],
                "task_inputs": ["接口代码"],
                "deliverables": ["前端页面"],
                "verification_method": "手工验收",
                "resource_requirements": {"agent": "frontend"},
                "requirement_ids": ["FR-001"],
                "acceptance_ids": ["AC-001"],
                "design_ids": ["DES-001"],
                "source_refs": [{"quote": "页面显示接口结果"}],
            },
        ],
        "dependencies": [
            {
                "source_task_id": "T1",
                "target_task_id": "T2",
                "predecessor_deliverable": "接口代码",
                "successor_input": "接口代码",
            }
        ],
        "schedule": {
            "assignments": [
                {"task_id": "T1", "agent_id": "api-engineer"},
                {"task_id": "T2", "agent_id": "frontend"},
            ]
        },
        "validation_result": {"passed": True},
        "lifecycle": {"state": "published", "frozen": True},
    }


def _row(plan):
    return {
        "id": PID,
        "sequence": 1,
        "status": "published",
        "origin": "provider",
        "revision": 1,
        "graph_hash": GRAPH_HASH,
        "source": {"sha256": SOURCE_HASH},
        "input": {},
        "plan": plan,
    }


def _advance_until_done(manager, state, limit=100):
    for _ in range(limit):
        if state["status"] != "running" or state.get("human"):
            return state
        state = manager.advance(state)
    raise AssertionError("execution did not reach terminal state")


class FakeLLM:
    def __init__(self, responses):
        self.responses = deque(responses)
        self.calls = []
        self.settings = SimpleNamespace(model="fake-agent-model", temperature=0.0)

    def chat(self, messages, **kwargs):
        self.calls.append({"messages": messages, **kwargs})
        if not self.responses:
            raise AssertionError("FakeLLM 收到了未预期的模型调用")
        return self.responses.popleft()


def _tool_call(name: str, args: dict, call_id: str = "call_1") -> ChatResult:
    return ChatResult(
        content="",
        model="fake-agent-model",
        tool_calls=[
            {
                "id": call_id,
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)},
            }
        ],
    )


def _agent_settings(directory: str) -> Settings:
    return Settings(
        api_key="fake-key",
        base_url="http://fake.local/v1",
        model="fake-agent-model",
        agent_workspace_root=directory,
        agent_max_turns=20,
        agent_max_commands=20,
        agent_command_timeout=15,
    )


class ReleaseManagerTests(unittest.TestCase):
    def test_m5_simulated_execution_completes_with_m5_agent_roles(self) -> None:
        plan = _m5_plan()
        row = _row(plan)
        manager = ReleaseManager(plan)

        state = manager.begin(row, False)
        self.assertEqual(state["status"], "running")
        self.assertEqual(state["max_adjustments"], 3)
        self.assertTrue(state["block_on_skip"])
        self.assertIn("api-engineer", state["allowed_agents"])
        state = _advance_until_done(manager, state)

        self.assertEqual(state["status"], "completed")
        self.assertEqual(state["summary"]["completed"], 2)
        self.assertEqual(state["execution_mode"], "simulated")
        for task in state["tasks"].values():
            self.assertEqual(task["status"], "completed")
            self.assertEqual(task["result"]["mode"], "simulated")
            self.assertFalse(task["result"]["verified"])
            self.assertFalse(
                any(conflict.get("kind") == "invalid_agent" for conflict in task["conflicts"])
            )

    def test_http_execution_passes_m5_context_and_upstream_results(self) -> None:
        plan = _m5_plan()
        row = _row(plan)
        calls = []

        class RecordingExecutor:
            endpoint = "http://agent.local/execute"

            def execute(self, task, context):
                calls.append((task, context))
                return {
                    "summary": "执行完成",
                    "checks": [{"item": "接口返回 200", "passed": True}],
                    "artifacts": ["out/T1.py"],
                }

        manager = ReleaseManager(plan, RecordingExecutor())
        state = manager.begin(row, False)
        state = _advance_until_done(manager, state)

        self.assertEqual(state["status"], "completed")
        self.assertEqual(state["execution_mode"], "http")
        self.assertEqual(len(calls), 2)
        first_task, first_context = calls[0]
        self.assertEqual(first_task["id"], "T1")
        self.assertIn("m5", first_task)
        self.assertEqual(first_task["m5"]["verification_method"], "自动化测试")
        self.assertEqual(first_task["m5"]["source_quotes"], ["接口返回 200"])
        self.assertIn("FR-001", first_task["m5"]["requirements"])
        self.assertEqual(first_context["upstream_results"], {})

        second_task, second_context = calls[1]
        self.assertEqual(second_task["id"], "T2")
        self.assertEqual(second_task["m5"]["handoffs"][0]["source_task_id"], "T1")
        self.assertIn("T1", second_context["upstream_results"])
        self.assertTrue(state["tasks"]["T1"]["result"]["verified"])
        self.assertTrue(state["tasks"]["T2"]["result"]["verified"])

    def test_http_failure_waits_for_human_once_and_retry_uses_new_manager(self) -> None:
        plan = _m5_plan()
        row = _row(plan)
        calls = []

        class FlakyExecutor:
            endpoint = "http://agent.local/execute"

            def execute(self, task, context):
                calls.append(task["id"])
                if len(calls) == 1:
                    return {"error": "远端暂时失败", "checks": []}
                return {"summary": "重试成功", "checks": [{"item": "通过", "passed": True}]}

        manager = ReleaseManager(plan, FlakyExecutor())
        state = manager.begin(row, False)
        state = _advance_until_done(manager, state)

        self.assertEqual(state["status"], "waiting_human")
        self.assertEqual(state["human"]["task_id"], "T1")
        self.assertEqual(state["human"]["attempts"], 1)
        self.assertIn("已暂停派发", state["human"]["detail"])
        self.assertEqual(len(calls), 1)

        # 模拟一次新的 HTTP 请求重新构造 ReleaseManager 后继续执行。
        retry_manager = ReleaseManager(plan, manager.executor)
        state = retry_manager.advance(state, "retry")
        self.assertEqual(state["status"], "running")
        state = _advance_until_done(retry_manager, state)

        self.assertEqual(state["status"], "completed")
        self.assertEqual(len(calls), 3)
        self.assertTrue(state["tasks"]["T2"]["result"]["verified"])

    def test_block_on_skip_blocks_downstream_tasks(self) -> None:
        plan = _m5_plan()
        row = _row(plan)
        manager = ReleaseManager(plan)
        state = manager.begin(row, True)
        state = _advance_until_done(manager, state)
        self.assertEqual(state["status"], "waiting_human")
        self.assertEqual(state["human"]["task_id"], "T1")

        state = manager.advance(state, "skip")
        state = _advance_until_done(manager, state)

        self.assertEqual(state["tasks"]["T1"]["status"], "skipped")
        self.assertEqual(state["tasks"]["T2"]["status"], "blocked")
        self.assertEqual(state["status"], "completed_with_issues")

    def test_stop_transitions_to_cancelled(self) -> None:
        plan = _m5_plan()
        manager = ReleaseManager(plan)
        state = manager.begin(_row(plan), False)
        state = manager.advance(state, "stop")
        self.assertEqual(state["status"], "cancelled")

    def test_agent_mode_passes_m5_context_and_completes_with_workspace(self) -> None:
        plan = _m5_plan()
        plan["source"]["files"] = {"design.md": "# 设计规格\n真实 Agent 架构约束。"}
        responses = [
            _tool_call("write_file", {"path": "hello.txt", "content": "hello"}),
            _tool_call("submit_task", {"summary": "写入 hello.txt"}),
            _tool_call(
                "run_command",
                {
                    "command": "python -c \"assert open('hello.txt').read() == 'hello'\"",
                    "acceptance_ids": ["local:T1:01"],
                },
            ),
            _tool_call(
                "submit_verification",
                {
                    "passed": True,
                    "summary": "独立验收通过",
                    "checks": [
                        {
                            "acceptance_id": "local:T1:01",
                            "passed": True,
                            "evidence": "运行检查通过，hello.txt 内容为 hello。",
                        }
                    ],
                },
            ),
            _tool_call("read_file", {"path": "hello.txt"}),
            _tool_call("submit_task", {"summary": "页面接入完成"}),
            _tool_call(
                "run_command",
                {
                    "command": "python -c \"assert open('hello.txt').read() == 'hello'\"",
                    "acceptance_ids": ["local:T2:01"],
                },
            ),
            _tool_call(
                "submit_verification",
                {
                    "passed": True,
                    "summary": "独立验收通过",
                    "checks": [
                        {
                            "acceptance_id": "local:T2:01",
                            "passed": True,
                            "evidence": "确认页面前置数据文件可读。",
                        }
                    ],
                },
            ),
        ]
        with tempfile.TemporaryDirectory() as directory:
            llm = FakeLLM(responses)
            executor = AgentTaskExecutor(
                _agent_settings(directory),
                plan=plan,
                llm_factory=lambda _settings: llm,
            )
            manager = ReleaseManager(plan, executor)
            state = manager.begin(_row(plan), False)
            self.assertEqual(state["execution_mode"], "agent")
            self.assertEqual(state["max_adjustments"], 3)
            self.assertIn("workspace", state)
            state = _advance_until_done(manager, state)

        self.assertEqual(state["status"], "completed")
        self.assertEqual(state["summary"]["completed"], 2)
        for task in state["tasks"].values():
            self.assertEqual(task["status"], "completed")
            self.assertEqual(task["result"]["mode"], "agent")
            self.assertTrue(task["result"]["verified"])
        self.assertIn("hello.txt", state["tasks"]["T1"]["result"]["artifacts"])
        user_messages = [
            str(message.get("content") or "")
            for call in llm.calls
            for message in call["messages"]
        ]
        self.assertTrue(any("真实 Agent 架构约束" in text for text in user_messages))
        self.assertTrue(any("T1" in text and "T2" in text for text in user_messages))
        self.assertTrue(any("关联验收编号" in text for text in user_messages))

    def test_agent_verification_failure_waits_human_and_retry_keeps_feedback(self) -> None:
        plan = _m5_plan()
        row = _row(plan)
        calls = []

        class FlakyAgentExecutor:
            execution_mode = "agent"
            endpoint = "builtin-agent:test"

            def execute(self, task, context):
                calls.append(task)
                if len(calls) == 1:
                    return {
                        "summary": "实现未通过",
                        "checks": [
                            {
                                "item": "接口返回 200",
                                "passed": False,
                                "error": "接口返回 500",
                            }
                        ],
                        "error": "",
                        "mode": "agent",
                    }
                return {
                    "summary": "重试成功",
                    "checks": [{"item": "接口返回 200", "passed": True}],
                    "mode": "agent",
                }

        manager = ReleaseManager(plan, FlakyAgentExecutor())
        state = manager.begin(row, False)
        state = _advance_until_done(manager, state)
        self.assertEqual(state["status"], "waiting_human")
        self.assertEqual(state["execution_mode"], "agent")
        self.assertEqual(state["human"]["task_id"], "T1")
        self.assertIn("任务验收未通过", state["human"]["problem"])
        self.assertIn("内置真实 Agent", state["human"]["detail"])

        retry_manager = ReleaseManager(plan, manager.executor)
        state = retry_manager.advance(state, "retry", "补充接口错误码要求")
        self.assertEqual(state["status"], "running")
        self.assertEqual(
            state["tasks"]["T1"]["last_feedback"]["note"], "补充接口错误码要求"
        )
        state = _advance_until_done(retry_manager, state)
        self.assertEqual(state["status"], "completed")
        self.assertEqual(len(calls), 3)
        self.assertIn("last_feedback", calls[1])
        self.assertTrue(state["tasks"]["T2"]["result"]["verified"])

    def test_agent_executor_verification_failure_shows_reason_to_human(self) -> None:
        plan = _m5_plan()
        responses = [
            _tool_call("write_file", {"path": "hello.txt", "content": "hello"}),
            _tool_call("submit_task", {"summary": "写入 hello.txt"}),
            _tool_call(
                "run_command",
                {
                    "command": "python -c \"raise SystemExit(1)\"",
                    "acceptance_ids": ["local:T1:01"],
                },
            ),
            _tool_call(
                "submit_verification",
                {
                    "passed": False,
                    "summary": "验收未通过",
                    "checks": [
                        {
                            "acceptance_id": "local:T1:01",
                            "passed": False,
                            "evidence": "",
                            "error": "接口未返回 200",
                        }
                    ],
                },
            ),
        ]
        with tempfile.TemporaryDirectory() as directory:
            llm = FakeLLM(responses)
            settings = _agent_settings(directory)
            settings = Settings(
                api_key=settings.api_key,
                base_url=settings.base_url,
                model=settings.model,
                agent_workspace_root=directory,
                agent_max_turns=20,
                agent_max_retries=0,
                agent_max_commands=20,
                agent_command_timeout=15,
            )
            executor = AgentTaskExecutor(
                settings,
                plan=plan,
                llm_factory=lambda _settings: llm,
            )
            manager = ReleaseManager(plan, executor)
            state = manager.begin(_row(plan), False)
            state = _advance_until_done(manager, state)

        self.assertEqual(state["status"], "waiting_human")
        self.assertIn("任务验收未通过", state["human"]["problem"])
        self.assertIn("接口返回 200", state["human"]["problem"])
        self.assertFalse(state["tasks"]["T1"]["result"]["verified"])
        first_check = state["tasks"]["T1"]["result"]["checks"][0]
        self.assertIn("退出码 1", first_check["error"])
        self.assertTrue(first_check.get("tool_evidence"))
        self.assertEqual(first_check["tool_evidence"][0]["exit_code"], 1)

    def test_agent_mode_auto_reworks_with_feedback_before_waiting_human(self) -> None:
        plan = _m5_plan()
        row = _row(plan)
        calls = []

        class AutoReworkAgentExecutor:
            execution_mode = "agent"
            endpoint = "builtin-agent:rework"
            settings = SimpleNamespace(agent_max_retries=1)

            def execute(self, task, context):
                calls.append(task)
                if len(calls) == 1:
                    return {
                        "summary": "首次未通过",
                        "checks": [
                            {"item": "接口返回 200", "passed": False, "error": "断言失败"}
                        ],
                        "error": "",
                        "mode": "agent",
                    }
                return {
                    "summary": f"{task['id']} 自动返工成功",
                    "checks": [{"item": "接口返回 200", "passed": True}],
                    "mode": "agent",
                }

        manager = ReleaseManager(plan, AutoReworkAgentExecutor())
        state = manager.begin(row, False)
        self.assertEqual(state["max_adjustments"], 2)
        state = _advance_until_done(manager, state)

        self.assertEqual(state["status"], "completed")
        self.assertEqual(len(calls), 3)
        self.assertIn("last_feedback", calls[1])
        self.assertEqual(
            calls[1]["last_feedback"]["result"]["checks"][0]["error"], "断言失败"
        )

    def test_agent_mode_pauses_immediately_on_executor_error(self) -> None:
        from backend.features.task_execution.engine.task_executor import ExecutorError

        plan = _m5_plan()
        row = _row(plan)
        calls = []

        class AuthErrorAgentExecutor:
            execution_mode = "agent"
            endpoint = "builtin-agent:auth"
            settings = SimpleNamespace(agent_max_retries=2)

            def execute(self, task, context):
                calls.append(task["id"])
                raise ExecutorError("API Key 无效或已过期（401）")

        manager = ReleaseManager(plan, AuthErrorAgentExecutor())
        state = manager.begin(row, False)
        self.assertEqual(state["max_adjustments"], 3)
        state = _advance_until_done(manager, state)

        self.assertEqual(state["status"], "waiting_human")
        self.assertEqual(len(calls), 1)
        self.assertIn("401", state["human"]["problem"])


class ExecutionEndpointTests(unittest.TestCase):
    def test_post_execution_starts_simulated_run_instead_of_500(self) -> None:
        plan = _m5_plan()
        row = _row(plan)
        settings = SimpleNamespace(
            execution_backend="simulated",
            execution_configured=False,
            execution_timeout=1,
            execution_endpoint="",
            execution_api_key="",
        )
        old_path = app.extensions["m5_graph"]["path"]
        with tempfile.TemporaryDirectory() as directory:
            repo = Versions(directory)
            with repo.connect() as db:
                db.execute(
                    "INSERT INTO snapshots(id,seq,stamp,status,title,body) VALUES(?,?,?,?,?,?)",
                    (
                        PID,
                        1,
                        time.time(),
                        "published",
                        "测试计划",
                        json.dumps(row, ensure_ascii=False),
                    ),
                )
            app.extensions["m5_graph"]["path"] = lambda: Path(directory)
            try:
                client = app.test_client()
                url = f"/api/v1/task-plans/workflows/{PID}/execution"
                with (
                    patch.object(m5_execution, "load_settings", return_value=settings),
                    patch.object(m5_execution, "checked_plan", side_effect=lambda item, mode: item["plan"]),
                    patch.object(m5_execution, "SIMULATION_DELAY", 0),
                ):
                    started = client.post(
                        url,
                        json={
                            "action": "start",
                            "mode": "simulated",
                            "sequence": 1,
                            "previous_run": None,
                        },
                    )
                    self.assertEqual(started.status_code, 200, started.get_data(as_text=True))
                    self.assertTrue(started.get_json()["ok"])

                    session = None
                    deadline = time.time() + 5
                    while time.time() < deadline:
                        response = client.get(url)
                        self.assertEqual(response.status_code, 200)
                        session = response.get_json()["data"]["session"]
                        if session and session["status"] not in ("running", "stopping"):
                            break
                        time.sleep(0.02)

                self.assertIsNotNone(session)
                self.assertEqual(session["status"], "completed")
                self.assertEqual(session["summary"]["completed"], 2)
                self.assertEqual(session["execution_mode"], "simulated")
            finally:
                app.extensions["m5_graph"]["path"] = old_path

    def test_post_execution_starts_agent_run_and_returns_agent_ready(self) -> None:
        plan = _m5_plan()
        row = _row(plan)
        settings = SimpleNamespace(
            execution_backend="http",
            execution_configured=True,
            execution_timeout=1,
            execution_endpoint="http://127.0.0.1:9100/api/execute",
            execution_api_key="",
            coding_configured=True,
            effective_coding_model="fake-agent-model",
        )

        class FakeAgentExecutor:
            execution_mode = "agent"
            endpoint = "builtin-agent:fake"

            def __init__(self, _settings, *, plan=None):
                self.plan = plan

            def prepare_run(self, _plan_id, _run_id):
                return Path(tempfile.gettempdir()) / "m5-agent-workspace"

            def execute(self, task, context):
                return {
                    "summary": f"{task['id']} 完成",
                    "checks": [{"item": "接口返回 200", "passed": True}],
                    "artifacts": ["hello.txt"],
                    "mode": "agent",
                }

        old_path = app.extensions["m5_graph"]["path"]
        with tempfile.TemporaryDirectory() as directory:
            repo = Versions(directory)
            with repo.connect() as db:
                db.execute(
                    "INSERT INTO snapshots(id,seq,stamp,status,title,body) VALUES(?,?,?,?,?,?)",
                    (
                        PID,
                        1,
                        time.time(),
                        "published",
                        "测试计划",
                        json.dumps(row, ensure_ascii=False),
                    ),
                )
            app.extensions["m5_graph"]["path"] = lambda: Path(directory)
            try:
                client = app.test_client()
                url = f"/api/v1/task-plans/workflows/{PID}/execution"
                with (
                    patch.object(m5_execution, "load_settings", return_value=settings),
                    patch.object(
                        m5_execution,
                        "checked_plan",
                        side_effect=lambda item, mode: item["plan"],
                    ),
                    patch.object(
                        m5_execution, "AgentTaskExecutor", FakeAgentExecutor
                    ),
                ):
                    started = client.post(
                        url,
                        json={
                            "action": "start",
                            "mode": "agent",
                            "sequence": 1,
                            "confirmed": True,
                            "previous_run": None,
                        },
                    )
                    self.assertEqual(started.status_code, 200, started.get_data(as_text=True))
                    payload = started.get_json()
                    self.assertTrue(payload["ok"])

                    session = None
                    deadline = time.time() + 5
                    while time.time() < deadline:
                        response = client.get(url)
                        self.assertEqual(response.status_code, 200)
                        data = response.get_json()["data"]
                        self.assertTrue(data["agent_ready"])
                        self.assertEqual(data["agent_model"], "fake-agent-model")
                        session = data["session"]
                        if session and session["status"] not in ("running", "stopping"):
                            break
                        time.sleep(0.02)

                self.assertIsNotNone(session)
                self.assertEqual(session["status"], "completed")
                self.assertEqual(session["execution_mode"], "agent")
                self.assertEqual(session["summary"]["completed"], 2)
                self.assertTrue(session["tasks"]["T1"]["result"]["verified"])
            finally:
                app.extensions["m5_graph"]["path"] = old_path

    def test_post_execution_retry_in_agent_mode_succeeds_without_reconfirm(self) -> None:
        plan = _m5_plan()
        row = _row(plan)
        settings = SimpleNamespace(
            execution_backend="simulated",
            execution_configured=False,
            execution_timeout=1,
            execution_endpoint="",
            execution_api_key="",
            coding_configured=True,
            effective_coding_model="fake-agent-model",
        )
        attempts = {"count": 0}

        class FlakyAgentExecutor:
            execution_mode = "agent"
            endpoint = "builtin-agent:fake"

            def __init__(self, _settings, *, plan=None):
                self.plan = plan

            def prepare_run(self, _plan_id, _run_id):
                return Path(tempfile.gettempdir()) / "m5-agent-retry-workspace"

            def execute(self, task, context):
                attempts["count"] += 1
                if attempts["count"] == 1:
                    return {
                        "summary": f"{task['id']} 首次验收未通过",
                        "checks": [
                            {"item": "接口返回 200", "passed": False, "error": "首次失败"}
                        ],
                        "artifacts": ["hello.txt"],
                        "mode": "agent",
                    }
                return {
                    "summary": f"{task['id']} 完成",
                    "checks": [{"item": "接口返回 200", "passed": True}],
                    "artifacts": ["hello.txt"],
                    "mode": "agent",
                }

        old_path = app.extensions["m5_graph"]["path"]
        with tempfile.TemporaryDirectory() as directory:
            repo = Versions(directory)
            with repo.connect() as db:
                db.execute(
                    "INSERT INTO snapshots(id,seq,stamp,status,title,body) VALUES(?,?,?,?,?,?)",
                    (
                        PID,
                        1,
                        time.time(),
                        "published",
                        "测试计划",
                        json.dumps(row, ensure_ascii=False),
                    ),
                )
            app.extensions["m5_graph"]["path"] = lambda: Path(directory)
            try:
                client = app.test_client()
                url = f"/api/v1/task-plans/workflows/{PID}/execution"
                with (
                    patch.object(m5_execution, "load_settings", return_value=settings),
                    patch.object(
                        m5_execution,
                        "checked_plan",
                        side_effect=lambda item, mode: item["plan"],
                    ),
                    patch.object(
                        m5_execution, "AgentTaskExecutor", FlakyAgentExecutor
                    ),
                ):
                    started = client.post(
                        url,
                        json={
                            "action": "start",
                            "mode": "agent",
                            "sequence": 1,
                            "confirmed": True,
                            "previous_run": None,
                        },
                    )
                    self.assertEqual(started.status_code, 200, started.get_data(as_text=True))

                    paused = None
                    deadline = time.time() + 5
                    while time.time() < deadline:
                        response = client.get(url)
                        paused = response.get_json()["data"]["session"]
                        if paused and paused["status"] == "waiting_human":
                            break
                        time.sleep(0.02)

                    self.assertIsNotNone(paused)
                    self.assertEqual(paused["status"], "waiting_human")

                    # 重试时不传 confirmed 也应正常恢复，而不是 409。
                    retried = client.post(
                        url,
                        json={
                            "action": "retry",
                            "mode": "agent",
                            "sequence": 1,
                            "run_id": paused["run_id"],
                            "tick": paused["tick"],
                            "note": "重新验收",
                        },
                    )
                    self.assertEqual(retried.status_code, 200, retried.get_data(as_text=True))

                    done = None
                    deadline = time.time() + 5
                    while time.time() < deadline:
                        response = client.get(url)
                        done = response.get_json()["data"]["session"]
                        if done and done["status"] not in ("running", "stopping"):
                            break
                        time.sleep(0.02)

                self.assertIsNotNone(done)
                self.assertEqual(done["status"], "completed")
                self.assertEqual(done["summary"]["completed"], 2)
                self.assertEqual(attempts["count"], 3)
            finally:
                app.extensions["m5_graph"]["path"] = old_path


if __name__ == "__main__":
    unittest.main()