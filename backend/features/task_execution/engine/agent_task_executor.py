"""内置代码 Agent 的单任务执行器。

M5 任务执行直接复用平台已有的 ``CodingAgent`` 与受控工作区：
- 执行 Agent 在本次运行的独立工作区内读写文件、运行命令与测试；
- 独立验收 Agent 只读检查工作区并逐条核验任务验收标准；
- 不调用外部 HTTP 执行服务，也不需要启动额外进程。
"""

from __future__ import annotations

import time
from dataclasses import replace
from typing import Any, Callable

from .acceptance_stages import delivery_task, integration_checks
from .acceptance_trace import link_local_checks, source_checks, trace_delivery
from .artifact_checks import _workspace_has_files, _no_artifact_verification
from .agent_workspace import AgentWorkspace, WorkspaceError, workspace_for_run
from .coding_agent import (
    AgentCancelled,
    AgentConfigError,
    AgentRunResult,
    AgentError,
    CodingAgent,
    normalize_verification,
    split_acceptance,
)
from .task_executor import ExecutorError
from .execution_budget import MeteredModel
from .task_files import TaskFiles, snapshot
from backend.shared.engine.llm_client import LLMClient, LLMError


def _setting(settings: Any, name: str, default: Any = "") -> Any:
    value = getattr(settings, name, None)
    return default if value is None else value


class AgentTaskExecutor:
    """让 M5 的单一任务协议直接驱动内置代码 Agent。"""

    execution_mode = "agent"

    def __init__(
        self,
        settings: Any,
        *,
        plan: dict | None = None,
        llm_factory: Callable | None = None,
    ) -> None:
        self.settings = settings
        self.plan = plan if isinstance(plan, dict) else {}
        self.staged = any(t.get("task_type") for t in self.plan.get("tasks") or [])
        self.sources = source_checks(self.plan) if self.staged else []
        self._llm_factory = llm_factory
        self._workspaces: dict[tuple[str, str], AgentWorkspace] = {}
        self._workspace_paths: dict[tuple[str, str], str] = {}

    # ------------------------------------------------------------------
    @property
    def endpoint(self) -> str:
        """用于 M5 的运行配置指纹；不包含密钥。"""
        base_url = _setting(
            self.settings,
            "effective_coding_base_url",
            _setting(self.settings, "base_url", ""),
        )
        model = _setting(
            self.settings,
            "effective_coding_model",
            _setting(self.settings, "model", ""),
        )
        return f"builtin-agent:{base_url}:{model}"

    @property
    def model(self) -> str:
        return str(
            _setting(
                self.settings,
                "effective_coding_model",
                _setting(self.settings, "model", ""),
            )
        )

    def _workspace_root(self):
        root = getattr(self.settings, "workspace_root", None)
        if root:
            return root
        from backend.shared.config import ROOT

        return ROOT / "workspaces"

    def prepare_run(self, plan_id: str, run_id: str) -> str:
        """准备并返回本次运行的工作区路径。"""
        workspace = self._workspace(plan_id, run_id)
        return str(workspace.root)

    def workspace_display(self, plan_id: str, run_id: str) -> str:
        return self._workspace_paths.get((str(plan_id), str(run_id)), "")

    def _workspace(self, plan_id: str, run_id: str) -> AgentWorkspace:
        key = (str(plan_id), str(run_id))
        workspace = self._workspaces.get(key)
        if workspace is not None:
            return workspace
        path = workspace_for_run(self._workspace_root(), plan_id, run_id)
        workspace = AgentWorkspace(
            path,
            allow_install=bool(_setting(self.settings, "agent_allow_install", False)),
            command_timeout=float(
                _setting(self.settings, "agent_command_timeout", 120.0)
            ),
        )
        self._workspaces[key] = workspace
        self._workspace_paths[key] = str(workspace.root)
        return workspace

    # ------------------------------------------------------------------
    def _secrets(self) -> list[str]:
        return [
            str(value)
            for value in (
                _setting(self.settings, "api_key", ""),
                _setting(self.settings, "coding_api_key", ""),
                _setting(self.settings, "execution_api_key", ""),
                _setting(self.settings, "api_access_key", ""),
            )
            if value
        ]

    def _redact(self, text: Any) -> str:
        value = str(text or "")
        for secret in self._secrets():
            if secret and len(secret) >= 6:
                value = value.replace(secret, "***")
        return value

    def _make_llm(self) -> LLMClient:
        if self._llm_factory is not None:
            return self._llm_factory(self.settings)
        settings = self.settings
        client_settings = replace(
            settings,
            api_key=_setting(
                settings,
                "effective_coding_api_key",
                _setting(settings, "api_key", ""),
            ),
            base_url=_setting(
                settings,
                "effective_coding_base_url",
                _setting(settings, "base_url", ""),
            ),
            model=_setting(
                settings,
                "effective_coding_model",
                _setting(settings, "model", ""),
            ),
            temperature=float(_setting(settings, "coding_temperature", 0.1)),
            timeout=float(_setting(settings, "coding_timeout", 180.0)),
        )
        return LLMClient(client_settings)

    # ------------------------------------------------------------------ 上下文
    def _design_context(self) -> str:
        source = self.plan.get("source") if isinstance(self.plan, dict) else {}
        if not isinstance(source, dict):
            source = {}
        parts: list[str] = []
        goal = str(source.get("goal") or "").strip()
        if goal:
            parts.append(f"项目目标：{goal}")
        scope = str(source.get("scope") or "").strip()
        if scope:
            parts.append(f"项目范围：{scope}")
        files = source.get("files")
        if isinstance(files, dict):
            for name, content in files.items():
                text = str(content or "").strip()
                if text:
                    parts.append(f"设计规格文件 {name}：\n{text}")
        elif isinstance(files, list):
            for index, item in enumerate(files, 1):
                if isinstance(item, dict):
                    name = item.get("name") or item.get("path") or f"文件{index}"
                    content = item.get("content") or item.get("text") or ""
                else:
                    name, content = f"文件{index}", item
                text = str(content or "").strip()
                if text:
                    parts.append(f"设计规格文件 {name}：\n{text}")
        if not parts:
            documents = self.plan.get("documents") if isinstance(self.plan, dict) else {}
            if isinstance(documents, dict):
                for key in ("tasks_md", "orchestration_md"):
                    text = str(documents.get(key) or "").strip()
                    if text:
                        parts.append(f"任务计划文档 {key}：\n{text}")
        return "\n\n".join(parts)[:30000]

    def _plan_summary(self) -> list[dict]:
        if not isinstance(self.plan, dict):
            return []
        tasks = self.plan.get("tasks") or []
        if not isinstance(tasks, list):
            return []
        dependencies: dict[str, list[str]] = {}
        for edge in self.plan.get("dependencies") or []:
            if not isinstance(edge, dict):
                continue
            source = edge.get("source_task_id")
            target = edge.get("target_task_id")
            if source and target:
                dependencies.setdefault(str(target), []).append(str(source))
        schedule = self.plan.get("schedule") or {}
        assignments: dict[str, str] = {}
        if isinstance(schedule, dict):
            for slot in schedule.get("assignments") or []:
                if isinstance(slot, dict) and slot.get("task_id"):
                    assignments[str(slot["task_id"])] = str(slot.get("agent_id") or "")
        agents = (self.plan.get("resource_plan") or {}).get("agents") or {}
        result = []
        for task in tasks:
            if not isinstance(task, dict):
                continue
            task_id = str(task.get("task_id") or task.get("id") or "")
            if not task_id:
                continue
            agent_id = assignments.get(task_id) or str(
                task.get("suggested_agent") or task.get("owner_role") or ""
            )
            agent_meta = agents.get(agent_id) if isinstance(agents, dict) else {}
            agent_name = (
                str(agent_meta.get("name") or agent_id)
                if isinstance(agent_meta, dict)
                else agent_id
            )
            result.append(
                {
                    "id": task_id,
                    "name": str(task.get("task_name") or task.get("name") or task_id),
                    "agent_name": agent_name or agent_id,
                    "depends_on": list(dict.fromkeys(dependencies.get(task_id, []))),
                }
            )
        return result

    # ------------------------------------------------------------------ 任务
    def _acceptance_checks(self, task: dict, m5: dict) -> tuple[str, list[dict]]:
        task_id = str(task.get("id") or "task")
        raw_items = m5.get("acceptance_criteria") or []
        if isinstance(raw_items, str):
            raw_items = [raw_items]
        items = [str(item).strip() for item in raw_items if str(item).strip()]
        if not items:
            acceptance_ids = [
                str(item) for item in (m5.get("acceptance_ids") or []) if str(item).strip()
            ]
            requirements = m5.get("requirements") or {}
            if isinstance(requirements, dict):
                for requirement in requirements.values():
                    if not isinstance(requirement, dict):
                        continue
                    acceptance = requirement.get("acceptance") or {}
                    if not isinstance(acceptance, dict):
                        continue
                    for identifier in acceptance_ids:
                        text = str(acceptance.get(identifier) or "").strip()
                        if text and text not in items:
                            items.append(text)
        if not items:
            items = split_acceptance(str(task.get("acceptance") or ""))
        if not items:
            deliverables = [
                str(item).strip()
                for item in (m5.get("deliverables") or [])
                if str(item).strip()
            ]
            title = str(task.get("name") or task_id)
            items = [
                (
                    "交付物已写入工作区且内容完整：" + "、".join(deliverables[:6]) + "。"
                    if deliverables
                    else f"任务「{title}」声明的交付内容已写入工作区并可核对。"
                ),
                "交付物与任务说明一致，可被后续任务读取使用或复核。",
            ]
        checks = [
            {
                "id": f"local:{task_id}:{index:02d}",
                "text": text,
                "requires_command": True,
            }
            for index, text in enumerate(dict.fromkeys(items), 1)
        ]
        link_local_checks(checks, self.sources, task_id)
        return "；".join(item["text"] for item in checks), checks

    def _task_payload(self, task: dict, m5: dict) -> dict:
        acceptance, checks = self._acceptance_checks(task, m5)
        verification_parts: list[str] = []
        method = str(m5.get("verification_method") or "").strip()
        if method:
            verification_parts.append(f"验证方法：{method}")
        acceptance_ids = [
            str(item) for item in (m5.get("acceptance_ids") or []) if str(item).strip()
        ]
        if acceptance_ids:
            verification_parts.append(
                "关联验收编号：" + "、".join(acceptance_ids[:40])
            )
        quotes = [
            str(item).strip()
            for item in (m5.get("source_quotes") or [])
            if str(item).strip()
        ]
        if quotes:
            verification_parts.append(
                "来源规格摘录：" + " | ".join(quotes[:6])[:2000]
            )
        verification_parts.append(
            "任务验收（local:）逐条检查当前交付物。集成验收（integration:）只验证已交接的上游与当前任务，"
            "不得提前要求未来任务的代码、整套测试或额外文件。当前明确要求的检查必须全部执行。"
            "正式 run_command 从首次检查就绑定实际覆盖的 ID，分别执行无关断言；"
            "仅环境探测不绑定。服务测试应限时启动、探活并清理子进程，勿直接运行不退出的服务。"
            "Windows 下使用单条跨平台命令（如 python 脚本.py），不要使用 bash 的 ;、&&、$?。"
        )
        payload = {
            "id": str(task.get("id") or ""),
            "name": str(task.get("name") or task.get("id") or ""),
            "agent": str(task.get("agent") or ""),
            "agent_name": str(task.get("agent_name") or task.get("agent") or ""),
            "agent_role": str(task.get("agent_role") or m5.get("agent_role") or ""),
            "priority": str(task.get("priority") or ""),
            "description": str(task.get("description") or ""),
            "acceptance": acceptance,
            "acceptance_checks": checks,
            "acceptance_ids": acceptance_ids,
            "requirement_ids": list(m5.get("requirement_ids") or []),
            "design_ids": list(m5.get("design_ids") or []),
            "deliverables": list(m5.get("deliverables") or []),
            "inputs": list(m5.get("task_inputs") or []),
            "verification_method": method,
            "verification_statement": "\n".join(verification_parts),
            "module": str(m5.get("module_id") or task.get("module") or ""),
        }
        return payload

    def _feedback(self, task: dict) -> list[dict]:
        summary = task.get("last_feedback")
        if not isinstance(summary, dict):
            return []
        previous = summary.get("result")
        previous = previous if isinstance(previous, dict) else {}
        checks = [
            {
                "item": str(item.get("item") or "验收项"),
                "passed": bool(item.get("passed")),
                "error": str(item.get("error") or ""),
                "evidence": str(item.get("evidence") or ""),
            }
            for item in (previous.get("checks") or [])
            if isinstance(item, dict)
        ]
        texts: list[str] = []
        if previous.get("error"):
            texts.append(f"上次失败原因：{previous['error']}")
        elif previous.get("summary"):
            texts.append(f"上次执行摘要：{previous['summary']}")
        note = str(summary.get("note") or "").strip()
        if note:
            texts.append(f"人工补充要求：{note}")
        reason = previous.get("failure_reason") or previous.get("output")
        action = previous.get("next_action")
        failed_items = [check["item"] for check in checks if not check["passed"]]
        commands = list(dict.fromkeys(
            self._redact(event["command"])[:240]
            for row in previous.get("checks", []) if not row.get("passed")
            for event in row.get("tool_evidence", []) if event.get("command") and not event.get("passed")
        ))
        if failed_items:
            action = (
                "按以下未通过项修复，先补缺失文件和测试入口，再进行定向复测："
                + "；".join(failed_items)[:720]
                + "。"
                + ("修复后定向复测：" + "；".join(commands[:3]) if commands else "")
                + str(action or "")
            )
        if not checks and not texts and not reason and not action:
            return []
        return [{
            "summary": self._redact("；".join(texts) or "上一轮未通过。"),
            "checks": checks,
            "failure_reason": self._redact(reason)[:1000],
            "next_action": self._redact(action)[:1200],
        }]

    def _command_failure(self, events: list[dict]) -> str:
        # 仅作排障信息，不把未绑定的命令计作验收证据。
        for event in reversed(events):
            if event.get("tool") != "run_command":
                continue
            result = event.get("result") or {}
            if "exit_code" not in result and not result.get("timed_out"):
                continue
            if result.get("exit_code") == 0 and not result.get("timed_out"):
                return ""
            command = self._redact((event.get("args") or {}).get("command"))[:180]
            status = "超时" if result.get("timed_out") else f"退出码 {result.get('exit_code')}"
            tail = self._redact(result.get("output") or result.get("error"))[-450:]
            return f"最近命令 {command} {status}：{tail}"
        return ""

    def _compact_tool_evidence(self, events: Any) -> list[dict]:
        if not isinstance(events, list):
            return []
        compact: list[dict] = []
        for event in events[-8:]:
            if not isinstance(event, dict):
                continue
            args = event.get("args") if isinstance(event.get("args"), dict) else {}
            result = event.get("result") if isinstance(event.get("result"), dict) else {}
            tool = str(event.get("tool") or "")
            entry: dict[str, Any] = {
                "tool": tool,
                "ok": bool(event.get("ok")),
                "passed": bool(event.get("passed")),
            }
            if tool == "run_command":
                entry["command"] = self._redact(args.get("command"))[:240]
                if type(result.get("exit_code")) is int:
                    entry["exit_code"] = result["exit_code"]
                if result.get("timed_out"):
                    entry["timed_out"] = True
                if result.get("error"):
                    entry["error"] = self._redact(result.get("error"))[:300]
                elif result.get("output"):
                    entry["output"] = self._redact(result.get("output"))[:400]
            elif tool == "read_file":
                entry["path"] = self._redact(args.get("path"))[:200]
                if result.get("error"):
                    entry["error"] = self._redact(result.get("error"))[:300]
            compact.append(entry)
        return compact

    def verify_delivery(self, session):
        """Run once after the complete M5 graph has passed its local and edge checks."""
        task = delivery_task()
        checks = task["acceptance_checks"]
        checks.extend(self.sources)
        task["verification_statement"] = (
            "原始验收编号必须按原文逐条实测。任务关联仅供追溯，不代表通过。"
            "每个编号单独绑定命令，或运行有逐项断言的测试套件，成功断言后每行输出“编号 PASS”。"
            "禁止只打印结果或把整套命令退出码当作逐项结论。"
        )
        verifier = None
        meter = None
        try:
            invalid = [row["id"] for row in self.sources if not row["text"] or not row["task_ids"]]
            if invalid:
                raise ExecutorError("原始验收项缺少唯一原文或任务关联：" + "、".join(invalid))
            workspace = self._workspace(session["plan_id"], session["run_id"])
            completed = {}
            specs = {row["task_id"]: row for row in self.plan["tasks"]}
            if set(specs) != set(session["order"]) or not specs:
                raise ExecutorError("任务列表与发布版本不一致。")
            for key in session["order"]:
                node = session["tasks"][key]
                result = node.get("result") or {}
                if node["status"] != "completed" or result.get("verified") is not True:
                    raise ExecutorError(f"{key} 未通过验收。")
                edges = [edge for edge in self.plan.get("dependencies") or []
                         if edge.get("target_task_id") == key]
                required = {row["id"] for row in integration_checks(key, edges)}
                _, local = self._acceptance_checks(node, specs[key])
                required.update(row["id"] for row in local)
                evidenced = {row.get("acceptance_id") for row in result.get("checks", [])
                             if row.get("passed") is True and any(
                                 event.get("tool") == "run_command" and event.get("exit_code") == 0
                                 and not event.get("timed_out") and event.get("passed") is True
                                 for event in row.get("tool_evidence", [])
                             )}
                if not required.issubset(evidenced):
                    raise ExecutorError(f"{key} 缺少任务或集成验收证据，请重新验证。")
                for path, digest in result.get("file_manifest", {}).items():
                    completed[path] = (key, digest)
            files = TaskFiles({}, task["id"], {}, {"completed_files": completed}, workspace)
            if not files.before:
                raise ExecutorError("最终工作区为空")
            meter = MeteredModel(self._make_llm(), 0, session.get("usage", {}).get("total_tokens", 0))
            verifier = CodingAgent(
                workspace, meter, mode="verify",
                max_turns=max(8, int(_setting(self.settings, "agent_max_turns", 80)) // 2),
                max_tokens=int(_setting(self.settings, "agent_max_tokens", 16384)),
                max_commands=int(_setting(self.settings, "agent_max_commands", 80)),
                tool_protocol=str(_setting(self.settings, "agent_tool_protocol", "auto") or "auto"),
                secrets=self._secrets(),
            )
            verifier.task_files = files
            result = verifier.run(task, {
                "requirement": session["requirement"],
                "design_context": self._design_context(),
                "plan": self._plan_summary(),
            })
            report = normalize_verification(result.final, checks, result.tool_events)
            verified_files = snapshot(workspace)
            issues = files.check(verified_files)
            if verified_files != files.before:
                issues.append("最终验收期间产物发生变化，需要重新验收。")
            if not issues and report["passed"]:
                report["verified_files"] = verified_files
            if issues:
                report.update(passed=False, summary="；".join(issues))
        except Exception as exc:
            message = self._redact(exc)
            report = normalize_verification({}, checks, [], error=message)
            report.update(passed=False, summary=message)
        trace_delivery(report, self.sources)
        for row in report["checks"]:
            row["stage"] = "delivery"
            row["tool_evidence"] = self._compact_tool_evidence(row.get("tool_evidence"))
        report["usage"] = meter.usage if meter else {}
        return report

    # ------------------------------------------------------------------ 执行
    def execute(self, task: dict, context: dict) -> dict:
        plan_id = str(context.get("plan_id") or "")
        run_id = str(context.get("run_id") or "")
        if not plan_id or not run_id:
            raise ExecutorError("缺少执行会话信息，无法启动内置 Agent。")
        m5 = task.get("m5") or context.get("m5") or {}
        if not isinstance(m5, dict):
            m5 = {}
        try:
            workspace = self._workspace(plan_id, run_id)
        except (OSError, WorkspaceError) as exc:
            raise ExecutorError(f"无法准备工作区：{self._redact(exc)}") from exc
        try:
            files = TaskFiles(self.plan, task["id"], m5, context, workspace)
            llm = MeteredModel(self._make_llm(), task.get("usage", {}).get("total_tokens", 0),
                               context.get("run_tokens", 0))
        except ExecutorError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ExecutorError(
                f"无法创建编码模型客户端：{self._redact(exc)}"
            ) from exc

        payload = self._task_payload(task, m5)
        payload["reserved_modules"] = sorted(files.modules)
        payload["handoff_files"] = files.inputs
        payload["readonly_files"] = sorted(files.readonly | files.reserved)
        requirement = str(context.get("requirement") or "")
        design_context = self._design_context()
        plan_summary = self._plan_summary()
        upstream = context.get("upstream_results") or {}
        agent_context = {
            "requirement": requirement,
            "design_context": design_context,
            "plan": plan_summary,
            "upstream_results": upstream,
        }
        started = time.perf_counter()
        max_turns = int(_setting(self.settings, "agent_max_turns", 80))
        max_tokens = int(_setting(self.settings, "agent_max_tokens", 16384))
        max_commands = int(_setting(self.settings, "agent_max_commands", 80))
        tool_protocol = str(_setting(self.settings, "agent_tool_protocol", "auto") or "auto")
        secrets = self._secrets()

        feedback = task.get("last_feedback") or {}
        previous = feedback.get("result") or {}
        recheck = (files.before and previous.get("recheck_files") == files.before
                   and not str(feedback.get("note") or "").strip())
        try:
            executor = CodingAgent(
                workspace,
                llm,
                mode="execute",
                max_turns=max_turns,
                max_tokens=max_tokens,
                max_commands=max_commands,
                tool_protocol=tool_protocol,
                secrets=secrets,
            )
            executor.task_files = files
            if recheck:
                agent_result = AgentRunResult(summary=previous.get("summary") or "重新独立验收现有文件")
            else:
                agent_result = executor.run(payload, agent_context, feedback=self._feedback(task))
        except AgentCancelled as exc:
            raise ExecutorError("内置 Agent 执行已取消。") from exc
        except (AgentConfigError, LLMError, AgentError) as exc:
            return {"verified": False, "needs_human": True, "error": self._redact(exc),
                    "usage": llm.usage, "checks": [], "mode": "agent", "artifacts": [],
                    "summary": "编码暂停，保留当前工作区。"}
        except Exception as exc:  # noqa: BLE001
            raise ExecutorError(
                f"内置 Agent 执行异常：{self._redact(exc)}"
            ) from exc

        verification_error = ""
        interrupted = False
        verifier = None
        handoffs = integration_checks(task["id"], m5.get("handoffs") or []) if self.staged else []
        rounds = [payload]
        if handoffs:
            rounds.append({
                **payload,
                "name": "集成验收 · " + payload["name"],
                "description": "仅核验当前任务与已交接上游的实际协作。每条交接需运行命令验证接口、数据或文件的真实使用。",
                "acceptance": "\n".join(row["text"] for row in handoffs),
                "acceptance_checks": handoffs,
                "verification_statement": "仅绑定本轮 integration: 编号，逐条核验交接。不得使用上一轮结论替代验证。",
            })
        integration_started = False
        if not _workspace_has_files(workspace):
            verification = _no_artifact_verification(payload, agent_result)
        else:
            collected = []
            for current in rounds:
                integration_started = current is not payload
                verifier = None
                try:
                    verifier = CodingAgent(
                        workspace, llm, mode="verify",
                        max_turns=max(8, max_turns // 2),
                        max_tokens=max_tokens, max_commands=max_commands,
                        tool_protocol=tool_protocol, secrets=secrets,
                    )
                    verifier.task_files = files
                    verify_result = verifier.run(current, {
                        **agent_context,
                        "agent_summary": agent_result.summary,
                        "human_note": str((task.get("last_feedback") or {}).get("note") or ""),
                    })
                    verification = normalize_verification(
                        verify_result.final, current["acceptance_checks"], verify_result.tool_events,
                    )
                except Exception as exc:  # noqa: BLE001
                    interrupted = isinstance(exc, LLMError) or bool(llm.blocked)
                    verification_error = self._redact(exc)
                    verification = normalize_verification(
                        {}, current["acceptance_checks"], [],
                        error=f"独立验收 Agent 未能完成验收：{verification_error}",
                    )
                collected.extend(verification["checks"])
                if not verification["passed"] or files.check(snapshot(workspace)):
                    break
            verification["checks"] = collected

        checks: list[dict] = []
        links = {row["id"]: row["source_acceptance_ids"] for row in payload["acceptance_checks"]}
        for item in verification.get("checks") or []:
            checks.append(
                {
                    "acceptance_id": str(item.get("acceptance_id") or ""),
                    "source_acceptance_ids": links.get(item.get("acceptance_id"), []),
                    "item": str(item.get("item") or "验收项"),
                    "passed": bool(item.get("passed")),
                    "error": self._redact(item.get("error"))[:1000],
                    "evidence": self._redact(item.get("evidence"))[:1000],
                    "tool_evidence": self._compact_tool_evidence(
                        item.get("tool_evidence")
                    ),
                }
            )
        after = snapshot(workspace)
        violations = files.check(after)
        if violations:
            checks.append({"item": "文件交付契约", "passed": False, "error": "；".join(violations)})
        passed = (bool(verification.get("passed")) and bool(checks) and not violations
                  and (not handoffs or integration_started))
        if not passed and checks and all(item["passed"] for item in checks):
            checks.append(
                {
                    "acceptance_id": "",
                    "stage": "integration" if integration_started else "task",
                    "item": "独立验收结论",
                    "passed": False,
                    "error": self._redact(
                        verification.get("summary") or "独立验收未通过。"
                    )[:1000],
                    "evidence": "",
                }
            )
        reason = action = ""
        if not passed:
            failed = next((c["error"] for c in checks if not c["passed"] and c["error"]), "")
            cause = verification.get("failure_reason") or verification_error or failed or verification.get("summary")
            diagnostic = self._command_failure(getattr(verifier, "tool_events", []))
            reason = self._redact("；".join(filter(None, [cause, diagnostic])))[:1000]
            action = verification.get("next_action") or (
                "保留已有文件，定位失败断言或命令，修正后针对失败项复测。"
                "若命令重复或超时，先检查子进程退出、端口占用和服务启动日志，禁止原样重复。"
                "已有功能正确时不要重写，提交给独立验收逐条绑定证据。"
            )
        duration_ms = int((time.perf_counter() - started) * 1000)

        retry_files = set(previous.get("artifacts") or [])
        owned = {
            path for path, digest in after.items()
            if (files.before.get(path) != digest or path in retry_files)
            and not files.protected(path)
        }
        owned.update(files.declared_paths(after))
        commit: dict = {}
        if passed:
            try:
                commit = workspace.commit(
                    f"task {payload['id']}: {payload['name']}"
                )
            except Exception as exc:  # noqa: BLE001
                commit = {"ok": False, "error": self._redact(exc)}

        error = llm.blocked or (verification_error if interrupted else "")
        failed_ids = sorted(row.get("acceptance_id") or row["item"] for row in checks if not row["passed"])
        unchanged = files.before == after
        if failed_ids and unchanged and previous.get("failed_ids") == failed_ids:
            error = error or "连续两轮失败项相同，文件内容未变化，已暂停自动返工。" + reason
        for check in checks:
            check.setdefault("stage", "integration" if check.get("acceptance_id", "").startswith("integration:") else "task")
        stages = {}
        for stage in ("task", "integration"):
            rows = [row for row in checks if row["stage"] == stage]
            if rows:
                stages[stage] = {
                    "passed": all(row["passed"] for row in rows),
                    "ids": [row.get("acceptance_id") for row in rows],
                }
        if handoffs and "integration" not in stages:
            stages["integration"] = {"passed": False, "status": "blocked", "ids": [row["id"] for row in handoffs]}
        if not checks:
            error = self._redact(
                verification.get("summary") or "独立验收未返回结果。"
            )[:1000]
        return {
            "summary": self._redact(agent_result.summary)[:4000],
            "recheck_only": bool(recheck),
            "output": self._redact((agent_result.final or {}).get("notes"))[:4000],
            "failure_reason": reason,
            "next_action": self._redact(action),
            "artifacts": sorted(owned),
            "file_manifest": {path: after[path] for path in sorted(owned)} if passed else {},
            "checks": checks,
            "error": error,
            "needs_human": bool(error),
            "recheck_files": after if interrupted and not violations else {},
            "failed_ids": failed_ids,
            "files_changed": not unchanged,
            "agent": str(task.get("agent_name") or task.get("agent") or ""),
            "duration_ms": duration_ms,
            "mode": "agent",
            "verified": passed,
            "verification": {
                "related_acceptance_ids": [row["id"] for row in self.sources if task["id"] in row["task_ids"]],
                "stages": stages,
                "passed": passed,
                "summary": self._redact(verification.get("summary"))[:2000],
                "checks": checks,
                "error": verification_error[:1000],
            },
            "checkpoint": str(commit.get("commit") or ""),
            "checkpoint_error": (
                ""
                if commit.get("ok", True)
                else self._redact(commit.get("error"))[:1000]
            ),
            "usage": llm.usage,
        }
