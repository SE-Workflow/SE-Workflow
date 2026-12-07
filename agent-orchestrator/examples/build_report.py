"""一键生成可视化 HTML 报告并在默认浏览器打开。

运行方式：

    python examples/build_report.py

生成的报告是单文件、零依赖、可离线打开的 HTML，位于
``examples/orchestration_report.html``，可直接拷贝给他人或嵌入交付。

除基础的流程图 / 甘特图 / 波次 / 指标外，本脚本还会运行增强分析并把结果
并入同一份报告：完整 CPM 浮动、蒙特卡洛风险、WBS 质量、故障重试模拟与
工期-成本多目标权衡。
"""

from __future__ import annotations

import json
import os
import sys
import webbrowser

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from agent_orchestrator import (  # noqa: E402
    OrchestrationService,
    RetryPolicy,
    agents_from_catalog,
    explore_tradeoffs,
    monte_carlo,
    save_plan_html,
    simulate_execution,
    tasks_from_decomposition,
    validate_wbs,
)
from agent_orchestrator.dag import DAG  # noqa: E402
from agent_orchestrator.service import OrchestrationMode  # noqa: E402

try:  # 直接运行脚本时 examples 目录在 sys.path
    from run_demo import AGENT_CATALOG, ScriptedLLM
except ImportError:  # 作为包运行时
    from examples.run_demo import AGENT_CATALOG, ScriptedLLM


def main() -> None:
    with open(os.path.join(HERE, "sample_decomposition.json"),
              encoding="utf-8") as fh:
        payload = json.load(fh)

    tasks = tasks_from_decomposition(payload)
    agents = agents_from_catalog(AGENT_CATALOG)
    requirement = payload.get("requirement", "")

    # LLM 辅助模式：含并行波次，可视化信息最完整
    service = OrchestrationService(llm_port=ScriptedLLM())
    plan = service.orchestrate(
        requirement, tasks, agents,
        mode=OrchestrationMode.LLM_ASSISTED,
    )

    # 从方案重建 DAG，供风险 / 模拟分析使用
    dag = DAG(
        [task.id for task in tasks],
        [(edge.source, edge.target) for edge in plan.edges],
    )
    makespan = plan.metrics["makespan"]

    # 蒙特卡洛：以确定性工期为基线，评估按期概率与工期分布
    risk = monte_carlo(
        dag, tasks, iterations=2000, deadline=makespan, seed=42,
    )

    # WBS 质量校验
    quality = validate_wbs(tasks)

    # 离散事件模拟：注入一次后端任务失败，观察重试与延期传播
    execution_report = simulate_execution(
        dag, plan.assignments,
        retry_policy=RetryPolicy(max_retries=2, backoff=0.5),
        fault_plan={"T04": 1},
        deadline=makespan,
    )

    # 工期-成本多目标权衡
    tradeoff_points, _ = explore_tradeoffs(requirement, tasks, agents)

    out_path = os.path.join(HERE, "orchestration_report.html")
    save_plan_html(
        plan, out_path, tasks=tasks, agents=agents,
        quality_report=quality,
        risk_simulation=risk,
        execution_report=execution_report,
        tradeoffs=tradeoff_points,
    )

    print("可视化报告已生成：", out_path)
    print("  蒙特卡洛期望工期 %.1f，标准差 %.1f" % (risk.mean, risk.std))
    print("  WBS 质量分 %.0f，passed=%s" % (quality.score, quality.passed))
    print("  模拟实际工期 %.1f（计划 %.1f），总重试 %d"
          % (execution_report.actual_makespan,
             execution_report.planned_makespan,
             execution_report.total_retries))
    print("正在打开浏览器 ...")
    webbrowser.open("file:///" + out_path.replace("\\", "/"))


if __name__ == "__main__":
    main()
