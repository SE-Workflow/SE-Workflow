"""任务编排器：资源受限列表调度 + CPM 关键链分析。

设计取舍：
- 任务工期 = effort / agent.efficiency；
- 每个 Agent 有 capacity 个并发槽位，默认 1（同一时刻只执行一个任务），不抢占；
- 优先级先看“到汇点的最长路径”（bottom level），再看业务优先级；
- 指派时选“最早可开工且最早完工”的 Agent 槽位，采用插入式空闲槽搜索；
- 另外用 CPM 计算零松弛任务，输出逻辑关键链，和资源受限的 makespan 区分开。
"""

from __future__ import annotations

from datetime import datetime
from typing import Iterable, Literal

from .governance import audit_plan, build_execution_waves
from .models import Agent, Assignment, Edge, OrchestrationPlan, Task, topological_order
from .taxonomy import agents_for_tasks, default_agents as all_default_agents
from .topology import build_topology_advice


PRIORITY_WEIGHT = {"P0": 3, "P1": 2, "P2": 1}


def _natural_task_key(task_id: str) -> tuple[int, str]:
    """确保 T2 排在 T10 前；不依赖任务数量或标题。"""
    prefix = "".join(char for char in task_id if not char.isdigit())
    digits = "".join(char for char in task_id if char.isdigit())
    return (int(digits) if digits else 0, prefix)


def default_agents(tasks: list[Task] | None = None) -> list[Agent]:
    """返回 Agent 集。

    传入任务时只生成任务实际需要的角色，避免出现“空转”的 Agent；
    不传任务时返回完整角色集，供配置示例或人工选择使用。
    """
    if tasks:
        return agents_for_tasks(tasks)
    return all_default_agents()


def _bottom_levels(tasks: list[Task], durations: dict[str, float] | None = None) -> dict[str, float]:
    """每个任务到汇点的最长路径（含自身工期），用于调度优先级。

    使用拓扑序 + 逆向动态规划，避免长链（上千任务）递归触发 RecursionError。
    """
    durations = durations or {task.id: task.effort for task in tasks}
    successors: dict[str, list[str]] = {task.id: [] for task in tasks}
    for task in tasks:
        for dep in task.depends_on:
            successors.setdefault(dep, []).append(task.id)

    memo: dict[str, float] = {}
    for task_id in reversed(topological_order(tasks)):
        best_child = max(
            (memo.get(child, durations.get(child, 0.0)) for child in successors.get(task_id, [])),
            default=0.0,
        )
        memo[task_id] = float(durations.get(task_id, 0.0)) + best_child
    return memo


def _critical_chain(
    tasks: list[Task], durations: dict[str, float] | None = None
) -> tuple[list[str], float]:
    """按工期加权的最长依赖链；返回 (任务序列, 总工期)。

    同样使用拓扑序 + 逆向动态规划，长链不会递归爆栈。
    """
    durations = durations or {task.id: task.effort for task in tasks}
    successors: dict[str, list[str]] = {task.id: [] for task in tasks}
    for task in tasks:
        for dep in task.depends_on:
            successors.setdefault(dep, []).append(task.id)

    memo: dict[str, tuple[float, list[str]]] = {}
    for task_id in reversed(topological_order(tasks)):
        best = (0.0, [])
        for child in sorted(successors.get(task_id, [])):
            length, path = memo.get(child, (0.0, []))
            if length > best[0]:
                best = (length, path)
        memo[task_id] = (
            float(durations.get(task_id, 0.0)) + best[0],
            [task_id] + best[1],
        )

    best = (0.0, [])
    for task in tasks:
        value = memo.get(task.id, (0.0, []))
        if value[0] > best[0]:
            best = value
    return best[1], best[0]


def _cpm_slack(tasks: list[Task], durations: dict[str, float]) -> dict[str, float]:
    """标准 CPM 前推/后推，返回每个任务的松弛时间。"""
    order = topological_order(tasks)
    predecessors: dict[str, list[str]] = {task.id: list(task.depends_on) for task in tasks}
    successors: dict[str, list[str]] = {task.id: [] for task in tasks}
    for task in tasks:
        for dep in task.depends_on:
            successors[dep].append(task.id)

    earliest_start: dict[str, float] = {}
    earliest_finish: dict[str, float] = {}
    for task_id in order:
        start = max((earliest_finish[dep] for dep in predecessors[task_id]), default=0.0)
        earliest_start[task_id] = start
        earliest_finish[task_id] = start + durations[task_id]

    project_duration = max(earliest_finish.values(), default=0.0)
    latest_finish: dict[str, float] = {}
    latest_start: dict[str, float] = {}
    for task_id in reversed(order):
        if not successors[task_id]:
            finish = project_duration
        else:
            finish = min(latest_start[child] for child in successors[task_id])
        latest_finish[task_id] = finish
        latest_start[task_id] = finish - durations[task_id]

    return {
        task_id: latest_start[task_id] - earliest_start[task_id]
        for task_id in order
    }


def _phase_gate_criteria(phase: str, tasks: list[Task]) -> list[str]:
    """生成阶段门的可执行标准，避免把每个任务的完整质量门字符串堆进表里。"""
    baseline = {
        "design": [
            "架构边界、组件接口、状态/数据契约和失败路径完成评审。",
            "需求-组件-接口映射完整，TBD/TBR 有责任人和关闭条件。",
            "设计变更已回写受影响的需求、任务和验证计划。",
        ],
        "implementation": [
            "全部实现任务通过代码评审、静态检查和单元测试。",
            "每条需求至少映射到一个实现任务，异常路径与回滚行为有测试证据。",
            "未关闭的阻塞缺陷为零，已知限制进入发布说明。",
        ],
        "verification": [
            "验证任务覆盖需求表中的 Verification Method/Statement，覆盖矩阵无“待补验证”。",
            "验证环境、输入、预期/实际结果和证据链接可独立复核。",
            "失败用例已修复或登记为带责任人和截止日期的偏差。",
        ],
        "delivery": [
            "安装、配置、升级、回滚和兼容性检查完成，发布清单签字。",
            "交付文档与需求追溯索引一致，运维/支持责任明确。",
            "P0 需求、阻塞缺陷和未验证项均为零，验收基线冻结。",
        ],
    }.get(phase, ["阶段任务全部完成并留存可复核证据。"])
    domain: list[str] = []
    for task in tasks:
        for clause in (task.quality_gate or "").split("；"):
            clause = clause.strip()
            if not clause or clause in baseline or clause in domain:
                continue
            if len(clause) > 48:
                clause = clause[:48] + "…"
            domain.append(clause)
    # 只保留少量跨任务适用的领域标准，完整任务级标准仍在任务明细中。
    for clause in domain[:4]:
        baseline.append(clause)
    if len(domain) > 4:
        baseline.append("其余任务级质量门见第 4 节任务清单与任务明细。")
    return baseline


Strategy = Literal["bottom_level", "earliest_first", "slack_first"]


def allocate_slots(tasks, agents, scheduling_deps, warnings, *, pinned=None, exclusive=None,
                   eligible: dict[str, list[str]] | None = None, ranked_candidates=False,
                   earliest_first=False, strategy: Strategy | None = None):
    """Explicit candidates override role lookup. Within them pinned is the preferred agent."""
    if strategy is None:
        strategy = "earliest_first" if earliest_first else "bottom_level"
    if strategy not in ("bottom_level", "earliest_first", "slack_first"):
        raise ValueError(f"未知排期策略 {strategy}")
    role_index: dict[str, list[Agent]] = {}
    for agent in agents:
        role_index.setdefault(agent.role, []).append(agent)
    if not agents:
        raise ValueError("至少需要一个 Agent")
    for agent in agents:
        if int(agent.capacity) < 1:
            raise ValueError(f"Agent {agent.id} 的 capacity 必须 >= 1")
        if float(agent.efficiency) <= 0:
            raise ValueError(f"Agent {agent.id} 的 efficiency 必须 > 0")

    pinned = pinned or {}
    eligible = eligible or {}
    by_id = {agent.id: agent for agent in agents}
    exclusive = exclusive or {}
    details, occupied = {}, {}
    index = {task.id: task for task in tasks}

    def candidates_for(task):
        ids = eligible.get(task.id)
        if ids:
            if any(key not in by_id for key in ids):
                raise ValueError(f"{task.id} 候选 Agent 不在目录中")
            return [by_id[key] for key in ids]
        candidates = role_index.get(task.role, [])
        if task.id in pinned:
            candidates = [a for a in candidates if a.id == pinned[task.id]]
            if not candidates:
                raise ValueError(f"{task.id} 角色与 Agent 不匹配")
        return candidates or agents

    choices = {task.id: candidates_for(task) for task in tasks}
    slack = {}
    if strategy == "slack_first":
        # 未指定具体 Agent 时，CPM 采用胜任者空闲时的最短工期。
        durations = {
            t.id: t.effort / max(a.efficiency for a in choices[t.id]) for t in tasks
        }
        slack = {k: round(v, 8) for k, v in _cpm_slack(tasks, durations).items()}
        bottom = _bottom_levels(tasks, durations)
    else:
        bottom = _bottom_levels(tasks)

    successors: dict[str, list[str]] = {task.id: [] for task in tasks}
    indegree: dict[str, int] = {task.id: len(scheduling_deps[task.id]) for task in tasks}
    for task in tasks:
        for dep in scheduling_deps[task.id]:
            successors[dep].append(task.id)

    # capacity 是并发槽位数，不是“效率倍数”；capacity=1 时退化为原来的单机串行。
    agent_slots = {
        agent.id: [0.0 for _ in range(max(1, int(agent.capacity)))]
        for agent in agents
    }
    assignment_map: dict[str, Assignment] = {}
    ready = [task.id for task in tasks if indegree[task.id] == 0]

    def pick_task(candidates: Iterable[str]) -> str:
        # Earliest-first avoids reserving an idle slot when another task can start now.
        def rank(tid):
            rank_value = slack.get(tid, 0.0)
            if strategy == "earliest_first":
                rank_value = max(
                    min(min(agent_slots[a.id]) for a in choices[tid]),
                    max((assignment_map[d].finish for d in scheduling_deps[tid]), default=0),
                    max((occupied.get(k, 0) for k in exclusive.get(tid, [])), default=0),
                )
            return rank_value, -bottom[tid], -PRIORITY_WEIGHT.get(index[tid].priority, 1), tid

        return min(candidates, key=rank)

    while ready:
        task_id = pick_task(ready)
        ready.remove(task_id)
        task = index[task_id]
        earliest = max(
            (assignment_map[dep].finish for dep in scheduling_deps[task_id]),
            default=0.0,
        )

        candidates = choices[task_id]
        if task.role not in role_index and not eligible.get(task_id):
            warnings.append(f"{task.id}: 角色 {task.role} 没有专属 Agent，回退到全局最早空闲 Agent。")

        preferred = pinned.get(task_id)
        if preferred is None and eligible.get(task_id):
            preferred = eligible[task_id][0]
        best = None
        for rank, agent in enumerate(candidates):
            for slot_index, slot_free in enumerate(agent_slots[agent.id]):
                start = max([earliest, slot_free] + [occupied.get(key, 0) for key in exclusive.get(task_id, [])])
                finish = start + task.effort / agent.efficiency
                # Only the 2.5 scheduler supplies a skill-ranked pool. Preserve older tie breaks.
                if ranked_candidates:
                    key = (finish, 0 if agent.id == preferred else 1, rank, start, agent.id, slot_index)
                else:
                    key = (finish, start, 0 if agent.id == preferred else 1, agent.id, slot_index)
                if best is None or key < best:
                    best = key
        assert best is not None
        if ranked_candidates:
            finish, _, _, start, agent_id, slot_index = best
        else:
            finish, start, _, agent_id, slot_index = best

        locks = exclusive.get(task_id, [])
        waiting = [key for key in locks if occupied.get(key, 0) > earliest]
        if agent_slots[agent_id][slot_index] > earliest:
            waiting.append(agent_id)
        details[task_id] = (slot_index, waiting)
        precision = 8 if pinned else 3
        finish = round(finish, precision)
        for key in locks:
            occupied[key] = finish
        assignment_map[task_id] = Assignment(
            task_id=task_id,
            agent_id=agent_id,
            start=round(start, precision),
            finish=round(finish, precision),
            duration=round(finish - start, precision),
        )
        agent_slots[agent_id][slot_index] = finish

        for child in successors[task_id]:
            indegree[child] -= 1
            if indegree[child] == 0:
                ready.append(child)

    if len(assignment_map) != len(tasks):
        raise ValueError("调度依赖存在环，无法分配全部任务")
    return assignment_map, details


def orchestrate(
    project: str,
    spec_title: str,
    tasks: list[Task],
    agents: list[Agent] | None = None,
    generated_at: str | None = None,
    context: dict | None = None,
    input_digest: str = "",
    readiness: dict | None = None,
) -> OrchestrationPlan:
    agents = agents or default_agents(tasks)
    generated_at = generated_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # 编辑重排时调用方通常直接回传 TaskPlan 的 source.context。审计需要
    # requirements 列表，而文档上下文用的是 requirements_context；这里做
    # 一次只读别名补齐，避免“重排后审计上下文突然消失”。
    context = dict(context or {})
    if not context.get("requirements") and context.get("requirements_context"):
        context["requirements"] = list(context.get("requirements_context") or [])
    if readiness is None and isinstance(context.get("readiness"), dict):
        readiness = context.get("readiness")

    warnings: list[str] = []
    # 写域未知或同波写域冲突时，波次已经标记为不可全并行。这里把该波次
    # 内的任务按稳定顺序串行化，避免“文档说串行、排期表却重叠”的自相矛盾。
    waves = build_execution_waves(tasks)
    scheduling_deps: dict[str, list[str]] = {
        task.id: list(task.depends_on) for task in tasks
    }
    serialized_wave_ids: list[str] = []
    for wave in waves:
        ids = list(wave.get("tasks") or [])
        if len(ids) < 2 or wave.get("parallelizable"):
            continue
        ordered = sorted(ids, key=lambda task_id: _natural_task_key(task_id))
        for previous, current in zip(ordered, ordered[1:]):
            scheduling_deps[current].append(previous)
        wave["scheduler_serialized"] = True
        serialized_wave_ids.append(str(wave.get("id") or ""))
    for wave in waves:
        if wave.get("scheduler_serialized"):
            warnings.append(
                f"{wave.get('id')}: 写域未知/重叠，已按安全策略串行排期；"
                "补齐 scope_paths 后可重新评估并行。"
            )

    assignment_map, _ = allocate_slots(tasks, agents, scheduling_deps, warnings)
    makespan = max((item.finish for item in assignment_map.values()), default=0.0)
    actual_durations = {item.task_id: item.duration for item in assignment_map.values()}
    critical_path, critical_length = _critical_chain(tasks, actual_durations)
    slack = _cpm_slack(tasks, actual_durations)

    assignments = sorted(assignment_map.values(), key=lambda item: (item.start, item.task_id))
    edges = [
        Edge(source=dep, target=task.id, kind="dependency")
        for task in tasks
        for dep in task.depends_on
    ]

    total_effort = sum(task.effort for task in tasks)
    utilization = {}
    busy: dict[str, float] = {agent.id: 0.0 for agent in agents}
    for item in assignments:
        busy[item.agent_id] += item.duration
    for agent in agents:
        capacity = max(1, int(agent.capacity))
        utilization[agent.id] = (
            round(busy[agent.id] / (makespan * capacity), 3) if makespan else 0.0
        )

    phase_order = ["design", "implementation", "verification", "delivery"]
    phase_labels = {
        "design": "设计与契约",
        "implementation": "实现",
        "verification": "验证",
        "delivery": "交付与发布",
    }
    phase_effort = {
        phase: round(sum(task.effort for task in tasks if task.phase == phase), 3)
        for phase in phase_order
    }
    phase_tasks = {
        phase: [task.id for task in tasks if task.phase == phase]
        for phase in phase_order
    }
    quality_gates: list[dict] = []
    milestones: list[dict] = []
    for index, phase in enumerate(phase_order, start=1):
        ids = phase_tasks[phase]
        if not ids:
            continue
        phase_assignments = [assignment_map[task_id] for task_id in ids if task_id in assignment_map]
        start = min((item.start for item in phase_assignments), default=0.0)
        finish = max((item.finish for item in phase_assignments), default=0.0)
        criteria = _phase_gate_criteria(
            phase, [task for task in tasks if task.phase == phase]
        )
        last_task = max(ids, key=lambda task_id: assignment_map[task_id].finish) if ids else ""
        quality_gates.append(
            {
                "id": f"QG-{index}",
                "phase": phase,
                "phase_label": phase_labels[phase],
                "tasks": ids,
                "criteria": criteria or [f"{phase_labels[phase]}阶段任务全部完成并留存证据。"],
                "gate_task": last_task,
                "start": round(start, 2),
                "finish": round(finish, 2),
            }
        )
        milestones.append(
            {
                "id": f"M{index}",
                "name": phase_labels[phase],
                "phase": phase,
                "tasks": ids,
                "effort": phase_effort[phase],
                "finish": round(finish, 2),
                "gate": f"QG-{index}",
            }
        )

    risks: list[dict] = []
    task_risk_map: dict[str, dict] = {}
    for task in tasks:
        if not task.risk:
            continue
        severity = "高" if task.priority == "P0" and task.phase in {"design", "implementation"} else "中"
        if task.risk in task_risk_map:
            entry = task_risk_map[task.risk]
            entry["tasks"].append(task.id)
            if severity == "高":
                entry["severity"] = "高"
            continue
        entry = {
            "tasks": [task.id],
            "description": task.risk,
            "severity": severity,
            "owner": task.role,
            "mitigation": "执行前澄清规格；在阶段门评审中记录处理结论。",
        }
        task_risk_map[task.risk] = entry
        risks.append(entry)
    for entry in risks:
        entry["task"] = "、".join(entry.pop("tasks"))
    bottleneck = (
        max(utilization, key=lambda name: utilization[name])
        if utilization
        else ""
    )
    if bottleneck and utilization.get(bottleneck, 0) >= 0.95:
        risks.append(
            {
                "id": "",
                "task": "",
                "title": f"瓶颈资源 {bottleneck} 满载",
                "description": f"{bottleneck} 利用率 {utilization[bottleneck]:.0%}，关键链上的等待会放大交付周期。",
                "severity": "高",
                "owner": bottleneck,
                "mitigation": "增加同角色并行资源，或把可拆分测试/文档任务转给第二负责人。",
            }
        )
    for warning in warnings[:5]:
        risks.append(
            {
                "id": "",
                "task": "",
                "title": "结构/排期警告",
                "description": warning,
                "severity": "中",
                "owner": "project-lead",
                "mitigation": "在计划评审中确认是否接受该假设，或补充输入后重跑。",
            }
        )
    for index, risk in enumerate(risks, start=1):
        risk["id"] = f"R{index:02d}"

    confidence_counts = {
        label: sum(1 for task in tasks if task.estimate_confidence == label)
        for label in ("high", "medium", "low")
    }
    optimistic_effort = round(
        sum(task.estimate_low or task.effort for task in tasks), 3
    )
    pessimistic_effort = round(
        sum(task.estimate_high or task.effort for task in tasks), 3
    )
    contingency_days = round(total_effort * 0.15, 1)
    average_parallelism = total_effort / makespan if makespan else 0.0
    # 管理储备是按工作量计的人日，不能直接当作日历工期加到 makespan 上。
    # 否则 NASA 这类高并行项目会把 597 人日对应的 89.7 人日储备完整串行叠加，
    # 得到 189.5 人日的虚假周期。按实际平均并行度折算，才与排期单位一致。
    planned_makespan = (
        makespan + contingency_days / max(average_parallelism, 1.0)
        if makespan else 0.0
    )
    if serialized_wave_ids:
        warnings.append(
            f"并行化策略：{len(serialized_wave_ids)} 个波次因写域未知/重叠被安全串行化，"
            f"当前 avg_parallelism={round(average_parallelism, 2)}；"
            "为任务补齐 scope_paths 并确认写域互斥后重新编排，可释放并行度。"
        )

    metrics = {
        "task_count": len(tasks),
        "workstream_count": len({task.workstream for task in tasks}),
        "p0_count": sum(1 for task in tasks if task.priority == "P0"),
        "total_effort": round(total_effort, 3),
        "makespan": round(makespan, 3),
        "avg_parallelism": round(average_parallelism, 3),
        "serialized_waves": len(serialized_wave_ids),
        "parallelizable_waves": sum(
            1
            for wave in waves
            if wave.get("parallelizable") and len(wave.get("tasks") or []) >= 2
        ),
        "critical_path_length": round(critical_length, 3),
        "resource_wait": round(makespan - critical_length, 3),
        "agent_utilization": utilization,
        "agent_capacity": {agent.id: max(1, int(agent.capacity)) for agent in agents},
        "bottleneck_agent": bottleneck,
        "zero_slack_tasks": sorted([task_id for task_id, value in slack.items() if abs(value) < 1e-9]),
        "max_slack": round(max(slack.values(), default=0.0), 3),
        "phase_effort": phase_effort,
        "phase_task_count": {phase: len(ids) for phase, ids in phase_tasks.items()},
        "estimate_confidence": confidence_counts,
        "estimate_range": {
            "optimistic": optimistic_effort,
            "likely": round(total_effort, 3),
            "pessimistic": pessimistic_effort,
        },
        "contingency_days": contingency_days,
        "planned_makespan": round(planned_makespan, 2),
        "quality_gate_count": len(quality_gates),
        "execution_wave_count": len(waves),
        "parallel_wave_count": sum(1 for wave in waves if wave.get("parallelizable")),
        "serialized_scope_waves": serialized_wave_ids,
        "scope_policy": "strict",
    }

    # 资源受限导致 makespan 比逻辑关键链长，是正常现象；提示用户看瓶颈。
    if makespan - critical_length > 0.5:
        warnings.append(
            f"资源受限使 makespan 比逻辑关键链长 {makespan - critical_length:.1f} 人日，"
            "重点看瓶颈 Agent 的负载而不是继续压缩单任务工期。"
        )

    assumptions = [
        "工期单位为「人日」，按 1 人全职投入估算；不是自然日承诺。",
        "每个 Agent 按 capacity 个并发槽位执行任务；默认 capacity=1，任务不可抢占。",
        "任务工期 = effort / efficiency，未计入沟通、评审等待与返工。",
        "依赖关系表示前置任务完成后后继才可开工，默认无额外滞后。",
        "排期从第 0 天开始，未设置日历工作日与节假日；落地时需映射项目日历。",
        "总工作量包含 15% 管理储备（contingency_days），未摊入单任务工期。",
    ]

    plan = OrchestrationPlan(
        project=project,
        spec_title=spec_title,
        generated_at=generated_at,
        tasks=tasks,
        agents=agents,
        assignments=assignments,
        edges=edges,
        makespan=round(makespan, 3),
        critical_path=critical_path,
        critical_length=round(critical_length, 3),
        metrics=metrics,
        assumptions=assumptions,
        warnings=list(dict.fromkeys(warnings)),
        context=context or {},
        risks=risks,
        quality_gates=quality_gates,
        readiness=readiness or {},
        execution_waves=waves,
        input_digest=input_digest,
    )
    plan.audit = audit_plan(plan)
    plan.metrics["audit_status"] = plan.audit.get("status", "")
    plan.metrics["audit_score"] = plan.audit.get("score", 0)
    plan.metrics["readiness_status"] = (plan.readiness or {}).get("status", "")
    try:
        plan.topology = build_topology_advice(plan)
    except Exception as exc:  # noqa: BLE001 - 建议层失败不能阻断主计划
        plan.topology = {}
        plan.warnings.append(f"编排拓扑建议生成失败，已保留主计划：{exc}")
    if plan.topology:
        plan.metrics["scale_profile"] = plan.topology["scale"]["profile"]
        plan.metrics["block_count"] = len(plan.topology["blocks"])
        plan.metrics["integration_gate_status"] = plan.topology["integration_gate"]["status"]
        plan.metrics["recommended_parallelism"] = plan.topology["policies"]["gating"][
            "recommended_parallelism"
        ]
    return plan


def load_agents_from_dicts(rows: list[dict]) -> list[Agent]:
    agents: list[Agent] = []
    for row in rows:
        agents.append(
            Agent(
                id=str(row["id"]),
                name=str(row.get("name", row["id"])),
                role=str(row.get("role", row["id"])),
                skills=[str(item) for item in row.get("skills", [])],
                efficiency=float(row.get("efficiency", 1.0)),
                capacity=int(row.get("capacity", 1)),
                color=str(row.get("color", "#64748b")),
            )
        )
    if not agents:
        raise ValueError("agents 配置为空")
    return agents
