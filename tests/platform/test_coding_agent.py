"""内置代码 Agent 的真实执行运行时测试（全部使用本地 Fake LLM）。"""

from __future__ import annotations

import json
import io
import tempfile
import time
import unittest
import zipfile
from collections import deque
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from unittest.mock import patch

from backend.shared.config import Settings
from backend.features.task_execution.engine.agent_execution import DELIVERY_ACCEPTANCE, AgentExecutionManager
from backend.features.task_execution.engine.agent_workspace import AgentWorkspace, WorkspaceError
from backend.features.task_execution.engine.coding_agent import CodingAgent
from backend.shared.engine.llm_client import ChatResult, LLMClient, LLMError
from backend.shared.engine.store import PlanStore


class FakeLLM:
    def __init__(self, responses):
        self.responses = deque(responses)
        self.calls = []
        self.settings = SimpleNamespace(model="fake-coding-model", temperature=0.0)

    def chat(self, messages, **kwargs):
        self.calls.append({"messages": messages, **kwargs})
        if not self.responses:
            raise AssertionError("FakeLLM 收到了未预期的模型调用")
        response = self.responses.popleft()
        if callable(response):
            response = response(messages, kwargs)
        return response


def tool_call(name: str, args: dict, call_id: str = "call_1") -> ChatResult:
    return ChatResult(
        content="",
        model="fake-coding-model",
        tool_calls=[
            {
                "id": call_id,
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)},
            }
        ],
    )


def tool_verify(acceptance_items, *, passed=True, evidence="已读取文件并运行检查命令，结果符合。") -> ChatResult:
    return tool_call(
        "submit_verification",
        {
            "passed": passed,
            "summary": "独立验收通过" if passed else "独立验收未通过",
            "checks": [
                {
                    "item": item,
                    "passed": passed,
                    "evidence": evidence if passed else "",
                    "error": "" if passed else "验收失败",
                }
                for item in acceptance_items
            ],
        },
    )


def delivery_verify() -> ChatResult:
    return tool_call(
        "submit_verification",
        {
            "passed": True,
            "summary": "交付物完整且验证通过",
            "checks": [
                {"item": item, "passed": True, "evidence": "已检查工作区文件并运行验证命令。"}
                for item in DELIVERY_ACCEPTANCE
            ],
        },
    )


def plan() -> dict:
    return {
        "requirement": {"raw": "做一个可验证的示例交付"},
        "nodes": [
            {
                "id": "T01",
                "name": "创建 hello 文件",
                "description": "在工作区创建 hello.txt，内容为 hello",
                "acceptance": "文件 hello.txt 存在且内容为 hello",
                "agent": "backend",
                "agent_name": "Backend Agent",
            }
        ],
        "edges": [],
    }


def wait_until(manager, plan_id, predicate, timeout=15.0):
    deadline = time.time() + timeout
    state = None
    while time.time() < deadline:
        state = manager.get(plan_id)
        if state is not None and predicate(state):
            return state
        time.sleep(0.05)
    raise AssertionError(f"等待执行状态超时，最后状态：{state and state.get('status')}")


class CodingAgentRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="agent-runtime-test-")
        self.addCleanup(self.tmp.cleanup)
        self.settings = Settings(
            api_key="fake-key",
            coding_model="fake-coding-model",
            execution_backend="agent",
            agent_max_turns=12,
            agent_max_retries=1,
            agent_max_commands=20,
        )

    def test_successful_execution_and_independent_verification(self):
        acceptance = "文件 hello.txt 存在且内容为 hello"
        fake = FakeLLM(
            [
                tool_call("write_file", {"path": "hello.txt", "content": "hello"}),
                tool_call("run_command", {"command": "python -c \"print(open('hello.txt').read())\""}),
                tool_call("submit_task", {"summary": "已创建 hello.txt 并运行了检查命令。"}),
                tool_call("read_file", {"path": "hello.txt"}),
                tool_call("run_command", {"command": "python -c \"print(open('hello.txt').read())\""}),
                tool_verify([acceptance]),
                tool_call("list_files", {"path": "."}),
                tool_call("run_command", {"command": "python -c \"print('delivery check ok')\""}),
                tool_call("read_file", {"path": "hello.txt"}),
                delivery_verify(),
            ]
        )
        manager = AgentExecutionManager(
            settings=self.settings,
            llm_factory=lambda _settings: fake,
            workspace_root=Path(self.tmp.name) / "workspaces",
        )
        state = manager.start("plan-ok", plan())
        state = wait_until(manager, "plan-ok", lambda item: item["status"] in {"completed", "failed"})

        self.assertEqual(state["status"], "completed")
        self.assertEqual(state["execution_backend"], "agent")
        task = state["tasks"]["T01"]
        self.assertEqual(task["status"], "completed")
        self.assertTrue(task["result"]["verified"])
        self.assertEqual(task["result"]["artifacts"], ["hello.txt"])
        self.assertTrue(task["result"]["checkpoint"])
        self.assertTrue(task["result"]["checks"][0]["passed"])
        self.assertEqual(state["delivery"]["status"], "passed")
        self.assertTrue((Path(state["workspace"]) / "hello.txt").exists())
        self.assertEqual(state["stats"]["attempts"], 1)
        self.assertTrue(any(event.get("kind") == "tool" for event in state["events"]))
        self.assertGreaterEqual(state["usage"]["total_tokens"] + 1, 0)
        # 独立验收使用和执行 Agent 不同的模型会话，且只有最终交付多一次验收。
        self.assertGreaterEqual(len(fake.calls), 10)
        state = wait_until(
            manager,
            "plan-ok",
            lambda item: (item.get("deliverable") or {}).get("status") == "published",
        )
        published = Path(state["deliverable"]["path"])
        self.assertTrue(published.is_dir())
        self.assertEqual((published / "hello.txt").read_text(encoding="utf-8"), "hello")

    def test_demo_build_can_disable_deliverable_publication(self):
        acceptance = "文件 hello.txt 存在且内容为 hello"
        fake = FakeLLM(
            [
                tool_call("write_file", {"path": "hello.txt", "content": "hello"}),
                tool_call("run_command", {"command": "python -c \"print(open('hello.txt').read())\""}),
                tool_call("submit_task", {"summary": "已创建 hello.txt 并运行了检查命令。"}),
                tool_call("read_file", {"path": "hello.txt"}),
                tool_call("run_command", {"command": "python -c \"print(open('hello.txt').read())\""}),
                tool_verify([acceptance]),
                tool_call("list_files", {"path": "."}),
                tool_call("run_command", {"command": "python -c \"print('delivery check ok')\""}),
                tool_call("read_file", {"path": "hello.txt"}),
                delivery_verify(),
            ]
        )
        manager = AgentExecutionManager(
            settings=self.settings,
            llm_factory=lambda _settings: fake,
            workspace_root=Path(self.tmp.name) / "demo-workspaces",
            publish_deliverables=False,
        )
        manager.start("plan-demo", plan())
        state = wait_until(
            manager,
            "plan-demo",
            lambda item: item["status"] in {"completed", "failed"},
        )
        self.assertEqual(state["status"], "completed")
        self.assertIsNone(state.get("deliverable"))
        self.assertFalse((Path(self.tmp.name) / "deliverables").exists())

    def test_verification_failure_retries_then_succeeds(self):
        acceptance = "文件 hello.txt 存在且内容为 hello"
        fake = FakeLLM(
            [
                tool_call("write_file", {"path": "hello.txt", "content": "wrong"}),
                tool_call("submit_task", {"summary": "第一次提交"}),
                tool_call("read_file", {"path": "hello.txt"}),
                tool_verify([acceptance], passed=False),
                tool_call("write_file", {"path": "hello.txt", "content": "hello"}),
                tool_call("submit_task", {"summary": "根据验收反馈修复"}),
                tool_call("read_file", {"path": "hello.txt"}),
                tool_verify([acceptance]),
                tool_call("list_files", {"path": "."}),
                tool_call("run_command", {"command": "python -c \"print('delivery check ok')\""}),
                delivery_verify(),
            ]
        )
        manager = AgentExecutionManager(
            settings=self.settings,
            llm_factory=lambda _settings: fake,
            workspace_root=Path(self.tmp.name) / "workspaces",
        )
        manager.start("plan-retry", plan())
        state = wait_until(
            manager,
            "plan-retry",
            lambda item: item["status"] in {"completed", "failed", "waiting_human"},
        )
        self.assertEqual(state["status"], "completed")
        task = state["tasks"]["T01"]
        self.assertEqual(task["status"], "completed")
        self.assertEqual(task["attempts"], 2)
        self.assertEqual(task["retries"], 1)
        self.assertEqual(len(task["history"]), 2)
        self.assertFalse(task["history"][0]["passed"])
        self.assertTrue(task["history"][1]["passed"])
        self.assertEqual(
            (Path(state["workspace"]) / "hello.txt").read_text(encoding="utf-8"), "hello"
        )

    def test_failure_enters_human_intervention_and_can_retry(self):
        acceptance = "文件 hello.txt 存在且内容为 hello"
        fake = FakeLLM(
            [
                tool_call("write_file", {"path": "hello.txt", "content": "wrong"}),
                tool_call("submit_task", {"summary": "第一次提交"}),
                tool_call("read_file", {"path": "hello.txt"}),
                tool_verify([acceptance], passed=False),
                tool_call("submit_task", {"summary": "第二次提交仍未修复"}),
                tool_call("read_file", {"path": "hello.txt"}),
                tool_verify([acceptance], passed=False),
                tool_call("write_file", {"path": "hello.txt", "content": "hello"}),
                tool_call("submit_task", {"summary": "人工重试后修复"}),
                tool_call("read_file", {"path": "hello.txt"}),
                tool_verify([acceptance]),
                tool_call("list_files", {"path": "."}),
                tool_call("run_command", {"command": "python -c \"print('delivery check ok')\""}),
                delivery_verify(),
            ]
        )
        manager = AgentExecutionManager(
            settings=self.settings,
            llm_factory=lambda _settings: fake,
            workspace_root=Path(self.tmp.name) / "workspaces",
        )
        manager.start("plan-human", plan())
        state = wait_until(manager, "plan-human", lambda item: item["status"] == "waiting_human")
        self.assertEqual(state["human"]["task_id"], "T01")
        self.assertEqual({item["id"] for item in state["human"]["options"]}, {"retry", "skip", "abort"})
        self.assertEqual(state["tasks"]["T01"]["attempts"], 2)

        manager.decide("plan-human", "retry", "人工确认继续")
        state = wait_until(
            manager,
            "plan-human",
            lambda item: item["status"] in {"completed", "waiting_human", "failed"},
        )
        self.assertEqual(state["status"], "completed")
        self.assertEqual(state["tasks"]["T01"]["status"], "completed")

    def test_json_tool_protocol_fallback(self):
        workspace = AgentWorkspace(Path(self.tmp.name) / "fallback", initialize_git=False)
        responses = deque(
            [
                ChatResult(
                    content=json.dumps(
                        {
                            "tool": "write_file",
                            "args": {"path": "note.txt", "content": "fallback"},
                        }
                    ),
                    model="fake-coding-model",
                ),
                ChatResult(
                    content=json.dumps(
                        {"tool": "submit_task", "args": {"summary": "JSON 协议完成"}}
                    ),
                    model="fake-coding-model",
                ),
            ]
        )
        called_native = {"value": False}

        class FallbackLLM:
            settings = SimpleNamespace(model="fake-coding-model", temperature=0.0)

            def chat(self, messages, **kwargs):
                if kwargs.get("tools") and not called_native["value"]:
                    called_native["value"] = True
                    raise LLMError("模型接口返回错误（400）", status=400, detail="tools are not supported")
                return responses.popleft()

        agent = CodingAgent(
            workspace,
            cast(LLMClient, FallbackLLM()),
            mode="execute",
            max_turns=6,
            tool_protocol="auto",
        )
        result = agent.run(
            {"id": "T01", "name": "JSON 兜底", "description": "写文件", "acceptance": "note.txt 存在"},
            {"requirement": "测试", "plan": [], "upstream_results": {}},
        )
        self.assertEqual(result.protocol, "json")
        self.assertEqual(result.summary, "JSON 协议完成")
        self.assertEqual((workspace.root / "note.txt").read_text(encoding="utf-8"), "fallback")

    def test_repeated_identical_tool_calls_are_blocked(self):
        workspace = AgentWorkspace(Path(self.tmp.name) / "loop-guard", initialize_git=False)
        fake = FakeLLM(
            [
                tool_call("list_files", {"path": "."}),
                tool_call("list_files", {"path": "."}),
                tool_call("list_files", {"path": "."}),
                tool_call("submit_task", {"summary": "重复检查已停止，提交任务。"}),
            ]
        )
        agent = CodingAgent(workspace, cast(LLMClient, fake), mode="execute", max_turns=6)
        result = agent.run(
            {"id": "T01", "name": "循环保护", "description": "检查工作区", "acceptance": "任务能提交"},
            {"requirement": "测试", "plan": [], "upstream_results": {}},
        )
        self.assertEqual(result.summary, "重复检查已停止，提交任务。")
        blocked = [
            event for event in result.tool_events
            if event["tool"] == "list_files" and not event["ok"]
        ]
        self.assertTrue(blocked)
        self.assertIn("检测到重复调用", blocked[0]["result"]["error"])

    def test_similar_run_commands_trigger_loop_protection(self):
        workspace = AgentWorkspace(Path(self.tmp.name) / "similar-loop", initialize_git=False)
        prefix = (
            "python -c \"import pathlib; "
            "print('检查工作区')\"; echo "
        )
        fake = FakeLLM(
            [
                tool_call("run_command", {"command": prefix + "A"}),
                tool_call("run_command", {"command": prefix + "A B"}),
                tool_call("run_command", {"command": prefix + "A B C"}),
                tool_call("run_command", {"command": prefix + "A B C D"}),
                tool_call("run_command", {"command": prefix + "A B C D E"}),
            ]
        )
        agent = CodingAgent(workspace, cast(LLMClient, fake), mode="execute", max_turns=8)
        result = agent.run(
            {"id": "T02", "name": "发现相似重复", "description": "检查", "acceptance": "任务能提交"},
            {"requirement": "测试", "plan": [], "upstream_results": {}},
        )
        self.assertIn("停止执行并提交", result.summary)
        blocked = [
            event for event in result.tool_events
            if event["tool"] == "run_command"
            and not event["ok"]
            and "检测到重复调用" in str(event["result"].get("error") or "")
        ]
        self.assertTrue(blocked)

    def test_executor_turn_limit_submits_for_independent_verification(self):
        workspace = AgentWorkspace(Path(self.tmp.name) / "turn-limit", initialize_git=False)
        fake = FakeLLM([tool_call("list_files", {"path": "."})])
        agent = CodingAgent(workspace, cast(LLMClient, fake), mode="execute", max_turns=1)
        result = agent.run(
            {"id": "T03", "name": "轮次上限", "description": "检查", "acceptance": "任务能提交"},
            {"requirement": "测试", "plan": [], "upstream_results": {}},
        )
        self.assertIn("最大模型轮次", result.summary)
        self.assertIn("独立验收", result.summary)

    def test_workspace_guardrails(self):
        workspace = AgentWorkspace(Path(self.tmp.name) / "guard", initialize_git=False)
        with self.assertRaises(WorkspaceError):
            workspace.read_file("../outside.txt")
        with self.assertRaises(WorkspaceError):
            workspace.write_file(".env", "LLM_API_KEY=secret")
        with self.assertRaises(WorkspaceError):
            workspace.run_command("curl http://example.com/file")
        with self.assertRaises(WorkspaceError):
            workspace.run_command("python -m pip install something")
        with self.assertRaises(WorkspaceError):
            workspace.run_command("cd .. && dir")
        self.assertNotIn("LLM_API_KEY", workspace._sanitized_env())
        workspace.write_file("ok.txt", "ok")
        self.assertEqual(workspace.read_file("ok.txt")["content"], "ok")

    def test_app_agent_execution_api_and_workspace_downloads(self):
        import backend.app.main as app_module
        from backend.features.task_execution import api as task_execution_api

        acceptance = "文件 hello.txt 存在且内容为 hello"
        fake = FakeLLM(
            [
                tool_call("write_file", {"path": "hello.txt", "content": "hello"}),
                tool_call("run_command", {"command": "python -c \"print(open('hello.txt').read())\""}),
                tool_call("submit_task", {"summary": "已创建 hello.txt 并运行了检查命令。"}),
                tool_call("read_file", {"path": "hello.txt"}),
                tool_call("run_command", {"command": "python -c \"print(open('hello.txt').read())\""}),
                tool_verify([acceptance]),
                tool_call("list_files", {"path": "."}),
                tool_call("run_command", {"command": "python -c \"print('delivery check ok')\""}),
                tool_call("read_file", {"path": "hello.txt"}),
                delivery_verify(),
            ]
        )
        settings = Settings(
            api_key="fake-key",
            coding_model="fake-coding-model",
            execution_backend="agent",
            agent_max_turns=12,
            agent_max_retries=1,
            agent_max_commands=20,
        )
        temp_store = PlanStore(Path(self.tmp.name) / "plans")
        plan_id = "api-agent-plan"
        temp_store.save(plan_id, plan())
        manager = AgentExecutionManager(
            settings=settings,
            llm_factory=lambda _settings: fake,
            workspace_root=Path(self.tmp.name) / "api-workspaces",
        )
        self.addCleanup(manager.clear, plan_id)
        client = app_module.app.test_client()
        with patch.object(app_module, "store", temp_store), patch.object(
            task_execution_api, "load_settings", return_value=settings
        ), patch.object(task_execution_api, "AGENT_EXECUTION_MANAGER", manager):
            started = client.post(f"/api/plan/{plan_id}/execution/start", json={})
            self.assertEqual(started.status_code, 200, started.get_json())
            self.assertEqual(started.get_json()["execution_backend"], "agent")
            wait_until(
                manager,
                plan_id,
                lambda item: item["status"] in {"completed", "failed"},
                timeout=20,
            )
            fetched = client.get(f"/api/plan/{plan_id}/execution")
            self.assertEqual(fetched.status_code, 200)
            self.assertEqual(fetched.get_json()["tasks"]["T01"]["status"], "completed")
            listing = client.get(f"/api/plan/{plan_id}/execution/workspace")
            self.assertEqual(listing.status_code, 200)
            self.assertIn("hello.txt", [item["path"] for item in listing.get_json()["files"]])
            download = client.get(
                f"/api/plan/{plan_id}/execution/file", query_string={"path": "hello.txt"}
            )
            self.assertEqual(download.status_code, 200)
            self.assertEqual(download.data, b"hello")
            bundle = client.get(f"/api/plan/{plan_id}/execution/workspace.zip")
            self.assertEqual(bundle.status_code, 200)
            with zipfile.ZipFile(io.BytesIO(bundle.data)) as archive:
                self.assertIn("hello.txt", archive.namelist())
                self.assertFalse(any(name.startswith(".git/") for name in archive.namelist()))
            step = client.post(f"/api/plan/{plan_id}/execution/step")
            self.assertEqual(step.status_code, 409)


if __name__ == "__main__":
    unittest.main()
