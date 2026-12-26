"""M5 V2 与底层共享的轻量资源受限排期内核。

本模块只依赖 ``spec2plan.models`` 与标准库，不导入 V1 离线解析、分解、
审计、渲染或拓扑建议模块，确保 M5 V2 正式工作流按需加载最小内核。
"""

from __future__ import annotations

from typing import Iterable, Literal

from .models import Agent, Assignment, Task, topological_order

PRIORITY_WEIGHT = {"P0": 3, "P1": 2, "P2": 1}

Strategy = Literal["bottom_level", "earliest_first", "slack_first"]

DEFAULT_AGENT_ROLES = (
    "api-engineer",
    "core-engineer",
    "data-engineer",
    "cli-engineer",
    "security-engineer",
    "test-engineer",
    "docs-engineer",
    "release-manager",
)

ROLE_LABELS = {
    "api-engineer": "接口工程师",
    "core-engineer": "核心实现工程师",
    "data-engineer": "数据工程师",
    "cli-engineer": "CLI 工程师",
    "security-engineer": "安全工程师",
    "test-engineer": "测试工程师",
    "docs-engineer": "文档工程师",
    "release-manager": "发布经理",
}

ROLE_SKILLS = {
    "api-engineer": ["api", "interface", "schema", "validation"],
    "core-engineer": ["implementation", "service", "algorithm", "integration"],
    "data-engineer": ["data", "storage", "migration", "schema"],
    "cli-engineer": ["cli", "ux", "command", "documentation"],
    "security-engineer": ["security", "privacy", "threat-model", "review"],
    "test-engineer": ["unit-test", "integration-test", "e2e", "performance"],
    "docs-engineer": ["docs", "observability", "runbook", "release-notes"],
    "release-manager": ["release", "rollout", "signoff", "prr"],
}

ROLE_COLORS = {
    "api-engineer": "#2563eb",
    "core-engineer": "#7c3aed",
    "data-engineer": "#0d9488",
    "cli-engineer": "#0891b2",
    "security-engineer": "#be123c",
    "test-engineer": "#059669",
    "docs-engineer": "#d97706",
    "release-manager": "#dc2626",
}


def default_agent_catalog() -> list[Agent]:
    """返回完整标准角色目录。"""
    return [
        Agent(
            id=role,
            name=ROLE_LABELS.get(role, role),
            role=role,
            skills=list(ROLE_SKILLS.get(role, [])),
            efficiency=1.0,
            color=ROLE_COLORS.get(role, "#64748b"),
        )
        for role in DEFAULT_AGENT_ROLES
    ]


def _bottom_levels(
    tasks: list[Task], durations: dict[str, float] | None = None
) -> dict[str, float]:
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


def allocate_slots(
    tasks,
    agents,
    scheduling_deps,
    warnings,
    *,
    pinned=None,
    exclusive=None,
    eligible: dict[str, list[str]] | None = None,
    ranked_candidates=False,
    earliest_first=False,
    strategy: Strategy | None = None,
):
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
                start = max(
                    [earliest, slot_free] + [occupied.get(key, 0) for key in exclusive.get(task_id, [])]
                )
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
