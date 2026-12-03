import json
import os
from collections import Counter
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

from .discussion import is_objection
from .human import LOCAL_TIME
from .schemas import FlowState, FunctionalRequirement, Model, RequirementsSpec, SolutionProposal, TraceabilityMatrix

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


def srs_markdown(spec: RequirementsSpec, history: list[RequirementsSpec]) -> str:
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
    parts += ["## 5. 界面原型与交互说明", block_fields([
        ("页面结构", spec.interaction.structure), ("操作流程", spec.interaction.operation_flow),
        ("交互逻辑", spec.interaction.logic), ("正常状态", spec.interaction.normal_state),
        ("加载状态", spec.interaction.loading_state), ("异常状态", spec.interaction.error_state),
        ("关键操作", spec.interaction.key_operations),
    ]), "## 6. 技术实现方案", block_fields([
        ("系统架构", spec.technical.architecture), ("技术栈", spec.technical.stack),
        ("模块划分", spec.technical.modules), ("数据流转", spec.technical.data_flow),
        ("关键逻辑", spec.technical.key_logic), ("外部依赖", spec.technical.dependencies),
    ]), "## 7. 验收标准", table(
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
        table(["编号", "说明", "决策人", "状态"],
              [(item.issue_id, item.summary, item.decision_owner, item.status) for item in spec.open_issues]),
        "### 会议与评审异议",
        table(["编号", "发言者", "摘要", "状态"],
              [(item.source_id, item.speaker, item.summary, item.status) for item in spec.dissent]),
        "### 人工决策",
        table(["编号", "操作", "对象", "操作者", "说明"],
              [(item.decision_id, item.action, item.target, item.actor, item.note) for item in spec.human_decisions]),
    ]
    return "\n\n".join(parts)


def matrix_markdown(matrix: TraceabilityMatrix) -> str:
    parts = [
        "# 需求追溯矩阵", f"需求版本 SRS-{matrix.spec_version:03} · 有效需求行 {matrix.coverage:.1%}",
        "## 从需求查来源", table(
            ["需求", "想法", "议题", "决策", "人工裁决", "方案", "章节", "评分卡", "评审", "验收"],
            [(row.requirement_id, row.idea_id, ", ".join(row.agenda_ids), ", ".join(row.decision_ids),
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
             "## 备选比较 · comparison", bullets(proposal.comparison),
             "## 推荐理由 · recommendation_reason", f"推荐 {proposal.recommended_option_id} · {proposal.recommendation_reason}"]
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
    return "\n\n".join(parts)


def scorecard_markdown(card) -> str:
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


def meeting_markdown(state: FlowState) -> str:
    meeting = state.meeting
    reason_rows = [(item.agenda_id, item.title, item.rounds, item.status, item.termination_reason or "讨论中")
                   for item in meeting.agenda]
    parts = [
        "# 会议记录", "## 议程与终止原因", table(["议题", "主题", "轮数", "状态", "终止原因"], reason_rows),
        "## 决策", table(["编号", "议题", "决策方式", "内容", "发言依据", "异议", "未决项"],
                        [(item.decision_id, item.agenda_id, item.decided_by, item.decision,
                          ", ".join(item.basis), ", ".join(item.dissent_ids), ", ".join(item.open_issue_ids))
                         for item in meeting.consensus]),
        "## 异议", table(["编号", "原发言", "发言者", "意见", "状态"],
                        [(item.dissent_id, item.source_id, item.speaker, item.summary, item.status)
                         for item in meeting.dissent]),
        "## 发言记录",
    ]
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


def metrics(state: FlowState) -> dict:
    turns = state.meeting.transcript
    objections = {turn.utterance_id for turn in turns if is_objection(turn)}
    responded = {key for turn in turns for key in turn.responses}
    agenda = state.meeting.agenda
    return state.metrics.model_dump() | {
        "run_mode": state.mode,
        "agenda": [{"id": item.agenda_id, "rounds": item.rounds, "messages": item.message_count,
                    "tokens": item.tokens, "seconds": round(item.active_seconds, 3),
                    "status": item.status, "termination_reason": item.termination_reason} for item in agenda],
        "utterances_by_agent": dict(Counter(turn.speaker for turn in turns)),
        "objection_count": len(objections),
        "objection_response_rate": len(objections & responded) / len(objections) if objections else None,
        "consensus_coverage": sum(item.status == "consensus" for item in agenda) / len(agenda) if agenda else None,
        "decision_coverage": len(state.meeting.consensus) / len(agenda) if agenda else None,
        "human_interventions": len(state.human_decisions),
        "proposal_revisions": max(0, len(state.proposals) - 1),
        "automatic_review_revisions": state.review_revisions,
        "first_review_passed": state.scorecards[0].passed if state.scorecards else None,
        "traceability_coverage": state.specs[-1].traceability.coverage if state.specs else None,
    }


def run_summary(state: FlowState) -> dict:
    return {
        "run_id": state.run_id, "mode": state.mode, "stage": state.stage, "revision": state.revision,
        "model": "MockModelClient" if state.mode == "mock" else state.configuration["model"]["name"],
        "configuration": state.configuration, "libraries": state.libraries,
        "versions": [{"id": p.proposal_id, "version": p.version, "reason": p.revision_reason,
                      "validation_errors": p.validation_errors} for p in state.proposals],
        "scorecards": [{"id": c.scorecard_id, "version": c.proposal_version,
                        "score": c.weighted_score, "passed": c.passed, "reasons": c.reasons} for c in state.scorecards],
        "specs": [{"version": s.version, "status": s.status, "approval_id": s.approval_id} for s in state.specs],
        "escalation": state.escalation, "error": state.error, "failed_stage": state.failed_stage,
        "recoverable": state.recoverable,
    }


def export(state: FlowState, directory: Path) -> None:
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
    write("HumanDecisions.json", [item.model_dump(mode="json") for item in state.human_decisions])
    if state.brief:
        write("IdeaBrief.json", state.brief)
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
