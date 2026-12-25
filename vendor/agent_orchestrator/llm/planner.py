"""LLM 编排器：调用端口、解析纠错并产出结构化编排提示（LLMHints）。

LLM 不直接产生最终方案——它的输出会被确定性引擎校验、修复与优化。
本模块负责：

1. 构造提示词并通过 ``LLMPort`` 调用模型；
2. 解析 JSON，失败时带错误信息自动纠错重试；
3. 归一化为 :class:`LLMHints`，与具体调度算法解耦。

LLM 不可用或持续失败时，由上层选择回退纯算法模式，编排永远可完成。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from ..models import AgentProfile, TaskSpec
from ..ports import LLMPort
from . import prompts
from .jsonio import JSONParseError, dumps_compact, extract_json

LOGGER = logging.getLogger(__name__)


@dataclass
class LLMHints:
    """LLM 给出的编排偏好。"""

    preferred_agents: dict[str, str] = field(default_factory=dict)
    edges: list[dict] = field(default_factory=list)
    parallel_groups: list[dict] = field(default_factory=list)
    risks: list[dict] = field(default_factory=list)
    summary: str = ""
    attempts: int = 0
    raw: dict = field(default_factory=dict)


class LLMOrchestrator:
    """封装一次 LLM 编排调用。"""

    def __init__(
        self,
        port: LLMPort,
        *,
        max_attempts: int = 3,
    ) -> None:
        self.port = port
        self.max_attempts = max(1, max_attempts)

    # ------------------------------------------------------------------
    def plan(
        self,
        requirement: str,
        tasks: list[TaskSpec],
        agents: list[AgentProfile],
    ) -> LLMHints:
        tasks_payload = [
            {
                "id": task.id,
                "name": task.name,
                "module": task.module,
                "priority": task.priority.value,
                "effort": task.effort,
                "suggested_agent": task.suggested_agent,
            }
            for task in tasks
        ]
        agent_lines = [
            f'`{agent.id}` {agent.name} —— {agent.role}' for agent in agents
        ]
        messages = prompts.build_messages(
            requirement,
            dumps_compact(tasks_payload),
            agent_lines,
        )

        payload: dict = {}
        last_error = ""
        for attempt in range(1, self.max_attempts + 1):
            content = self.port.complete(messages, json_mode=True)
            try:
                payload = extract_json(content)
            except JSONParseError as exc:
                last_error = exc.message
                LOGGER.warning("LLM 编排第 %s 次解析失败：%s", attempt, exc.message)
                if attempt >= self.max_attempts:
                    break
                messages = messages + [
                    {"role": "assistant", "content": content},
                    {
                        "role": "user",
                        "content": prompts.build_repair_message(exc.message, content),
                    },
                ]
                continue

            if not isinstance(payload, dict):
                last_error = "输出不是 JSON 对象"
                continue
            return self._to_hints(payload, attempts=attempt)

        LOGGER.warning("LLM 编排未能产出有效结果（%s），回退纯算法。", last_error)
        return LLMHints(attempts=self.max_attempts)

    # ------------------------------------------------------------------
    @staticmethod
    def _to_hints(payload: dict, *, attempts: int) -> LLMHints:
        assignments = payload.get("assignments") or []
        preferred: dict[str, str] = {}
        for item in assignments:
            if not isinstance(item, dict):
                continue
            task_id = str(item.get("task_id") or item.get("node") or "")
            agent_id = str(item.get("agent_id") or item.get("agent") or "")
            if task_id and agent_id:
                preferred[task_id] = agent_id

        return LLMHints(
            preferred_agents=preferred,
            edges=[e for e in (payload.get("edges") or []) if isinstance(e, dict)],
            parallel_groups=[
                g for g in (payload.get("parallel_groups") or []) if isinstance(g, dict)
            ],
            risks=[r for r in (payload.get("risks") or []) if isinstance(r, dict)],
            summary=str(payload.get("summary") or ""),
            attempts=attempts,
            raw=payload,
        )
