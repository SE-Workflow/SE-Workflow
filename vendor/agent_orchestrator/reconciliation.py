"""对账与修复：把 LLM 提示归一化成可执行的确定性输入。

LLM 的输出可能包含非法 Agent 标识、悬空引用、成环边或空结果。本模块是
智能层与确定性层之间的闸门：

- 归一化 Agent 标识，丢弃不合法偏好并记录；
- 清洗依赖边，贪心去环、去悬空；
- LLM 无有效边时，按"模块化拼积木"的方式生成确定性兜底依赖
  （模块内串接、模块间按波次交接）；
- 汇总 LLM 并行组与全部诊断信息。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .dag import DAG
from .llm import LLMHints
from .models import AgentProfile, EdgeKind, TaskSpec


@dataclass
class ReconciledInput:
    """对账后的干净编排输入。"""

    edges: list[tuple[str, str]]
    edge_kinds: dict[tuple[str, str], EdgeKind] = field(default_factory=dict)
    preferences: dict[str, str] = field(default_factory=dict)
    parallel_groups: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _normalize_agent_id(raw: str, valid_ids: set[str]) -> str | None:
    text = str(raw or "").strip().lower()
    if not text:
        return None
    if text in valid_ids:
        return text
    # 去掉常见后缀再匹配
    simplified = text.replace("agent", "").strip(" -_")
    if simplified in valid_ids:
        return simplified
    for agent_id in valid_ids:
        if agent_id in text or text in agent_id:
            return agent_id
    return None


def module_fallback_edges(tasks: list[TaskSpec]) -> list[tuple[str, str]]:
    """模块化兜底依赖：模块内按顺序串接，模块间按波次交接。

    贴合"每人负责一个模块、最后拼积木"的协作方式：模块内部任务形成
    可独立交付的链，模块之间通过前模块收口任务到后模块入口任务交接。
    """
    modules: dict[str, list[str]] = {}
    for task in tasks:
        modules.setdefault(task.module, []).append(task.id)

    edges: list[tuple[str, str]] = []
    module_chains: list[list[str]] = []
    for members in modules.values():
        module_chains.append(members)
        edges.extend(
            (members[i], members[i + 1]) for i in range(len(members) - 1)
        )
    # 模块间波次交接
    for previous, current in zip(module_chains, module_chains[1:]):
        edges.append((previous[-1], current[0]))
    return edges


def explicit_dependency_edges(
    tasks: list[TaskSpec],
    task_ids: set[str],
) -> tuple[list[tuple[str, str]], list[str]]:
    """从 WBS 字典的 ``depends_on`` 提取显式前置依赖边。

    边方向为 (前置任务 → 当前任务)；悬空引用与自环被过滤并产生诊断，
    重复边去重。显式依赖是受控任务分解文档给出的确定性事实，在依赖
    优先级中最高，LLM 建议与模块化兜底均不得覆盖。
    """
    edges: list[tuple[str, str]] = []
    warnings: list[str] = []
    for task in tasks:
        for prerequisite in task.depends_on:
            prerequisite = str(prerequisite).strip()
            pair = (prerequisite, task.id)
            if prerequisite not in task_ids:
                warnings.append(
                    f"任务 {task.id} 的前置依赖 {prerequisite} 不存在，已忽略。"
                )
                continue
            if prerequisite == task.id:
                warnings.append(f"任务 {task.id} 不能依赖自身，已忽略。")
                continue
            if pair not in edges:
                edges.append(pair)
    return edges, warnings


def reconcile(
    hints: LLMHints | None,
    tasks: list[TaskSpec],
    agents: list[AgentProfile],
) -> ReconciledInput:
    """把 LLM 提示（可能为空）对账成确定性编排输入。"""
    valid_agents = {agent.id for agent in agents}
    warnings: list[str] = []
    result = ReconciledInput(edges=[])

    # ---- Agent 偏好归一化
    if hints:
        for task_id, raw_agent in hints.preferred_agents.items():
            if task_id not in {t.id for t in tasks}:
                continue
            normalized = _normalize_agent_id(raw_agent, valid_agents)
            if normalized:
                result.preferences[task_id] = normalized
            else:
                warnings.append(
                    f"LLM 对任务 {task_id} 指派的 Agent「{raw_agent}」不在清单中，已忽略该偏好。"
                )

    # ---- 依赖边解析（优先级：WBS 显式 > LLM 建议 > 模块化兜底）
    task_ids = {task.id for task in tasks}

    # 1) WBS 显式依赖（受保护的确定性事实，排在最前）
    explicit_edges, explicit_warnings = explicit_dependency_edges(tasks, task_ids)
    warnings.extend(explicit_warnings)

    # 2) LLM 建议边（清洗悬空/自环并去重）
    raw_edges: list[dict] = hints.edges if hints else []
    llm_edges: list[tuple[str, str]] = []
    llm_kinds: dict[tuple[str, str], EdgeKind] = {}
    for item in raw_edges:
        source = str(item.get("from") or item.get("source") or "")
        target = str(item.get("to") or item.get("target") or "")
        if source not in task_ids or target not in task_ids or source == target:
            continue
        pair = (source, target)
        if pair not in llm_edges:
            llm_edges.append(pair)
            llm_kinds[pair] = EdgeKind.coerce(item.get("kind"))

    # 合并：显式边在前，贪心去环时优先保留；LLM 边仅补充未重复项
    ordered: list[tuple[str, str]] = []
    origin: dict[tuple[str, str], str] = {}
    kinds: dict[tuple[str, str], EdgeKind] = {}
    for pair in explicit_edges:
        if pair not in ordered:
            ordered.append(pair)
            origin[pair] = "wbs"
            kinds[pair] = EdgeKind.DEPENDENCY
    for pair in llm_edges:
        if pair not in ordered:
            ordered.append(pair)
            origin[pair] = "llm"
            kinds[pair] = llm_kinds[pair]

    if ordered:
        dag, rejected = DAG.build_acyclic(sorted(task_ids), ordered)
        for item in rejected:
            pair = (item.source, item.target)
            if item.reason == "会形成环":
                if origin.get(pair) == "wbs":
                    warnings.append(
                        f"WBS 显式依赖 {item.source}→{item.target} 会形成环，"
                        "已移除，请检查任务分解文档。"
                    )
                else:
                    warnings.append(
                        f"LLM 依赖 {item.source}→{item.target} 与既有依赖冲突"
                        "会形成环，已移除。"
                    )
            else:
                label = "WBS 显式依赖" if origin.get(pair) == "wbs" else "LLM 依赖"
                warnings.append(
                    f"{label} {item.source}→{item.target} {item.reason}，已移除。"
                )
        result.edges = dag.edge_pairs()
        result.edge_kinds = {
            pair: kinds.get(pair, EdgeKind.DEPENDENCY) for pair in result.edges
        }

    # 3) 完全没有有效边时，模块化兜底（最后手段）
    if not result.edges:
        result.edges = module_fallback_edges(tasks)
        result.edge_kinds = {pair: EdgeKind.DEPENDENCY for pair in result.edges}
        if (hints and hints.edges) or explicit_edges:
            warnings.append("显式/LLM 依赖均无效，已改用模块化兜底编排。")

    # ---- 并行组透传（合法性校验）
    if hints:
        for group in hints.parallel_groups:
            nodes = group.get("nodes") or group.get("node_ids") or []
            valid = [n for n in nodes if n in task_ids]
            if len(valid) >= 2:
                result.parallel_groups.append(
                    {
                        "name": str(group.get("name") or "可并行组"),
                        "nodes": valid,
                    }
                )
        for risk in hints.risks:
            warnings.append(f"LLM 风险提示（{risk.get('task_id', '?')}）：{risk.get('risk', '')}")

    result.warnings = warnings
    return result
