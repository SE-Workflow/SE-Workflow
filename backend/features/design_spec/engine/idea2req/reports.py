import json
import os
import re
from collections import Counter
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

from .config import Settings
from .discussion import is_objection
from .evaluation import check_run_solution, issue_groups, required_reviewers
from .human import LOCAL_TIME
from .loop_budget import budget
from .planning import mapping_batches, run_mapping_requests
from .schemas import FlowState, FunctionalRequirement, IssueReviewResult, Model, RequirementsSpec, SolutionProposal, Stage, TraceabilityMatrix

SECTION_NAMES = {
    "goals": "建设目标", "scope_in": "建设范围", "scope_out": "范围外",
    "core_functions": "核心功能", "architecture": "系统架构", "process": "业务流程",
    "technology": "技术选型", "implementation": "实施步骤", "dependencies": "外部依赖",
    "cost_estimate": "成本与资源估算", "risks": "风险与应对", "advantages": "优点",
    "disadvantages": "缺点", "acceptance": "验收标准",
}
SPEC_STATUS = {"pending_validation": "待语义复核", "draft": "待人工审批", "invalid": "校验未通过",
               "rejected": "人工退回", "frozen": "已冻结"}


def json_text(value) -> str:
    if isinstance(value, Model):
        return value.model_dump_json(indent=2)
    return json.dumps(value, ensure_ascii=False, indent=2)


def local_time(value: datetime | str) -> str:
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    return value.astimezone(LOCAL_TIME).isoformat(timespec="seconds")


def bullets(values) -> str:
    return "\n".join(f"- {item}" for item in values) if values else "暂无记录。"


def table(headers, rows) -> str:
    def line(values) -> str:
        escaped = [str(value).replace("|", r"\|").replace("\r", "").replace("\n", "<br>")
                   for value in values]
        return "| " + " | ".join(escaped) + " |"

    return "\n".join([line(headers), line(["---"] * len(headers)), *(line(row) for row in rows)])


def block_fields(values) -> str:
    return "\n\n".join(f"**{label}**\n\n{bullets(value) if isinstance(value, list) else value}"
                       for label, value in values)


def _cell(value):
    if isinstance(value, list):
        return "、".join(map(str, value)) or "—"
    return value


def _rows(headers, rows):
    return table(headers, ([_cell(v) for v in row] for row in rows))


def document_table(spec):
    return table(["来源编号", "文档", "位置", "分段", "SHA-256"], [
        (row.source_id, row.filename, row.location, row.part, row.sha256) for row in spec.document_sources])


def srs_v2_markdown(spec):
    overview = spec.overview
    parts = ["# 软件需求规格说明书", "## 1. 元数据",
             _rows(["项目", "版本", "方案", "状态", "模式", "审批编号", "内容指纹"],
                   [(overview.product_name, f"SRS-{spec.version:03} · v2", f"SP-{spec.proposal_version:03}",
                     SPEC_STATUS[spec.status], spec.run_mode, spec.approval_id or "待确认", spec.validation_digest or "待校验")]),
             "## 2. 目标与范围", _rows(["项目属性", "内容"], [
                 ("负责人", overview.owners), ("用户", overview.target_users), ("目标", spec.background.goals),
                 ("背景", spec.background.context), ("痛点", spec.background.pain_points),
                 ("场景", spec.background.scenarios), ("价值", overview.core_value),
                 ("范围内", overview.scope_in), ("范围外", overview.scope_out),
                 ("成功标准", spec.background.success_criteria)])]
    for kind, title in [("FR", "3. 功能需求"), ("NFR", "4. 非功能需求")]:
        parts.append("## " + title)
        for entry in spec.requirements:
            d = entry.details
            if d.kind != kind:
                continue
            rows = [("类型", kind), ("名称", d.name), ("描述", d.description), ("优先级", d.priority),
                    ("状态", SPEC_STATUS[entry.status]), ("版本", entry.version), ("来源", d.source_ids),
                    ("方案章节", d.solution_sections), ("关联决策", entry.decision_ids or "not_applicable · 直接来自原文"),
                    ("前置条件", d.preconditions), ("正常流程", d.normal_flow), ("异常处理", d.error_handling)]
            if kind == "FR":
                rows.extend([("模块", d.module), ("输入", d.inputs), ("输出", d.outputs),
                             ("业务规则", d.business_rules), ("边界", d.boundaries)])
            else:
                rows.append(("类别", d.category))
            parts.extend(["### " + entry.requirement_id, _rows(["字段", "内容"], rows)])
    parts.extend(["## 5. 验收与验证",
                  _rows(["需求", "验收编号", "验收条件", "验证方法", "探针", "所需证据"],
                        [(r.requirement_id, t.test_id, t.criterion, r.verification_method, r.probe, r.evidence_required)
                         for r in spec.requirements for t in r.tests]),
                  "## 6. 业务规则与约束",
                  _rows(["类别", "内容"], [("规则", spec.business_rules), ("数据", spec.data_requirements),
                                       ("外部接口", spec.external_interfaces), ("约束", spec.constraints),
                                       ("假设", spec.assumptions), ("校验问题", spec.validation_errors)]),
                  "## 7. 风险与未决项",
                  _rows(["类别", "内容", "处理"], [("风险", r.description, r.mitigation) for r in spec.risks]
                        + [(i.issue_id, i.summary, i.decision_owner) for i in spec.open_issues]),
                  "## 8. 来源与追溯",
                  _rows(["来源", "事实", "原文"], [(k, v.value, v.quote) for k, v in sorted(spec.confirmed_sources.items())]),
                  _rows(["需求", "议题", "决策", "评审", "验收"],
                        [(r.requirement_id, r.agenda_ids, r.decision_ids, r.review_ids, r.test_ids)
                         for r in spec.traceability.rows])])
    if spec.document_sources:
        parts.extend(["### 文档引用位置", document_table(spec)])
    return "\n\n".join(parts)


DESIGN_TITLES = ("元数据", "目标与范围", "架构总览", "模块契约", "接口契约", "数据模型", "关键流程与业务规则",
                 "非功能要求", "安全与权限", "失败、恢复与回滚", "测试与验证计划", "设计决策记录",
                 "风险、假设与未决项", "需求-设计-验证追溯", "已有项目基线与影响", "交接清单")


def design_v2_markdown(d, mode):
    def fields(*pairs):
        return _rows(["字段", "内容"], pairs)

    def contracts(headers, entries):
        return _rows(headers, [list(entry.model_dump().values()) for entry in entries])

    def applicability(kind):
        return "\n".join(f"\n{m.design_id} · not_applicable · {' '.join(reason.splitlines())}\n"
                         for m in d.modules if (reason := getattr(m, kind)))

    impact = d.project_impact
    sections = [
        fields(("格式", "v2"), ("模式", mode), ("设计", f"SDD-{d.version:03}"),
               ("冻结需求", f"SRS-{d.requirements_version:03}"), ("需求指纹", d.requirements_digest)),
        fields(("目标", d.goals), ("范围内", d.scope_in), ("范围外", d.scope_out)),
        fields(("架构", d.architecture), ("技术", d.technology), ("约束", d.implementation_constraints)),
        _rows(["模块", "标识", "名称", "职责", "依赖", "需求", "接口", "数据", "验收", "风险", "证据"],
              [(m.design_id, m.key, m.name, m.responsibility, m.depends_on, m.requirement_ids, m.interface_ids,
                m.data_ids, m.acceptance_ids, m.risks, m.evidence_refs) for m in d.modules]),
        contracts(["类型", "名称", "请求", "响应", "错误", "鉴权", "版本", "幂等性", "说明", "接口", "模块"],
                  d.interfaces) + applicability("interface_na_reason"),
        contracts(["实体", "字段", "约束", "关系", "持久化", "迁移", "编号", "需求"],
                  d.data_models) + applicability("data_na_reason"),
        fields(("流程", d.sections["process"]), ("业务规则", d.sections["logic"])),
        contracts(["编号", "类别", "目标", "测量", "验证方法", "优先级", "需求"], d.nonfunctional),
        fields(("安全与权限", d.sections["security"])),
        fields(("异常与恢复", d.sections["errors"])),
        fields(("测试策略", d.sections["testing"])) + "\n\n" +
        contracts(["测试", "需求", "验收", "类型", "说明", "探针", "预期结果", "所需证据", "阶段"], d.verification_plan),
        contracts(["决策", "标题", "背景", "选项", "结论", "理由", "影响", "状态", "需求"], d.decisions),
        contracts(["编号", "类别", "描述", "等级", "负责人", "状态", "需求", "缓解措施", "处理结果"], d.concerns)
        + "\n\n" + _rows(["需求", "冲突", "建议"], [(c.requirement_ids, c.conflict, c.suggestion)
                                                   for c in d.change_requests]),
        _rows(["需求", "模块", "验收", "验证", "豁免依据"],
              [(p.requirement_id, d.traceability[p.requirement_id], p.acceptance_id, p.test_id,
                d.exemptions.get(p.requirement_id, "—")) for p in d.verification_plan]),
        fields(("适用性", impact.status), ("理由", impact.reason), ("基线", impact.baseline), ("影响", impact.impact)),
        fields(("交接前核对", d.handoff_checklist)),
    ]
    chapters = [f"## {i}. {title}\n\n{body}" for i, (title, body) in
                enumerate(zip(DESIGN_TITLES, sections, strict=True), 1)]
    return "\n\n".join([f"# 软件设计规格 SDD-{d.version:03}", *chapters])


def srs_markdown(spec: RequirementsSpec, history: list[RequirementsSpec]) -> str:
    if getattr(spec, "schema_version", 1) == 2:
        return srs_v2_markdown(spec)
    mode = "模拟模型" if spec.run_mode == "mock" else "模型服务"
    parts = [f"# {spec.overview.product_name} · 软件需求规格说明书",
             f"版本 SRS-{spec.version:03} · 建设方案 SP-{spec.proposal_version:03} · "
             f"**{SPEC_STATUS[spec.status]}** · {mode}",
             "## 1. 产品概述",
             block_fields([("负责人", spec.overview.owners), ("目标用户", spec.overview.target_users),
                           ("核心价值", spec.overview.core_value), ("范围内", spec.overview.scope_in),
                           ("范围外", spec.overview.scope_out)]),
             "## 2. 需求背景",
             block_fields([("项目背景", spec.background.context), ("用户痛点", spec.background.pain_points),
                           ("目标场景", spec.background.scenarios), ("项目目标", spec.background.goals),
                           ("成功标准", spec.background.success_criteria)]),
             "## 3. 功能需求"]
    if spec.validation_errors:
        parts[2:2] = ["## 草案校验记录", bullets(spec.validation_errors)]
    if spec.approval_id:
        parts.insert(2, f"审批 {spec.approval_id} · 内容指纹 {spec.validation_digest or '旧版记录'}")
    if spec.workflow_profile == "core":
        parts[-1:-1] = ["## 系统规则与外部边界", block_fields([
            ("业务规则", spec.business_rules), ("数据需求", spec.data_requirements),
            ("外部接口需求", spec.external_interfaces),
        ])]
    for item in spec.requirements:
        req = item.details
        if not isinstance(req, FunctionalRequirement):
            continue
        parts += [
            f"### {req.module} · {item.requirement_id} {req.name}",
            req.description,
            block_fields([("前置条件", req.preconditions), ("输入", req.inputs), ("输出", req.outputs),
                          ("正常流程", req.normal_flow), ("业务规则", req.business_rules),
                          ("异常处理", req.error_handling), ("边界条件", req.boundaries),
                          ("优先级", req.priority), ("来源编号", ", ".join(req.source_ids) or "待确认"),
                          ("验收用例", ", ".join(test.test_id for test in item.tests))]),
        ]
    parts += ["## 4. 非功能需求", table(
        ["需求", "类别", "优先级", "要求", "来源", "验收用例"],
        [(f"{item.requirement_id} {item.details.name}", item.details.category, item.details.priority,
          item.details.description, ", ".join(item.details.source_ids), ", ".join(t.test_id for t in item.tests))
         for item in spec.requirements if item.details.kind == "NFR"],
    )]
    if spec.workflow_profile == "core":
        for item in spec.requirements:
            req = item.details
            if req.kind == "NFR":
                parts += [f"### {item.requirement_id} {req.name}", block_fields([
                    ("前置条件", req.preconditions), ("正常行为", req.normal_flow), ("异常行为", req.error_handling),
                ])]
    if spec.interaction:
        parts += ["## 5. 界面原型与交互说明", block_fields([
        ("页面结构", spec.interaction.structure), ("操作流程", spec.interaction.operation_flow),
        ("交互逻辑", spec.interaction.logic), ("正常状态", spec.interaction.normal_state),
        ("加载状态", spec.interaction.loading_state), ("异常状态", spec.interaction.error_state),
        ("关键操作", spec.interaction.key_operations),
        ])]
    if spec.technical:
        parts += ["## 6. 技术实现方案", block_fields([
        ("系统架构", spec.technical.architecture), ("技术栈", spec.technical.stack),
        ("模块划分", spec.technical.modules), ("数据流转", spec.technical.data_flow),
        ("关键逻辑", spec.technical.key_logic), ("外部依赖", spec.technical.dependencies),
        ])]
    parts += ["## 7. 验收标准", table(
        ["需求编号", "用例编号", "通过条件"],
        [(item.requirement_id, test.test_id, test.criterion) for item in spec.requirements for test in item.tests],
    ), "## 8. 版本历史"]
    version_rows = []
    for previous in history:
        if previous.version > spec.version:
            break
        approval = next((decision.actor for decision in previous.human_decisions
                         if decision.decision_id == previous.approval_id), "待审批")
        version_rows.append((f"SRS-{previous.version:03}", local_time(previous.authored_on)[:10], previous.authored_by,
                             f"依据 SP-{previous.proposal_version:03} 生成 · {SPEC_STATUS[previous.status]}", approval))
    parts += [
        table(["版本", "日期（UTC+08:00）", "修订人", "修订", "审批人员"], version_rows),
        "## 9. 约束、假设与未决事项",
        block_fields([("约束", spec.constraints), ("假设", spec.assumptions)]),
        "### 风险与应对",
        table(["风险", "应对"], [(risk.description, risk.mitigation) for risk in spec.risks]),
        "### 未决事项",
        table(["编号", "说明", "决策人", "状态", "阻断交接"],
              [(item.issue_id, item.summary, item.decision_owner, item.status, "是" if item.critical else "否")
               for item in spec.open_issues]),
        "### 会议与评审异议",
        table(["编号", "发言者", "摘要", "状态"],
              [(item.source_id, item.speaker, item.summary, item.status) for item in spec.dissent]),
        "### 人工决策",
        table(["编号", "操作", "对象", "操作者", "说明"],
              [(item.decision_id, item.action, item.target, item.actor, item.note) for item in spec.human_decisions]),
    ]
    if spec.confirmed_sources:
        parts += ["### 用户原文来源", table(["来源编号", "确认事实", "原文"],
                  [(key, fact.value, fact.quote) for key, fact in spec.confirmed_sources.items()])]
    if spec.document_sources:
        parts.extend(["### 文档引用位置", document_table(spec)])
    if spec.workflow_profile == "core":
        parts.append(matrix_markdown(spec.traceability).replace("# 需求追溯矩阵", "## 需求追溯矩阵", 1))
    return "\n\n".join(parts)


def matrix_markdown(matrix: TraceabilityMatrix) -> str:
    parts = [
        "# 需求追溯矩阵", f"需求版本 SRS-{matrix.spec_version:03} · 有效需求行 {matrix.coverage:.1%}",
        "## 从需求查来源", table(
            ["需求", "想法", "原文来源", "议题", "决策", "人工裁决", "方案", "章节", "评审汇总", "评审", "验收"],
            [(row.requirement_id, row.idea_id, ", ".join(row.input_source_ids), ", ".join(row.agenda_ids), ", ".join(row.decision_ids),
              ", ".join(row.human_decision_ids), row.proposal_id, ", ".join(row.section_ids), row.scorecard_id,
              ", ".join(row.review_ids), ", ".join(row.test_ids)) for row in matrix.rows]),
        "## 从来源查需求", table(
            ["来源", "需求编号"], [(key, ", ".join(items)) for key, items in sorted(matrix.reverse.items())]),
        "## 从评审查整改", table(
            ["原评审", "原方案", "整改方案", "章节", "变更"],
            [(item.review_id, f"SP-{item.prior_version:03}", item.addressed_in,
              ", ".join(item.section_ids), item.change) for item in matrix.remediations]),
    ]
    if matrix.errors:
        parts += ["## 待修复的追溯缺口", bullets(matrix.errors)]
    return "\n\n".join(parts)


def proposal_markdown(proposal: SolutionProposal) -> str:
    parts = [f"# 建设方案 {proposal.proposal_id}", proposal.revision_reason,
             "## 推荐理由 · recommendation_reason", f"推荐 {proposal.recommended_option_id} · {proposal.recommendation_reason}"]
    if proposal.project_context:
        labels = {"title": "项目名称", "background": "项目背景", "target_users": "目标用户",
                  "scenarios": "应用场景", "ruling": "人工裁决"}
        parts[2:2] = ["## 项目概述", block_fields([(labels.get(key, key), value)
                                                   for key, value in proposal.project_context.items() if value])]
    if proposal.comparison:
        parts += ["## 备选比较 · comparison", bullets(proposal.comparison)]
    if proposal.alternative_reason:
        parts += ["## 备选生成原因", proposal.alternative_reason]
    if proposal.required_specialists:
        parts += ["## 所需专项评审", table(["角色", "依据"], proposal.required_specialists.items())]
    if proposal.validation_errors:
        parts += ["## 映射校验反馈", bullets(proposal.validation_errors)]
    for option in proposal.options:
        parts.append(f"## {option.option_id} · {option.name}")
        for field, value in option.model_dump(exclude={"option_id", "name"}).items():
            parts.append(f"### {SECTION_NAMES[field]} · {option.option_id}.{field}")
            if field == "cost_estimate":
                parts.append(block_fields([("资源", value["resources"]), ("估算依据", value["basis"]),
                                           ("估算假设", value["assumptions"])]))
            elif field == "risks":
                parts.append(table(["风险", "应对"], [(r["description"], r["mitigation"]) for r in value]))
            else:
                parts.append(bullets(value) if isinstance(value, list) else value)
    parts += [
        "## 共识映射",
        table(["决策", "方案章节", "落实点"],
              [(item.decision_id, item.section_id, item.implementation) for item in proposal.decision_links]),
        "## 未决事项处理建议",
        table(["编号", "章节", "建议", "影响", "风险", "决策人", "状态"],
              [(item.issue_id, item.section_id, item.treatment, item.impact, item.risk, item.decision_owner, item.status)
               for item in proposal.issue_plans]),
        "## 整改响应",
        table(["评审编号", "修改章节", "变更"],
              [(item.review_id, ", ".join(item.section_ids), item.change) for item in proposal.review_responses]),
    ]
    if proposal.source_links:
        parts += ["## 原文映射", table(["来源", "方案章节", "章节原文"],
                  [(item.source_id, item.section_id, item.implementation) for item in proposal.source_links])]
    return "\n\n".join(parts)


def scorecard_markdown(card) -> str:
    if card.weighted_score is None:
        return "\n\n".join([
            f"# {card.scorecard_id} · SP-{card.proposal_version:03} 独立评审",
            f"**{card.verdict or ('通过' if card.passed else '待整改')}** · {card.summary}",
            "## 角色和复核范围",
            table(["评审", "角色", "结论", "复核章节", "沿用未受影响的评审"],
                  [(review.review_id, review.reviewer, review.verdict, ", ".join(review.reviewed_sections),
                    f"SP-{review.reused_from_version:03}" if review.reused_from_version else "—")
                   for review in card.reviews if isinstance(review, IssueReviewResult)]),
            "## 评审问题",
            table(["编号", "评审角色", "等级", "状态", "版本", "位置", "问题", "建议", "依据", "关联决定"],
                  [(issue.issue_id, "、".join(roles), issue.severity, issue.status, issue.target_version or card.proposal_version,
                    issue.target_section, issue.description,
                    issue.suggested_fix, " / ".join(entry.quote for entry in issue.evidence),
                    "、".join(issue.related_decisions))
                   for issue, roles, _ in issue_groups(card.reviews)]),
        ])
    return "\n\n".join([
        f"# {card.scorecard_id} · SP-{card.proposal_version:03} 独立评审",
        f"**{'通过' if card.passed else '退回'}** · 加权 {card.weighted_score:.2f} ／ 门槛 {card.threshold:.2f}"
        f" · 总体评分极差 {card.spread} ／ 上限 {card.max_spread}",
        card.summary,
        *(["## 门禁原因", bullets(card.reasons)] if card.reasons else []),
        "## 独立评分",
        table(["编号", "评审者", "维度", "权重", "单项分", "总体分", "阻断", "理由", "方案依据", "建议"], [
            (r.review_id, r.reviewer, r.dimension, f"{r.weight:.0%}", r.score, r.overall_score,
             "是" if r.blocker else "否", r.rationale,
             " / ".join(f"{e.section_id} “{e.quote}”" for e in r.evidence), r.improvement_suggestion)
            for r in card.reviews]),
        "## 整改清单",
        table(["编号", "评审编号", "整改事项", "阻断"],
              [(r.remediation_id, r.review_id, r.action, "是" if r.blocker else "否") for r in card.remediation]),
    ])


def decision_rows(meeting) -> list[dict]:
    conclusions = {row.agenda_id: row for row in meeting.consensus}
    turns = {}
    for message in meeting.transcript:
        turns.setdefault(message.agenda_item, []).append(message)
    return [{
        "agenda_id": item.agenda_id, "question": item.question, "reopens": item.reopens,
        "status": "reopened" if (item.reopens and item.status in {"open", "in_progress"}) or
                  (entry and entry.status == "superseded") else
                  {"consensus": "agreed", "human": "ruled", "deferred": "deferred",
                   "vote": "ruled", "chair": "ruled"}.get(item.status, "open"),
        "decision_id": entry.decision_id if entry else None,
        "conclusion": entry.decision if entry else None, "basis": entry.basis if entry else [],
        "rationale": entry.rationale if entry else None, "source_ids": item.source_ids,
        "open_issue_ids": [issue.issue_id for issue in meeting.open_issues if issue.agenda_id == item.agenda_id],
        "candidates": list(dict.fromkeys(turn.claim for turn in turns.get(item.agenda_id, [])
                                         if turn.phase in {"propose", "revise"})),
        "positions": [{"utterance_id": turn.utterance_id, "role": turn.role, "round": turn.round,
                       "position": turn.position, "claim": turn.claim, "rationale": turn.rationale}
                      for turn in turns.get(item.agenda_id, []) if turn.position],
        "dissent": [turn.utterance_id for turn in turns.get(item.agenda_id, []) if is_objection(turn)],
    } for item in meeting.agenda if (entry := conclusions.get(item.agenda_id)) or item.status != "superseded"]


def design_markdown(design, *, mode: str) -> str:
    if getattr(design, "schema_version", 1) == 2:
        return design_v2_markdown(design, mode)
    labels = {"process": "核心业务流程", "data": "数据模型与存储", "api": "API 与接口",
              "logic": "核心逻辑与状态", "ui": "页面与交互", "errors": "异常处理",
              "security": "权限与安全", "testing": "测试与验收", "deployment": "部署与运行"}
    parts = [f"# 软件设计规格 SDD-{design.version:03}",
             f"依据需求 SRS-{design.requirements_version:03} · {'Mock' if mode == 'mock' else '模型服务'}",
             "## 目标与实现约束", bullets(design.goals), bullets(design.implementation_constraints),
             "## 系统架构与技术选型", design.architecture, bullets(design.technology), "## 模块划分"]
    for module in design.modules:
        parts += [f"### {module.design_id} {module.name}", block_fields([
            ("职责", module.responsibilities), ("接口", module.interfaces), ("依赖模块", module.depends_on),
            ("关联需求", module.requirement_ids), ("验收", module.acceptance),
        ])]
    for key, label in labels.items():
        if key in design.sections:
            parts += [f"## {label}", bullets(design.sections[key])]
    parts += ["## 需求与设计追溯", table(["需求", "设计模块", "无需软件设计的原因"],
              [(key, "、".join(modules), design.exemptions.get(key, "")) for key, modules in design.traceability.items()])]
    if design.change_requests:
        parts += ["## 需求变更请求", table(["关联需求", "冲突", "建议"],
                   [("、".join(entry.requirement_ids), entry.conflict, entry.suggestion) for entry in design.change_requests])]
    return "\n\n".join(parts)


def archived_document(store, state, item) -> tuple[dict, str]:
    """Read legacy content by digest under the local store, never by a saved absolute path."""
    root = store.path.parent.resolve()
    folder = store.path.with_suffix(".sdd-history").name
    directory = root / folder / sha256(state.run_id.encode()).hexdigest()[:16]
    documents = {}
    for name, digest in (item.files or {}).items():
        if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError("历史文件摘要格式无效")
        path = directory / digest
        if path.resolve() != path or not path.is_file():
            raise ValueError("找不到可信的本地历史文件")
        content = path.read_bytes()
        if sha256(content).hexdigest() != digest:
            raise ValueError("历史文件与保存的摘要不一致")
        documents[name] = content.decode("utf-8-sig")
    data = item.model_dump(mode="json") | {"archived_export": True, "documents": documents}
    sections = [f"# 历史工件 {item.artifact_id}", "仅供查阅，无法作为当前流程的审批或交接凭据。"]
    sections.extend(f"## {name}\n\n{text}" for name, text in documents.items())
    if not documents:
        sections.extend([f"输入工件：{', '.join(ref.artifact_id for ref in item.input_artifacts)}",
                         f"历史状态：{item.status}", *item.validation_result])
    return data, "\n\n".join(sections)


def artifact_document(store, state, item) -> tuple[dict, str]:
    from .artifacts import structured_data

    if (state.schema_version == 1 and state.change and not state.specs and not state.designs
            and item.kind in {"requirements", "requirements_review", "design", "handoff"}):
        return archived_document(store, state, item)
    source = store.load(state.run_id, item.source_revision)
    data = structured_data(source, item)
    kind, index = item.kind, item.version - 1
    if kind == "idea":
        from .data_assets import data_need_lines

        brief = source.brief
        pending = list(dict.fromkeys([*brief.questions.values(), *(entry.summary for entry in brief.pending_items)]))
        data_lines = data_need_lines(source)
        body = "\n\n".join([f"# 想法 {item.artifact_id}", source.raw_idea,
                            "## 待确认事项", bullets(pending) if pending else "本版本没有列出待确认事项。",
                            *(["## 运行数据需求", bullets(data_lines)] if data_lines else []),
                            "## 确认事实", table(["字段", "事实", "用户原文"],
                            [(field, fact.value, fact.quote) for field, fact in brief.source_facts().values()]),
                            "## 暂用假设", bullets(list(dict.fromkeys(brief.assumptions))),
                            data["ruling"]["note"] if data["ruling"] else ""])
    elif kind == "discussion":
        body = meeting_markdown(source)
    elif kind == "proposal":
        body = proposal_markdown(source.proposals[index])
    elif kind == "review":
        body = scorecard_markdown(source.scorecards[index])
    elif kind == "requirements":
        body = srs_markdown(source.specs[index], source.specs)
    elif kind == "requirements_review":
        body = f"# SRS-{data['version']:03} 校验\n\n" + (bullets(data["errors"]) if data["errors"] else "校验通过。")
    elif kind == "design":
        body = design_markdown(source.designs[index], mode=source.mode)
    else:
        body = data["design_content"]
    if source.mode == "mock" and kind not in {"requirements", "design", "handoff"}:
        body = "> Mock · 离线模拟\n\n" + body
    return data, body


def meeting_markdown(state: FlowState) -> str:
    meeting = state.meeting
    reason_rows = [(item.agenda_id, item.title, item.rounds, item.status, item.termination_reason or "讨论中")
                   for item in meeting.agenda]
    parts = [
        "# 会议记录", "## 议程与终止原因", table(["议题", "主题", "轮数", "状态", "终止原因"], reason_rows),
        "## 决策", table(["编号", "议题", "状态", "决策方式", "内容", "依据", "参与角色", "理由",
                          "约束", "假设", "影响", "替代来源", "异议", "未决项"],
                        [(item.decision_id, item.agenda_id, item.status, item.decided_by, item.decision,
                          "、".join(item.basis), "、".join(item.participants), item.rationale or "—",
                          "、".join(item.constraints), "、".join(item.assumptions), "、".join(item.impacts),
                          "、".join(item.supersedes), "、".join(item.dissent_ids), "、".join(item.open_issue_ids))
                         for item in meeting.consensus]),
        "## 异议", table(["编号", "原发言", "发言者", "意见", "状态"],
                        [(item.dissent_id, item.source_id, item.speaker, item.summary, item.status)
                         for item in meeting.dissent]),
        "## 发言记录",
    ]
    if meeting.agenda_expansion_reason:
        parts.insert(3, f"议程扩展原因 · {meeting.agenda_expansion_reason}")
    for turn in meeting.transcript:
        parts += [
            f"### {turn.utterance_id} · {turn.agenda_item} 第 {turn.round} 轮 · {turn.role}",
            f"{local_time(turn.at)} · {turn.phase} / {turn.stance} / {turn.position or '—'}",
            block_fields([("观点", turn.claim), ("理由", turn.rationale), ("证据", turn.evidence),
                          ("引用", ", ".join(turn.refs) or "—"),
                          ("建议变更", turn.proposed_change or "—"),
                          ("已回应的意见", [f"{key} · {value}" for key, value in turn.responses.items()]),
                          ("已确认的修订", turn.confirmed_objections)]),
        ]
    return "\n\n".join(parts)


def stage_metrics(state: FlowState) -> dict:
    """Measurements from saved calls and artifacts, including incomplete stages."""
    from .state_machine import STAGE_GROUPS

    result = {}
    for stage in STAGE_GROUPS:
        usage = state.metrics.stage_usage.get(stage)
        records = [r for r in state.artifacts if r.kind == stage]
        issues = [i for i in state.issue_ledger if i.stage == stage]
        last = records[-1] if records else None
        result[stage] = {
            "calls": usage.calls if usage else 0,
            "input_tokens": usage.prompt_tokens if usage else 0,
            "output_tokens": usage.completion_tokens if usage else 0,
            "active_seconds": round(usage.seconds, 4) if usage else 0,
            "versions": len(records), "status": last.status if last else None,
            "artifact_id": last.artifact_id if last else None, "digest": last.digest if last else None,
            "validation_errors": len(last.validation_result) if last else None,
            "issues": len(issues), "open_issues": sum(i.status != "closed" for i in issues),
            "verified_closures": sum(i.status == "closed" and bool(i.closure_evidence) for i in issues),
            "human_reopens": state.loop_usage.human.get(stage, 0),
            "automatic_revisions": state.loop_usage.automatic.get(stage, 0),
        }
    return result


def metrics(state: FlowState) -> dict:
    turns = state.meeting.transcript
    objections = {turn.utterance_id for turn in turns if is_objection(turn)}
    responded = {key for turn in turns for key in turn.responses}
    agenda = state.meeting.agenda
    decisions = {item.decision_id for item in state.meeting.active_decisions}
    proposal = state.proposals[-1] if state.proposals else None
    mapped = {link.decision_id for link in proposal.decision_links
              if link.section_id.startswith(proposal.recommended_option_id + ".")} if proposal else set()
    return state.metrics.model_dump() | {
        "stages": stage_metrics(state),
        "analysis_profile": state.profile_history[-1].model_dump(mode="json") if state.profile_history else None,
        "loop_usage": state.loop_usage.model_dump(mode="json"),
        "loop_budget": budget(state, Settings.for_run(state.configuration).workflow),
        "run_mode": state.mode,
        "agenda": [{"id": item.agenda_id, "rounds": item.rounds, "messages": item.message_count,
                    "tokens": item.tokens, "seconds": round(item.active_seconds, 3),
                    "status": item.status, "termination_reason": item.termination_reason} for item in agenda],
        "utterances_by_agent": dict(Counter(turn.speaker for turn in turns)),
        "objection_count": len(objections),
        "objection_response_rate": len(objections & responded) / len(objections) if objections else None,
        "consensus_coverage": sum(item.status == "consensus" for item in agenda) / len(agenda) if agenda else None,
        "decision_coverage": len(state.meeting.consensus) / len(agenda) if agenda else None,
        "decision_mapping_coverage": len(decisions & mapped) / len(decisions) if decisions else None,
        "total_discussion_rounds": sum(item.rounds for item in agenda),
        "option_counts": [len(item.options) for item in state.proposals],
        "reviewer_counts": [len(item.reviews) for item in state.scorecards],
        "human_interventions": len(state.human_decisions),
        "proposal_revisions": max(0, len(state.proposals) - 1),
        "automatic_review_revisions": state.review_revisions,
        "first_review_passed": state.scorecards[0].passed if state.scorecards else None,
        "traceability_coverage": state.specs[-1].traceability.coverage if state.specs else None,
    }


def mapping_validation_summary(state: FlowState) -> dict | None:
    work = state.mapping_validation_work
    if work is None or not state.proposals:
        return None
    proposal = next((p for p in reversed(state.proposals) if work.proposal_version in {None, p.version}), None)
    if proposal is None:
        return None
    batch_ids = work.batch_ids
    if not batch_ids:
        if check_run_solution(state, proposal):
            return None
        lightweight = Settings.for_run(state.configuration).workflow.mode == "lightweight"
        requests = run_mapping_requests(state, proposal, work.required_issue_ids)
        batch_ids = list(mapping_batches(requests, work.split_batches, split_decisions=lightweight))
    pending = [key for key in batch_ids if key not in work.results]
    failures = {key: work.failures[key] for key in pending if key in work.failures}
    message = state.error or ""
    label, _, _ = message.partition("。")
    if not failures and label.startswith("语义复核批次 ") and (key := label.removeprefix("语义复核批次 ")) in pending:
        failures[key] = message
    return {
        "proposal_version": proposal.version, "total": len(batch_ids), "completed": len(batch_ids) - len(pending),
        "pending_batches": pending, "failed_batches": failures,
        "feedback": [{"check_id": key, "errors": work.results[key].errors}
                     for key in batch_ids if key in work.results and work.results[key].errors],
    }


def independent_review_summary(state: FlowState) -> dict | None:
    if not state.proposals or Stage.INDEPENDENT_REVIEW not in {state.stage, state.failed_stage}:
        return None
    settings = Settings.for_run(state.configuration)
    if settings.workflow.mode != "lightweight":
        return None
    proposal = state.proposals[-1]
    prior = state.scorecards[-1] if state.scorecards else None
    reviews = [review for review in state.pending_reviews if review.proposal_version == proposal.version]
    required = required_reviewers(settings.review, proposal, reviews, prior)
    completed = {review.reviewer for review in reviews if isinstance(review, IssueReviewResult)}
    return {
        "proposal_version": proposal.version,
        "completed_reviewers": [role for role in required if role in completed],
        "pending_reviewers": [role for role in required if role not in completed],
        "pending_evidence": {role: work.pending_evidence for role, work in state.issue_review_work.items()
                             if work.proposal_version == proposal.version and work.pending_evidence},
    }


def run_summary(state: FlowState) -> dict:
    summary = {
        "run_id": state.run_id, "mode": state.mode, "stage": state.stage, "revision": state.revision,
        "schema_version": state.schema_version, "idea_sha256": sha256(state.raw_idea.encode()).hexdigest(),
        "model": "MockModelClient" if state.mode == "mock" else state.configuration["model"]["name"],
        "configuration": state.configuration, "libraries": state.libraries,
        "versions": [{"id": p.proposal_id, "version": p.version, "reason": p.revision_reason,
                      "validation_errors": p.validation_errors} for p in state.proposals],
        "scorecards": [{"id": c.scorecard_id, "version": c.proposal_version,
                        "score": c.weighted_score, "passed": c.passed, "reasons": c.reasons} for c in state.scorecards],
        "specs": [{"version": s.version, "status": s.status, "approval_id": s.approval_id,
                   "approval_digest": s.validation_digest if s.status == "frozen" else None} for s in state.specs],
        "escalation": state.escalation, "error": state.error, "failed_stage": state.failed_stage,
        "recoverable": state.recoverable,
        "artifacts": [item.model_dump(mode="json") for item in state.artifacts],
    }
    if progress := mapping_validation_summary(state):
        summary["mapping_validation"] = progress
    if progress := independent_review_summary(state):
        summary["independent_review"] = progress
    return summary


def export(state: FlowState, directory: Path, store=None) -> None:
    directory.mkdir(parents=True, exist_ok=True)

    def write(name: str, value) -> None:
        content = json_text(value) if name.endswith(".json") else value
        with NamedTemporaryFile("w", encoding="utf-8", newline="\n", dir=directory, delete=False) as temp:
            temporary = Path(temp.name)
            try:
                temp.write(content + "\n")
            except BaseException:
                temp.close()
                temporary.unlink(missing_ok=True)
                raise
        try:
            os.replace(temporary, directory / name)
        finally:
            temporary.unlink(missing_ok=True)

    write("Run.json", run_summary(state))
    write("Metrics.json", metrics(state))
    write("StageMetrics.json", stage_metrics(state))
    if state.inputs:
        from .input_analysis import evidence
        from .inputs import load_input

        write("Inputs.json", [item.model_dump(mode="json") for item in state.inputs])
        write("DocumentSources.json", evidence(state))
        if state.project_impact:
            write("ProjectImpact.json", state.project_impact)
            if store is not None:
                _, inventory = load_input(store.path.parent, state.project_id)
                write("ProjectInventory.json", inventory)
    if state.data_assets:
        from .data_assets import load_asset_content

        root = store.path.parent if store is not None else None
        assets = []
        for asset in state.data_assets:
            row = asset.model_dump(mode="json")
            if root is not None:
                content = load_asset_content(root, asset)
                row["content"] = content
                assets.append(row)
            else:
                assets.append(row)
        write("DataAssets.json", assets)
        if root is not None:
            folder = directory / "data_assets"
            folder.mkdir(parents=True, exist_ok=True)
            for asset in state.data_assets:
                safe = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", f"{asset.asset_id}-{asset.name}").strip(" .")
                (folder / (safe or asset.asset_id)).write_text(
                    load_asset_content(root, asset), encoding="utf-8", newline="\n",
                )
    if state.profile_history:
        write("AnalysisProfile.json", [decision.model_dump(mode="json") for decision in state.profile_history])
    write("IssueLedger.json", [row.model_dump(mode="json") for row in state.issue_ledger])
    if state.schema_version == 2:
        write("DesignReviews.json", {key: row.model_dump(mode="json") for key, row in state.design_reviews.items()})
    write("HumanDecisions.json", [item.model_dump(mode="json") for item in state.human_decisions])
    if state.brief:
        write("IdeaBrief.json", state.brief)
    if state.data_needs:
        write("DataNeeds.json", [need.model_dump(mode="json") for need in state.data_needs])
    if state.meeting.agenda:
        write("MeetingRecord.json", state.meeting)
        write("MeetingRecord.md", meeting_markdown(state))
        plans = {item.issue_id: item for item in state.proposals[-1].issue_plans} if state.proposals else {}
        issues = state.meeting.open_issues
        rows = []
        for item in issues:
            plan = plans.get(item.issue_id)
            rows.append((item.issue_id, item.agenda_id, item.summary, item.status, item.decision_owner,
                         ", ".join(item.source_ids), plan.treatment if plan else "待拟定"))
        write("OpenIssues.md", "# 未决事项\n\n" + (
            table(["编号", "议题", "说明", "状态", "决策人", "来源", "处理建议"], rows)
            if rows else "当前未登记未决事项。"))
    for proposal in state.proposals:
        write(f"SolutionProposal-v{proposal.version:03}.json", proposal)
        write(f"SolutionProposal-v{proposal.version:03}.md", proposal_markdown(proposal))
    for card in state.scorecards:
        write(f"Scorecard-v{card.proposal_version:03}.json", card)
        write(f"Scorecard-v{card.proposal_version:03}.md", scorecard_markdown(card))
    for spec in state.specs:
        write(f"RequirementsSpec-v{spec.version:03}.json", spec)
        write(f"RequirementsSpec-v{spec.version:03}.md", srs_markdown(spec, state.specs))
    if state.specs:
        spec = state.specs[-1]
        write("RequirementsSpec.json", spec)
        write("RequirementsSpec.md", srs_markdown(spec, state.specs))
        write("TraceabilityMatrix.json", spec.traceability)
        write("TraceabilityMatrix.md", matrix_markdown(spec.traceability))
    if state.artifacts and store is not None:
        write("artifacts.json", [item.model_dump(mode="json") for item in state.artifacts])
        latest = {}
        for item in state.artifacts:
            data, body = artifact_document(store, state, item)
            write(f"{item.kind}-v{item.version:03}.json", data)
            write(f"{item.kind}-v{item.version:03}.md", body)
            latest[item.kind] = data, body
        for kind, (data, body) in latest.items():
            write(f"{kind}.json", data)
            write(f"{kind}.md", body)
        for kind, field, filename in (("discussion", "decisions", "decisions"), ("review", "issues", "review_issues"),
                                      ("requirements", "traceability", "traceability"),
                                      ("design", "traceability", "design_traceability")):
            if kind in latest:
                write(f"{filename}.json", latest[kind][0][field])
        if state.stage == Stage.COMPLETED and state.schema_version == 2:
            from .artifacts import require_current

            handoff = require_current(state, "handoff")
            names = ("Run.json", "Metrics.json", "StageMetrics.json", "artifacts.json", "requirements.json",
                     "design.json", "handoff.json", "IssueLedger.json", "HumanDecisions.json", "DesignReviews.json")
            write("M1Evidence.json", {
                "format": 1, "run_id": state.run_id, "revision": state.revision, "handoff_digest": handoff.digest,
                "sha256": {name: sha256((directory / name).read_bytes()).hexdigest() for name in names},
            })
