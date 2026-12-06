"""独立演示：用样本任务分解跑通两种编排模式。

运行方式（在模块根目录或 examples 目录下均可）：

    python examples/run_demo.py

脚本完全离线：LLM 模式用内置的脚本化"智能体"演示，不需要任何 API Key。
真实接入时，把 ScriptedLLM 替换成 LLMClientAdapter(你的LLMClient) 即可。
"""

from __future__ import annotations

import json
import os
import sys

# 让脚本在未安装包的情况下也能直接导入上级目录的 agent_orchestrator
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from agent_orchestrator import (  # noqa: E402
    OrchestrationService,
    agents_from_catalog,
    tasks_from_decomposition,
    to_legacy_orchestration,
)
from agent_orchestrator.service import OrchestrationMode  # noqa: E402


# 宿主系统的 Agent 目录（结构对齐原项目 config/agents.py）
# cost_weight：单位工时成本；resource_capacity：多维资源总量
_CAPACITY = {"cpu": 4, "memory": 8}
AGENT_CATALOG = {
    "pm": {"name": "项目经理", "role": "统筹", "color": "#8b5cf6", "icon": "PM",
           "cost_weight": 1.0, "resource_capacity": dict(_CAPACITY)},
    "architect": {"name": "架构师", "role": "架构", "color": "#0ea5e9", "icon": "AR",
                  "cost_weight": 1.3, "resource_capacity": dict(_CAPACITY)},
    "backend": {"name": "后端工程师", "role": "后端", "color": "#10b981", "icon": "BE",
                "cost_weight": 1.2, "resource_capacity": dict(_CAPACITY)},
    "frontend": {"name": "前端工程师", "role": "前端", "color": "#3b82f6", "icon": "FE",
                 "cost_weight": 1.1, "resource_capacity": dict(_CAPACITY)},
    "ai": {"name": "AI 工程师", "role": "算法", "color": "#f59e0b", "icon": "AI",
           "cost_weight": 1.4, "resource_capacity": dict(_CAPACITY)},
    "security": {"name": "安全工程师", "role": "安全", "color": "#ef4444", "icon": "SE",
                 "cost_weight": 1.2, "resource_capacity": dict(_CAPACITY)},
    "qa": {"name": "测试工程师", "role": "测试", "color": "#ec4899", "icon": "QA",
           "cost_weight": 0.9, "resource_capacity": dict(_CAPACITY)},
    "devops": {"name": "运维工程师", "role": "交付", "color": "#64748b", "icon": "DO",
               "cost_weight": 1.0, "resource_capacity": dict(_CAPACITY)},
}


class ScriptedLLM:
    """模拟工业界 LLM：产出带并行研发波次的编排偏好（JSON 字符串）。"""

    def complete(self, messages, **opts):
        plan = {
            "summary": "设计与契约先行，后端/前端/编排三路并行，测试收口",
            "edges": [
                {"from": "T01", "to": "T02"},
                {"from": "T02", "to": "T03"},
                {"from": "T03", "to": "T04"},
                {"from": "T03", "to": "T05"},
                {"from": "T03", "to": "T06"},
                {"from": "T04", "to": "T07"},
                {"from": "T05", "to": "T07"},
                {"from": "T04", "to": "T08"},
                {"from": "T06", "to": "T08"},
                {"from": "T07", "to": "T09"},
                {"from": "T08", "to": "T09"},
                {"from": "T09", "to": "T10"},
            ],
            "assignments": [
                {"task_id": "T01", "agent_id": "architect", "confidence": 0.95},
                {"task_id": "T02", "agent_id": "pm", "confidence": 0.9},
                {"task_id": "T03", "agent_id": "architect", "confidence": 0.9},
                {"task_id": "T04", "agent_id": "backend", "confidence": 0.95},
                {"task_id": "T05", "agent_id": "frontend", "confidence": 0.95},
                {"task_id": "T06", "agent_id": "ai", "confidence": 0.95},
                {"task_id": "T07", "agent_id": "frontend", "confidence": 0.85},
                {"task_id": "T08", "agent_id": "security", "confidence": 0.85},
                {"task_id": "T09", "agent_id": "qa", "confidence": 0.9},
                {"task_id": "T10", "agent_id": "devops", "confidence": 0.8},
            ],
            "parallel_groups": [
                {"name": "研发并行波次", "nodes": ["T04", "T05", "T06"]}
            ],
            "risks": [
                {"task_id": "T07", "risk": "前后端联调可能阻塞，需提前对齐契约"}
            ],
        }
        return json.dumps(plan, ensure_ascii=False)


def hr(title: str) -> None:
    print("\n" + "=" * 68)
    print(title)
    print("=" * 68)


def print_plan(plan) -> None:
    print(f"摘要：{plan.meta.get('summary')}")
    print(f"模式：{plan.meta['mode']}    策略：{plan.policy.value}")

    print("\n— 阶段波次 —")
    for stage in plan.stages:
        flag = "并行" if stage.parallel else "串行"
        print(f"  {stage.name}（{flag}）：{', '.join(stage.node_ids)}")

    print("\n— 任务指派（含调度区间与决策来源）—")
    for assignment in plan.assignments:
        print(
            f"  {assignment.task_id} -> {assignment.agent_id:<8} "
            f"[{assignment.start:5.1f}, {assignment.finish:5.1f}]  "
            f"来源={assignment.source}"
        )

    m = plan.metrics
    print("\n— 质量指标 —")
    print(f"  总工期 makespan      : {m['makespan']}")
    print(f"  关键路径长度         : {m['critical_path_length']}")
    print(f"  平均并行度           : {m['parallelism']['avg_parallelism']}")
    print(f"  平均利用率           : {m['utilization']['mean']}")
    print(f"  负载 CV / 基尼       : {m['load_balance']['cv']} / {m['load_balance']['gini']}")
    print(f"  综合健康度           : {m['health_score']}")
    print(f"  关键路径             : {' -> '.join(plan.critical_path)}")
    if plan.warnings:
        print("\n— 告警 —")
        for warning in plan.warnings:
            print(f"  ! {warning}")


def main() -> None:
    sample_path = os.path.join(HERE, "sample_decomposition.json")
    with open(sample_path, "r", encoding="utf-8") as fh:
        payload = json.load(fh)

    tasks = tasks_from_decomposition(payload)
    agents = agents_from_catalog(AGENT_CATALOG)
    requirement = payload.get("requirement", "")

    # 模式一：纯算法（零外部依赖，结果可复现）
    hr("模式一：ALGORITHMIC 确定性 HEFT 编排（无 LLM，保守串行兜底）")
    algo_plan = OrchestrationService().orchestrate(requirement, tasks, agents)
    print_plan(algo_plan)

    # 模式二：LLM 辅助（LLM 出偏好，确定性引擎校验/修复/优化）
    hr("模式二：LLM_ASSISTED 混合编排（LLM 识别并行，引擎兜底）")
    llm_service = OrchestrationService(llm_port=ScriptedLLM())
    llm_plan = llm_service.orchestrate(
        requirement, tasks, agents, mode=OrchestrationMode.LLM_ASSISTED
    )
    print_plan(llm_plan)

    # 接入验证：同构输出，可直接喂给原项目前端
    hr("接入验证：to_legacy_orchestration 同构输出")
    legacy = to_legacy_orchestration(llm_plan)
    print("  顶层字段：", list(legacy.keys()))
    print("  指派任务数：", len(legacy["assignments"]))
    print("  边数量：", len(legacy["edges"]))
    print("\n演示完成。该 dict 与原项目 normalize_orchestration 输出同构，可直接接入。")


if __name__ == "__main__":
    main()
