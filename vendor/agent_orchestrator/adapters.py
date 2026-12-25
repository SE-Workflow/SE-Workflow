"""适配器：与宿主系统（任务分解 / Agent 目录 / LLM 客户端）对接。

模块内部只认领域模型，宿主侧的松散 dict 与客户端在这里完成转换，保证
编排核心可移植、可独立运行。提供：

- 输入：``tasks_from_decomposition``、``agents_from_catalog``；
- LLM：``LLMClientAdapter``（把任意 OpenAI 风格客户端适配成 LLMPort）；
- 输出：``to_legacy_orchestration``（与原项目编排结果完全同构，直接接入）。
"""

from __future__ import annotations

from typing import Any

from .models import (
    AgentProfile,
    OrchestrationPlan,
    TaskSpec,
)
from .skills import AGENT_DEFAULT_SKILLS


# ----------------------------------------------------------------------
# 输入适配器
# ----------------------------------------------------------------------
def tasks_from_decomposition(payload: Any) -> list[TaskSpec]:
    """从任务分解产物构造 TaskSpec 列表。

    接受三种形态：
    - 完整 decomposition 对象：``{"tasks": [...]}``；
    - 直接的任务数组：``[ {...}, {...} ]``；
    - 单个任务 dict。
    """
    if isinstance(payload, dict) and "tasks" in payload:
        raw_tasks = payload.get("tasks") or []
    elif isinstance(payload, list):
        raw_tasks = payload
    elif isinstance(payload, dict):
        raw_tasks = [payload]
    else:
        raw_tasks = []

    tasks: list[TaskSpec] = []
    seen: set[str] = set()
    for raw in raw_tasks:
        if not isinstance(raw, dict):
            continue
        task = TaskSpec.from_dict(raw)
        if task.id in seen:
            # 与 OrchestrationService._validate 保持同一口径：重复 ID 是
            # 上游数据错误，不能在适配器里静默改名后继续排程。
            raise ValueError(f"任务 ID 存在重复：{task.id}")
        seen.add(task.id)
        tasks.append(task)
    return tasks


def agents_from_catalog(catalog: dict[str, dict]) -> list[AgentProfile]:
    """把宿主 Agent 目录（原项目 AGENTS 结构）转成 AgentProfile。

    自动用标准技能表补齐技能，容量 / 效率等可被条目内的显式字段覆盖，
    未提供时使用工业级默认值。
    """
    profiles: list[AgentProfile] = []
    for agent_id, meta in catalog.items():
        meta = dict(meta or {})
        meta.setdefault("id", agent_id)
        meta.setdefault("skills", list(AGENT_DEFAULT_SKILLS.get(agent_id, ())))
        meta.setdefault("capacity", 4)
        meta.setdefault("efficiency", 1.0)
        profiles.append(AgentProfile.from_dict(meta))
    return profiles


# ----------------------------------------------------------------------
# LLM 适配器
# ----------------------------------------------------------------------
class LLMClientAdapter:
    """把 OpenAI 风格客户端适配成编排模块的 LLMPort。

    被适配对象只需提供：
    ``chat(messages, *, json_mode, temperature, max_tokens) -> 对象.content``
    原项目 ``engine.llm_client.LLMClient`` 可直接传入。
    """

    def __init__(self, client: Any) -> None:
        self.client = client

    def complete(
        self,
        messages: list[dict],
        *,
        json_mode: bool = True,
        temperature: float = 0.2,
        max_tokens: int = 5000,
    ) -> str:
        result = self.client.chat(
            messages,
            json_mode=json_mode,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        return getattr(result, "content", str(result))


# ----------------------------------------------------------------------
# 输出适配器
# ----------------------------------------------------------------------
def to_legacy_orchestration(plan: OrchestrationPlan) -> dict:
    """输出与原项目 ``normalize_orchestration`` 同构的 dict，可直接接入。

    结构：summary / edges / stages / assignments / parallel_groups / warnings。
    """
    assignment_map = plan.assignment_map()
    profiles = {
        str(item.get("id")): item
        for item in (plan.meta.get("agent_profiles") or [])
        if isinstance(item, dict) and item.get("id")
    }

    def responsibility(agent_id: str) -> str:
        role = str((profiles.get(agent_id) or {}).get("role") or "").strip()
        if not role:
            return "主责承接"
        return role if "主责承接" in role else f"{role}；主责承接"

    assignments: dict[str, dict] = {}
    for task_id, assignment in assignment_map.items():
        assignments[task_id] = {
            "agent": assignment.agent_id,
            "role": responsibility(assignment.agent_id),
            # 以下字段让宿主结果页/甘特图无需重跑 HEFT 就能展示真实排期
            "start": round(assignment.start, 2),
            "finish": round(assignment.finish, 2),
            "duration": round(assignment.duration, 2),
            "score": round(assignment.score.total_score, 4),
            "source": assignment.source,
            "overridden": assignment.overridden,
            "override_reason": assignment.override_reason,
            "data_ready": round(assignment.data_ready, 2),
            "wait_reason": assignment.wait_reason,
            "wait_kind": assignment.wait_kind,
            "owner_role": assignment.owner_role,
            "requirement_ids": list(assignment.requirement_ids),
            "acceptance_ids": list(assignment.acceptance_ids),
        }

    return {
        "summary": plan.meta.get("summary", "工业级编排模块产出"),
        # 严格对齐 normalize_orchestration：edge 仅含 from/to/kind/label
        "edges": [
            {
                "from": edge.source,
                "to": edge.target,
                "kind": edge.kind.value,
                "label": edge.label,
            }
            for edge in plan.edges
        ],
        "stages": [
            {
                "level": stage.level,
                "name": stage.name,
                "parallel": stage.parallel,
                "nodes": list(stage.node_ids),
                "start": round(stage.start, 2),
                "finish": round(stage.finish, 2),
                "peak": stage.peak,
                "waiting": stage.waiting,
            }
            for stage in plan.stages
        ],
        "assignments": assignments,
        # 兼容旧桥接层的 nodes 合并分支：没有它，legacy.get("nodes") 永远是死代码
        "nodes": [
            {
                "id": assignment.task_id,
                "agent": assignment.agent_id,
                "role": assignments.get(assignment.task_id, {}).get("role")
                or responsibility(assignment.agent_id),
                "scheduled_start": round(assignment.start, 2),
                "scheduled_finish": round(assignment.finish, 2),
                "assignment_source": assignment.source,
                "assignment_score": round(assignment.score.total_score, 4),
                "assignment_overridden": assignment.overridden,
                "assignment_reason": assignment.override_reason,
                "wait_reason": assignment.wait_reason,
                "wait_kind": assignment.wait_kind,
                "data_ready": round(assignment.data_ready, 2),
                "owner_role": assignment.owner_role,
                "requirement_ids": list(assignment.requirement_ids),
                "acceptance_ids": list(assignment.acceptance_ids),
            }
            for assignment in plan.assignments
        ],
        "critical_path": list(plan.critical_path),
        "critical_links": list(plan.critical_links),
        "metrics": dict(plan.metrics or {}),
        # normalize 约定并行组字段为 node_ids
        "parallel_groups": [
            {"name": group.name, "node_ids": list(group.node_ids)}
            for group in plan.parallel_groups
        ],
        "warnings": list(plan.warnings),
    }
