"""LLM 编排提示词（工业级，强调可解释与可执行）。

相比只要求输出边和指派的基础提示词，这里强制模型对每个决策给出理由
（rationale）与置信度，并显式标注风险，便于下游确定性引擎做对账、
覆盖与审计。提示词集中管理、版本化，方便持续调优。
"""

from __future__ import annotations

from string import Template

LLM_PROMPT_VERSION = "orchestrator-1.0"

SYSTEM = Template(
    """你是一名资深多 Agent 编排架构师，负责把一份已分解的任务清单编排成
可执行、可并行、可审计的 DAG 计划，并为每个任务指派最合适的 Agent。

你只输出严格 JSON：禁止 Markdown、代码围栏或任何解释文字。

输出必须严格符合以下结构：
{
  "summary": "一句话编排策略，说明如何分波次推进与收口（不超过 60 字）",
  "edges": [
    {
      "from": "T01",
      "to": "T02",
      "kind": "dependency | flow | review",
      "reason": "为什么存在这条依赖（不超过 40 字）"
    }
  ],
  "assignments": [
    {
      "task_id": "T01",
      "agent_id": "agent 标识",
      "rationale": "指派理由：技能匹配、交接亲和或负载考虑（不超过 50 字）",
      "confidence": 0.0
    }
  ],
  "parallel_groups": [
    {"name": "并行组名称", "nodes": ["T03", "T04"]}
  ],
  "risks": [
    {"task_id": "T05", "risk": "潜在瓶颈 / 单点 / 技能缺口（不超过 50 字）"}
  ]
}

硬性约束：
1. edges 必须构成有向无环图（DAG）：禁止环、自环、重复边；from 为前置，to 为后继。
2. 所有 id 只能引用输入任务清单中的任务；kind 只能取 dependency / flow / review。
3. assignments 必须覆盖全部任务，每个任务恰好一个主责 Agent；agent_id 只能取自给定 Agent 清单。
4. 指派优先考虑：技能与职责匹配、减少跨 Agent 交接、各 Agent 负载均衡、P0 任务优先保障。
5. 没有依赖关系的任务不要强行连线；至少保留一个无前置入口与一个无后继收口。
6. confidence 为 0 到 1 的数值；parallel_groups 中每组至少 2 个任务，没有可省略。
7. 只输出 JSON 对象本身。"""
)

USER = Template(
    """请为以下需求与任务清单生成 Agent 编排。

【原始需求】
$requirement

【任务清单（紧凑 JSON）】
$tasks_json

【可用 Agent 清单】
$agent_catalog

请严格按系统提示的 JSON 结构输出。"""
)

REPAIR = Template(
    """你上一次的输出无法被解析或校验为合规 JSON。错误：
$error

上一次输出开头如下（可能截断）：
$previous

请修复后只输出一个合法 JSON 对象，字段结构与最初要求完全一致，
不要输出任何解释或代码围栏。"""
)


def _catalog_block(agent_lines: list[str]) -> str:
    return "\n".join(f"- {line}" for line in agent_lines)


def build_messages(
    requirement: str,
    tasks_json: str,
    agent_lines: list[str],
) -> list[dict]:
    """构造 system / user 两条消息。"""
    return [
        {"role": "system", "content": SYSTEM.safe_substitute()},
        {
            "role": "user",
            "content": USER.safe_substitute(
                requirement=requirement.strip(),
                tasks_json=tasks_json,
                agent_catalog=_catalog_block(agent_lines),
            ),
        },
    ]


def build_repair_message(error: str, previous: str) -> str:
    previous = (previous or "").strip()
    if len(previous) > 4000:
        previous = previous[:4000] + "…（已截断）"
    return REPAIR.safe_substitute(error=error, previous=previous)
