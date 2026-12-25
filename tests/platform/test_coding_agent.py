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
from backend.features.task_execution.engine.coding_agent import CodingAgent, normalize_verification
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


def tool_verify(*, passed=True, evidence="已读取 hello.txt，内容符合。") -> ChatResult:
    return tool_call(
        "submit_verification",
        {
            "passed": passed,
            "summary": "独立验收通过" if passed else "独立验收未通过",
            "checks": [
                {
                    "acceptance_id": "local:T01:01",
                    "passed": passed,
                    "evidence": evidence if passed else "",
                    "error": "" if passed else "验收失败",
                }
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
                {"acceptance_id": identifier, "passed": True, "evidence": "已检查工作区文件并运行验证命令。"}
                for identifier in DELIVERY_IDS
            ],
        },
    )


DELIVERY_IDS = [f"delivery:{index:02d}" for index in range(1, len(DELIVERY_ACCEPTANCE) + 1)]


def inspect_hello() -> ChatResult:
    return tool_call("read_file", {"path": "hello.txt", "acceptance_ids": ["local:T01:01"]})


def delivery_probe() -> ChatResult:
    return tool_call("run_command", {
        "command": "python -c \"assert open('hello.txt').read() == 'hello'\"",
        "acceptance_ids": DELIVERY_IDS,
    })


def test_verification_only_passes_ids_with_successful_bound_checks():
    criteria = [
        {"id": "AC-FULL", "text": "满额拒绝", "requires_command": True},
        {"id": "AC-REPLACE", "text": "取消后补报", "requires_command": True},
        {"id": "AC-PERSIST", "text": "刷新后保留", "requires_command": True},
    ]
    reports = [
        {"acceptance_id": row["id"], "passed": True, "evidence": "模型声称通过"}
        for row in reversed(criteria)
    ]
    with tempfile.TemporaryDirectory() as directory:
        workspace = AgentWorkspace(Path(directory), initialize_git=False)
        agent = CodingAgent(workspace, FakeLLM([
            tool_call("run_command", {
                "command": "python -c \"print('third enrollment refused')\"",
                "acceptance_ids": ["AC-FULL"],
            }),
            tool_call("run_command", {
                "command": "python -c \"raise SystemExit(2)\"",
                "acceptance_ids": ["AC-REPLACE"],
            }),
            tool_call("submit_verification", {"passed": True, "checks": reports}),
        ]), mode="verify")
        run = agent.run({"acceptance_checks": criteria}, {})
    result = normalize_verification(run.final, criteria, run.tool_events)
    assert result["passed"] is False
    checks = {check["acceptance_id"]: check for check in result["checks"]}
    assert checks["AC-FULL"]["passed"] is True
    assert checks["AC-FULL"]["tool_evidence"][0]["result"]["exit_code"] == 0
    assert checks["AC-REPLACE"]["passed"] is False
    assert checks["AC-REPLACE"]["tool_evidence"][0]["result"]["exit_code"] == 2
    assert checks["AC-PERSIST"]["passed"] is False
    assert checks["AC-PERSIST"]["tool_evidence"] == []


def test_verification_rejects_duplicate_id_and_unrelated_command():
    criteria = [{"id": "AC-PERSIST", "text": "刷新后保留", "requires_command": True}]
    report = {"acceptance_id": "AC-PERSIST", "passed": True, "evidence": "已运行"}
    events = [{
        "tool": "run_command", "args": {"command": "python test_registration.py", "acceptance_ids": ["AC-OTHER"]},
        "ok": True, "result": {"exit_code": 0},
    }]
    unrelated = normalize_verification({"passed": True, "checks": [report]}, criteria, events)
    assert unrelated["checks"][0]["passed"] is False
    events[0]["args"]["acceptance_ids"] = ["AC-PERSIST"]
    duplicate = normalize_verification({"passed": True, "checks": [report, report]}, criteria, events)
    assert duplicate["checks"][0]["passed"] is False
    unknown = normalize_verification({
        "passed": True, "checks": [report, {**report, "acceptance_id": "AC-OTHER"}],
    }, criteria, events)
    assert unknown["passed"] is False


def test_verification_allows_later_passing_command_and_reports_latest_failure():
    criteria = [{"id": "AC-1", "text": "接口返回 200", "requires_command": True}]
    report = {"acceptance_id": "AC-1", "passed": True, "evidence": "修正命令后验证通过"}

    recovered = normalize_verification(
        {"passed": True, "checks": [report]},
        criteria,
        [
            {
                "tool": "run_command",
                "args": {"command": "python bad_probe.py", "acceptance_ids": ["AC-1"]},
                "ok": True,
                "result": {"exit_code": 2, "output": "No such file"},
            },
            {
                "tool": "run_command",
                "args": {"command": "python3 -m pytest tests/test_ok.py", "acceptance_ids": ["AC-1"]},
                "ok": True,
                "result": {"exit_code": 0, "output": "1 passed"},
            },
        ],
    )
    assert recovered["passed"] is True
    assert recovered["checks"][0]["passed"] is True

    regressed = normalize_verification(
        {"passed": True, "checks": [report]},
        criteria,
        [
            {
                "tool": "run_command",
                "args": {"command": "python3 -m pytest tests/test_ok.py", "acceptance_ids": ["AC-1"]},
                "ok": True,
                "result": {"exit_code": 0, "output": "1 passed"},
            },
            {
                "tool": "run_command",
                "args": {"command": "python3 -m pytest tests/test_fail.py", "acceptance_ids": ["AC-1"]},
                "ok": True,
                "result": {"exit_code": 1, "output": "AssertionError"},
            },
        ],
    )
    assert regressed["passed"] is False
    assert regressed["checks"][0]["passed"] is False
    assert "tests/test_fail.py" in regressed["checks"][0]["error"]
    assert "退出码 1" in regressed["checks"][0]["error"]

    # requires_command=False 时，后续 read_file 也不能掩盖失败的 run_command。
    read_after_failed_cmd = normalize_verification(
        {"passed": True, "checks": [report]},
        [{"id": "AC-1", "text": "接口返回 200", "requires_command": False}],
        [
            {
                "tool": "run_command",
                "args": {"command": "python3 -m pytest tests/test_fail.py", "acceptance_ids": ["AC-1"]},
                "ok": True,
                "result": {"exit_code": 1, "output": "failed"},
            },
            {
                "tool": "read_file",
                "args": {"path": "app.py", "acceptance_ids": ["AC-1"]},
                "ok": True,
                "result": {"content": "def ok(): pass"},
            },
        ],
    )
    assert read_after_failed_cmd["passed"] is False
    assert "退出码 1" in read_after_failed_cmd["checks"][0]["error"]


def test_verifier_reminds_to_bind_acceptance_ids_when_unbound_command_passed():
    criteria = [
        {"id": "local:T9-1:01", "text": "测试退出码 0", "requires_command": True},
        {"id": "local:T9-1:02", "text": "覆盖关键场景", "requires_command": True},
    ]
    reports = [
        {"acceptance_id": row["id"], "passed": True, "evidence": "测试全部通过"}
        for row in criteria
    ]
    with tempfile.TemporaryDirectory() as directory:
        workspace = AgentWorkspace(Path(directory), initialize_git=False)
        llm = FakeLLM([
            # 第一次跑命令忘记传 acceptance_ids
            tool_call("run_command", {"command": "python -c \"print('ok')\""}),
            # 直接提交：应被提醒补传 acceptance_ids，而不是立刻结束
            tool_call("submit_verification", {"passed": True, "summary": "通过", "checks": reports}),
            # 按提醒补传 acceptance_ids 再提交
            tool_call(
                "run_command",
                {
                    "command": "python -c \"print('ok')\"",
                    "acceptance_ids": ["local:T9-1:01", "local:T9-1:02"],
                },
            ),
            tool_call("submit_verification", {"passed": True, "summary": "通过", "checks": reports}),
        ])
        agent = CodingAgent(workspace, cast(LLMClient, llm), mode="verify", max_turns=8)
        run = agent.run({"acceptance_checks": criteria}, {})
    result = normalize_verification(run.final, criteria, run.tool_events)
    assert result["passed"] is True
    assert all(check["passed"] for check in result["checks"])
    assert len(llm.calls) == 4
    reminder_events = [
        event for event in run.tool_events
        if event["tool"] == "submit_verification" and not event["ok"]
    ]
    assert len(reminder_events) == 1
    assert "local:T9-1:01" in str(reminder_events[0]["result"].get("error") or "")


def test_different_pytest_targets_and_env_prefixes_do_not_trigger_loop_guard():
    from backend.features.task_execution.engine.coding_agent import _commands_are_similar

    assert _commands_are_similar(
        "python -m pytest tests/test_page.py::test_render_plain_text -q",
        "python -m pytest tests/test_page.py::test_toggle_completion -q",
    ) is False
    assert _commands_are_similar(
        "TZ=UTC node tests/js/time_convert_check.js",
        "TZ=Asia/Shanghai node tests/js/time_convert_check.js",
    ) is False
    assert _commands_are_similar(
        "python -c \"import pathlib; print('检查工作区')\"; echo A",
        "python -c \"import pathlib; print('检查工作区')\"; echo A B",
    ) is True


def test_turn_budget_reminder_is_injected_and_verify_receives_human_note():
    from backend.features.task_execution.engine.coding_agent import VERIFY_TOOLS

    for tool in VERIFY_TOOLS:
        fn = tool["function"]
        if fn["name"] in {"run_command", "read_file"}:
            assert "acceptance_ids" in fn["parameters"]["required"]

    with tempfile.TemporaryDirectory() as directory:
        workspace = AgentWorkspace(Path(directory), initialize_git=False)
        exec_llm = FakeLLM([
            tool_call("list_files", {"path": "."}),
            tool_call("list_files", {"path": ".", "max_depth": 1}),
            tool_call("list_files", {"path": ".", "max_depth": 3}),
            tool_call("list_files", {"path": ".", "max_depth": 4}),
            tool_call("write_file", {"path": "README.md", "content": "# ok"}),
            tool_call("submit_task", {"summary": "收到预算提醒后落盘提交"}),
        ])
        exec_agent = CodingAgent(workspace, cast(LLMClient, exec_llm), mode="execute", max_turns=6)
        exec_run = exec_agent.run(
            {"id": "T9-2", "name": "文档", "description": "写文档", "acceptance": "README 存在"},
            {"requirement": "测试", "plan": [], "upstream_results": {}},
        )
        assert exec_run.summary == "收到预算提醒后落盘提交"
        fifth_call_texts = [str(m.get("content") or "") for m in exec_llm.calls[4]["messages"]]
        assert any("轮次预算提醒" in text and "尚未写入任何文件" in text for text in fifth_call_texts)

        verify_llm = FakeLLM([
            tool_call("read_file", {"path": "README.md", "acceptance_ids": ["local:T9-2:01"]}),
            tool_call(
                "submit_verification",
                {
                    "passed": True,
                    "summary": "通过",
                    "checks": [{"acceptance_id": "local:T9-2:01", "passed": True, "evidence": "README 存在"}],
                },
            ),
        ])
        verify_agent = CodingAgent(workspace, cast(LLMClient, verify_llm), mode="verify", max_turns=6)
        verify_agent.run(
            {"id": "T9-2", "name": "文档", "acceptance_checks": [{"id": "local:T9-2:01", "text": "README 存在"}]},
            {"requirement": "测试", "plan": [], "agent_summary": "完成", "human_note": "优先核对 README.md"},
        )
        verify_prompt = str(verify_llm.calls[0]["messages"][1]["content"])
        assert "优先核对 README.md" in verify_prompt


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
        fake = FakeLLM(
            [
                tool_call("write_file", {"path": "hello.txt", "content": "hello"}),
                tool_call("run_command", {"command": "python -c \"print(open('hello.txt').read())\""}),
                tool_call("submit_task", {"summary": "已创建 hello.txt 并运行了检查命令。"}),
                inspect_hello(),
                tool_call("run_command", {"command": "python -c \"print(open('hello.txt').read())\""}),
                tool_verify(),
                tool_call("list_files", {"path": "."}),
                delivery_probe(),
                inspect_hello(),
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
        fake = FakeLLM(
            [
                tool_call("write_file", {"path": "hello.txt", "content": "hello"}),
                tool_call("run_command", {"command": "python -c \"print(open('hello.txt').read())\""}),
                tool_call("submit_task", {"summary": "已创建 hello.txt 并运行了检查命令。"}),
                inspect_hello(),
                tool_call("run_command", {"command": "python -c \"print(open('hello.txt').read())\""}),
                tool_verify(),
                tool_call("list_files", {"path": "."}),
                delivery_probe(),
                inspect_hello(),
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
        fake = FakeLLM(
            [
                tool_call("write_file", {"path": "hello.txt", "content": "wrong"}),
                tool_call("submit_task", {"summary": "第一次提交"}),
                inspect_hello(),
                tool_verify(passed=False),
                tool_call("write_file", {"path": "hello.txt", "content": "hello"}),
                tool_call("submit_task", {"summary": "根据验收反馈修复"}),
                inspect_hello(),
                tool_verify(),
                tool_call("list_files", {"path": "."}),
                delivery_probe(),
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
        fake = FakeLLM(
            [
                tool_call("write_file", {"path": "hello.txt", "content": "wrong"}),
                tool_call("submit_task", {"summary": "第一次提交"}),
                inspect_hello(),
                tool_verify(passed=False),
                tool_call("submit_task", {"summary": "第二次提交仍未修复"}),
                inspect_hello(),
                tool_verify(passed=False),
                tool_call("write_file", {"path": "hello.txt", "content": "hello"}),
                tool_call("submit_task", {"summary": "人工重试后修复"}),
                inspect_hello(),
                tool_verify(),
                tool_call("list_files", {"path": "."}),
                delivery_probe(),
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

        fake = FakeLLM(
            [
                tool_call("write_file", {"path": "hello.txt", "content": "hello"}),
                tool_call("run_command", {"command": "python -c \"print(open('hello.txt').read())\""}),
                tool_call("submit_task", {"summary": "已创建 hello.txt 并运行了检查命令。"}),
                inspect_hello(),
                tool_call("run_command", {"command": "python -c \"print(open('hello.txt').read())\""}),
                tool_verify(),
                tool_call("list_files", {"path": "."}),
                delivery_probe(),
                inspect_hello(),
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
