"""Task context is a prompt optimization, never verification evidence."""
import json
import time
from types import SimpleNamespace

import pytest

from backend.shared.engine.llm_client import ChatResult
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


def test_shifting_read_context_offsets_trigger_loop_guard(tmp_path):
    agent = CodingAgent(AgentWorkspace(tmp_path, initialize_git=False), None)
    agent._design_context = "设计上下文" * 2000
    for turn, offset in enumerate(range(0, 700, 100), 1):
        result, _ = agent._dispatch("read_context", {"offset": offset}, turn)
        assert result["ok"]
        if turn % 3 == 0:
            agent._dispatch("list_files", {"path": "."}, turn + 100)
    assert agent._context_loop_detected
    assert "hint" in result
    assert "未写出交付物" in result["hint"]

    written, _ = agent._dispatch("write_file", {"path": "index.html", "content": "ok"}, 50)
    assert written["ok"]
    assert not agent._context_loop_detected
    assert agent._context_reads == 0


def test_repeated_overlapping_reads_stop_before_write(tmp_path):
    agent = CodingAgent(AgentWorkspace(tmp_path, initialize_git=False), None)
    (tmp_path / "design.md").write_text(
        "\n".join(f"line {index}" for index in range(1, 201)), encoding="utf8"
    )
    result = {}
    for turn, (start, end) in enumerate(
        [(1, 100), (1, 100), (30, 130), (60, 160), (40, 140), (70, 170),
         (20, 120), (80, 180), (50, 150), (90, 190)], 1
    ):
        result, _ = agent._dispatch(
            "read_file", {"path": "design.md", "start_line": start, "end_line": end}, turn
        )
    assert agent._pre_write_loop_detected
    assert "先写出可运行的入口文件与核心实现" in result["hint"]


def test_existing_workspace_hints_targeted_edit_instead_of_overwrite(tmp_path):
    agent = CodingAgent(
        AgentWorkspace(tmp_path, initialize_git=False), None,
        workspace_has_files=True,
    )
    (tmp_path / "design.md").write_text(
        "\n".join(f"line {index}" for index in range(1, 201)), encoding="utf8"
    )
    result = {}
    for turn, (start, end) in enumerate(
        [(1, 100), (1, 100), (30, 130), (60, 160), (40, 140)], 1
    ):
        result, _ = agent._dispatch(
            "read_file", {"path": "design.md", "start_line": start, "end_line": end}, turn
        )
    assert "edit_file" in result["hint"]
    assert "不要继续复读" in result["hint"]


def test_no_artifact_verification_skips_empty_workspace(tmp_path):
    from backend.features.task_execution.engine.agent_execution import (
        _no_artifact_verification, _workspace_has_files,
    )

    workspace = AgentWorkspace(tmp_path, initialize_git=False)
    task = {"acceptance_checks": [{"id": "AC-1", "text": "应存在交付物"}]}
    assert not _workspace_has_files(workspace)
    verification = _no_artifact_verification(task)
    assert verification["passed"] is False
    assert verification["raw_passed"] is False
    assert "跳过独立验收" in verification["summary"]
    assert verification["checks"][0]["acceptance_id"] == "AC-1"
    assert "未写出文件" in verification["checks"][0]["error"]

    workspace.write_file("index.html", "<html></html>")
    assert _workspace_has_files(workspace)


def _idle_rework_plan():
    acceptance = [
        "设计文档覆盖原始设计片段-AMBER-42",
        "设计文档覆盖显示与更新规则",
        "评审记录覆盖边界与需求映射",
    ]
    design = "\n".join([
        "# 示例项目 软件设计规格",
        "## 1. 目标与范围",
        "按设计规格实现并保留可追溯记录。",
        "## 2. 需求条目",
        "- FR-001 显示与更新：" + "规格说明" * 40,
        "  - 验收：显示与内存状态一致。",
        "## 3. 设计概要",
        "| 设计编号 | 模块 | 职责 | 接口 | 关联需求 |",
        "| --- | --- | --- | --- | --- |",
        "| DES-001 | 模块A | 原始设计片段-AMBER-42 是唯一显示区域的设计依据，满足 FR-001。 | render | FR-001 |",
        "| DES-002 | 模块B | " + "其他模块内容" * 900 + " | other | FR-002 |",
        "## 4. 架构与约束",
        "| 约束 C01 | 使用本地静态文件 |",
    ])
    return {
        "requirement": {"raw": "需要一份可核对的设计文档与评审记录"},
        "nodes": [{
            "id": "TASK-1", "name": "设计 3. 设计概要", "agent": "backend",
            "phase": "design", "description": "原始设计片段-AMBER-42 对应的 DES-001 设计说明，满足 FR-001",
            "acceptance": "；".join(acceptance),
            "requirement_ids": [], "design_ids": [], "acceptance_ids": [],
            "inputs": ["设计规格第 7 行「3. 设计概要」的原文与约束"],
            "deliverables": ["设计文档/接口契约 + 评审记录"],
        }],
        "edges": [],
        "task_decomposition": {
            "plan_id": "idle-rework-plan", "plan_version": "1.0", "revision": 1,
            "source": {
                "requirements": [{"acceptance": [
                    {"id": f"AC-{index}", "text": text} for index, text in enumerate(acceptance, 1)
                ]}],
                "context": {"design_content": design},
            },
            "validation_result": {"passed": True, "execution_ready": True, "acceptance_total": 3},
            "tasks": [{"task_id": "TASK-1", "acceptance_ids": ["AC-1", "AC-2", "AC-3"]}],
        },
    }


class _IdleLoopModel:
    """Only reads design context with shifting offsets, never writes a file."""

    settings = SimpleNamespace(model="idle-loop-fixture", temperature=0)

    def __init__(self):
        self.prompts: list[str] = []
        self.systems: list[str] = []
        self.calls = 0

    def chat(self, messages, **kwargs):
        self.calls += 1
        if (self.calls - 1) % 6 == 0:
            self.prompts.append(str(messages[1].get("content") or ""))
            self.systems.append(str(messages[0].get("content") or ""))
        name, arguments = ("read_context", {"offset": (self.calls - 1) % 6 * 100})
        return ChatResult(content="", model=self.settings.model, tool_calls=[{
            "id": f"idle-{self.calls}", "type": "function",
            "function": {"name": name, "arguments": json.dumps(arguments)},
        }])


def test_context_idle_rework_carries_reason_design_and_acceptance(tmp_path):
    from backend.features.task_execution.engine.agent_execution import AgentExecutionManager
    from backend.shared.config import Settings

    model = _IdleLoopModel()
    manager = AgentExecutionManager(
        settings=Settings(api_key="fixture", execution_backend="agent"),
        workspace_root=tmp_path / "workspaces",
        llm_factory=lambda _: model,
    )
    manager.start("idle-rework-plan", _idle_rework_plan())
    deadline = time.monotonic() + 20
    report = {}
    while time.monotonic() < deadline:
        report = manager.get("idle-rework-plan") or {}
        if report.get("status") in {"waiting_human", "completed", "failed"}:
            break
        time.sleep(0.02)
    assert report["status"] == "waiting_human", report
    assert report["current_task"] == "TASK-1"
    assert len(model.prompts) == 3
    second = model.prompts[1]
    for expected in (
        "read_context 循环保护触发，未生成交付物。",
        "原始设计片段-AMBER-42",
        "设计文档覆盖原始设计片段-AMBER-42",
        "设计文档覆盖显示与更新规则",
        "评审记录覆盖边界与需求映射",
        "设计文档/接口契约 + 评审记录",
        "上一轮失败原因",
        "本轮必须执行的下一步",
        "禁止先反复读取已有设计文档或切换 read_context 偏移",
    ):
        assert expected in second, expected
    assert "不得仅靠切换 offset 或行号反复翻页" in model.systems[1]
    assert "其他模块内容" * 10 not in second
    # The second attempt also fails without writing a file.
    assert "read_context 循环保护触发，未生成交付物。" in model.prompts[2]
    assert "read_context 循环保护触发" in report["human"]["failure_reason"]
    attempts = report["tasks"]["TASK-1"]["history"]
    assert len(attempts) == 3
    assert all(not item["verification"]["passed"] for item in attempts)
    assert all("跳过独立验收" in item["verification"]["summary"] for item in attempts)


def test_no_artifact_rework_writes_file_then_runs_independent_verification(tmp_path):
    from backend.features.task_execution.engine.agent_execution import AgentExecutionManager
    from backend.shared.config import Settings
    from backend.shared.engine.llm_client import ChatResult

    class _RecoverModel:
        settings = SimpleNamespace(model="recover-fixture", temperature=0)

        def __init__(self):
            self.calls = 0

        def chat(self, messages, **kwargs):
            self.calls += 1
            if self.calls <= 6:
                name, arguments = "read_context", {"offset": (self.calls - 1) * 100}
            elif self.calls == 7:
                name, arguments = "write_file", {"path": "docs/design.md", "content": "原始设计片段-AMBER-42"}
            elif self.calls == 8:
                name, arguments = "submit_task", {"summary": "已写出设计文档与评审记录"}
            elif self.calls == 9:
                name, arguments = (
                    "read_file", {"path": "docs/design.md",
                                  "acceptance_ids": [f"local:TASK-1:0{index}" for index in range(1, 4)]}
                )
            else:
                name, arguments = ("submit_verification", {
                    "passed": True,
                    "summary": "设计文档与评审记录已核对",
                    "checks": [
                        {"acceptance_id": f"local:TASK-1:0{index}", "passed": True,
                         "evidence": "read_file 已核对"}
                        for index in range(1, 4)
                    ],
                })
            return ChatResult(content="", model=self.settings.model, tool_calls=[{
                "id": f"recover-{self.calls}", "type": "function",
                "function": {"name": name, "arguments": json.dumps(arguments)},
            }])

    model = _RecoverModel()
    manager = AgentExecutionManager(
        settings=Settings(api_key="fixture", execution_backend="agent"),
        workspace_root=tmp_path / "workspaces",
        llm_factory=lambda _: model,
    )
    manager.start("idle-rework-plan", _idle_rework_plan())
    deadline = time.monotonic() + 20
    report = {}
    while time.monotonic() < deadline:
        report = manager.get("idle-rework-plan") or {}
        if report.get("status") in {"waiting_human", "completed", "failed"}:
            break
        time.sleep(0.02)
    attempts = report["tasks"]["TASK-1"]["history"]
    assert len(attempts) == 2
    assert not attempts[0]["verification"]["passed"]
    assert "跳过独立验收" in attempts[0]["verification"]["summary"]
    assert attempts[1]["verification"]["passed"]
    assert len(attempts[1]["verification"]["checks"]) == 3
    assert all(check["tool_evidence"] for check in attempts[1]["verification"]["checks"])


def test_post_write_rotating_reads_stop_coding_and_keep_verification(tmp_path):
    """Rotating read_file ranges / python -c slices after a write must stop the
    coding loop, then still go through independent verification with evidence."""
    from backend.features.task_execution.engine.agent_execution import AgentExecutionManager
    from backend.shared.config import Settings

    class _PostWriteSpinModel:
        settings = SimpleNamespace(model="post-write-spin-fixture", temperature=0)

        def __init__(self, verify_passed: bool):
            self.verify_passed = verify_passed
            self.calls = 0
            self.verify_started = None

        def chat(self, messages, **kwargs):
            self.calls += 1
            verify_mode = "submit_verification" in messages[0]["content"]
            if verify_mode:
                if self.verify_started is None:
                    self.verify_started = self.calls
                if self.calls == self.verify_started:
                    name, arguments = (
                        "read_file", {"path": "docs/design.md",
                                      "acceptance_ids": [f"local:TASK-1:0{i}" for i in range(1, 4)]}
                    )
                else:
                    name, arguments = ("submit_verification", {
                        "passed": self.verify_passed,
                        "summary": "独立验收结论",
                        "checks": [
                            {"acceptance_id": f"local:TASK-1:0{i}", "passed": self.verify_passed,
                             "evidence": "read_file 已核对"}
                            for i in range(1, 4)
                        ],
                    })
            elif self.calls == 1:
                name, arguments = ("write_file", {"path": "docs/design.md", "content": "设计文档正文"})
            elif self.calls % 2 == 0:
                name, arguments = ("read_file", {"path": "docs/design.md",
                                                 "start_line": 1 + (self.calls % 5)})
            else:
                start = (self.calls % 7) * 100
                name, arguments = ("run_command", {
                    "command": f"python -c \"import io;print(io.open('docs/design.md').read()[{start}:{start + 100}])\""
                })
            return ChatResult(content="", model=self.settings.model, tool_calls=[{
                "id": f"spin-{self.calls}", "type": "function",
                "function": {"name": name, "arguments": json.dumps(arguments)},
            }])

    for verify_passed in (False, True):
        model = _PostWriteSpinModel(verify_passed)
        manager = AgentExecutionManager(
            settings=Settings(api_key="fixture", execution_backend="agent"),
            workspace_root=tmp_path / f"workspaces-{verify_passed}",
            llm_factory=lambda _: model,
        )
        manager.start("idle-rework-plan", _idle_rework_plan())
        deadline = time.monotonic() + 20
        report = {}
        while time.monotonic() < deadline:
            report = manager.get("idle-rework-plan") or {}
            if report.get("status") in {"waiting_human", "completed", "failed"}:
                break
            time.sleep(0.02)
        history = report["tasks"]["TASK-1"]["history"]
        assert history
        attempt = history[0]
        assert "写后重复读取/检查保护触发" in attempt["agent_final"]["notes"]
        assert "未判定验收通过" in attempt["agent_final"]["notes"]
        assert attempt["passed"] is verify_passed
        assert len(attempt["verification"]["checks"]) == 3
        assert all(
            check["acceptance_id"] == f"local:TASK-1:0{i}"
            and bool(check["tool_evidence"])
            for i, check in enumerate(attempt["verification"]["checks"], 1)
        )
        # Coding loop stopped well before the 80-turn cap.
        executor_calls = [
            event for event in report["events"]
            if event.get("kind") == "tool" and event.get("role") == "executor"
            and event.get("attempt") == 1
        ]
        assert len(executor_calls) < 20
