"""模块3 高级能力演示（自包含，可直接运行）。

为什么需要它：默认 Mock 分解只产出 9 个基础字段，模块3 真正的工业级能力
（多维资源约束、时间窗、截止期、PERT 三点估算、蒙特卡洛、工期-成本 Pareto）
没有数据输入、不会被触发。本脚本自带一套「异构 Agent 目录」和带完整高级
字段的任务，把这些能力真实跑出来，答辩时可直接演示。

运行：
    python agent_orchestrator/examples/advanced_demo

零第三方依赖，仅使用标准库与本仓库 agent_orchestrator。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

# 保证无论从哪个目录运行，都能 import 仓库内的 agent_orchestrator。
# 本文件位于 agent_orchestrator/examples/，上溯两级才是项目根。
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from agent_orchestrator import (  # noqa: E402
    OrchestrationConfig,
    OrchestrationService,
    agents_from_catalog,
    tasks_from_decomposition,
)
from agent_orchestrator.dag import DAG  # noqa: E402
from agent_orchestrator.uncertainty import monte_carlo, pert_estimate  # noqa: E402
from agent_orchestrator.multiobjective import explore_tradeoffs  # noqa: E402

# 固定随机种子，保证蒙特卡洛结果可复现。
RANDOM_SEED = 2026
# 用来评估按期概率的参考截止期。
PROJECT_DEADLINE = 30.0


# ----------------------------------------------------------------------
# 1. 异构 Agent 目录：容量 / 效率 / 成本权重 / 资源容量各不同
# ----------------------------------------------------------------------
AGENT_CATALOG = {
    "pm": {
        "name": "PM Agent", "capacity": 2, "efficiency": 1.0, "cost_weight": 1.2,
    },
    "ux": {
        "name": "UX Agent", "capacity": 2, "efficiency": 1.0, "cost_weight": 1.0,
    },
    "architect": {
        "name": "Architect Agent", "capacity": 2, "efficiency": 1.2, "cost_weight": 1.5,
        # 显式技能：保留默认三项，再补 api，使其能与 backend/data 竞争接口任务。
        "skills": ["architecture", "api-contract", "tech-selection", "api"],
    },
    "backend": {
        "name": "Backend Agent", "capacity": 3, "efficiency": 1.0, "cost_weight": 1.0,
        "resource_capacity": {"cpu": 8.0, "memory": 16.0},
    },
    "frontend": {
        "name": "Frontend Agent", "capacity": 3, "efficiency": 1.0, "cost_weight": 0.9,
        "resource_capacity": {"cpu": 4.0, "memory": 8.0},
    },
    "data": {
        # capacity 给到 4，排除并发槽干扰，使 T10b 的等待只可能来自资源约束。
        "name": "Data Agent", "capacity": 4, "efficiency": 0.8, "cost_weight": 0.7,
        "resource_capacity": {"cpu": 6.0, "memory": 24.0},
        "skills": ["data-modeling", "analytics", "metrics", "recommendation", "api"],
    },
    "devops": {
        "name": "DevOps Agent", "capacity": 2, "efficiency": 1.0, "cost_weight": 0.8,
        "resource_capacity": {"cpu": 4.0, "memory": 8.0},
    },
}


def _task(tid, name, agent, effort, depends, *, skills, resources=None,
          release=0.0, deadline=None, wbs="", cost=None):
    """构造一个带完整高级字段的任务 dict。"""
    return {
        "id": tid,
        "name": name,
        "description": f"{name}：交付对应产物并通过验收。",
        "module": wbs.split(".")[0] if wbs else "通用",
        "priority": "P0" if tid in {"T01", "T03", "T06"} else "P1",
        "effort": effort,
        "agent": agent,
        "acceptance": "功能与验收用例通过，文档更新。",
        "required_skills": skills,
        # ---- 高级字段 ----
        "release_time": release,
        "deadline": deadline,
        "resources": resources or {},
        "optimistic": round(effort * 0.7, 2),
        "pessimistic": round(effort * 1.5, 2),
        "wbs_code": wbs,
        "cost": cost if cost is not None else round(effort * 1.0, 2),
        "depends_on": depends,
    }


# ----------------------------------------------------------------------
# 2. 带高级字段的 13 个任务（依赖构成无环 DAG）
# ----------------------------------------------------------------------
TASK_RAW = [
    _task("T01", "需求澄清与范围", "pm", 3, [], skills=["project-management"], wbs="1", deadline=6),
    _task("T02", "交互与视觉设计", "ux", 4, ["T01"], skills=["ux-design"], wbs="2"),
    _task("T03", "总体架构设计", "architect", 5, ["T01"], skills=["architecture"], wbs="3"),
    _task("T04", "数据模型设计", "data", 3, ["T03"], skills=["data-modeling"], wbs="3.1"),
    _task("T05", "用户服务开发", "backend", 6, ["T03", "T04"], skills=["backend", "database"],
          resources={"cpu": 2.0, "memory": 4.0}, wbs="4.1"),
    _task("T06", "订单服务开发", "backend", 8, ["T05"], skills=["backend", "business-logic"],
          resources={"cpu": 2.0, "memory": 8.0}, release=4.0, wbs="4.2"),
    # 无资源、只需 api 技能：architect/backend/data 都能承接，由权重决定选谁。
    _task("T07", "接口契约与数据接口", "data", 5, ["T04"], skills=["api"], wbs="4.3"),
    _task("T08", "前端框架搭建", "frontend", 4, ["T02", "T03"], skills=["frontend", "web-ui"],
          resources={"cpu": 1.0, "memory": 2.0}, wbs="5.1"),
    _task("T09", "前端页面开发", "frontend", 7, ["T06", "T08"], skills=["frontend", "components"],
          resources={"cpu": 1.0, "memory": 4.0}, wbs="5.2"),
    # T10 与 T10b 都只依赖 T04、彼此并行，资源需求之和超过 data 容量
    # （cpu 4+3=7 > 6，memory 16+12=28 > 24），后到者必须等资源释放。
    _task("T10", "推荐与数据分析", "data", 6, ["T04"], skills=["analytics", "metrics"],
          resources={"cpu": 4.0, "memory": 16.0}, deadline=18.0, wbs="6.1"),
    _task("T10b", "数据看板指标", "data", 4, ["T04"], skills=["metrics", "analytics"],
          resources={"cpu": 3.0, "memory": 12.0}, wbs="6.2"),
    _task("T11", "联调与验收", "pm", 4, ["T09", "T10", "T10b"], skills=["acceptance-gate"], wbs="7"),
    _task("T12", "CI/CD 与部署", "devops", 3, ["T11"], skills=["devops", "ci-cd"],
          resources={"cpu": 1.0, "memory": 2.0}, wbs="8"),
]


def line(title: str) -> None:
    print("\n" + "=" * 68)
    print(title)
    print("=" * 68)


def main() -> int:
    agents = agents_from_catalog(AGENT_CATALOG)
    tasks = tasks_from_decomposition({"tasks": TASK_RAW})
    config = OrchestrationConfig(reduce_edges=False, min_skill_score=0.35)

    # ---- 3. 确定性 HEFT 编排 ----
    plan = OrchestrationService(config).orchestrate(
        "在线内容平台（高级能力演示）", tasks, agents
    )
    m = plan.metrics

    line("一、HEFT 总览")
    print(f"总工期 makespan = {m['makespan']} | 关键路径长度 = {m['critical_path_length']}")
    print(f"关键路径 = {' → '.join(plan.critical_path)}")
    print(f"平均利用率 = {m['utilization']['mean']} | 负载均衡 CV = {m['load_balance']['cv']}")
    print(f"健康度评分 = {m['health_score']}")

    line("二、逐任务指派与排期（含资源/截止期）")
    assign_map = {a.task_id: a for a in plan.assignments}
    deadline_map = {d["task_id"]: d for d in m["deadlines"]["details"]}
    print(f"{'任务':<5}{'承接Agent':<10}{'开始':>7}{'完成':>7}{'关键':>5}{'截止期达成':>10}")
    for spec in tasks:
        a = assign_map[spec.id]
        crit = "是" if spec.id in plan.critical_path else ""
        d = deadline_map.get(spec.id)
        dstate = ("准时" if d["on_time"] else "逾期") if d else "-"
        print(f"{spec.id:<5}{a.agent_id:<10}{a.start:>7.1f}{a.finish:>7.1f}{crit:>5}{dstate:>10}")

    line("三、执行成本（按 Agent 汇总）")
    for agent_id, cost in m["cost"]["by_agent"].items():
        print(f"{agent_id:<10} 成本 = {cost}")
    print(f"合计执行成本 = {m['cost']['total']}")

    line("四、告警（含逾期/资源/降级提示）")
    for w in plan.warnings:
        print("· " + w)

    line("五、PERT 三点估算（期望 / 方差）")
    for spec in tasks:
        p = pert_estimate(spec)
        print(f"{spec.id:<5} 期望 = {p.expected:<7} 方差 = {p.variance}")

    # ---- 蒙特卡洛：需要 DAG ----
    raw_edges = [(p, t.id) for t in tasks for p in t.depends_on]
    dag = DAG([t.id for t in tasks], raw_edges)
    sim = monte_carlo(
        dag, tasks, iterations=2000, deadline=PROJECT_DEADLINE,
        distribution="beta_pert", seed=RANDOM_SEED,
    )
    line(f"六、蒙特卡洛工期分布（{sim.iterations} 次，参考截止期 {PROJECT_DEADLINE}）")
    print(f"均值 = {sim.mean} | 标准差 = {sim.std}")
    print("分位数 = " + ", ".join(f"{k}:{v}" for k, v in sim.percentiles.items()))
    print(f"按期（≤{PROJECT_DEADLINE}）概率 = {sim.on_time_probability}")
    print("直方图计数 = " + str(sim.histogram()["counts"]))

    # ---- 工期-成本 Pareto ----
    points, front = explore_tradeoffs(
        "在线内容平台（高级能力演示）", tasks, agents, base_config=config
    )
    line("七、工期-成本 Pareto 权衡")
    front_labels = {p.label for p in front}
    for p in points:
        tag = "【Pareto 前沿】" if p.label in front_labels else ""
        print(f"{p.label:<6} makespan = {p.makespan:<7} 成本 = {p.cost} {tag}")

    # ---- 导出完整 JSON 结果 ----
    out_path = Path(__file__).with_name("advanced_demo_result.json")
    payload = {
        "metrics": m,
        "assignments": [
            {"task_id": a.task_id, "agent_id": a.agent_id,
             "start": a.start, "finish": a.finish}
            for a in plan.assignments
        ],
        "monte_carlo": sim.to_dict(),
        "pareto": [
            {"label": p.label, "makespan": p.makespan, "cost": p.cost,
             "is_pareto": p.label in front_labels}
            for p in points
        ],
        "warnings": plan.warnings,
    }
    out_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"\n完整结果已导出：{out_path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
