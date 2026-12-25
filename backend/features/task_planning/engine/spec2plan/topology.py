"""静态编排拓扑建议：轻量单 Dev、区块分层、集成门与上下文预算。

这个模块只读已生成的任务图、Agent 分配和依赖边，输出给下游编排器的
**建议层元数据**；它不启动 Agent、不执行任务、不改变 makespan，也不
创建虚构的 review/e2e 节点。
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any

from .models import OrchestrationPlan, Task, topological_order

_API_RE = re.compile(r"\bapi\b|\bopenapi\b|\bcontract\b|接口|契约", re.IGNORECASE)
_E2E_RE = re.compile(r"\be2e\b|end[- ]to[- ]end|端到端|browser|浏览器", re.IGNORECASE)
_REVIEW_RE = re.compile(r"\breview\b|code review|审查|复核|评审", re.IGNORECASE)


def _matches(task: Task, pattern: re.Pattern[str]) -> bool:
    haystack = " ".join(
        [task.title, task.description, task.role, " ".join(task.tags)]
    )
    return bool(pattern.search(haystack))


def _scale_profile(task_count: int, total_effort: float, wave_count: int) -> str:
    """按静态规模给出保守画像，不把“任务多”直接等同于复杂度。"""
    if task_count <= 16 and total_effort <= 30.0 and wave_count <= 5:
        return "lean"
    if task_count >= 40 or total_effort >= 80.0 or wave_count >= 9:
        return "layered"
    return "standard"


def _block_id(index: int) -> str:
    return f"B{index:02d}"


def _agent_for_task(assignments: dict[str, str], task_id: str) -> str:
    return assignments.get(task_id, "")


def _lead_candidate(
    task_ids: list[str],
    assignments: dict[str, str],
    agents_by_id: dict[str, Any],
) -> dict[str, Any]:
    counts = Counter(
        _agent_for_task(assignments, task_id)
        for task_id in task_ids
        if _agent_for_task(assignments, task_id)
    )
    if not counts:
        return {
            "status": "unassigned",
            "agent_id": "待指定",
            "role": "",
            "assigned_tasks": 0,
            "basis": "该区块没有已分配 Agent；不写入虚构负责人。",
        }
    agent_id, assigned = sorted(counts.items(), key=lambda item: (-item[1], item[0]))[0]
    agent = agents_by_id.get(agent_id)
    return {
        "status": "candidate",
        "agent_id": agent_id,
        "role": getattr(agent, "role", "") if agent else "",
        "assigned_tasks": assigned,
        "basis": "该区块内已分配任务数最多的现有 Agent；不是新增管理岗。",
    }


def _single_dev_candidate(
    tasks: list[Task],
    assignments: dict[str, str],
    agents_by_id: dict[str, Any],
) -> dict[str, Any]:
    """轻量项目只建议一个现有执行者，不新增“主 Dev”岗位。"""
    counts: Counter[str] = Counter()
    for task in tasks:
        if task.phase not in {"design", "implementation"}:
            continue
        agent_id = _agent_for_task(assignments, task.id)
        if agent_id:
            counts[agent_id] += 1
    if not counts:
        return {
            "status": "unassigned",
            "agent_id": "待指定",
            "role": "",
            "implementation_tasks": 0,
            "basis": "当前计划没有已分配的设计/实现任务；由人工指定单 Dev。",
        }
    agent_id, assigned = sorted(counts.items(), key=lambda item: (-item[1], item[0]))[0]
    agent = agents_by_id.get(agent_id)
    return {
        "status": "candidate",
        "agent_id": agent_id,
        "role": getattr(agent, "role", "") if agent else "",
        "implementation_tasks": assigned,
        "basis": "现有 Agent 中承担设计/实现任务最多者；只作为串行执行候选。",
    }


def _dependency_pairs(plan: OrchestrationPlan) -> list[tuple[str, str]]:
    """合并且去重 edges 与 task.depends_on，避免边表缺项导致边界误判。"""
    known = {task.id for task in plan.tasks}
    pairs = {
        (edge.source, edge.target)
        for edge in plan.edges
        if edge.source in known and edge.target in known
    }
    for task in plan.tasks:
        for dependency in task.depends_on:
            if dependency in known:
                pairs.add((dependency, task.id))
    return sorted(pairs)


def _successors(plan: OrchestrationPlan) -> dict[str, list[str]]:
    successors: dict[str, list[str]] = {task.id: [] for task in plan.tasks}
    for source, target in _dependency_pairs(plan):
        successors[source].append(target)
    return successors


def _predecessors(plan: OrchestrationPlan) -> dict[str, list[str]]:
    predecessors: dict[str, list[str]] = {task.id: [] for task in plan.tasks}
    for source, target in _dependency_pairs(plan):
        predecessors[target].append(source)
    return predecessors


def _closure(
    start_ids: list[str],
    adjacency: dict[str, list[str]],
) -> list[str]:
    """迭代闭包，避免长依赖链触发递归限制。"""
    seen: set[str] = set()
    queue = [task_id for task_id in start_ids if task_id in adjacency]
    while queue:
        current = queue.pop()
        if current in seen:
            continue
        seen.add(current)
        queue.extend(
            nxt for nxt in adjacency.get(current, []) if nxt not in seen
        )
    return sorted(seen)


def _block_contracts(
    task_ids: list[str],
    tasks_by_id: dict[str, Task],
    predecessors: dict[str, list[str]],
    successors: dict[str, list[str]],
) -> dict[str, Any]:
    """计算区块入口/出口边界，并用 boundary_status 标注是否真正统一。"""
    block_set = set(task_ids)
    entry_ids = [
        task_id
        for task_id in task_ids
        if not any(dep in block_set for dep in predecessors.get(task_id, []))
    ]
    exit_ids = [
        task_id
        for task_id in task_ids
        if not any(nxt in block_set for nxt in successors.get(task_id, []))
    ]
    # 没有依赖的孤立区块把全部任务视为入口和出口；这不是补造节点。
    entry = entry_ids or list(task_ids)
    exit_ = exit_ids or list(task_ids)
    isolated = all(
        not predecessors.get(task_id) and not successors.get(task_id)
        for task_id in task_ids
    )
    if isolated:
        boundary_status = "isolated"
    elif len(entry) == 1 and len(exit_) == 1:
        boundary_status = "unified"
    else:
        boundary_status = "fragmented"
    return {
        "entry_task_ids": entry,
        "exit_task_ids": exit_,
        "entry_count": len(entry),
        "exit_count": len(exit_),
        "boundary_status": boundary_status,
        "entry_titles": [
            tasks_by_id[task_id].title for task_id in entry
        ][:5],
        "exit_titles": [
            tasks_by_id[task_id].title for task_id in exit_
        ][:5],
    }


def _router_candidate(agents: list[Any], accountable: str = "") -> dict[str, Any]:
    manager_words = (
        "project-manager", "project manager", "program-manager", "program manager",
        "engineering-manager", "engineering manager", "lead", "coordinator",
        "orchestrator", "router", "负责人", "项目经理", "协调",
    )
    for agent in agents:
        needle = f"{getattr(agent, 'name', '')} {getattr(agent, 'role', '')}".lower()
        if any(word in needle for word in manager_words):
            return {
                "status": "candidate",
                "agent_id": agent.id,
                "role": getattr(agent, "role", ""),
                "basis": "现有 Agent 的角色/名称包含管理、协调或路由语义。",
            }
    if accountable:
        return {
            "status": "named",
            "agent_id": accountable,
            "role": "项目负责人/协调者",
            "basis": "来自 --owner/--approver 的具名负责人；未新增执行 Agent。",
        }
    return {
        "status": "unassigned",
        "agent_id": "待指定",
        "role": "项目负责人/协调者",
        "basis": "当前计划没有 manager/lead 角色；由人工负责人承担，不虚构 Agent。",
    }


def _artifact_label(text: str, limit: int = 80) -> str:
    """从 output_contract 中提取交付物短标签，避免把验收长文复制到交接表。"""
    value = str(text).strip()
    if any(marker in value for marker in ("验收证据", "质量门", "验证方法", "检查项")):
        return ""
    for prefix in ("交付物：", "交付物:", "产出：", "产物："):
        if value.startswith(prefix):
            value = value[len(prefix):].strip()
            break
    for separator in ("；", "。", "\n"):
        if separator in value:
            value = value.split(separator, 1)[0].strip()
    return value[:limit]


def _edge_blocks(
    plan: OrchestrationPlan,
    task_to_block: dict[str, str],
) -> list[dict[str, Any]]:
    grouped: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)
    for source_id, target_id in _dependency_pairs(plan):
        source_block = task_to_block.get(source_id)
        target_block = task_to_block.get(target_id)
        if source_block and target_block and source_block != target_block:
            grouped[(source_block, target_block)].append((source_id, target_id))
    handoffs: list[dict[str, Any]] = []
    task_by_id = {task.id: task for task in plan.tasks}
    for (source_block, target_block), pairs in sorted(grouped.items()):
        artifacts: list[str] = []
        for source_id, _ in pairs[:4]:
            source = task_by_id.get(source_id)
            if source is None:
                continue
            for item in source.output_contract[:2]:
                label = _artifact_label(item)
                if label and label not in artifacts:
                    artifacts.append(label)
        handoffs.append({
            "from_block": source_block,
            "to_block": target_block,
            "edge_count": len(pairs),
            "task_pairs": [
                {"from": source_id, "to": target_id}
                for source_id, target_id in pairs[:8]
            ],
            "artifact_contracts": artifacts[:4] or ["见源任务 output_contract"],
        })
    return handoffs


def _rollback_advice(
    plan: OrchestrationPlan,
    trigger_ids: list[str],
    predecessors: dict[str, list[str]],
    successors: dict[str, list[str]],
    has_review: bool = False,
) -> dict[str, Any]:
    """围绕 review/e2e 触发点给出返工范围，不伪造“已回退”。"""
    triggers = sorted(set(trigger_ids))
    if not triggers:
        return {
            "status": "undefined",
            "executed": False,
            "execution_status": "not-run",
            "trigger_task_ids": [],
            "scope_task_ids": [],
            "downstream_impact_task_ids": [],
            "rework_entry_task_ids": [],
            "affected_task_count": 0,
            "policy": "没有 review/e2e 节点，回退范围必须由人工指定。",
        }
    task_by_id = {task.id: task for task in plan.tasks}
    upstream = _closure(triggers, predecessors)
    downstream = _closure(triggers, successors)
    rework = [
        task_id
        for task_id in upstream
        if task_by_id.get(task_id)
        and task_by_id[task_id].phase in {"design", "implementation"}
    ]
    return {
        "status": "review-defined" if has_review else "partial",
        "executed": False,
        "execution_status": "not-run",
        "basis": "仅按任务图和依赖边计算回退范围；不代表已经发生回退。",
        "trigger_task_ids": triggers[:8],
        "scope_task_ids": upstream[:20],
        "downstream_impact_task_ids": [
            task_id for task_id in downstream if task_id not in set(upstream)
        ][:20],
        "rework_entry_task_ids": rework[:10],
        "affected_task_count": len(upstream),
        "policy": (
            "review/e2e 的有效阻塞意见按依赖反向闭包确定返工范围；"
            "返工后必须重跑受影响验证与 review，未复验不得放行下游。"
        ),
    }


def _block_rollback_scopes(
    blocks: list[dict[str, Any]],
    upstream_ids: list[str],
    tasks_by_id: dict[str, Task],
) -> list[dict[str, Any]]:
    """把全局回退闭包收敛到受影响区块，避免大项目一律全量返工。"""
    upstream = set(upstream_ids)
    scopes: list[dict[str, Any]] = []
    for block in blocks:
        scoped = [
            task_id for task_id in block["task_ids"] if task_id in upstream
        ]
        if not scoped:
            continue
        rework_candidates = [
            task_id
            for task_id in scoped
            if tasks_by_id[task_id].phase in {"design", "implementation"}
        ]
        entries = [
            task_id
            for task_id in block["contract"]["entry_task_ids"]
            if task_id in rework_candidates
        ]
        scopes.append(
            {
                "block_id": block["id"],
                "block_name": block["name"],
                "boundary_status": block["contract"]["boundary_status"],
                "scope_task_ids": scoped[:12],
                "rework_entry_task_ids": (entries or rework_candidates[:3])[:5],
                "affected_task_count": len(scoped),
            }
        )
    return scopes


def build_topology_advice(plan: OrchestrationPlan) -> dict[str, Any]:
    """生成可审计的编排拓扑建议。

    借鉴轻量项目“单 Dev 串行 + 集成门”和大型项目“Router → 区块负责人
    → Workers”的组织方式，但只输出建议层元数据，不改变任务、依赖、
    Agent 分配或 makespan。
    """
    tasks = list(plan.tasks)
    agents_by_id = {agent.id: agent for agent in plan.agents}
    assignments = {item.task_id: item.agent_id for item in plan.assignments}
    task_by_id = {task.id: task for task in tasks}
    total_effort = round(sum(task.effort for task in tasks), 2)
    wave_count = len(plan.execution_waves)
    max_wave_size = max(
        (len(wave.get("tasks", [])) for wave in plan.execution_waves),
        default=0,
    )
    scale = _scale_profile(len(tasks), total_effort, wave_count)
    accountable = str((plan.context or {}).get("accountable", "") or "").strip()
    predecessors = _predecessors(plan)
    successors = _successors(plan)

    # 三类集成节点只从现有任务中识别；缺失就写 missing，不补造。
    api_ids = [
        task.id for task in tasks
        if task.phase in {"design", "implementation"} and _matches(task, _API_RE)
    ]
    e2e_ids = [
        task.id for task in tasks
        if task.phase == "verification" and _matches(task, _E2E_RE)
    ]
    review_ids = [
        task.id for task in tasks
        if task.phase in {"implementation", "verification"} and _matches(task, _REVIEW_RE)
    ]
    nodes = {
        "api_contract": api_ids,
        "e2e": e2e_ids,
        "review": review_ids,
    }
    present = [name for name, ids in nodes.items() if ids]
    missing = [name for name, ids in nodes.items() if not ids]
    gate_status = "complete" if not missing else "partial" if present else "missing"
    review_owner = accountable or "待指定"
    review_owner_status = "no-review-node"
    if review_ids:
        assigned = _agent_for_task(assignments, review_ids[0])
        if assigned:
            review_owner = assigned
            review_owner_status = "assigned-agent"
    rework_entry = (e2e_ids or api_ids or [])
    rollback_triggers = review_ids or e2e_ids or api_ids
    rollback = _rollback_advice(
        plan,
        rollback_triggers,
        predecessors,
        successors,
        bool(review_ids),
    )
    review_gate = {
        "status": "defined" if review_ids else "missing",
        "task_ids": review_ids[:8],
        "owner": review_owner,
        "authority": "blocking" if review_ids else "manual-required",
        "decisions": ["approve", "reject", "rework"] if review_ids else ["manual-review"],
        "re_review_required": True,
        "single_rollback_entry": len(review_ids) == 1,
        "rollback_status": rollback["status"],
    }
    integration_gate = {
        "status": gate_status,
        "nodes": nodes,
        "missing_nodes": missing,
        "review_owner": review_owner,
        "review_owner_status": review_owner_status,
        "rework_entry_task_ids": rework_entry[:5],
        "rollback_status": "review-gate-defined" if review_ids else "review-gate-missing",
        "review_gate": review_gate,
        "rollback": rollback,
        "policy": (
            "编码/实现任务先自检；API、e2e、review 使用同一候选版本。"
            "review 的有效阻塞意见进入返工；返工候选必须重跑受影响验证与 review，"
            "复验通过前下游门禁不得放行。"
        ),
    }

    # 以现有 workstream 为功能区块，不重新切任务；只给下游提供区块边界。
    by_workstream: dict[str, list[str]] = {}
    for task in tasks:
        by_workstream.setdefault(task.workstream or "未分类", []).append(task.id)
    task_to_block: dict[str, str] = {}
    blocks: list[dict[str, Any]] = []
    for index, (name, task_ids) in enumerate(by_workstream.items(), start=1):
        block_id = _block_id(index)
        for task_id in task_ids:
            task_to_block[task_id] = block_id
        block_tasks = [task_by_id[task_id] for task_id in task_ids]
        phases = Counter(task.phase for task in block_tasks)
        worker_ids = sorted(
            {
                _agent_for_task(assignments, task_id)
                for task_id in task_ids
                if _agent_for_task(assignments, task_id)
            }
        )
        contracts = _block_contracts(
            task_ids, task_by_id, predecessors, successors
        )
        blocks.append({
            "id": block_id,
            "name": name,
            "task_ids": task_ids,
            "task_count": len(task_ids),
            "effort": round(sum(task.effort for task in block_tasks), 2),
            "phase_breakdown": dict(sorted(phases.items())),
            "lead_candidate": _lead_candidate(task_ids, assignments, agents_by_id),
            "worker_agent_ids": worker_ids,
            "contract": contracts,
        })
    block_by_id = {block["id"]: block for block in blocks}
    handoffs = _edge_blocks(plan, task_to_block)
    for handoff in handoffs:
        source = block_by_id.get(handoff["from_block"])
        target = block_by_id.get(handoff["to_block"])
        receiver_ids = sorted(
            {pair["to"] for pair in handoff.get("task_pairs", []) if pair.get("to")}
        )
        sender_ids = sorted(
            {pair["from"] for pair in handoff.get("task_pairs", []) if pair.get("from")}
        )
        if source:
            source.setdefault("outgoing", []).append(handoff["to_block"])
            source_exit = set(source["contract"]["exit_task_ids"])
            handoff["exit_task_ids"] = [
                task_id for task_id in sender_ids if task_id in source_exit
            ][:8]
            handoff["exit_bypass_task_ids"] = [
                task_id for task_id in sender_ids if task_id not in source_exit
            ][:8]
        if target:
            target.setdefault("incoming", []).append(handoff["from_block"])
            target_entry = set(target["contract"]["entry_task_ids"])
            handoff["entry_task_ids"] = [
                task_id for task_id in receiver_ids if task_id in target_entry
            ][:8]
            handoff["boundary_bypass_task_ids"] = [
                task_id for task_id in receiver_ids if task_id not in target_entry
            ][:8]
        handoff["target_task_ids"] = receiver_ids[:8]
        handoff["entry_contract"] = {
            "target_block": handoff["to_block"],
            "entry_task_ids": handoff.get("entry_task_ids", []),
            "must_receive": handoff.get("artifact_contracts", []),
            "bypass_task_ids": handoff.get("boundary_bypass_task_ids", []),
            "policy": (
                "上游交付物应通过目标区块入口任务接收；若存在 bypass 任务，"
                "说明当前依赖边绕过了统一入口，需要在执行前合并边界或增加入口适配任务。"
            ),
        }

    cross_block_edges = sum(int(item.get("edge_count", 0)) for item in handoffs)
    max_block_tasks = max((block["task_count"] for block in blocks), default=0)
    if rollback_triggers:
        upstream_all = _closure(rollback_triggers, predecessors)
        block_scopes = _block_rollback_scopes(blocks, upstream_all, task_by_id)
        if block_scopes:
            rollback["block_scopes"] = block_scopes[:12]
            rollback["scoped_block_count"] = len(block_scopes)
            rollback["rework_entry_task_ids"] = sorted(
                {
                    task_id
                    for scope in block_scopes
                    for task_id in scope["rework_entry_task_ids"]
                }
            )[:10]
            rollback["scope_policy"] = (
                "按受影响区块收敛回退范围；区块内重跑其入口及下游验证，"
                "不默认把整个项目全部重跑。跨区块接口变更仍需人工确认。"
            )
            integration_gate["rework_entry_task_ids"] = list(
                rollback["rework_entry_task_ids"]
            )[:5]
            review_gate["rollback_status"] = rollback["status"]
    scale_signals = {
        "block_count": len(blocks),
        "max_block_tasks": max_block_tasks,
        "cross_block_edges": cross_block_edges,
        "integration_nodes": {
            key: len(value) for key, value in nodes.items()
        },
    }
    scale = {
        "profile": scale,
        "label": {
            "lean": "轻量：单 Dev 串行 + 集成门",
            "standard": "标准：角色化 DAG + 条件门",
            "layered": "分层：Router → 区块负责人 → Workers",
        }[scale],
        "task_count": len(tasks),
        "total_effort": total_effort,
        "wave_count": wave_count,
        "max_wave_size": max_wave_size,
        "agent_count": len(plan.agents),
        "makespan": round(plan.makespan, 2),
        "signals": scale_signals,
        "confidence": "heuristic",
        "rationale": (
            "任务数、总工作量与波次数只用于选择保守建议；区块数、跨区块边和集成节点"
            "用于解释规模边界，不改变任务、依赖、Agent 分配或 makespan。"
        ),
    }

    # 组织建议只引用现有 Agent；没有管理角色时明确待指定。
    router = _router_candidate(plan.agents, accountable)
    recommended_mode = {
        "lean": "single-dev-serial",
        "standard": "role-based-dag",
        "layered": "router-block-workers",
    }[scale["profile"]]
    single_dev = _single_dev_candidate(tasks, assignments, agents_by_id)
    if scale["profile"] == "lean":
        # 轻量画像按组1的单 Dev 串行思路，不设置区块负责人；专业角色保留为按需支持。
        router = {
            "status": "not-needed-for-lean",
            "agent_id": "—",
            "role": "单 Dev / 执行者自协调",
            "basis": "轻量画像不设 Router；由执行者自协调，集成门保留人工审批。",
        }
        block_leads: list[dict] = []
        lead_ids: set[str] = set()
        executor = single_dev.get("agent_id")
        worker_ids = sorted(agent.id for agent in plan.agents)
        support_ids = [
            agent_id for agent_id in worker_ids
            if agent_id != executor and agent_id != "待指定"
        ]
        try:
            serial_order = topological_order(tasks)
        except ValueError:
            serial_order = []
        implementation_ids = {
            task.id for task in tasks
            if task.phase in {"design", "implementation"}
        }
        serial_plan = {
            "mode": "single-dev-serial",
            "parallelism": 1,
            "agent_id": executor,
            "support_agent_ids": support_ids,
            "task_order": serial_order,
            "implementation_order": [
                task_id for task_id in serial_order if task_id in implementation_ids
            ],
            "self_check": (
                "每个实现任务完成前由执行者自检并回传证据；"
                "自检失败不得进入下一个实现任务。"
            ),
            "integration_checkpoints": (review_ids or e2e_ids)[:8],
            "policy": (
                "同一时刻只允许一个实现任务；专业 Agent 仅按需支持接口、测试或评审，"
                "不并行拆成多个负责人。"
            ),
        }
        layers = [
            {
                "level": 0,
                "name": "单 Dev / 自协调",
                "agent_ids": [executor] if executor else ["待指定"],
                "scope": "program",
                "reports_to": None,
            },
            {
                "level": 1,
                "name": "按需支持",
                "agent_ids": support_ids,
                "scope": "on-demand",
                "reports_to": executor,
            },
        ]
        reporting_policy = (
            "轻量项目由单 Dev 串行执行；专业角色按需提供接口、测试或评审支持，不并行拆成多负责人。"
            "worker 只回传结构化回执；status 更新写台账不唤醒其他 Agent。"
        )
    else:
        block_leads = [
            {
                "block_id": block["id"],
                "block_name": block["name"],
                "layer": 1,
                "reports_to": router.get("agent_id", "待指定"),
                "manages_task_ids": block["task_ids"][:20],
                "worker_agent_ids": block["worker_agent_ids"],
                **block["lead_candidate"],
            }
            for block in blocks
        ]
        lead_ids = {
            item["agent_id"] for item in block_leads
            if item.get("status") == "candidate" and item.get("agent_id") != "待指定"
        }
        worker_ids = sorted(
            agent.id for agent in plan.agents
            if agent.id != router.get("agent_id")
        )
        serial_plan = {
            "mode": "not-applicable",
            "parallelism": 0,
            "agent_id": "",
            "support_agent_ids": [],
            "task_order": [],
            "integration_checkpoints": [],
            "policy": "标准/分层画像不强制单 Dev 串行；按区块负责人和条件门并行。",
        }
        layers = [
            {
                "level": 0,
                "name": "Router",
                "agent_ids": [router.get("agent_id", "待指定")],
                "scope": "program",
                "reports_to": None,
            },
            {
                "level": 1,
                "name": "区块负责人",
                "agent_ids": sorted(lead_ids),
                "scope": "block",
                "reports_to": router.get("agent_id", "待指定"),
            },
            {
                "level": 2,
                "name": "Workers",
                "agent_ids": worker_ids,
                "scope": "task",
                "reports_to": "区块负责人",
            },
        ]
        reporting_policy = (
            "worker 只向区块负责人回传结构化回执；区块负责人向 router/项目负责人汇总；"
            "status 更新写台账不唤醒其他 Agent。"
        )

    decision_rights = (
        {
            "single_dev": ["任务排序", "实现决策", "自检放行"],
            "support": ["接口/测试/评审建议"],
            "human": ["发布放行", "范围/接口变更", "高风险回退"],
        }
        if scale["profile"] == "lean"
        else {
            "router": ["跨区块优先级", "升级仲裁", "变更受理"],
            "block_lead": ["区块内排期", "交接验收", "返工发起"],
            "worker": ["任务执行", "证据回传"],
            "human": ["发布放行", "范围/接口变更", "高风险回退"],
        }
    )
    organization = {
        "recommended_mode": recommended_mode,
        "router": router,
        "single_dev": (
            single_dev
            if scale["profile"] == "lean"
            else {
                "status": "not-applicable",
                "agent_id": "",
                "role": "",
                "implementation_tasks": 0,
                "basis": "标准/分层画像使用 Router/区块负责人，不强制单 Dev。",
            }
        ),
        "serial_plan": serial_plan,
        "layers": layers,
        "block_leads": block_leads,
        "lead_agent_ids": sorted(lead_ids),
        "worker_agent_ids": worker_ids,
        "reporting_policy": reporting_policy,
        "decision_rights": decision_rights,
        "handoff_protocol": (
            "区块之间只通过统一的入口/出口契约交接；上游交付物先进入目标区块入口任务，"
            "不能绕过入口直接修改下游任务。"
        ),
    }

    recommended_parallelism = 1 if scale["profile"] == "lean" else (
        4 if scale["profile"] == "layered" else min(4, max(1, max_wave_size))
    )
    policies = {
        "context": {
            "task_context": "source_refs + input_contract + 直接依赖任务的 output_contract",
            "do_not_load": ["整份规格全文", "无关历史日志", "其他区块的完整报告"],
            "checkpoint": "按波次或区块生成一次摘要，不逐任务重复灌入上下文",
            "budget": {
                "max_task_input_files": 8,
                "max_dependency_receipts": 4,
                "max_history_tasks": 6,
                "max_task_report_lines": 40,
                "max_block_summary_lines": 60,
                "max_program_summary_lines": 30,
                "basis": "建议值，用于控制上下文和报告洪水；不是运行时实测值。",
            },
            "summary_hierarchy": ["task", "block", "program"],
        },
        "report": {
            "worker_fields": [
                "task_id", "status", "changed_files", "commands",
                "evidence", "blockers", "next",
            ],
            "status_updates": "静默写台账，不唤醒其他 Agent",
            "full_logs": "原始日志落文件，回执只带结论、命令、证据和阻塞",
            "summary_levels": [
                {
                    "level": "task",
                    "fields": ["task_id", "status", "changed_files", "commands", "evidence", "blockers"],
                    "max_lines": 40,
                },
                {
                    "level": "block",
                    "fields": ["block_id", "completed", "blocked", "decisions", "evidence_refs"],
                    "max_lines": 60,
                },
                {
                    "level": "program",
                    "fields": ["status", "milestones", "risks", "open_decisions"],
                    "max_lines": 30,
                },
            ],
            "dedupe": "同一 blocker/失败模式只保留一条，其他任务引用同一证据 ID。",
        },
        "gating": {
            "conditional_gate": (
                "静态依赖边只表示先后顺序；verification/review 门由负责人"
                "读取真实证据后开启，不因上游任务完成自动放行。"
            ),
            "max_parallel_workers": 4,
            "recommended_parallelism": recommended_parallelism,
            "human_approval": "发布、跨区块范围变更和高风险回退必须人工确认",
            "human_decision_points": [
                {
                    "id": "HD-01",
                    "decision": "发布放行",
                    "when": "计划请求进入发布基线",
                    "owner": accountable or "人工负责人",
                },
                {
                    "id": "HD-02",
                    "decision": "范围/接口变更",
                    "when": "跨区块 handoff 契约发生变化",
                    "owner": "Router + 人工负责人",
                },
                {
                    "id": "HD-03",
                    "decision": "高风险回退",
                    "when": "review 阻塞或回退范围涉及多个区块",
                    "owner": accountable or "人工负责人",
                },
            ],
        },
    }

    return {
        "schema": "spec2plan-topology/v1",
        "advisory": True,
        "does_not_change_plan": True,
        "scale": scale,
        "integration_gate": integration_gate,
        "blocks": blocks,
        "handoffs": handoffs,
        "organization": organization,
        "policies": policies,
    }
