"""对接模块2（序图 / tem）TaskPlan 的端到端演示。

模块2 把模块1 的需求规格分解为三级 WBS（交付模块 → 工作包 → 可执行任务），
产出一份 TaskPlan（JSON）。本脚本演示模块3 如何直接消费它：

    python examples/run_taskplan_demo.py

脚本完全离线，示例数据位于 examples/data/TaskPlan.json，无需任何 API Key。
真实接入时，把模块2 导出的 TaskPlan dict 直接传入即可，无需手工字段映射。
"""

from __future__ import annotations

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from agent_orchestrator import (  # noqa: E402
    OrchestrationService,
    UpstreamConfig,
    agents_from_taskplan,
    orchestrate_taskplan,
    parse_taskplan,
    save_plan_html,
    tasks_from_taskplan,
    verify_orchestration_coverage,
)


def load_taskplan() -> dict:
    path = os.path.join(HERE, "data", "TaskPlan.json")
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def run_step_by_step(payload: dict) -> None:
    """方式一：分步 API，便于在各环节嵌入自定义逻辑。"""
    print("=" * 64)
    print("方式一：分步 API（parse → convert → orchestrate → verify）")
    print("=" * 64)

    upstream_config = UpstreamConfig(
        hours_per_person_day=8.0,      # 模块2 约定：1 人天 = 8 人时
        convert_hours_to_days=True,    # 内部统一用人天
        strict=True,
    )

    # 1. 解析并严格校验模块2 TaskPlan
    taskplan = parse_taskplan(payload, upstream_config)
    print(f"解析成功：{len(taskplan.modules)} 模块 / "
          f"{len(taskplan.work_packages)} 工作包 / {len(taskplan.tasks)} 任务")

    # 2. 转换为内部 TaskSpec（人时 → 人天，追溯字段透传）
    specs = tasks_from_taskplan(taskplan, upstream_config)
    first = specs[0]
    print(f"示例任务 {first.id}：effort={first.effort} 人天，"
          f"建议角色={first.suggested_agent}，需求={first.requirement_ids}")

    # 3. 按 TaskPlan 角色自动生成标准 Agent 画像（也可传入自定义目录）
    agents = agents_from_taskplan(taskplan)
    print(f"自动生成 {len(agents)} 个 Agent：" +
          ", ".join(agent.id for agent in agents))

    # 4. 确定性 HEFT 编排
    plan = OrchestrationService().orchestrate(
        taskplan.summary, specs, agents
    )

    # 5. 编排覆盖校验（模块3 职责：每个上游任务都被分配、追溯不断）
    coverage = verify_orchestration_coverage(plan, taskplan)
    print(f"覆盖校验通过={coverage.passed}，承接需求编号 "
          f"{coverage.requirement_refs_carried} 条、验收编号 "
          f"{coverage.acceptance_refs_carried} 条")
    print(f"关键路径：{' → '.join(plan.critical_path)}")


def run_one_call(payload: dict) -> None:
    """方式二：高层入口，一条调用完成全部工作。"""
    print("=" * 64)
    print("方式二：高层入口 orchestrate_taskplan")
    print("=" * 64)

    plan = orchestrate_taskplan(payload)
    coverage = plan.meta["orchestration_coverage"]
    print(f"编排 {len(plan.assignments)} 个任务、{len(plan.edges)} 条依赖，"
          f"覆盖校验通过={coverage['passed']}")

    # 取回任务与 Agent 以便报告渲染完整明细
    taskplan = parse_taskplan(payload)
    specs = tasks_from_taskplan(taskplan)
    agents = agents_from_taskplan(taskplan)
    html_path = os.path.join(HERE, "taskplan_demo_report.html")
    save_plan_html(plan, html_path, specs, agents)
    print(f"HTML 报告已生成：{html_path}")


def main() -> None:
    payload = load_taskplan()
    run_step_by_step(payload)
    run_one_call(payload)
    print("=" * 64)
    print("模块2 TaskPlan 对接演示完成。")


if __name__ == "__main__":
    main()
