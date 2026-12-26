"""两条执行路径共用的空工作区判定及返工反馈。"""

import os
from typing import Any

from .agent_workspace import AgentWorkspace


def _workspace_has_files(workspace: AgentWorkspace) -> bool:
    """Read-only check for any non-.git file in the task workspace."""
    for current, dirs, files in os.walk(workspace.root):
        dirs[:] = [name for name in dirs if name not in {".git", "__pycache__", ".pytest_cache", ".venv", "node_modules"}]
        if any(not name.endswith((".pyc", ".pyo")) for name in files):
            return True
    return False


def _no_artifact_verification(task: dict, agent_result: Any = None) -> dict:
    """Verification result when the executor produced no files at all."""
    notes = str((getattr(agent_result, "final", None) or {}).get("notes") or "").strip()
    summary = str(getattr(agent_result, "summary", "") or "").strip()
    failure_reason = notes or summary or "执行 Agent 未写出任何交付物。"
    deliverables = "、".join(
        str(item) for item in (task.get("deliverables") or [])[:6] if str(item).strip()
    ) or "任务要求的交付物"
    next_action = (
        "下一轮禁止先反复读取已有设计文档或切换 read_context 偏移；"
        "直接使用上方已提供的设计原文摘录、完整验收标准和交付物要求，"
        f"先落盘「{deliverables}」的入口文件/骨架（长文档或代码先写核心部分再分段补齐），"
        "再针对具体缺口补读原文，完成后调用 submit_task。"
    )
    return {
        "passed": False,
        "raw_passed": False,
        "summary": "执行 Agent 未生成任何交付物，已跳过独立验收以避免浪费 Token。",
        "failure_reason": failure_reason,
        "next_action": next_action,
        "checks": [
            {
                "acceptance_id": criterion["id"],
                "item": criterion["text"] or criterion["id"],
                "passed": False,
                "evidence": "",
                "tool_evidence": [],
                "failed_tool": None,
                "note": "",
                "error": "工作区无任何交付物，执行 Agent 未写出文件。",
            }
            for criterion in task.get("acceptance_checks") or []
        ],
    }
