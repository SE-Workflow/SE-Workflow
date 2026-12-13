"""命令行入口：设计规格 → 任务分解 → 编排计划（可视化按需生成）。

CLI 与库、HTTP 共用 ``pipeline.generate_plan``；本文件只负责参数解析、文件
读取和可选的输出/复核插件，不复制分解与排期逻辑。
"""

from __future__ import annotations

import argparse
import json
import sys
import traceback
from pathlib import Path

from .document_io import read_spec_file
from .pipeline import (
    GenerationOptions,
    generate_plan,
    load_actuals,
    load_approvals,
    load_baseline_keys,
    load_scope_map,
    load_verification_map,
    load_verification_plan,
    slug,
)
from .render import write_outputs
from .work_calendar import normalize_calendar


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="把设计规格文档分解为任务，并生成 Agent 编排计划；可视化按需生成。"
    )
    parser.add_argument(
        "--input",
        "-i",
        required=True,
        help="设计规格文件（Markdown/MDX/RST/RFC/HTML；安装 documents 扩展后支持 PDF/DOCX）",
    )
    parser.add_argument("--out", "-o", default="", help="输出目录；默认 outputs/<spec-slug>")
    parser.add_argument("--project", "-p", default="", help="项目名；默认取规格标题")
    parser.add_argument(
        "--owner",
        default="",
        help="可选项目负责人姓名；写入 RACI 的 A（最终批准）。不填则保持“待指定”，不自动编造人名",
    )
    parser.add_argument(
        "--approver",
        default="",
        help="可选发布/质量门审批人姓名；默认沿用 owner，仍为空时保持“待指定”",
    )
    parser.add_argument(
        "--granularity",
        choices=["coarse", "medium", "fine"],
        default="medium",
        help="任务粒度：coarse 合并设计工作包，medium 按设计/需求/测试/文档分层，fine 保留更多小节",
    )
    parser.add_argument(
        "--max-tasks",
        type=int,
        default=120,
        help="任务数硬预算；默认 120，0 表示不设上限；超出时按相邻工作单元合并，保留需求/验收/来源",
    )
    parser.add_argument("--agents", default="", help="可选 agents.json，自定义角色/效率/技能")
    parser.add_argument(
        "--baseline",
        default="",
        help="可选上一版 tasks.json；输出新增/删除/未变的稳定任务键差异",
    )
    parser.add_argument(
        "--actuals",
        default="",
        help="可选实际工时 JSON；按 stable_key 回填历史实际工作量，并降低估算不确定性",
    )
    parser.add_argument(
        "--approvals",
        default="",
        help="可选签核记录 JSON；记录 RG-1/QG-A/阶段门的批准、待批或拒绝状态",
    )
    parser.add_argument(
        "--calendar",
        default="",
        help="可选工作日历 JSON；把零起点人日偏移映射为项目工作日日期，不改变排期数值",
    )
    parser.add_argument(
        "--scope-map",
        default="",
        help="可选需求→写作用域 JSON；显式声明每个需求允许修改的路径，排期据此判断并行冲突",
    )
    parser.add_argument(
        "--verification-plan",
        default="",
        help="可选人工验证计划 JSON；在分解前为需求提供 method/statement/commands/probes，生成真实验证任务而不是缺口任务",
    )
    parser.add_argument(
        "--verification-map",
        default="",
        help="可选人工验证契约映射 JSON；把需求绑定到已存在的验证任务，并补充命令/探针，不创建假证据",
    )
    parser.add_argument(
        "--require-approval",
        action="store_true",
        help="签核状态不是 approved 时返回退出码 3；文档仍会生成，供 CI 区分草案与批准基线",
    )
    parser.add_argument(
        "--model-review",
        action="store_true",
        help="可选扩展：生成后调用已配置的 OpenAI 兼容模型做一次结构化复核；不改变确定性计划",
    )
    parser.add_argument(
        "--model-provider",
        default="",
        help="与 --model-review 一起使用，指定模型服务 ID；不填时使用默认服务",
    )
    parser.add_argument(
        "--settings-dir",
        default="",
        help="模型服务设置目录；默认读取 SPEC2PLAN_SETTINGS_DIR（兼容 SPECFLOW_SETTINGS_DIR）或 ~/.spec2plan",
    )
    parser.add_argument(
        "--visualize",
        action="store_true",
        help="可选扩展：额外生成 plan.html 可视化；默认不生成",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="异常时输出完整 traceback，便于开发定位；默认只输出可读错误",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    spec_path = Path(args.input)
    if not spec_path.exists():
        print(f"输入不存在：{spec_path}", file=sys.stderr)
        return 2
    if args.max_tasks < 0:
        print("--max-tasks 不能为负数。", file=sys.stderr)
        return 2

    try:
        raw, source_encoding = read_spec_file(spec_path)
    except (OSError, ValueError) as exc:
        print(f"无法读取输入：{exc}", file=sys.stderr)
        return 2

    try:
        baseline_keys = load_baseline_keys(Path(args.baseline)) if args.baseline else None
        actuals = load_actuals(Path(args.actuals)) if args.actuals else None
        approvals = load_approvals(Path(args.approvals)) if args.approvals else None
        calendar = None
        if args.calendar:
            payload = json.loads(Path(args.calendar).read_text(encoding="utf-8-sig"))
            calendar = normalize_calendar(payload)
        verification_map = (
            load_verification_map(Path(args.verification_map))
            if args.verification_map else None
        )
        verification_plan = (
            load_verification_plan(Path(args.verification_plan))
            if args.verification_plan else None
        )
        scope_map = load_scope_map(Path(args.scope_map)) if args.scope_map else None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        print(f"可选配置无效：{exc}", file=sys.stderr)
        return 2

    try:
        agents = None
        if args.agents:
            rows = json.loads(Path(args.agents).read_text(encoding="utf-8"))
            if not isinstance(rows, list):
                raise ValueError("agents.json 必须是角色数组。")
            agents = rows

        generated = generate_plan(
            raw,
            source_name=str(spec_path),
            options=GenerationOptions(
                project=args.project,
                owner=args.owner,
                approver=args.approver,
                granularity=args.granularity,
                max_tasks=args.max_tasks,
                agents=agents,
                baseline_keys=baseline_keys,
                baseline_label=str(Path(args.baseline)) if args.baseline else "",
                actuals=actuals,
                approvals=approvals,
                calendar=calendar,
                verification_map=verification_map,
                verification_map_label=str(Path(args.verification_map)) if args.verification_map else "",
                verification_plan=verification_plan,
                verification_plan_label=str(Path(args.verification_plan)) if args.verification_plan else "",
                scope_map=scope_map,
                source_encoding=source_encoding,
            ),
        )
        plan = generated.plan
        analysis = generated.analysis

        if args.model_review:
            # 模型复核是独立可选插件；CLI 核心不导入 cryptography/模型实现。
            from .plugins.model_review.review import review_plan
            from .plugins.model_review.settings import ModelSettingsStore

            settings = ModelSettingsStore(Path(args.settings_dir) if args.settings_dir else None)
            provider = settings.resolve(args.model_provider.strip() or None)
            if provider is None:
                raise ValueError(
                    "未选择模型服务；请先在网页“模型服务”中配置，或设置 LLM_BASE_URL/LLM_MODEL。"
                )
            review = review_plan(provider, raw, plan)
            plan.audit = dict(plan.audit or {})
            plan.audit["model_review"] = review
            plan.metrics["model_review_status"] = review["status"]
            plan.metrics["model_review_model"] = review["model"]
            plan.context["model_review"] = {
                "status": review["status"],
                "provider_id": review["provider_id"],
                "model": review["model"],
                "advisory": review["advisory"],
            }

        out_dir = Path(args.out) if args.out else Path("outputs") / slug(plan.project)
        paths = write_outputs(plan, out_dir, visualize=args.visualize)
    except Exception as exc:
        print(f"处理失败：{exc}", file=sys.stderr)
        if args.debug:
            traceback.print_exc()
        else:
            print("提示：加 --debug 查看完整 traceback。", file=sys.stderr)
        return 1

    print(f"项目：{plan.project}")
    print(f"规格：{plan.spec_title}（{spec_path}）")
    print(
        f"规格类型：{analysis.spec_type}；工作单元：{len(analysis.units)}；"
        f"任务：{len(plan.tasks)}"
    )
    print(f"Agent：{len(plan.agents)}；makespan：{plan.makespan:.1f} 人日")
    print(f"关键链：{' -> '.join(plan.critical_path)}（{plan.critical_length:.1f} 人日）")
    readiness = plan.readiness or {}
    print(
        f"规格就绪：{readiness.get('label', '未检查')}（{readiness.get('score', 0):.1f}/100）；"
        f"计划审计：{plan.audit.get('label', '未检查')}（{plan.audit.get('score', 0):.1f}/100）；"
        f"执行波次：{len(plan.execution_waves)}"
    )
    topology = plan.topology or {}
    if topology:
        scale = topology.get("scale", {})
        gate = topology.get("integration_gate", {})
        organization = topology.get("organization", {})
        boundary_counts = {
            status: sum(
                1
                for block in topology.get("blocks", [])
                if (block.get("contract") or {}).get("boundary_status") == status
            )
            for status in ("unified", "fragmented", "isolated")
        }
        print(
            f"编排拓扑：{scale.get('label', '—')}；组织 {organization.get('recommended_mode', '—')}；"
            f"集成门 {gate.get('status', '—')}；区块 {len(topology.get('blocks', []))}"
            f"（统一入口 {boundary_counts['unified']} / 分散 {boundary_counts['fragmented']}）；"
            f"建议并行 "
            f"{(topology.get('policies') or {}).get('gating', {}).get('recommended_parallelism', '—')}"
        )
    model_review = (plan.audit or {}).get("model_review") or {}
    if model_review:
        print(
            f"模型复核：{model_review.get('model')}；覆盖分 {model_review.get('coverage_score')}/100；"
            f"发现 {len(model_review.get('findings') or [])} 条建议"
        )
    if baseline_keys is not None:
        delta = plan.metrics.get("task_delta", {})
        print(
            f"基线差异：新增 {delta.get('added', 0)}；删除 {delta.get('removed', 0)}；"
            f"未变 {delta.get('unchanged', 0)}"
        )
    calibration = plan.context.get("calibration")
    if calibration is not None:
        print(
            f"实际工时校准：匹配 {calibration['matched_count']}；"
            f"未匹配 {calibration['unmatched_count']}；"
            f"总工作量 {calibration['total_effort_before']:.1f} → {calibration['total_effort_after']:.1f} 人日"
        )
    if approvals is not None:
        summary = plan.context.get("approval_summary", {})
        print(
            f"签核状态：{summary.get('status', 'unknown')}；"
            f"已批准 {len(summary.get('approved_gates', []))}/{len(summary.get('required_gates', []))} 个门禁"
        )
    if calendar is not None:
        print(
            f"日历映射：{plan.metrics.get('calendar_start')} → {plan.metrics.get('calendar_finish')}"
            "（工作日展示口径，不改变 makespan）"
        )
    if plan.warnings:
        print("提示：")
        for warning in plan.warnings:
            print(f"- {warning}")
    for name, path in paths.items():
        print(f"输出 {name}: {path}")
    if args.require_approval:
        summary = plan.context.get("approval_summary") or {}
        status = summary.get("status", "missing")
        if status != "approved":
            print(
                f"签核门禁未通过：当前状态 {status}；需要 RG-1、QG-A 和全部阶段门批准。",
                file=sys.stderr,
            )
            return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
