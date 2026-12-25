"""Read-only lifecycle projection. Neither template links nor membership affect scheduling."""

from __future__ import annotations

import re
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from math import fsum

from spec2plan.models import Task
from spec2plan.scheduler import _critical_chain
from .design_input import require


@dataclass(frozen=True)
class Stage:
    stage_key: str
    label: str
    order: int
    kind: str
    default_depends: tuple[str, ...]
    summary: str


LIFECYCLE_STAGES = (
    Stage("requirements_planning", "需求与规划", 1, "planning", (), "明确范围、里程碑和验收基线。"),
    Stage(
        "product_ux_design",
        "产品与体验设计",
        2,
        "design",
        ("requirements_planning",),
        "定义用户旅程、原型和交互规范。",
    ),
    Stage(
        "tech_architecture",
        "技术架构设计",
        3,
        "design",
        ("requirements_planning",),
        "确定技术选型、接口契约和数据模型。",
    ),
    Stage(
        "env_infrastructure",
        "环境与基础设施",
        4,
        "foundation",
        ("tech_architecture",),
        "准备开发和测试环境、工程底座及构建流水线。",
    ),
    Stage(
        "feature_development",
        "功能开发",
        5,
        "development",
        ("product_ux_design", "tech_architecture", "env_infrastructure"),
        "实现业务能力并验证各项交付物。",
    ),
    Stage(
        "system_integration",
        "系统集成联调",
        6,
        "integration",
        ("feature_development",),
        "打通模块间调用和外部服务交接。",
    ),
    Stage(
        "test_plan_design",
        "测试方案设计",
        7,
        "quality",
        ("requirements_planning", "tech_architecture"),
        "设计测试场景、数据、工具和通过标准。",
    ),
    Stage(
        "functional_testing",
        "功能测试",
        8,
        "testing",
        ("system_integration", "test_plan_design"),
        "验证功能行为、异常分支和端到端场景。",
    ),
    Stage(
        "security_testing",
        "安全测试",
        9,
        "testing",
        ("system_integration", "test_plan_design"),
        "验证权限边界、隐私保护和安全约束。",
    ),
    Stage(
        "defect_fixing",
        "缺陷修复",
        10,
        "stabilization",
        ("functional_testing", "security_testing"),
        "定位缺陷、修复并记录受影响范围。",
    ),
    Stage(
        "regression_testing",
        "回归测试",
        11,
        "testing",
        ("defect_fixing",),
        "复测修复结果，确认既有功能未受损。",
    ),
    Stage(
        "quality_release_review",
        "质量报告与发布评审",
        12,
        "gate",
        ("regression_testing",),
        "汇总质量证据，评审剩余风险和发布条件。",
    ),
    Stage(
        "project_acceptance",
        "项目整体验收",
        13,
        "acceptance",
        ("quality_release_review",),
        "依据项目验收基线核对整体交付，并记录签收结论。",
    ),
    Stage(
        "deployment_release",
        "部署发布",
        14,
        "release",
        ("project_acceptance",),
        "执行部署、灰度和上线检查，准备回滚。",
    ),
    Stage(
        "operations_monitoring",
        "上线运维",
        15,
        "operations",
        ("deployment_release",),
        "监控服务、响应告警并复盘运行情况。",
    ),
)
_BY_KEY = {s.stage_key: s for s in LIFECYCLE_STAGES}

# Prefer explicit responsibilities to role defaults. A developer's verification method
# can mention a test without making the implementation a separate testing task.
_RULES = (
    (
        "operations_monitoring",
        r"运维|监控|值守|告警|复盘|\b(?:operations|ops|monitoring|on call|alerting|postmortem)\b",
    ),
    (
        "quality_release_review",
        r"质量报告|(?:发布|上线|准出)评审|quality report|release review|go live review|exit review",
    ),
    (
        "deployment_release",
        r"部署|上线|灰度|打包发布|回滚脚本|deploy|rollout|canary|go live|rollback script|^(?:发布|release)$",
    ),
    (
        "project_acceptance",
        r"整体验收|项目验收|终验|验收签收|用户验收|\buat\b|(?:project|final|user) acceptance|sign off",
    ),
    ("regression_testing", r"回归测试|全量回归|回归验证|regression"),
    (
        "defect_fixing",
        r"缺陷修复|修复(?:缺陷|问题|漏洞|bug)|bug\s*修复|问题收敛|(?:bug|defect) ?fix|fix(?:ing)? (?:bugs?|defects?)",
    ),
    ("security_testing", r"渗透测试|漏洞扫描|penetration test|vulnerability scan"),
    (
        "test_plan_design",
        r"测试(?:方案|计划|设计|策略|框架)|用例设计|设计测试用例|test (?:plan|design|strategy|framework|case design)",
    ),
    (
        "functional_testing",
        r"功能测试|功能验证|端到端验证|集成测试|集成验证|(?:functional|end to end|integration|e2e) (?:test|verification|validation)",
    ),
    (
        "system_integration",
        r"联调|系统集成|端到端打通|外部服务(?:对接|适配)|system integration|integrate|^integration$|service adapter",
    ),
    (
        "env_infrastructure",
        r"环境(?:搭建|准备|配置|初始化)|搭建.{0,6}环境|基础设施|脚手架|工程骨架|存储底座初始化|流水线|ci[/ ]cd|infrastructure|environment|scaffold",
    ),
    (
        "tech_architecture",
        r"架构|接口契约|数据模型设计|技术选型|architecture|api contract|data model design|technology selection",
    ),
    (
        "product_ux_design",
        r"产品设计|原型|交互设计|视觉设计|体验设计|\bux\b|prototype|(?:ui|product|interaction|visual) design|^(?:产品|product)$",
    ),
    (
        "requirements_planning",
        r"需求澄清|需求分析|^需求$|规划|范围基线|requirements?|planning|scope baseline",
    ),
)
_SECURITY = (
    r"安全|隐私|权限|越权|合规|数据最小化|security|privacy|compliance|permission|data minimization"
)
_TEST = r"测试|验证|验收|校验安全|\b(?:test|tests|testing|qa|verification|validation|acceptance|verify|validate)\b"


_FOUNDATION = re.compile(
    r"托管|脚手架|工程骨架|基础设施|环境(?:搭建|配置|准备|初始化|基线)|(?:搭建|准备|配置|初始化).{0,6}环境|"
    r"(?:测试|验收).{0,4}设备|存储.{0,5}基线|构建配置|部署准备|"
    r"hosting|scaffold|infrastructure|environment (?:setup|preparation)|storage baseline"
)
_RELEASE = re.compile(
    r"最终发布|发布门禁|上线门禁|正式上线|灰度|打包发布|执行生产发布|部署到生产|"
    r"final release|go live|rollout|deploy to production"
)
CLOSING = {
    "functional_testing",
    "security_testing",
    "regression_testing",
    "quality_release_review",
    "project_acceptance",
}


def classify_task_stage(
    task, *, predecessors=None, successors=None, context=None
) -> tuple[str, str]:
    def norm(text):
        return re.sub(r"[-_]+", " ", (text or "").casefold()).strip()

    phase, kind, title = (norm(task.get(k)) for k in ("task_phase", "task_type", "task_name"))
    roles = {
        (task.get(k) or "").casefold().replace("_", "-") for k in ("owner_role", "suggested_agent")
    }
    primary = " ".join((phase, kind, title))
    evidence = norm(
        " ".join(
            [
                task.get("task_description") or "",
                *(task.get("deliverables") or []),
                task.get("verification_method") or "",
            ]
        )
    )
    if predecessors is not None:
        # Accept task records for individual calls, or IDs with the shared graph context.
        context = context or {}
        prior = set()
        for parent in predecessors:
            if isinstance(parent, dict):
                prior.add(parent.get("stage_key") or classify_task_stage(parent)[0])
            else:
                prior.add(context.get("stages", {}).get(parent, parent))
        planning = {"requirements_planning", "tech_architecture", "product_ux_design"}
        early = prior <= planning | {"env_infrastructure", "feature_development"}
        setup = (
            _FOUNDATION.search(title)
            or (
                not re.search(r"实现|开发|上线|发布|灰度|打包", title)
                and _FOUNDATION.search(norm(task.get("task_description")))
            )
            or (
                roles & {"release-manager", "devops"}
                and re.search(r"配置|基线|准备|初始化|setup", title)
            )
        )
        if early and setup and not _RELEASE.search(title):
            basis = "仅依赖前期规划或设计" if prior else "无前置依赖"
            if prior - planning:
                basis = "依赖开发或基础设施产物，任务负责环境准备"
            if successors:
                basis += f"，为 {len(successors)} 项后续任务提供基线"
            return "env_infrastructure", f"{basis}，结合依赖上下文归入环境与基础设施"
        if re.search(r"质量评审|质量报告|发布评审|上线评审|release review", title):
            return "quality_release_review", "任务负责质量或发布评审"
        if _RELEASE.search(title) or (
            prior & CLOSING and re.search(r"打包|发布|部署|上线|packag|release|deploy", title)
        ):
            return "deployment_release", (
                "依赖测试、质量评审或验收，执行部署发布"
                if prior & CLOSING
                else "任务明确执行最终发布门禁"
            )
    implementation = re.search(r"实现|开发|implementation|development|coding", primary)
    # Building a test environment is infrastructure work, even when the title contains “测试”.
    testing = re.search(_TEST, re.sub(r"测试环境|test(?:ing)? environment", "", primary))
    testing = testing or roles & {"test-engineer", "qa"}
    security = roles & {"security-engineer", "security"}
    for stage in LIFECYCLE_STAGES:
        if any(
            value in (stage.label, stage.stage_key.replace("_", " ")) for value in (phase, kind)
        ):
            if stage.stage_key == "functional_testing" and (
                security or re.search(_SECURITY, primary)
            ):
                return "security_testing", "功能验证涉及安全职责"
            return stage.stage_key, "明确指定阶段：" + stage.label

    for key, pattern in _RULES:
        if key == "security_testing":
            if security and testing:
                return "security_testing", "命中安全角色与验证语义"
            if (testing and re.search(_SECURITY, primary + " " + evidence)) or (
                not implementation and re.search(_SECURITY, evidence) and re.search(_TEST, evidence)
            ):
                return "security_testing", "验证内容涉及安全、权限或隐私"
        if key == "functional_testing" and testing:
            return key, "命中测试或验收职责"
        if any(re.search(pattern, value) for value in (phase, kind, title)):
            return key, "阶段、类型或标题指向" + _BY_KEY[key].label
        if not implementation and re.search(pattern, evidence):
            return key, "描述、交付物或验证方法指向" + _BY_KEY[key].label

    for role, key in (
        ("ops", "operations_monitoring"),
        ("release-manager", "deployment_release"),
        ("devops", "deployment_release"),
        ("architect", "tech_architecture"),
        ("ux", "product_ux_design"),
        ("pm", "requirements_planning"),
    ):
        if role in roles:
            return key, f"角色 {role} 对应{_BY_KEY[key].label}"
    return (
        "feature_development",
        "命中业务实现或开发职责" if implementation else "默认归入功能开发阶段",
    )


def _order(ids, pairs):
    # Preserve insertion order for stable tie breaking across processes.
    predecessors = {key: [] for key in ids}
    require(len(predecessors) == len(ids), "融合图节点重复")
    seen = set()
    for a, b in pairs:
        require(a in predecessors and b in predecessors, f"融合图悬空依赖 {a} → {b}")
        require(a != b, f"融合图自环 {a}")
        require((a, b) not in seen, f"融合图重复边 {a} → {b}")
        seen.add((a, b))
        predecessors[b].append(a)
    try:
        return list(TopologicalSorter(predecessors).static_order())
    except CycleError as exc:
        raise ValueError("融合图依赖环 " + " → ".join(exc.args[1])) from exc


def _critical_ids(schedule, pairs):
    if not schedule:
        return set()
    if "critical_path" in schedule:
        return set(schedule["critical_path"])
    # Formal Schedule stores slots, with critical_path outside the schedule contract.
    # Use the same pinned durations, ordering and tie breaking as graph_schedule.
    if not schedule.get("assignments"):
        return set()
    durations = {a["task_id"]: round(a["finish"] - a["start"], 8) for a in schedule["assignments"]}
    pred = {tid: [] for tid in schedule["order"]}
    for a, b in pairs:
        pred[b].append(a)
    work = [
        Task(
            id=k, title=k, description="", workstream="", role="", effort=durations[k], depends_on=v
        )
        for k, v in pred.items()
    ]
    return set(_critical_chain(work, durations)[0])


def map_task_stages(tasks, pairs, order):
    pred = {tid: [] for tid in tasks}
    succ = {tid: [] for tid in tasks}
    for a, b in pairs:
        pred[b].append(a)
        succ[a].append(b)
    context = dict(tasks=tasks, predecessors=pred, successors=succ, stages={})
    mapped = {}
    for tid in order:
        mapped[tid] = classify_task_stage(
            tasks[tid], predecessors=pred[tid], successors=succ[tid], context=context
        )
        context["stages"][tid] = mapped[tid][0]
    return mapped


def build_stage_flow(graph, schedule=None, *, contextual=True) -> dict:
    """Build an acyclic display graph without modifying the business graph or schedule."""
    tasks = {t["task_id"]: t for t in graph["tasks"]}
    require(len(tasks) == len(graph["tasks"]), "业务任务编号重复")
    pairs = {}
    for index, e in enumerate(graph["dependencies"]):
        pair = e["source_task_id"], e["target_task_id"]
        pairs.setdefault(pair, []).append(index)
    order = _order(list(tasks), pairs)
    critical = _critical_ids(schedule, pairs)
    mapped = (
        map_task_stages(tasks, pairs, order)
        if contextual
        else {tid: classify_task_stage(tasks[tid]) for tid in order}
    )
    stages, nodes, edges, back, warnings = [], [], [], [], []
    for s in LIFECYCLE_STAGES:
        key = s.stage_key
        sid = "STAGE:" + key
        ids = [tid for tid in order if mapped[tid][0] == key]
        effort = fsum(tasks[t]["estimated_effort_person_days"] for t in ids)
        status = "covered" if ids else "template_only"
        note = (
            f"包含 {len(ids)} 项规格任务，合计 {effort:g} 人日"
            if ids
            else "标准研发阶段占位（当前规格未声明此阶段任务，不计入工期）"
        )
        stages.append(
            dict(
                stage_key=key,
                label=s.label,
                order=s.order,
                kind=s.kind,
                summary=s.summary,
                depends_on=list(s.default_depends),
                status=status,
                task_ids=ids,
                task_count=len(ids),
                total_effort_person_days=effort,
                is_critical=not critical.isdisjoint(ids),
                summary_note=note,
            )
        )
        nodes.append(
            dict(
                id=sid,
                node_type="stage",
                stage_key=key,
                label=s.label,
                order=s.order,
                status=status,
                task_count=len(ids),
                effort_person_days=effort,
            )
        )
        for parent in s.default_depends:
            require(_BY_KEY[parent].order < s.order, "阶段模板依赖必须前向")
            edges.append(dict(source="STAGE:" + parent, target=sid, edge_type="stage_template"))
        for tid in ids:
            edges.append(dict(source=sid, target="TASK:" + tid, edge_type="stage_contains"))
    for tid in order:
        t = tasks[tid]
        key, reason = mapped[tid]
        nodes.append(
            dict(
                id="TASK:" + tid,
                node_type="task",
                task_id=tid,
                stage_key=key,
                label=t["task_name"],
                priority=t["priority"],
                owner_role=t["owner_role"],
                suggested_agent=t["suggested_agent"],
                effort_person_days=t["estimated_effort_person_days"],
                mapping_reason=reason,
            )
        )
    for (a, b), indices in pairs.items():
        src, dst = (_BY_KEY[mapped[t][0]] for t in (a, b))
        e = graph["dependencies"][indices[0]]
        link = dict(
            source="TASK:" + a,
            target="TASK:" + b,
            dependency_indices=indices,
            reason=e.get("dependency_reason", "")[:240],
            deliverable=e.get("predecessor_deliverable", "")[:240],
        )
        if src.order > dst.order:
            back.append(dict(**link, edge_type="business_back_edge"))
            warnings.append(
                f"{a}（{src.label}）→ {b}（{dst.label}）为逆向跨阶段依赖，仅在任务执行 DAG 中保留。"
            )
        else:
            edges.append(
                dict(
                    **link, edge_type="business_internal" if src == dst else "business_cross_stage"
                )
            )
    topology = _order([n["id"] for n in nodes], ((e["source"], e["target"]) for e in edges))
    covered = sum(bool(s["task_ids"]) for s in stages)
    return dict(
        schema_version="1.0.0",
        stages=stages,
        nodes=nodes,
        edges=edges,
        cross_stage_back_edges=back,
        warnings=warnings,
        topological_order=topology,
        coverage_summary=dict(
            total_stages=len(stages),
            covered_stages=covered,
            template_only_stages=len(stages) - covered,
            mapped_tasks=len(tasks),
            total_effort_person_days=fsum(
                t["estimated_effort_person_days"] for t in tasks.values()
            ),
        ),
    )
