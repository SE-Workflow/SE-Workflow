"""模块1 → 模块2 → 模块3 端到端衔接与追溯验证（全离线，无需 LLM、无需 API Key）。

链路：
  模块1 idea2req 产出 RequirementsSpec（FR/NFR 需求 + 验收测试）
    → 模块2 tem 消费规格，产出三级 WBS TaskPlan（任务带 requirement_ids 追溯）
    → 模块3 agent-orchestrator 消费 TaskPlan，产出编排方案与 HTML 报告

本脚本不重新调用 LLM，而是用三个模块已经落盘的真实产物做衔接校验：
  1. 模块1需求编号集合，是否被模块2任务完整引用、覆盖率 100%；
  2. 模块3转换后是否保留每个任务的 requirement_ids / acceptance_ids；
  3. 模块3是否给每个任务都分配了 Agent、覆盖校验是否通过；
  4. 重新生成 HTML 报告。

运行：
    python examples/e2e_verify.py
可选：
    python examples/e2e_verify.py --srs 路径/RequirementsSpec.json --plan 路径/TaskPlan.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from agent_orchestrator import (  # noqa: E402
    orchestrate_taskplan,
    parse_taskplan,
    save_plan_html,
    tasks_from_taskplan,
    agents_from_taskplan,
    verify_orchestration_coverage,
)

DEFAULT_SRS = os.path.join(
    os.path.dirname(ROOT), "idea2req", "idea2req", "examples", "demo", "RequirementsSpec.json"
)
DEFAULT_PLAN = os.path.join(HERE, "data", "TaskPlan.json")
DEFAULT_HTML = os.path.join(HERE, "taskplan_demo_report.html")


def load_json(path: str):
    if not os.path.exists(path):
        raise FileNotFoundError(f"找不到文件：{path}")
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def main() -> int:
    parser = argparse.ArgumentParser(description="三模块端到端衔接验证")
    parser.add_argument("--srs", default=DEFAULT_SRS, help="模块1 RequirementsSpec.json")
    parser.add_argument("--plan", default=DEFAULT_PLAN, help="模块2 TaskPlan.json")
    parser.add_argument("--html", default=DEFAULT_HTML, help="模块3输出 HTML 路径")
    args = parser.parse_args()

    failures: list[str] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
        if not ok:
            failures.append(name)

    # ---------- 模块1 ----------
    print("=" * 68)
    print("模块1 idea2req：RequirementsSpec")
    print("=" * 68)
    srs = load_json(args.srs)
    srs_ids = {r["requirement_id"] for r in srs["requirements"]}
    srs_test_ids = {
        t["test_id"] for r in srs["requirements"] for t in r.get("tests", [])
    }
    check("模块1需求条目", len(srs_ids) > 0, f"{len(srs_ids)} 个需求（FR/NFR）")
    check("模块1验收测试", len(srs_test_ids) > 0, f"{len(srs_test_ids)} 个验收测试")

    # ---------- 模块2 ----------
    print("=" * 68)
    print("模块2 tem：TaskPlan（三级 WBS）")
    print("=" * 68)
    taskplan = load_json(args.plan)
    tasks = taskplan["tasks"]
    referenced = {rid for t in tasks for rid in t.get("requirement_ids", [])}
    acc_referenced = {aid for t in tasks for aid in t.get("acceptance_ids", [])}

    check("模块2任务编号唯一", len({t["task_id"] for t in tasks}) == len(tasks),
          f"{len(tasks)} 个任务")
    check("模块2引用的需求都来自模块1", referenced <= srs_ids,
          f"引用 {len(referenced)} 个需求，越界 {len(referenced - srs_ids)} 个")
    check("模块2完整覆盖模块1需求", referenced == srs_ids,
          f"覆盖 {len(referenced)}/{len(srs_ids)}")
    check("模块2验收编号都来自模块1", acc_referenced <= srs_test_ids,
          f"越界 {len(acc_referenced - srs_test_ids)} 个")
    coverage = (taskplan.get("validation_result") or {}).get("requirement_coverage")
    check("模块2覆盖率=100%", coverage == 100.0, f"requirement_coverage={coverage}")

    # ---------- 模块3 ----------
    print("=" * 68)
    print("模块3 agent-orchestrator：编排方案")
    print("=" * 68)
    parsed = parse_taskplan(taskplan)
    specs = tasks_from_taskplan(parsed)
    agents = agents_from_taskplan(parsed)
    plan = orchestrate_taskplan(taskplan, agents=agents)

    spec_by_id = {s.id: s for s in specs}
    trace_ok = all(spec_by_id[a.task_id].requirement_ids for a in plan.assignments)
    check("模块3保留每个任务的 requirement_ids", trace_ok,
          f"抽查 {len(plan.assignments)} 个任务")
    assigned = {a.task_id for a in plan.assignments}
    task_ids = {t["task_id"] for t in tasks}
    check("模块3给每个任务分配了 Agent", assigned == task_ids,
          f"分配 {len(assigned)}/{len(task_ids)}")
    cov = verify_orchestration_coverage(plan, parsed)
    check("模块3编排覆盖校验通过", cov.passed,
          f"承接需求 {cov.requirement_refs_carried} 条、验收 {cov.acceptance_refs_carried} 条")
    check("模块3关键路径可计算", len(plan.critical_path) > 0,
          " → ".join(plan.critical_path))

    save_plan_html(plan, args.html, specs, agents)
    check("模块3 HTML 报告已生成", os.path.exists(args.html), args.html)

    # ---------- 总结 ----------
    print("=" * 68)
    if failures:
        print(f"端到端验证未通过，{len(failures)} 项失败：{failures}")
        return 1
    print("端到端验证全部通过：模块1 → 模块2 → 模块3 衔接完整、追溯不断。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
