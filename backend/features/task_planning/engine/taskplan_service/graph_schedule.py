"""Project validated tasks onto the shared Spec2Plan capacity scheduler."""

from __future__ import annotations

import collections
from dataclasses import dataclass, replace
from datetime import date
from math import fsum

from spec2plan.models import Agent, Assignment, Task
from spec2plan.scheduler import (
    _critical_chain,
    allocate_slots,
    default_agent_catalog as default_agents,
)
from spec2plan.work_calendar import normalize_calendar, date_for_offset
from .graph_contract import dag, eligible_assignments, resolve_project_agents
from .design_input import require


def directory(extra=None, settings=None):
    catalog = {a.id: a.to_dict() for a in default_agents()}
    for key, meta in (extra or {}).items():
        catalog[key] = Agent(
            key,
            meta["name"],
            key,
            skills=list(meta.get("skills", [meta["role"]])),
            color=meta["color"],
        ).to_dict()
    require(settings is None or isinstance(settings, dict), "资源配置须为对象")
    for key, values in (settings or {}).items():
        require(
            key in catalog
            and isinstance(values, dict)
            and values.keys() <= {"capacity", "efficiency"},
            f"未知角色或资源选项 {key}",
        )
        cap, eff = values.get("capacity", 1), values.get("efficiency", 1)
        require(
            type(cap) is int and 1 <= cap <= 64 and type(eff) in (int, float) and 0.05 <= eff <= 20,
            f"{key} 的并发容量或人日效率不合法",
        )
        catalog[key].update(capacity=cap, efficiency=eff)
    return catalog


V22 = "spec2plan-model/2.2.0"
V23 = "spec2plan-model/2.3.0"
V24 = "spec2plan-model/2.4.0"
GENERATOR = "spec2plan-model/2.5.0"
THREE_STRATEGIES = ("bottom_level", "earliest_first", "slack_first")
STRATEGIES = {
    "spec2plan-model/2.0.0": ("bottom_level",),
    "spec2plan-model/2.1.0": ("bottom_level", "earliest_first"),
    V22: THREE_STRATEGIES,
    V23: THREE_STRATEGIES,
    V24: THREE_STRATEGIES,
    GENERATOR: THREE_STRATEGIES,
}
ASSUMPTION = "仅假设该角色并发槽位 +1，其余依赖、独占资源锁与工期估算不变，未计入协作沟通开销。"
COMBINED_ASSUMPTION = (
    "仅假设这两个瓶颈角色同时并发槽位 +1，其余依赖、独占资源锁与工期估算不变，"
    "未计入协作沟通开销；若后续补齐测试或发布任务，需重新计算正式工期。"
)


@dataclass
class _Allocation:
    makespan: float
    strategy: str
    assigned: dict[str, Assignment]
    slots: dict[str, tuple[int, list[str]]]
    waits: dict[str, float]


def _best_allocation(work, agents, pred, pinned, locks, mode, eligible) -> _Allocation:
    best = best_score = None
    for index, strategy in enumerate(STRATEGIES[mode]):
        assigned, slots = allocate_slots(
            work,
            agents,
            pred,
            [],
            pinned=pinned,
            eligible=eligible,
            ranked_candidates=mode == GENERATOR,
            exclusive=locks,
            strategy=strategy,
        )
        waits = {}
        for tid, deps in pred.items():
            a = assigned[tid]
            ready = max((assigned[p].finish for p in deps), default=0)
            require(a.start >= ready and a.finish > a.start, f"{tid} 排期不满足依赖或工期")
            waits[tid] = round(a.start - ready, 8)
        makespan = max(a.finish for a in assigned.values())
        # 2.1 同工期时始终保留第一种策略，历史快照逐字段依赖此规则。
        total_wait = round(fsum(waits.values()), 8) if mode in (V22, V23, V24, GENERATOR) else 0
        score = (makespan, total_wait, index)
        if best_score is None or score < best_score:
            best_score = score
            best = _Allocation(makespan, strategy, assigned, slots, waits)
    assert best is not None
    return best


def _simulate(work, agents, pred, pinned, locks, rows, resources, makespan, mode, eligible):
    waits = collections.Counter()
    for row in rows:
        if row["agent_id"] in row["wait_for"]:
            waits[row["agent_id"]] += row["wait"]
    utilization = resources["utilization"]
    candidates = sorted(
        (a for a in agents if a.id in resources["bottlenecks"]),
        key=lambda a: (-waits[a.id], -utilization[a.id], a.id),
    )[:2]

    def trial(changes):
        capacities = {c["agent_id"]: c["simulated_capacity"] for c in changes}
        expanded = [
            replace(a, capacity=capacities[a.id]) if a.id in capacities else a for a in agents
        ]
        duration = _best_allocation(work, expanded, pred, pinned, locks, mode, eligible).makespan
        return duration, round(makespan - duration, 8)

    adjustments = [
        dict(agent_id=a.id, current_capacity=a.capacity, simulated_capacity=a.capacity + 1)
        for a in candidates
    ]
    singles = []
    best_single = 0.0
    for adjustment in adjustments:
        duration, saved = trial([adjustment])
        best_single = max(best_single, saved)
        if saved > 1e-6:
            singles.append(
                dict(
                    **adjustment,
                    current_makespan=makespan,
                    simulated_makespan=duration,
                    saved_workdays=saved,
                    assumption=ASSUMPTION,
                )
            )
    if mode == V22:
        return {"bottleneck_simulations": singles}

    combined = []
    # 两个并行分支可能同时卡住工期，即使单独扩容都没有收益，也要试算组合。
    if len(adjustments) == 2:
        duration, saved = trial(adjustments)
        extra = round(saved - best_single, 8)
        if extra > 1e-6:
            combined.append(
                dict(
                    adjustments=adjustments,
                    current_makespan=makespan,
                    simulated_makespan=duration,
                    saved_workdays=saved,
                    extra_saved_vs_best_single=extra,
                    assumption=COMBINED_ASSUMPTION,
                )
            )
    return {"bottleneck_simulations": singles, "combined_bottleneck_simulations": combined}


def schedule(
    graph,
    catalog,
    calendar,
    scopes=None,
    *,
    optimize=True,
    strategy_mode=GENERATOR,
    enable_skill_sharing=False,
    project_agents=None,
    resource_settings=None,
    existing_team=None,
):
    if not optimize:
        strategy_mode = "spec2plan-model/2.0.0"
    require(strategy_mode in STRATEGIES, f"未知排期版本 {strategy_mode}")
    order, pred = dag(graph)
    eligible = {}
    if strategy_mode == GENERATOR:
        team = resolve_project_agents(
            graph,
            catalog,
            configured_team=project_agents,
            resource_settings=resource_settings,
            existing_team=existing_team,
        )
        eligible = eligible_assignments(
            graph,
            catalog,
            enable_skill_sharing=enable_skill_sharing,
            topology=(order, pred),
            project_agents=sorted(team),
        )
    elif strategy_mode == V24:
        eligible = eligible_assignments(
            graph,
            catalog,
            enable_skill_sharing=enable_skill_sharing,
            topology=(order, pred),
            legacy=True,
        )
    by_id = {t["task_id"]: t for t in graph["tasks"]}
    calendar = normalize_calendar(calendar)
    phases = collections.defaultdict(list)
    pinned, locks, work = {}, {}, []
    for tid in order:
        t = by_id[tid]
        pinned[tid] = t["suggested_agent"]
        phases[t["task_phase"]].append(tid)
        work.append(
            Task(
                id=tid,
                title=t["task_name"],
                description=t["task_description"],
                role=t["owner_role"],
                effort=t["estimated_effort_person_days"],
                priority=t["priority"],
                workstream=t["module_id"],
                depends_on=pred[tid],
            )
        )
        locks[tid] = [x for x in t["resource_requirements"] if x.startswith("exclusive:")]
        for rid in t["requirement_ids"]:
            paths = (scopes or {}).get(rid, [])
            require(
                isinstance(paths, list) and all(isinstance(p, str) and p.strip() for p in paths),
                f"{rid} 写域格式错误",
            )
            locks[tid] += ["path:" + p.rstrip("/") for p in paths]
    # Snapshot even idle candidates so verification replays the same skill directory.
    agent_ids = (
        team if strategy_mode == GENERATOR else set(pinned.values()).union(*eligible.values())
    )
    agents = [Agent(**catalog[k]) for k in sorted(agent_ids)]
    best = _best_allocation(work, agents, pred, pinned, locks, strategy_mode, eligible)
    assigned, makespan = best.assigned, best.makespan
    path, length = _critical_chain(work, {k: v.duration for k, v in assigned.items()})
    rows, parallel, conflicts = [], [], []
    busy = collections.Counter()
    for tid in sorted(order, key=lambda k: (assigned[k].start, k)):
        a = assigned[tid]
        slot, reasons = best.slots[tid]
        wait = best.waits[tid]
        if wait:
            conflicts.append(f"{tid} 等待 {' / '.join(reasons)} 共 {wait:g} 工作日")
        busy[a.agent_id] += a.duration
        rows.append(
            dict(
                task_id=tid,
                agent_id=a.agent_id,
                slot=slot + 1,
                start=a.start,
                finish=a.finish,
                start_date=str(date_for_offset(calendar, a.start)),
                finish_date=str(date_for_offset(calendar, a.finish, finish=True)),
                wait=wait,
                wait_for=reasons,
            )
        )
        if strategy_mode in (V24, GENERATOR) and (eligible or enable_skill_sharing):
            rows[-1].update(
                owner_role=by_id[tid]["owner_role"], delegated=a.agent_id != pinned[tid]
            )
    for start in sorted({r["start"] for r in rows}):
        overlap = [r["task_id"] for r in rows if r["start"] <= start < r["finish"]]
        if len(overlap) > 1:
            parallel.append(overlap)
    utilization = {a.id: round(busy[a.id] / (makespan * a.capacity), 5) for a in agents}
    end = date_for_offset(calendar, makespan, finish=True)
    resources = dict(
        agents={a.id: a.to_dict() for a in agents},
        utilization=utilization,
        conflicts=conflicts,
        bottlenecks=sorted(
            {k for k, v in utilization.items() if v >= 0.95}
            | {name for r in rows for name in r["wait_for"]}
        ),
    )
    if strategy_mode == GENERATOR:
        # Verify outside declarations against frozen roles without creating resource slots.
        outside = {k for t in graph["tasks"] for k in t.get("eligible_agents", [])} - team
        if outside:
            resources["excluded_agent_roles"] = {k: catalog[k]["role"] for k in sorted(outside)}
    result = dict(
        order=order,
        parallel=parallel,
        phases=dict(phases),
        assignments=rows,
        calendar=calendar,
        makespan=makespan,
        total_person_days=round(sum(t.effort for t in work), 8),
        critical_length=round(length, 8),
        completion_date=str(end),
        calendar_days=(end - date.fromisoformat(calendar["start_date"])).days + 1,
    )
    if strategy_mode in (V22, V23, V24, GENERATOR):
        result["scheduler_strategy"] = best.strategy
        resources.update(
            _simulate(
                work,
                agents,
                pred,
                pinned,
                locks,
                rows,
                resources,
                makespan,
                strategy_mode,
                eligible,
            )
        )
    return result, path, resources
