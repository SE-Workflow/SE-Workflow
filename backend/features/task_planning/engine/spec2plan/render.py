"""输出渲染：任务分解 Markdown、编排 Markdown、单文件可视化 HTML。"""

from __future__ import annotations

import html
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from .models import OrchestrationPlan, Task
from .taxonomy import WORKSTREAM_COLORS, ordered_workstreams


def _md_cell(value: str) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ").strip()


def _short_ids(ids: list[str], limit: int = 12) -> str:
    """限制长列表在 Markdown 中的行宽；完整数据仍保留在 JSON。"""
    if not ids:
        return "—"
    if len(ids) <= limit:
        return "、".join(ids)
    return "、".join(ids[:limit]) + f"…（共 {len(ids)} 个）"


def _join_criteria(items: list[str]) -> str:
    return "；".join(
        str(item).strip().rstrip("。；;")
        for item in items
        if str(item).strip()
    )


def _verification_contract_label(task: Task) -> str:
    """只描述契约强度，不把“有命令”误写成“已验证”。"""
    commands = len(task.verification_commands or [])
    probes = len(task.verification_probes or [])
    if commands or probes:
        return f"可执行（{commands} 命令 / {probes} 探针，未执行）"
    if task.evidence_required:
        return "人工证据（待采集）"
    if any(
        "验证契约" in str(item) or "验收——" in str(item)
        for item in (task.acceptance or [])
    ):
        return "人工验收（需取证）"
    if task.verification_method or task.verification_statement:
        return "证据要求待定义"
    return "缺验证契约"


def _execution_pack(task: Task, *, spec_acceptance_total: int | None = None) -> dict[str, str]:
    """任务执行包的 DoR/DoD 视图；缺口显式标出，不补造字段。"""
    start_gaps: list[str] = []
    if len(task.description.strip()) < 20:
        start_gaps.append("描述不足")
    if not task.input_contract:
        start_gaps.append("缺输入")
    if not task.output_contract:
        start_gaps.append("缺输出")
    if not task.acceptance:
        start_gaps.append("缺验收")
    scope_note = "" if task.scope_known else "写域待补，按串行执行"
    acceptance_note = "需求验收基线待补，完成门禁阻塞" if spec_acceptance_total == 0 else ""
    if start_gaps:
        gaps = list(start_gaps)
        if acceptance_note:
            gaps.append(acceptance_note)
        dor = "不可开工：" + "、".join(gaps)
    else:
        notes = [item for item in (acceptance_note, scope_note) if item]
        dor = "可开工" + (f"（{'；'.join(notes)}）" if notes else "")

    contract = _verification_contract_label(task)
    if spec_acceptance_total == 0:
        dod = "不可验收：规格无验收基线"
    elif not task.acceptance:
        dod = "不可验收：缺验收条件"
    elif contract.startswith(("可执行", "人工证据", "人工验收")):
        dod = "可验收（需执行/取证）"
    else:
        dod = "不可验收：" + contract
    return {"dor": dor, "dod": dod, "verification": contract, "scope": scope_note}


def _spec_acceptance_total(plan: OrchestrationPlan) -> int:
    recorded = (plan.metrics or {}).get("source_acceptance_total")
    if isinstance(recorded, int) and not isinstance(recorded, bool):
        return recorded
    requirements = (
        (plan.context or {}).get("requirements_context")
        or (plan.context or {}).get("requirements")
        or []
    )
    total = 0
    for item in requirements:
        if isinstance(item, dict):
            total += len(item.get("acceptance") or [])
        else:
            total += len(getattr(item, "acceptance", None) or [])
    return total


def _execution_pack_stats(plan: OrchestrationPlan) -> dict[str, int]:
    spec_acceptance_total = _spec_acceptance_total(plan)
    rows = [
        _execution_pack(task, spec_acceptance_total=spec_acceptance_total)
        for task in plan.tasks
    ]
    return {
        "total": len(rows),
        "dor_ready": sum(1 for row in rows if row["dor"].startswith("可开工")),
        "dod_ready": sum(1 for row in rows if row["dod"].startswith("可验收")),
        "scope_unknown": sum(1 for task in plan.tasks if not task.scope_known),
        "verification_missing": sum(
            1 for row in rows if row["verification"] == "缺验证契约"
        ),
        "spec_acceptance_total": spec_acceptance_total,
    }


_PHASE_LABELS = {
    "design": "设计与契约",
    "implementation": "实现",
    "verification": "验证",
    "delivery": "交付与发布",
}


_GOVERNANCE_LABELS = {
    "pass": "通过",
    "warn": "需关注",
    "fail": "阻塞",
    "ready": "就绪",
    "conditional": "有条件就绪",
    "blocked": "未就绪",
}


def _governance_label(value: str) -> str:
    return _GOVERNANCE_LABELS.get(value, value or "未检查")


def _render_approvals(plan: OrchestrationPlan, number: int = 11) -> list[str]:
    """输出人工签核记录；没有记录时明确标为未提供，不伪造批准。"""
    summary = (plan.context or {}).get("approval_summary") or {}
    records = (plan.context or {}).get("approvals") or []
    lines = [f"## {number}. 签核与批准记录", ""]
    status = summary.get("status", "missing")
    lines.append(f"- 签核状态：`{status}`。")
    if summary.get("required_gates"):
        approved = summary.get("approved_gates", [])
        missing = summary.get("missing_gates", [])
        lines.append(
            f"- 门禁覆盖：已批准 {len(approved)}/{len(summary['required_gates'])}；"
            f"缺少批准：{'、'.join(missing[:8]) or '无'}。"
        )
    if not records:
        lines.append("- 尚未提供签核记录；本文档是待评审草案，不能作为开工或发布承诺。")
        lines.append("")
        return lines
    lines.append("")
    lines.append("| 门禁 | 状态 | 批准人 | 日期 | 意见 |")
    lines.append("| --- | --- | --- | --- | --- |")
    for record in records:
        lines.append(
            f"| {_md_cell(record.get('gate_id', ''))} | {_md_cell(record.get('status', ''))} | "
            f"{_md_cell(record.get('approver', ''))} | {_md_cell(record.get('approved_at', '') or '—')} | "
            f"{_md_cell(record.get('comment', '') or '—')} |"
        )
    lines.append("")
    return lines


def document_control(plan: OrchestrationPlan, doc_type: str) -> dict:
    """生成文档控制信息；不伪造输入版本，没有版本就明确写 unversioned。"""
    base = dict((plan.context or {}).get("document_control", {}))
    return {
        "doc_type": doc_type,
        "schema_version": plan.schema_version,
        "spec_version": base.get("spec_version") or "unversioned",
        "source_status": base.get("source_status") or "unknown",
        "source_encoding": base.get("source_encoding") or "utf-8",
        "input_digest": plan.input_digest or "未记录",
        "generated_at": plan.generated_at,
        "status": "draft",
        "approval_status": ((plan.context or {}).get("approval_summary", {}) or {}).get(
            "status", "missing"
        ),
    }


def _frontmatter(plan: OrchestrationPlan, doc_type: str) -> list[str]:
    control = document_control(plan, doc_type)
    lines = ["---"]
    for key in (
        "doc_type", "schema_version", "spec_version", "source_status",
        "source_encoding", "input_digest", "generated_at", "status", "approval_status",
    ):
        lines.append(f"{key}: {json.dumps(str(control[key]), ensure_ascii=False)}")
    lines.append("---")
    lines.append("")
    return lines


def _model_review_lines(plan: OrchestrationPlan) -> list[str]:
    review = (plan.audit or {}).get("model_review") or {}
    if not review:
        return []
    lines = ["### 模型复核（建议层，不改变确定性计划）", ""]
    lines.append(
        f"- 模型：`{_md_cell(str(review.get('model') or '—'))}`"
        f"；服务：{_md_cell(str(review.get('provider_name') or review.get('provider_id') or '—'))}"
    )
    lines.append(f"- 覆盖分：{review.get('coverage_score', '—')}/100；结论：{_md_cell(str(review.get('summary') or ''))}")
    lines.append(f"- 约束：{_md_cell(str(review.get('note') or '模型复核只提供建议，不改变任务、依赖、工期和审计结论。'))}")
    usage = review.get("usage") or {}
    if usage.get("known"):
        lines.append(f"- 用量：输入 {usage.get('input_tokens')} / 输出 {usage.get('output_tokens')} tokens")
    elif usage:
        lines.append("- 用量：服务未返回完整 token 统计；不补零、不估算。")
    lines.append("")
    findings = review.get("findings") or []
    if findings:
        lines.append("| 严重度 | 类别 | 问题 | 证据 | 建议动作 |")
        lines.append("| --- | --- | --- | --- | --- |")
        for item in findings:
            lines.append(
                f"| {_md_cell(str(item.get('severity', '')))} | {_md_cell(str(item.get('category', '')))} | "
                f"{_md_cell(str(item.get('message', '')))} | {_md_cell(str(item.get('evidence', '')))} | "
                f"{_md_cell(str(item.get('recommendation', '')))} |"
            )
    else:
        lines.append("- 模型未给出新增缺口；仍需人工复核。")
    lines.append("")
    return lines


def _check_table(checks: list[dict]) -> list[str]:
    lines = [
        "| 检查 | 类别 | 结论 | 说明 / 动作 |",
        "| --- | --- | --- | --- |",
    ]
    for item in checks:
        detail = str(item.get("detail", ""))
        action = str(item.get("action", ""))
        if action:
            detail = f"{detail} 动作：{action}"
        lines.append(
            f"| {item.get('id', '—')} | {_md_cell(item.get('category', '—'))} | "
            f"{_governance_label(item.get('status', ''))} | {_md_cell(detail)} |"
        )
    return lines


def _wave_map(plan: OrchestrationPlan) -> dict[str, dict]:
    result: dict[str, dict] = {}
    for wave in plan.execution_waves:
        for task_id in wave.get("tasks", []):
            result[task_id] = wave
    return result


def _downstream_ids(plan: OrchestrationPlan, task_id: str) -> list[str]:
    return [
        task.id for task in plan.tasks
        if task_id in task.depends_on
    ]


def _phase_label(phase: str) -> str:
    return _PHASE_LABELS.get(phase, phase)


def _task_kind(task) -> str:
    for tag in task.tags:
        if tag.startswith("kind:"):
            return tag.split(":", 1)[1]
    return ""


def _candidate_tests(plan: OrchestrationPlan, requirement_text: str) -> list[str]:
    """按需求中的专有标识匹配候选测试任务；只是候选，必须在评审中确认。"""
    # 只抽取具有标识特征的词：反引号内的符号、驼峰/全大写缩写、snake_case、点号标识。
    # 不维护任何领域词表，避免把某一个规格的术语带进通用模块。
    quoted = re.findall(r"`([^`\n]{2,80})`", requirement_text)
    identifiers = re.findall(
        r"\b(?:"
        r"[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+"
        r"|[A-Za-z][A-Za-z0-9]*\.[A-Za-z0-9.]+"
        r"|[a-z][A-Za-z0-9]*[A-Z][A-Za-z0-9]*"
        r"|[A-Z][A-Za-z0-9]*[A-Z][A-Za-z0-9]*"
        r")\b",
        requirement_text,
    )
    stopwords = {
        "api", "http", "https", "url", "uri", "test", "tests", "testing",
        "system", "data", "value", "values", "field", "fields", "request",
        "response", "server", "client", "error", "errors", "feature",
        "features", "default", "true", "false", "none", "null", "string",
        "number", "must", "should", "required", "validation",
    }
    terms: list[str] = []
    for raw in [*quoted, *identifiers]:
        token = raw.strip().strip("`").strip()
        if not token or " " in token or "\t" in token:
            continue
        if len(token) < 3 or len(token) > 80:
            continue
        if token.lower() in stopwords:
            continue
        terms.append(token)
    terms = list(dict.fromkeys(term.lower() for term in terms))
    lowered = requirement_text.lower()
    is_performance_requirement = bool(
        re.search(r"性能|吞吐|延迟|扩容|可扩展|benchmark|throughput|latency|scalab", lowered, re.IGNORECASE)
    )
    candidates: list[str] = []
    for task in plan.tasks:
        if _task_kind(task) != "test" or "verification-gap" in task.tags:
            continue
        if re.search(r"性能|吞吐|延迟|benchmark|performance|throughput|latency", task.title, re.IGNORECASE) and not is_performance_requirement:
            continue
        haystack = " ".join([task.title, task.description, *task.acceptance]).lower()
        if any(keyword and keyword in haystack for keyword in terms):
            candidates.append(task.id)
    return candidates[:4]


def build_traceability(plan: OrchestrationPlan) -> dict[str, Any]:
    """生成可被外部系统消费的需求—任务追溯矩阵。

    Markdown 覆盖矩阵和 JSON 输出必须使用同一份计算结果，避免“文档看起来
    已映射、JSON 仍然是空的”这种漂移。这里只表达映射关系；`已映射` 不等于
    验证已执行，验证证据状态单独记录在 `verification_contract` 中。
    """
    requirements = list((plan.context or {}).get("requirements", []) or [])
    rows: list[dict[str, object]] = []
    for req in requirements:
        req_id = str(req.get("id", ""))
        design_tasks = [
            task for task in plan.tasks
            if req_id in task.requirement_ids and _task_kind(task) == "design"
        ]
        impl_tasks = [
            task for task in plan.tasks
            if req_id in task.requirement_ids and _task_kind(task) == "requirement"
        ]
        verification_tasks = [
            task for task in plan.tasks
            if req_id in task.requirement_ids
            and _task_kind(task) == "test"
            and "verification" in task.tags
            and "verification-gap" not in task.tags
        ]
        gap_tasks = [
            task for task in plan.tasks
            if req_id in task.requirement_ids
            and "verification-gap" in task.tags
        ]
        candidate_ids = (
            []
            if verification_tasks or gap_tasks
            else _candidate_tests(plan, str(req.get("text", "")))
        )
        has_command = any(
            task.verification_commands or task.verification_probes
            for task in verification_tasks
        )
        if impl_tasks and verification_tasks:
            status = "已映射"
        elif impl_tasks:
            status = "待补验证"
        elif verification_tasks:
            status = "仅验证/缺实现"
        else:
            status = "未分配"
        if verification_tasks and has_command:
            verification_contract = "可执行（未执行）"
        elif verification_tasks:
            verification_contract = "待补命令/探针"
        elif gap_tasks:
            verification_contract = "已安排补齐"
        else:
            verification_contract = "无"
        rows.append({
            "id": req_id,
            "text": req.get("text", ""),
            "section": req.get("section", ""),
            "workstream": req.get("workstream", ""),
            "explicit": bool(req.get("explicit", False)),
            "verification_method": req.get("verification_method", ""),
            "verification_statement": req.get("verification_statement", ""),
            "design_task_ids": [task.id for task in design_tasks],
            "implementation_task_ids": [task.id for task in impl_tasks],
            "verification_task_ids": [task.id for task in verification_tasks],
            "verification_gap_task_ids": [task.id for task in gap_tasks],
            "candidate_test_ids": candidate_ids,
            "verification_contract": verification_contract,
            "status": status,
        })

    summary = {
        "requirement_count": len(rows),
        "mapped_count": sum(1 for row in rows if row["status"] == "已映射"),
        "pending_verification_count": sum(
            1 for row in rows if row["status"] == "待补验证"
        ),
        "only_verification_count": sum(
            1 for row in rows if row["status"] == "仅验证/缺实现"
        ),
        "unassigned_count": sum(1 for row in rows if row["status"] == "未分配"),
        "executable_verification_count": sum(
            1 for row in rows if row["verification_contract"] == "可执行（未执行）"
        ),
    }
    gaps = {
        "unassigned_requirement_ids": [
            row["id"] for row in rows if row["status"] == "未分配"
        ],
        "pending_verification_ids": [
            row["id"] for row in rows if row["status"] == "待补验证"
        ],
        "missing_command_ids": [
            row["id"] for row in rows if row["verification_contract"] == "待补命令/探针"
        ],
    }
    return {"requirements": rows, "summary": summary, "gaps": gaps}



def render_tasks_md(plan: OrchestrationPlan) -> str:
    lines: list[str] = []
    workstreams = ordered_workstreams(plan.tasks)
    context = plan.context or {}
    digest = plan.input_digest[:12] if plan.input_digest else "未记录"
    requirement_context = context.get("requirements", [])
    lines.extend(_frontmatter(plan, "tasks"))
    lines.append(f"# {plan.project} 任务分解文档")
    lines.append("")
    lines.append(f"> 输入规格：{plan.spec_title}")
    lines.append(f"> 生成时间：{plan.generated_at}")
    lines.append(f"> 输入指纹：sha256:{digest}")
    lines.append("> 输出模式：任务分解（任务清单 + 验收 + 追溯 + 质量门 + 风险）")
    if plan.metrics.get("spec_type"):
        lines.append(f"> 规格类型：{plan.metrics['spec_type']}")
    lines.append("")

    lines.append("## 1. 文档控制与适用范围")
    lines.append("")
    lines.append("| 控制项 | 值 |")
    lines.append("| --- | --- |")
    lines.append(f"| 项目 | {_md_cell(plan.project)} |")
    lines.append(f"| 输入文件 | `{_md_cell(context.get('source_file', '—'))}` |")
    lines.append(f"| SHA-256 | `{_md_cell(plan.input_digest or '未记录')}` |")
    control = document_control(plan, "tasks")
    audit = plan.audit or {}
    release = audit.get("release_baseline", {}) or {}
    lines.append(f"| 文档类型/状态 | tasks / {control['status']} |")
    lines.append(f"| 规格版本 | {_md_cell(str(control['spec_version']))} |")
    lines.append(f"| Schema 版本 | {_md_cell(str(control['schema_version']))} |")
    lines.append(f"| 发布基线判定 | {_md_cell(release.get('label', '未判定'))} |")
    lines.append(f"| 章节数 | {context.get('section_count', '—')} |")
    lines.append(f"| 工作单元数 | {context.get('work_unit_count', len(plan.tasks))} |")
    task_cap = context.get("task_cap", 0)
    cap_label = "不设上限" if not task_cap else str(task_cap)
    lines.append(f"| 任务数上限 | {cap_label} |")
    lines.append(f"| 需求条目数 | {len(requirement_context)} |")
    lines.append("")
    lines.append("**目标（来自规格）**")
    lines.append("")
    for goal in context.get("goals", [])[:6]:
        lines.append(f"- {goal}")
    if not context.get("goals"):
        lines.append("- 规格未显式给出目标章节；执行前需要项目负责人补齐。")
    lines.append("")
    lines.append("**非目标（来自规格）**")
    lines.append("")
    for non_goal in context.get("non_goals", [])[:6]:
        lines.append(f"- {non_goal}")
    if not context.get("non_goals"):
        lines.append("- 规格未显式声明非目标；范围蔓延需在变更评审中控制。")
    lines.append("")
    lines.append("**使用边界**")
    lines.append("")
    lines.append("- 任务 ID 只在当前输入指纹下稳定；规格章节插入/删除后应重新生成并对比，而不是手工修补旧表。")
    lines.append("- 工期是启发式初估值，必须用历史投入或团队估算校准；估算区间和 15% 管理储备需在评审中确认。")
    lines.append("- 本文件是执行与评审基线，不替代架构评审、安全评审、发布评审等组织流程。")
    lines.append("")

    readiness = plan.readiness or {}
    lines.append("### 1.1 规格就绪检查（RG-1）")
    lines.append("")
    if readiness:
        gate = readiness.get("gate", {})
        lines.append(
            f"**结论：{_governance_label(readiness.get('status', ''))}；"
            f"就绪分 {readiness.get('score', 0):.1f}/100。**"
        )
        lines.append("")
        lines.append(str(gate.get("note", "")).strip())
        lines.append("")
        lines.extend(_check_table(readiness.get("checks", [])))
        lines.append("")
        if readiness.get("blockers"):
            lines.append("**阻塞项**")
            lines.append("")
            for item in readiness["blockers"]:
                lines.append(f"- {item}")
            lines.append("")
        if readiness.get("actions"):
            lines.append("**关闭动作**")
            lines.append("")
            for item in readiness["actions"]:
                lines.append(f"- {item}")
            lines.append("")
        lines.append("> 本门不阻止生成计划；阻塞项必须在设计评审/计划评审中关闭后才能进入实现阶段。")
    else:
        lines.append("- 未执行规格就绪检查（直接调用库 API 时需由调用方传入 ``readiness``）。")
    lines.append("")

    lines.append("## 2. 分解口径")
    lines.append("")
    lines.append("- 任务粒度：单个工程动作优先；纯需求型规格按“章节 + 3–8 条同域需求”形成实现批次，批次内逐条需求仍必须独立追溯和验收。")
    lines.append("- 追溯要求：每个任务绑定规格章节、行号与原文摘录；需求任务额外绑定稳定需求 ID，批量任务保留全部需求 ID。")
    lines.append("- 验收要求：验收条件必须描述可观察行为、测试证据或评审证据；批量任务必须逐条回填覆盖矩阵，不能以批次完成代替单条验收。")
    lines.append("- 依赖口径：只保留真实产出依赖；实现按设计域锚定，验证按需求 ID 锚定对应实现批次。")
    lines.append("- 估算口径：按任务类型、文本规模、需求条数和验证方法做启发式估算；置信度与估算依据逐任务记录，不对批量任务设置 5 人日封顶。")
    lines.append("")
    lines.append("### 2.1 任务就绪与完成定义（DoR / DoD）")
    lines.append("")
    lines.append("- **DoR（任务就绪）**：有规格出处和原文摘录；有可复核验收条件；前置依赖及理由已记录；工期、置信度和交付物已填写。")
    lines.append("- **DoD（任务完成）**：交付物已产出；验收条件逐条有证据；任务级质量门通过；对下游任务的交接契约已更新。")
    lines.append("- 未满足 DoR 的任务不得进入“进行中”；未满足 DoD 的任务不得被阶段门统计为完成。")
    lines.append("")

    lines.append("## 3. 阶段与工作流概览")
    lines.append("")
    lines.append("| 阶段 | 任务数 | 总工期（人日） | 里程碑/阶段门 |")
    lines.append("| --- | ---: | ---: | --- |")
    for phase in ("design", "implementation", "verification", "delivery"):
        items = [task for task in plan.tasks if task.phase == phase]
        if not items:
            continue
        lines.append(
            f"| {_phase_label(phase)} | {len(items)} | {sum(task.effort for task in items):.1f} | "
            f"{_md_cell(items[0].milestone or '—')} |"
        )
    lines.append("")
    lines.append("| 工作流 | 任务数 | 总工期（人日） | 主要负责角色 |")
    lines.append("| --- | ---: | ---: | --- |")
    for workstream in workstreams:
        items = [task for task in plan.tasks if task.workstream == workstream]
        if not items:
            continue
        roles = "、".join(sorted({task.role for task in items}))
        lines.append(
            f"| {workstream} | {len(items)} | {sum(task.effort for task in items):.1f} | {_md_cell(roles)} |"
        )
    lines.append("")

    lines.append("## 4. 任务清单")
    lines.append("")
    wave_map = _wave_map(plan)
    lines.append("| ID | 任务 | 阶段 | 波次 | 角色 | 工期 | 置信度 | 优先级 | 前置 | 交付物 | 写域 |")
    lines.append("| --- | --- | --- | --- | --- | ---: | --- | --- | --- | --- | --- |")
    for task in plan.tasks:
        deps = "、".join(task.depends_on) if task.depends_on else "—"
        wave = wave_map.get(task.id, {})
        wave_label = f"{wave.get('id', '—')}" if wave else "—"
        if wave.get("parallelizable"):
            wave_label += "（P）"
        scope = "、".join(task.scope_paths) if task.scope_known else "未提供"
        lines.append(
            f"| {task.id} | {_md_cell(task.title)} | {_phase_label(task.phase)} | {wave_label} | {_md_cell(task.role)} | "
            f"{task.effort:.1f} | {task.estimate_confidence} | {task.priority} | {_md_cell(deps)} | {_md_cell(task.deliverable)} | {_md_cell(scope)} |"
        )
    lines.append("")
    lines.append("> 波次表示依赖图上的执行批次；`（P）` 表示该波次存在可并行任务，实际并发仍受 Agent 容量约束。")
    lines.append("")

    lines.append("## 5. 追溯与覆盖矩阵")
    lines.append("")
    lines.append("### 5.1 需求覆盖矩阵")
    lines.append("")
    traceability = build_traceability(plan)
    traceability_rows = traceability["requirements"]
    if requirement_context:
        lines.append("| 需求 ID | 需求摘要 | 设计任务 | 实现任务 | 验证任务 | 验证方式 | 验证语句 | 验证契约 | 覆盖状态 |")
        lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
        for row in traceability_rows:
            req_id = row["id"]
            design_ids = row["design_task_ids"]
            impl_ids = row["implementation_task_ids"]
            verification_ids = row["verification_task_ids"]
            gap_ids = row.get("verification_gap_task_ids", [])
            candidate_ids = row["candidate_test_ids"]
            candidate_has_evidence = any(
                task.id in candidate_ids
                and (task.verification_commands or task.verification_probes)
                for task in plan.tasks
            )
            if verification_ids:
                verification_cell = "、".join(verification_ids)
            elif gap_ids:
                verification_cell = "、".join(gap_ids) + "（缺口补齐）"
            else:
                verification_cell = (
                    "候选：" + "、".join(candidate_ids)
                    + ("（有命令/探针）" if candidate_has_evidence else "（待补）")
                    if candidate_ids else "—"
                )
            method = str(row.get("verification_method", "") or "—")
            statement = _md_cell(str(row.get("verification_statement", "") or "—")[:90])
            lines.append(
                f"| {_md_cell(req_id)} | {_md_cell(str(row.get('text', ''))[:140])} | "
                f"{'、'.join(design_ids) or '—'} | {'、'.join(impl_ids) or '—'} | "
                f"{verification_cell} | {_md_cell(method)} | {statement} | "
                f"{row['verification_contract']} | {row['status']} |"
            )
        lines.append("")
        lines.append("> “验证任务”优先取需求表中直接映射的验证任务；没有直接映射时显示“缺口补齐”任务，仍无时才按关键词给出候选测试，并标注候选是否自带命令/探针。`验证方式/验证语句` 来自规格原文，空值表示规格未定义；`验证契约` 的“可执行”只表示任务带有命令/探针契约，不表示测试已经执行。状态为“待补验证”的需求必须在测试计划评审中补齐正式验证关系。")
    else:
        lines.append("- 输入规格没有显式需求 ID；请用 5.2 的规格条目追溯矩阵做章节级追溯，并人工确认是否需要补需求清单。")
    lines.append("")

    lines.append("### 5.2 规格条目—任务—证据矩阵")
    lines.append("")
    lines.append("| 任务 | 规格章节 | 行号 | 需求 ID | 验收条件数 | 质量门 |")
    lines.append("| --- | --- | ---: | --- | ---: | --- |")
    for task in plan.tasks:
        ref = task.source_refs[0] if task.source_refs else None
        section = ref.section if ref else "—"
        line = ref.line if ref else 0
        lines.append(
            f"| {task.id} | {_md_cell(section)} | {line} | {'、'.join(task.requirement_ids) or '—'} | "
            f"{len(task.acceptance)} | {_md_cell(task.quality_gate or '—')} |"
        )
    lines.append("")
    lines.append("### 5.3 覆盖缺口")
    lines.append("")
    gaps = traceability["gaps"]
    unassigned_ids = gaps["unassigned_requirement_ids"]
    missing_verification_ids = gaps["pending_verification_ids"]
    if unassigned_ids:
        lines.append("- 未分配实现任务的需求：" + "、".join(unassigned_ids))
    if missing_verification_ids:
        lines.append("- 尚无直接验证任务的需求：" + "、".join(missing_verification_ids))
    if gaps["missing_command_ids"]:
        lines.append("- 已有验证任务但缺命令/探针的需求：" + "、".join(gaps["missing_command_ids"]))
    if not unassigned_ids and not missing_verification_ids:
        lines.append("- 当前没有显式实现/验证映射缺口；仍需在测试评审中确认候选验证关系。")
    lines.append("")

    lines.append("## 6. 任务明细与追溯")
    lines.append("")
    for task in plan.tasks:
        lines.append(f"### {task.id} · {task.title}")
        lines.append("")
        lines.append(f"- 阶段/里程碑：{_phase_label(task.phase)} / {task.milestone or '—'}")
        lines.append(f"- 工作流/角色：{task.workstream} / {task.role}")
        lines.append(f"- 工期/置信度：{task.effort:.1f} 人日 / {task.estimate_confidence}")
        if task.estimate_low and task.estimate_high:
            lines.append(
                f"- 估算区间：{task.estimate_low:.1f}–{task.estimate_high:.1f} 人日"
                "（由置信度带生成的乐观/悲观边界）"
            )
        lines.append(f"- 优先级：{task.priority}")
        wave = wave_map.get(task.id, {})
        if wave:
            if wave.get("parallelizable"):
                parallel = "，可与同波次任务并行（受 Agent 容量约束）"
            elif wave.get("scope_conflicts"):
                parallel = "，本波存在写域冲突，按串行顺序启动"
            elif wave.get("scope_unknown_tasks"):
                parallel = "，本波存在写域未确认任务，按严格串行启动"
            else:
                parallel = ""
            lines.append(f"- 执行波次：{wave.get('id', '—')}（{wave.get('entry_criteria', '')}）{parallel}")
        downstream = _downstream_ids(plan, task.id)
        lines.append(
            f"- 交接契约：上游 {('、'.join(task.depends_on) or '无')}；"
            f"下游 {('、'.join(downstream) or '阶段门/交付')}；"
            f"复核 {task.quality_gate or '任务级评审'}"
        )
        if task.requirement_ids:
            lines.append(f"- 覆盖需求：{'、'.join(task.requirement_ids)}")
        lines.append(f"- 质量门：{task.quality_gate or '—'}")
        lines.append(f"- 估算依据：{task.estimate_basis or '—'}")
        lines.append(f"- 交付物：{task.deliverable or '—'}")
        if task.scope_known:
            lines.append(f"- 写作用域：{'、'.join(task.scope_paths)}")
        else:
            lines.append("- 写作用域：规格未提供显式路径（未参与同波冲突判定）")
        lines.append(f"- 输入契约：{'；'.join(task.input_contract) or '—'}")
        lines.append(f"- 输出契约：{'；'.join(task.output_contract) or '—'}")
        lines.append(f"- 计划理由：{task.planning_rationale or '—'}")
        lines.append("")
        lines.append(f"**描述**：{task.description}")
        lines.append("")
        if task.verification_method or task.verification_statement:
            lines.append("**验证证据契约**")
            lines.append("")
            lines.append(f"- 方法：{task.verification_method or '未指定'}")
            lines.append(f"- 验证语句：{task.verification_statement or '未指定'}")
            lines.append(f"- 环境：{task.verification_environment or '未提供，需在验证计划评审中补齐'}")
            lines.append(f"- 可执行命令/基准：{'；'.join(task.verification_commands) or '未提供，禁止用代码审阅替代真实探针'}")
            lines.append(f"- 测试探针/用例：{'；'.join(task.verification_probes) or '未提供测试文件或用例'}")
            if task.evidence_required:
                lines.append("- 证据要求：")
                for item in task.evidence_required[:6]:
                    lines.append(f"  - {item}")
            lines.append("")
        lines.append("**验收条件**")
        lines.append("")
        for index, item in enumerate(task.acceptance, start=1):
            lines.append(f"{index}. {item}")
        lines.append("")
        if task.depends_on:
            lines.append("**前置依赖与理由**")
            lines.append("")
            lines.append("| 前置 | 理由 |")
            lines.append("| --- | --- |")
            for dep in task.depends_on:
                reason = task.dependency_rationale.get(dep, "由任务依赖图约束。")
                lines.append(f"| {dep} | {_md_cell(reason)} |")
            lines.append("")
        if task.risk:
            lines.append(f"**风险提示**：{task.risk}")
            lines.append("")
        lines.append("**规格出处**")
        lines.append("")
        for ref in task.source_refs:
            quote = ref.quote.replace("\n", " ")
            if len(quote) > 220:
                quote = quote[:217] + "..."
            lines.append(
                f"- `{ref.section}`（第 {ref.line} 行）："
                f"{'（派生说明，非规格原文）' if getattr(ref, 'derived', False) else ''}{quote}"
            )
        lines.append("")

    lines.append("## 7. 阶段门与质量门")
    lines.append("")
    if plan.quality_gates:
        lines.append("| 门 | 阶段 | 覆盖任务 | 通过标准 | 最晚完成 |")
        lines.append("| --- | --- | --- | --- | ---: |")
        for gate in plan.quality_gates:
            lines.append(
                f"| {gate.get('id')} | {gate.get('phase_label')} | {'、'.join(gate.get('tasks', []))} | "
                f"{_md_cell(_join_criteria(gate.get('criteria', [])))} | {gate.get('finish', 0):.1f} 人日 |"
            )
        lines.append("")
        lines.append("> 质量门未通过时，后继阶段不得开工；需要偏差审批时在变更记录中登记，不得口头放行。")
    else:
        lines.append("- 未生成阶段门；请检查任务是否包含 design/implementation/verification/delivery 阶段。")
    lines.append("")

    lines.append("## 8. 风险登记")
    lines.append("")
    if plan.risks:
        lines.append("| 风险 ID | 关联任务 | 风险 | 等级 | 责任角色 | 缓解措施 |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for risk in plan.risks:
            lines.append(
                f"| {risk.get('id')} | {risk.get('task') or '—'} | {_md_cell(risk.get('description', ''))} | "
                f"{risk.get('severity')} | {_md_cell(risk.get('owner', '—'))} | {_md_cell(risk.get('mitigation', ''))} |"
            )
    else:
        lines.append("- 未识别到显式任务风险；仍需在项目风险登记册中记录外部依赖与环境风险。")
    lines.append("")

    lines.append("## 9. 估算、假设与变更控制")
    lines.append("")
    lines.append("**估算与缓冲**")
    lines.append("")
    lines.append(f"- 总工作量：{plan.metrics.get('total_effort', 0):.1f} 人日。")
    lines.append(f"- 管理储备：{plan.metrics.get('contingency_days', 0):.1f} 人日（总工作量的 15%）。")
    lines.append(f"- 估算置信度分布：{plan.metrics.get('estimate_confidence', {})}。")
    calibration = (plan.context or {}).get("calibration")
    if calibration:
        lines.append(
            f"- 实际工时回填：匹配 {calibration.get('matched_count', 0)} 条；"
            f"未匹配 {calibration.get('unmatched_count', 0)} 条；"
            f"总工作量 {calibration.get('total_effort_before', 0):.1f} → "
            f"{calibration.get('total_effort_after', 0):.1f} 人日。"
        )
    lines.append("- 置信度为 low 的任务必须在计划评审中重新估算；不得把单点估算当作承诺日期。")
    lines.append("")
    lines.append("**假设**")
    lines.append("")
    for assumption in plan.assumptions:
        lines.append(f"- {assumption}")
    lines.append("")
    lines.append("**变更控制**")
    lines.append("")
    change = (plan.context or {}).get("change_control")
    if change:
        lines.append(
            f"- 基线：`{change.get('baseline_file')}`；新增 {change.get('added_count', 0)}，"
            f"删除 {change.get('removed_count', 0)}，未变 {change.get('unchanged_count', 0)}。"
        )
        if change.get("added"):
            lines.append(f"- 新增稳定任务键：{', '.join(change['added'])}。")
        if change.get("removed"):
            lines.append(f"- 删除稳定任务键（需确认是否范围缩减或遗漏）：{', '.join(change['removed'])}。")
    lines.append("1. 规格变更后重新运行 CLI，生成新的任务分解与编排文档，并对比输入指纹和任务差异。")
    lines.append("2. 需求、验收条件、依赖或角色发生变化时，先更新对应任务及其质量门，再更新排期。")
    lines.append("3. 任何手工调整必须记录理由、影响的任务 ID 与审批人；禁止只改 JSON/表格而不改来源。")
    lines.append("4. 发布前核对：输入指纹、需求覆盖缺口、质量门记录、风险登记和回滚演练证据。")
    lines.append("")

    lines.append("## 10. 待确认项")
    lines.append("")
    for warning in plan.warnings:
        lines.append(f"- {warning}")
    if not plan.warnings:
        lines.append("- 无自动生成的结构警告；仍需项目负责人确认范围、人员与外部依赖。")
    lines.append("")
    lines.extend(_render_approvals(plan))
    return "\n".join(lines)


def _render_topology_summary(plan: OrchestrationPlan) -> list[str]:
    topology = plan.topology or {}
    if not topology:
        return []
    scale = topology.get("scale", {})
    policies = topology.get("policies", {})
    gating = policies.get("gating", {})
    gate = topology.get("integration_gate", {})
    organization = topology.get("organization", {})
    layer_chain = " → ".join(
        f"{layer.get('name', '—')}({len(layer.get('agent_ids', []))})"
        for layer in organization.get("layers", [])
    ) or "—"
    entry_task_count = len({
        task_id
        for block in topology.get("blocks", [])
        for task_id in block.get("contract", {}).get("entry_task_ids", [])
    })
    unified_blocks = sum(
        1
        for block in topology.get("blocks", [])
        if block.get("contract", {}).get("boundary_status") == "unified"
    )
    fragmented_blocks = sum(
        1
        for block in topology.get("blocks", [])
        if block.get("contract", {}).get("boundary_status") == "fragmented"
    )
    serial_enabled = (
        "启用"
        if organization.get("serial_plan", {}).get("mode") == "single-dev-serial"
        else "不启用"
    )
    serial_agent = _md_cell(
        organization.get("serial_plan", {}).get("agent_id", "—")
    )
    lines = [
        "### 1.2 规模画像与编排拓扑（建议层）",
        "",
        "| 项目 | 建议 |",
        "| --- | --- |",
        f"| 规模画像 | {_md_cell(scale.get('label', '—'))}（`{_md_cell(scale.get('profile', '—'))}`） |",
        f"| 规模依据 | 任务 {scale.get('task_count', 0)} / 总工作量 {scale.get('total_effort', 0):.1f} 人日 / "
        f"波次 {scale.get('wave_count', 0)} / Agent {scale.get('agent_count', 0)} |",
        f"| 当前最大波次并行 | {scale.get('max_wave_size', 0)}（受 Agent 容量与写域约束） |",
        f"| 建议并行上限 | {gating.get('recommended_parallelism', 1)} 个 worker；硬上限 "
        f"{gating.get('max_parallel_workers', 4)} |",
        f"| 建议组织模式 | {_md_cell(organization.get('recommended_mode', '—'))}；"
        f"Router：{_md_cell(organization.get('router', {}).get('agent_id', '待指定'))} |",
        f"| 集成门 | {_md_cell(gate.get('status', '—'))}；缺失节点："
        f"{_md_cell('、'.join(gate.get('missing_nodes', [])) or '无')} |",
        f"| 功能区块 / 交接 | {len(topology.get('blocks', []))} 个区块 / "
        f"{len(topology.get('handoffs', []))} 条跨区块交接 |",
        f"| 层级链 | {_md_cell(layer_chain)} |",
        f"| 区块边界 | {unified_blocks} 个区块为单入口/单出口；"
        f"{fragmented_blocks} 个区块边界分散；入口任务去重后 {entry_task_count} 个 |",
        f"| 单 Dev 串行 | {serial_enabled}；执行者 {serial_agent} |",
        "",
        "> 这是静态度量得到的编排建议，只读任务图、依赖边和 Agent 分配；"
        "**不改变**任务、依赖、分配或 makespan，也不代表任何 Agent 已启动。",
        "",
    ]
    if scale.get("profile") == "lean":
        lines.append(
            "> 当前排期仍按多角色 DAG 计算；单 Dev 串行是执行组织建议，"
            "不改变上表的 makespan 和波次。"
        )
        lines.append("")
    return lines


def _render_organization(plan: OrchestrationPlan) -> list[str]:
    topology = plan.topology or {}
    organization = topology.get("organization") or {}
    if not organization:
        return []
    router = organization.get("router", {})
    mode = organization.get("recommended_mode", "role-based-dag")
    title = (
        "轻量组织建议（单 Dev 串行 + 集成门）"
        if mode == "single-dev-serial"
        else "分层组织建议（Router → 区块负责人 → Workers）"
    )
    lines = [
        f"### 2.1 {title}",
        "",
        "| 层级 | Agent | 职责边界 | 汇报对象 |",
        "| --- | --- | --- | --- |",
    ]
    layers = organization.get("layers") or []
    if layers:
        for layer in layers:
            agent_ids = layer.get("agent_ids", [])
            lines.append(
                f"| L{layer.get('level', '—')} {_md_cell(layer.get('name', '—'))} | "
                f"{_md_cell('、'.join(agent_ids) or '待指定')} | "
                f"{_md_cell(layer.get('scope', '—'))} | "
                f"{_md_cell(layer.get('reports_to') or '—')} |"
            )
    else:
        lines.append(
            f"| Router | {_md_cell(router.get('agent_id', '待指定'))} | "
            f"{_md_cell(router.get('basis', '由现有角色候选；不新增虚构管理岗。'))} | — |"
        )
    lines.append("")
    if mode == "single-dev-serial":
        serial = organization.get("serial_plan", {})
        order = serial.get("implementation_order") or serial.get("task_order", [])
        lines.append(
            f"- 单 Dev 候选：{_md_cell(serial.get('agent_id', '待指定'))}；"
            f"并行度 {serial.get('parallelism', 1)}；"
            f"按需支持：{_md_cell('、'.join(serial.get('support_agent_ids', [])) or '无')}。"
        )
        lines.append(
            f"- 实现串行顺序（前 12 个任务）：{_short_ids(order, 12) if order else '—'}；"
            f"完整顺序见 `orchestration.json` 的 `organization.serial_plan`。"
        )
        lines.append(f"- 串行约束：{_md_cell(serial.get('policy', '—'))}")
        lines.append(f"- 自检要求：{_md_cell(serial.get('self_check', '—'))}")
    for item in organization.get("block_leads", []):
        lines.append(
            f"- 区块负责人 {item.get('block_id', '')}：{_md_cell(item.get('agent_id', '待指定'))}"
            f"（{_md_cell(item.get('role', '—'))}），负责 {_md_cell(item.get('block_name', ''))}；"
            f"汇报给 {_md_cell(item.get('reports_to', '—'))}。"
        )
    workers = organization.get("worker_agent_ids", [])
    if mode == "single-dev-serial":
        lines.append(
            f"- 执行 Agent（单 Dev 及按需支持）：{_md_cell('、'.join(workers) or '—')}；"
            "本模式不设 Router 或区块负责人，由单 Dev 自协调。"
        )
    else:
        lines.append(
            f"- Worker 候选（含兼任区块负责人的执行 Agent）：{_md_cell('、'.join(workers) or '—')}。"
            "区块负责人不是纯管理岗；Router/外部协调者才只做协调和门禁决策。"
        )
    lines.append(f"- 汇报纪律：{_md_cell(organization.get('reporting_policy', ''))}")
    if organization.get("handoff_protocol") and (
        mode != "single-dev-serial" or topology.get("handoffs")
    ):
        lines.append(f"- 交接协议：{_md_cell(organization.get('handoff_protocol', ''))}")
    rights = organization.get("decision_rights", {})
    if rights:
        lines.append(
            "- 决策权："
            + "；".join(
                f"{_md_cell(key)}：{_md_cell('、'.join(value))}"
                for key, value in rights.items()
            )
            + "。"
        )
    lines.append(
        "- 轻量项目采用“单 Dev 串行 + 集成门”；大型项目启用 Router、区块负责人和分层 Workers。"
        "严肃发布、范围变更和高风险回退仍需人工审核。"
    )
    lines.append("")
    return lines


def _render_integration_gate(plan: OrchestrationPlan) -> list[str]:
    gate = (plan.topology or {}).get("integration_gate") or {}
    if not gate:
        return []
    nodes = gate.get("nodes", {})
    lines = [
        "### 3.1 集成门与回退路径（建议层）",
        "",
        "| 集成节点 | 状态 | 现有任务 |",
        "| --- | --- | --- |",
    ]
    for key, label in (
        ("api_contract", "API/契约"),
        ("e2e", "E2E/端到端"),
        ("review", "独立 Review"),
    ):
        ids = nodes.get(key, [])
        lines.append(
            f"| {label} | {'已识别' if ids else '缺失'} | {_short_ids(ids, 8) if ids else '—（不补造节点）'} |"
        )
    lines.append("")
    lines.append(f"- 集成门状态：`{gate.get('status', 'missing')}`。")
    lines.append(
        f"- Review 所有者：`{_md_cell(gate.get('review_owner', '待指定'))}`"
        f"（{_md_cell(gate.get('review_owner_status', 'no-review-node'))}）；"
        f"回退状态：`{gate.get('rollback_status', 'review-gate-missing')}`。"
    )
    lines.append(
        f"- 返工入口：{_short_ids(gate.get('rework_entry_task_ids', []), 8) if gate.get('rework_entry_task_ids') else '人工指定（没有可执行 e2e/api 节点）'}。"
    )
    review_gate = gate.get("review_gate", {})
    lines.append(
        f"- Review 决策权：`{review_gate.get('authority', 'manual-required')}`；"
        f"决策集合：{_md_cell('、'.join(review_gate.get('decisions', [])) or '人工决定')}；"
        f"复验必需：{'是' if review_gate.get('re_review_required') else '否'}。"
    )
    lines.append(
        f"- Review 单点：{'是' if review_gate.get('single_rollback_entry') else '否'}；"
        f"现有 review 节点 {len(review_gate.get('task_ids', []))} 个"
        + ("；多个 review 节点必须指定主 review 后再作为统一回退入口。" if not review_gate.get('single_rollback_entry') else "。")
    )
    rollback = gate.get("rollback", {})
    lines.append(
        f"- 回退范围（建议定义，未执行）：`{rollback.get('status', 'undefined')}`；"
        f"受影响任务 {rollback.get('affected_task_count', 0)} 个；"
        f"返工候选 {_short_ids(rollback.get('rework_entry_task_ids', []), 8) if rollback.get('rework_entry_task_ids') else '人工指定'}。"
    )
    if rollback.get("scope_task_ids"):
        lines.append(
            f"- 回退闭包（显示前 12 个；记录 {len(rollback.get('scope_task_ids', []))} 个 / "
            f"受影响 {rollback.get('affected_task_count', 0)} 个）："
            f"{_short_ids(rollback.get('scope_task_ids', []), 12)}；"
            f"下游影响（显示前 8 个）："
            f"{_short_ids(rollback.get('downstream_impact_task_ids', []), 8) or '—'}。"
        )
    block_scopes = rollback.get("block_scopes", [])
    if block_scopes:
        lines.append(
            f"- 区块级回退：{rollback.get('scoped_block_count', len(block_scopes))} 个受影响区块；"
            "只重跑区块入口及其下游验证，不默认全项目返工。"
        )
        for scope in block_scopes[:6]:
            lines.append(
                f"  - {scope.get('block_id')} {_md_cell(scope.get('block_name', ''))}："
                f"{scope.get('affected_task_count', 0)} 个任务；"
                f"返工入口 {_short_ids(scope.get('rework_entry_task_ids', []), 4) or '—'}。"
            )
    lines.append(f"- {_md_cell(gate.get('policy', ''))}")
    if gate.get("missing_nodes"):
        lines.append(
            "- **缺口**：缺少 "
            + "、".join(gate["missing_nodes"])
            + " 节点；下游可采用人工 Review/验收替代，但不能把“节点缺失”写成“已通过”。"
        )
    lines.append("")
    return lines


def _render_blocks(plan: OrchestrationPlan) -> list[str]:
    topology = plan.topology or {}
    blocks = topology.get("blocks", [])
    if not blocks:
        return []
    lines = [
        "### 4.2 功能区块与交接边界",
        "",
        "| 区块 | 名称 | 任务 | 工作量 | 负责人候选 | 入口任务 | 出口任务 | 入边区块 | 出边区块 |",
        "| --- | --- | --- | ---: | --- | --- | --- | --- | --- |",
    ]
    for block in blocks:
        lead = block.get("lead_candidate", {})
        contract = block.get("contract", {})
        boundary = contract.get("boundary_status", "")
        entry_text = _short_ids(contract.get("entry_task_ids", []), 4) or "—"
        exit_text = _short_ids(contract.get("exit_task_ids", []), 4) or "—"
        if boundary == "fragmented":
            entry_text += "（分散）"
            exit_text += "（分散）"
        lines.append(
            f"| {block.get('id')} | {_md_cell(block.get('name', ''))} | "
            f"{_short_ids(block.get('task_ids', []), 12)} | {block.get('effort', 0):.1f} | "
            f"{_md_cell(lead.get('agent_id', '待指定'))} | "
            f"{entry_text} | {exit_text} | "
            f"{'、'.join(block.get('incoming', [])) or '—'} | "
            f"{'、'.join(block.get('outgoing', [])) or '—'} |"
        )
    lines.append("")
    if any(len(block.get("task_ids", [])) > 12 for block in blocks):
        lines.append("> 任务列超过 12 个时只显示前 12 个；完整任务清单见 `orchestration.json`。")
        lines.append("")
    handoffs = topology.get("handoffs", [])
    if handoffs:
        lines.append("| 从 | 到 | 依赖边 | 任务对（最多 8 条） | 目标入口任务 | 交付契约摘要 |")
        lines.append("| --- | --- | ---: | --- | --- | --- |")
        for item in handoffs[:12]:
            pairs = "；".join(
                f"{pair.get('from')}→{pair.get('to')}"
                for pair in item.get("task_pairs", [])
            ) or "—"
            artifacts = "；".join(item.get("artifact_contracts", [])) or "—"
            lines.append(
                f"| {item.get('from_block')} | {item.get('to_block')} | "
                f"{item.get('edge_count', 0)} | {_md_cell(pairs)} | "
                f"{_short_ids(item.get('entry_task_ids', []), 4) or '—'} | "
                f"{_md_cell(artifacts)} |"
            )
        lines.append("")
        if len(handoffs) > 12:
            lines.append(f"> 仅显示前 12 条跨区块交接，共 {len(handoffs)} 条；完整数据见 `orchestration.json`。")
            lines.append("")
    else:
        lines.append("- 未发现跨区块依赖；每个区块可以按各自门禁独立推进。")
        lines.append("")
    bypass_items = [
        item for item in handoffs
        if item.get("boundary_bypass_task_ids") or item.get("exit_bypass_task_ids")
    ]
    if bypass_items:
        lines.append(
            "- **边界缺口**："
            f"{len(bypass_items)} 条跨区块交接绕过了区块入口或出口任务；"
            "执行前必须合并边界、增加入口适配任务，或由人工确认直接依赖。"
        )
        for item in bypass_items[:5]:
            lines.append(
                f"  - {item.get('from_block')}→{item.get('to_block')}："
                f"入口 bypass {_short_ids(item.get('boundary_bypass_task_ids', []), 4) or '无'}；"
                f"出口 bypass {_short_ids(item.get('exit_bypass_task_ids', []), 4) or '无'}。"
            )
        lines.append("")
    lines.append(
        "> 区块按现有 `workstream` 聚合，不重新切分任务；跨区块交接以真实依赖边和任务契约为证据。"
        "`fragmented` 或 bypass 是**需人工收敛的边界缺口**，不能当成已满足统一入口。"
    )
    lines.append("")
    return lines


def _render_context_policy(plan: OrchestrationPlan) -> list[str]:
    policies = (plan.topology or {}).get("policies") or {}
    if not policies:
        return []
    context = policies.get("context", {})
    report = policies.get("report", {})
    gating = policies.get("gating", {})
    budget = context.get("budget", {})
    report_levels = "；".join(
        f"{item.get('level')} ≤ {item.get('max_lines')} 行"
        for item in report.get("summary_levels", [])
    ) or "—"
    lines = [
        "### 8.1 上下文与报告预算（执行建议）",
        "",
        f"- 任务上下文：{_md_cell(context.get('task_context', '—'))}。",
        f"- 禁止加载：{_md_cell('、'.join(context.get('do_not_load', [])) or '—')}。",
        f"- 上下文检查点：{_md_cell(context.get('checkpoint', '—'))}。",
        f"- 摘要层级：{_md_cell(' → '.join(context.get('summary_hierarchy', [])) or '—')}。",
        f"- 建议预算：任务输入文件 ≤ {budget.get('max_task_input_files', '—')}；"
        f"依赖回执 ≤ {budget.get('max_dependency_receipts', '—')}；"
        f"历史任务 ≤ {budget.get('max_history_tasks', '—')}；"
        f"任务回执 ≤ {budget.get('max_task_report_lines', '—')} 行；"
        f"区块摘要 ≤ {budget.get('max_block_summary_lines', '—')} 行；"
        f"项目摘要 ≤ {budget.get('max_program_summary_lines', '—')} 行。"
        f"（{_md_cell(budget.get('basis', '建议值'))}）",
        f"- Worker 回执字段：{_md_cell('、'.join(report.get('worker_fields', [])) or '—')}。",
        f"- 报告分级：{_md_cell(report_levels)}。",
        f"- 去重：{_md_cell(report.get('dedupe', '—'))}。",
        f"- 状态更新：{_md_cell(report.get('status_updates', '—'))}；"
        f"日志策略：{_md_cell(report.get('full_logs', '—'))}。",
        f"- 条件门：{_md_cell(gating.get('conditional_gate', '—'))}",
        f"- 并行上限：{gating.get('recommended_parallelism', 1)} 个 worker；"
        f"硬上限 {gating.get('max_parallel_workers', 4)}。",
        f"- 人工审批：{_md_cell(gating.get('human_approval', '—'))}。",
    ]
    decisions = gating.get("human_decision_points", [])
    if decisions:
        lines.append(
            "- 人工决策点："
            + "；".join(
                f"{item.get('id')} {item.get('decision')}（{item.get('when')}，"
                f"负责人 {item.get('owner')}）"
                for item in decisions
            )
            + "。"
        )
    lines.extend([
        "",
        "> 以上是给下游编排器的执行约束建议，不是本模块的运行日志；"
        "本模块不启动 Agent、不轮询、不持有任务状态。",
        "",
    ])
    return lines


def render_orchestration_md(plan: OrchestrationPlan) -> str:
    lines: list[str] = []
    digest = plan.input_digest[:12] if plan.input_digest else "未记录"
    pack_stats = _execution_pack_stats(plan)
    lines.extend(_frontmatter(plan, "orchestration"))
    lines.append(f"# {plan.project} 任务编排文档")
    lines.append("")
    lines.append(f"> 输入规格：{plan.spec_title}")
    lines.append(f"> 生成时间：{plan.generated_at}")
    lines.append(f"> 输入指纹：sha256:{digest}")
    lines.append("> 输出模式：资源受限排期 + 阶段门/质量门 + 计划审计 + 执行波次 + 风险登记 + 估算缓冲")
    if plan.metrics.get("spec_type"):
        lines.append(f"> 规格类型：{plan.metrics['spec_type']}")
    lines.append("")

    lines.append("## 1. 编排结果摘要")
    lines.append("")
    lines.append("| 指标 | 值 | 说明 |")
    lines.append("| --- | --- | --- |")
    control = document_control(plan, "orchestration")
    lines.append(f"| 规格版本 | {_md_cell(str(control['spec_version']))} | 输入 frontmatter/元数据；无版本时用 input_digest |")
    lines.append(f"| Schema 版本 | {_md_cell(str(control['schema_version']))} | 输出结构版本 |")
    lines.append(f"| 任务数 | {plan.metrics.get('task_count', 0)} | 已通过结构/来源/验收校验 |")
    lines.append(
        f"| 执行包完备度 | DoR {pack_stats['dor_ready']}/{pack_stats['total']} · "
        f"DoD {pack_stats['dod_ready']}/{pack_stats['total']} | "
        f"规格验收基线 {pack_stats['spec_acceptance_total']} 条；"
        f"写域未声明 {pack_stats['scope_unknown']} 个；缺验证契约 {pack_stats['verification_missing']} 个；"
        "逐任务见附录 A |"
    )
    total_capacity = sum(max(1, int(agent.capacity)) for agent in plan.agents)
    lines.append(
        f"| Agent 数 | {len(plan.agents)} | 总并发槽位 {total_capacity}；capacity 默认 1，表示单人串行 |"
    )
    approval_summary = (plan.context or {}).get("approval_summary") or {}
    lines.append(
        f"| 签核状态 | {_md_cell(approval_summary.get('status', 'missing'))} | "
        "人工签核记录；自动审计不能替代批准 |"
    )
    lines.append(f"| 总工作量 | {plan.metrics.get('total_effort', 0):.1f} 人日 | 不含管理储备 |")
    est_range = plan.metrics.get("estimate_range", {})
    lines.append(
        f"| 总工作量区间 | {est_range.get('optimistic', plan.metrics.get('total_effort', 0)):.1f}–"
        f"{est_range.get('pessimistic', plan.metrics.get('total_effort', 0)):.1f} 人日 | "
        "按置信度带生成的乐观/悲观边界，不是统计置信区间 |"
    )
    lines.append(f"| 完工时间（makespan） | {plan.makespan:.1f} 人日 | 资源受限排期结果 |")
    lines.append(f"| 管理储备 | {plan.metrics.get('contingency_days', 0):.1f} 人日 | 总工作量的 15% |")
    lines.append(f"| 计划周期（含储备） | {plan.metrics.get('planned_makespan', plan.makespan):.1f} 人日 | 管理储备按平均并行度折算后叠加 |")
    if plan.metrics.get("calendar_start"):
        lines.append(
            f"| 日历参考 | {_md_cell(plan.metrics['calendar_start'])} → "
            f"{_md_cell(plan.metrics.get('calendar_finish', ''))} | "
            "按工作日日历映射；是展示口径，不改变 makespan |"
        )
    lines.append(f"| 平均并行度 | {plan.metrics.get('avg_parallelism', 0):.2f} | 总工作量 / makespan |")
    lines.append(f"| 逻辑关键链长度 | {plan.critical_length:.1f} 人日 | 不考虑资源竞争的依赖最长链 |")
    lines.append(f"| 资源等待 | {plan.metrics.get('resource_wait', 0):.1f} 人日 | makespan 与逻辑关键链的差值 |")
    lines.append(f"| 瓶颈 Agent | {plan.metrics.get('bottleneck_agent', '—')} | 利用率最高的执行角色 |")
    confidence = plan.metrics.get("estimate_confidence", {})
    lines.append(f"| 估算置信度 | high {confidence.get('high', 0)} / medium {confidence.get('medium', 0)} / low {confidence.get('low', 0)} | 需要低置信度任务在评审中重估 |")
    lines.append(f"| 执行波次 | {len(plan.execution_waves)} | 依赖图上的可并行派发批次 |")
    readiness = plan.readiness or {}
    audit = plan.audit or {}
    lines.append(
        f"| 规格就绪 | {_governance_label(readiness.get('status', ''))} / {readiness.get('score', 0):.1f} | "
        f"{_md_cell(readiness.get('summary', '未执行规格就绪检查'))} |"
    )
    lines.append(
        f"| 计划审计 | {_governance_label(audit.get('status', ''))} / {audit.get('score', 0):.1f} | "
        f"{_md_cell(audit.get('summary', '未执行计划审计'))} |"
    )
    release = audit.get("release_baseline", {}) or {}
    lines.append(
        f"| 发布基线 | {_md_cell(release.get('label', '未判定'))} | "
        f"验证任务 {release.get('verification_tasks_with_evidence', 0)}/{release.get('verification_tasks', 0)} 带可执行命令/探针 |"
    )
    lines.append("")

    lines.append("### 1.1 规格就绪门（RG-1）")
    lines.append("")
    if readiness:
        lines.append(
            f"**结论：{_governance_label(readiness.get('status', ''))}；"
            f"就绪分 {readiness.get('score', 0):.1f}/100。**"
        )
        lines.append("")
        lines.extend(_check_table(readiness.get("checks", [])))
        lines.append("")
        if readiness.get("blockers"):
            lines.append("**阻塞项**：" + "；".join(str(item) for item in readiness["blockers"]))
            lines.append("")
    else:
        lines.append("- 未执行规格就绪检查；建议由调用方在 `analyze_spec` 后传入 `readiness`。")
        lines.append("")

    lines.extend(_render_topology_summary(plan))

    lines.append("## 2. 角色、责任与 RACI")
    lines.append("")
    accountable = str((plan.context or {}).get("accountable", "") or "").strip()
    owner_label = accountable or "项目负责人（待指定）"
    lines.append("| Agent | 名称 | 角色 | 技能 | 效率 | 容量 | 分配任务 | 项目负责人 |")
    lines.append("| --- | --- | --- | --- | ---: | ---: | --- | --- |")
    for agent in plan.agents:
        items = [item for item in plan.assignments if item.agent_id == agent.id]
        task_names = "、".join(item.task_id for item in items) or "—"
        lines.append(
            f"| {agent.id} | {_md_cell(agent.name)} | {_md_cell(agent.role)} | {_md_cell('、'.join(agent.skills))} | "
            f"{agent.efficiency:.2f} | {max(1, int(agent.capacity))} | {_md_cell(task_names)} | "
            f"{_md_cell(accountable or '待项目指派')} |"
        )
    lines.append("")
    role_set = sorted({agent.role for agent in plan.agents})
    lines.append("**RACI（R=负责执行，A=最终批准，C=需咨询，I=需知会）**")
    lines.append("")
    lines.append("| 角色 | 设计与契约 | 实现 | 验证 | 交付与发布 | 实际任务数 |")
    lines.append("| --- | --- | --- | --- | --- | ---: |")
    # A 是治理责任，不应由“任务数最多”的执行角色自动兼任。
    lines.append(f"| {_md_cell(owner_label)} | A | A | A | A | 0 |")
    support_by_phase = {
        "design": {"test-engineer", "docs-engineer", "release-manager", "security-engineer"},
        "implementation": {"test-engineer", "docs-engineer", "release-manager", "security-engineer"},
        "verification": {"api-engineer", "core-engineer", "security-engineer", "docs-engineer"},
        "delivery": {"api-engineer", "core-engineer", "test-engineer", "security-engineer", "data-engineer", "cli-engineer"},
    }
    for role in role_set:
        def mark(phase: str) -> str:
            has_task = any(task.phase == phase and task.role == role for task in plan.tasks)
            if has_task:
                return "R"
            if role in support_by_phase.get(phase, set()):
                return "C"
            return "I"
        task_count = sum(1 for task in plan.tasks if task.role == role)
        lines.append(
            f"| {role} | {mark('design')} | {mark('implementation')} | {mark('verification')} | "
            f"{mark('delivery')} | {task_count} |"
        )
    lines.append("")
    lines.append(
        f"> RACI 依据实际任务阶段和角色分配生成；A 由 {owner_label} 承担。"
        + (
            "具名审批人来自 --approver/--owner 输入。"
            if accountable
            else "开工前必须把“待指定”替换为具名审批人，可通过 --approver 或 --owner 传入。"
        )
    )
    lines.append("")

    lines.extend(_render_organization(plan))

    lines.append("## 3. 里程碑与阶段门")
    lines.append("")
    if plan.quality_gates:
        lines.append("| 门 | 阶段 | 覆盖任务 | 通过标准 | 最晚完成 |")
        lines.append("| --- | --- | --- | --- | ---: |")
        for gate in plan.quality_gates:
            lines.append(
                f"| {gate.get('id')} | {gate.get('phase_label')} | {'、'.join(gate.get('tasks', []))} | "
                f"{_md_cell(_join_criteria(gate.get('criteria', [])))} | {gate.get('finish', 0):.1f} 人日 |"
            )
        lines.append("")
    else:
        lines.append("- 未生成阶段门；请检查任务阶段字段。")
        lines.append("")

    lines.extend(_render_integration_gate(plan))

    lines.append("## 4. 排期表")
    lines.append("")
    wave_map = _wave_map(plan)
    lines.append("| 任务 | 名称 | 阶段 | 波次 | Agent | 开始 | 完成 | 工期 | 置信度 | 质量门 |")
    lines.append("| --- | --- | --- | --- | --- | ---: | ---: | ---: | --- | --- |")
    for item in plan.assignments:
        task = plan.task_by_id(item.task_id)
        wave_label = wave_map.get(task.id, {}).get("id", "—")
        lines.append(
            f"| {item.task_id} | {_md_cell(task.title)} | {_phase_label(task.phase)} | {wave_label} | {item.agent_id} | "
            f"{item.start:.1f} | {item.finish:.1f} | {item.duration:.1f} | {task.estimate_confidence} | {_md_cell(task.quality_gate or '—')} |"
        )
    lines.append("")
    lines.append("> 时间单位为人日，从第 0 天开始；未映射项目日历、节假日和评审等待。")
    lines.append("")

    lines.append("### 4.1 执行波次与并行批次")
    lines.append("")
    if plan.execution_waves:
        lines.append("| 波次 | 任务 | 角色 | 工作量（人日） | 可并行 | 写域冲突 | 入口/出口条件 |")
        lines.append("| --- | --- | --- | ---: | --- | ---: | --- |")
        for wave in plan.execution_waves:
            conflict_count = len(wave.get("scope_conflicts", []))
            lines.append(
                f"| {wave.get('id')} | {'、'.join(wave.get('tasks', []))} | "
                f"{_md_cell('、'.join(wave.get('roles', [])))} | {wave.get('effort', 0):.1f} | "
                f"{'是' if wave.get('parallelizable') else '否'} | {conflict_count} | "
                f"{_md_cell(str(wave.get('entry_criteria', '')) + ' / ' + str(wave.get('exit_criteria', '')))} |"
            )
        lines.append("")
        lines.append("> 波次只表示依赖图上的候选批次；写域未知或重叠的波次已在排期中强制串行，实际开始时间以第 4 节排期为准。")
        lines.append("")
        lines.append("#### 4.1.1 写域覆盖与冲突")
        lines.append("")
        lines.append("| 波次 | 已知写域任务 | 未确认写域任务 | 冲突 | 建议 |")
        lines.append("| --- | --- | --- | --- | --- |")
        for wave in plan.execution_waves:
            conflicts = wave.get("scope_conflicts", [])
            known = wave.get("scope_known_tasks", [])
            unknown = wave.get("scope_unknown_tasks", [])
            detail = "；".join(
                f"{item.get('tasks', ['—'])[0]} ↔ {item.get('tasks', ['—'])[1]}："
                f"{'、'.join(item.get('paths', []))}"
                for item in conflicts
            ) or "无"
            lines.append(
                f"| {wave.get('id')} | {'、'.join(known) or '—'} | "
                f"{'、'.join(unknown) or '—'} | {_md_cell(detail)} | "
                f"{'串行/缩窄写域' if conflicts else '必须串行（写域未确认）' if unknown else '可并行（受 Agent 容量约束）'} |"
            )
        lines.append("")
        lines.append("> 写域只来自规格中显式出现的文件/目录路径；规格未提供路径时不会凭空推断，也不会制造假冲突。")
    else:
        lines.append("- 未生成执行波次；请检查任务依赖图。")
    lines.append("")

    lines.extend(_render_blocks(plan))

    lines.append("## 5. 关键链")
    lines.append("")
    lines.append("按依赖与工期加权的最长链（逻辑关键链，不等同于资源受限后的实际完工路径）：")
    lines.append("")
    lines.append("```text")
    cursor = 0.0
    for task_id in plan.critical_path:
        task = plan.task_by_id(task_id)
        cursor += task.effort
        lines.append(f"{task_id} {task.title}  (累计 {cursor:.1f} 人日)")
    lines.append("```")
    lines.append("")

    lines.append("## 6. Agent 负载与资源平衡")
    lines.append("")
    lines.append("| Agent | 忙碌人日 | 利用率 | 任务 | 备注 |")
    lines.append("| --- | ---: | ---: | --- | --- |")
    for agent in plan.agents:
        items = [item for item in plan.assignments if item.agent_id == agent.id]
        busy = sum(item.duration for item in items)
        utilization = plan.metrics.get("agent_utilization", {}).get(agent.id, 0)
        task_names = "、".join(item.task_id for item in items) or "—"
        note = "最高负载" if agent.id == plan.metrics.get("bottleneck_agent") else ""
        if note and utilization >= 0.9:
            note = "瓶颈资源"
        lines.append(f"| {agent.id} | {busy:.1f} | {utilization:.0%} | {task_names} | {note} |")
    lines.append("")
    bottleneck = plan.metrics.get("bottleneck_agent")
    if bottleneck:
        lines.append(f"**资源平衡建议**：当前瓶颈是 `{bottleneck}`。优先把可拆分的测试/文档任务转给第二责任人，或增加同角色并行资源；不要通过压缩单任务工期来掩盖资源等待。")
        lines.append("")

    lines.append("## 7. 风险登记")
    lines.append("")
    if plan.risks:
        lines.append("| 风险 ID | 关联任务 | 风险 | 等级 | 责任角色 | 缓解措施 |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for risk in plan.risks:
            lines.append(
                f"| {risk.get('id')} | {risk.get('task') or '—'} | {_md_cell(risk.get('description', ''))} | "
                f"{risk.get('severity')} | {_md_cell(risk.get('owner', '—'))} | {_md_cell(risk.get('mitigation', ''))} |"
            )
    else:
        lines.append("- 未识别到显式任务风险；仍需在项目风险登记册中记录外部依赖与环境风险。")
    lines.append("")

    lines.append("## 8. 估算、缓冲与假设")
    lines.append("")
    lines.append(f"- 总工作量 {plan.metrics.get('total_effort', 0):.1f} 人日；管理储备 {plan.metrics.get('contingency_days', 0):.1f} 人日。")
    lines.append(f"- 计划周期（含储备）{plan.metrics.get('planned_makespan', plan.makespan):.1f} 人日；这是内部排期口径，不是对外承诺日期。")
    lines.append("- 低置信度任务必须在阶段门评审中重新估算；单点估算不得直接变为合同交付日期。")
    lines.append("")
    for assumption in plan.assumptions:
        lines.append(f"- {assumption}")
    lines.append("")

    lines.extend(_render_context_policy(plan))

    lines.append("## 9. 变更控制与迭代方式")
    lines.append("")
    change = (plan.context or {}).get("change_control")
    if change:
        lines.append(
            f"本版相对基线 `{change.get('baseline_file')}`：新增 {change.get('added_count', 0)}，"
            f"删除 {change.get('removed_count', 0)}，未变 {change.get('unchanged_count', 0)}。"
        )
        lines.append("")
    lines.append("1. 规格变更后重新通过 M5 V2 工作流生成新的 `tasks.json` / `orchestration.json`。")
    lines.append("2. 用 `--agents agents.json` 调整角色、效率或增删 Agent，比较 makespan、瓶颈与资源等待变化。")
    lines.append("3. 只改工期估算时，保留任务 ID 与依赖不变，便于对比两版排期。")
    lines.append("4. 每次输出带输入指纹、生成时间与指标，可作为回归基线；不要手工编辑 JSON 后再声称是工具输出。")
    lines.append("5. 发布前核对：质量门签字、风险关闭记录、回滚演练证据和需求覆盖缺口。")
    lines.append("")

    lines.append("## 10. 计划审计与一致性门")
    lines.append("")
    audit = plan.audit or {}
    if audit:
        lines.append(
            f"**结论：{_governance_label(audit.get('status', ''))}；"
            f"审计分 {audit.get('score', 0):.1f}/100。**"
        )
        lines.append("")
        release = audit.get("release_baseline", {}) or {}
        if release:
            lines.append(f"**发布基线：{release.get('label', '未判定')}**")
            lines.append("")
            if release.get("blockers"):
                for item in release["blockers"]:
                    lines.append(f"- {item}")
                lines.append("")
        lines.extend(_check_table(audit.get("checks", [])))
        lines.append("")
        if audit.get("blockers"):
            lines.append("**阻塞项**")
            lines.append("")
            for item in audit["blockers"]:
                lines.append(f"- {item}")
            lines.append("")
        if audit.get("actions"):
            lines.append("**关闭动作**")
            lines.append("")
            for item in audit["actions"]:
                lines.append(f"- {item}")
            lines.append("")
    else:
        lines.append("- 未执行计划审计；不能把当前排期作为承诺基线。")
        lines.append("")

    lines.extend(_model_review_lines(plan))

    lines.append("## 11. 待确认项")
    lines.append("")
    if plan.warnings:
        for warning in plan.warnings:
            lines.append(f"- {warning}")
    else:
        lines.append("- 无自动生成的结构警告；仍需确认人员指派、项目日历与外部依赖。")
    lines.append("")
    lines.extend(_render_approvals(plan, number=12))

    lines.append("## 附录 A. 执行工件与逐任务执行包")
    lines.append("")
    lines.append(
        "本文件是编排与治理基线，不是唯一的执行输入。执行者必须同时取得下表工件；"
        "只持有 `orchestration_md` 时只能做协调，不能据此声称任务可开工或已完成。"
    )
    lines.append("")
    lines.append("### A.1 必需工件")
    lines.append("")
    lines.append("| 工件 | 作用 | 缺失后果 |")
    lines.append("| --- | --- | --- |")
    lines.append(
        "| TaskPlan JSON | 机器契约：任务、依赖、验收、验证字段 | 调度器/执行器无法可靠读取任务边界 |"
    )
    lines.append(
        "| `tasks_md` 第 6 章 | 逐任务完整执行包：输入、输出、验收、验证、出处 | 执行者只能看到排期摘要，无法确认交付物与证据 |"
    )
    lines.append(
        "| `orchestration_md`（本文件） | 组织、阶段门、排期、回退、变更控制 | 缺少协作与门禁约束，任务仍可能执行但不可治理 |"
    )
    lines.append(
        "| 验证证据 | 命令输出、探针结果或人工取证记录 | 任务可以开工，但不能满足 DoD，发布基线保持阻塞 |"
    )
    lines.append(
        "| 人工验证计划 | 需求级方法/语句/命令/探针输入，决定验证任务是否可执行 | 没有它时验证任务只能登记为缺口或人工取证，不能声称自动验证 |"
    )
    lines.append(
        "| 写域映射 | 需求/设计模块声明的 `scope_paths`，决定并行是否安全 | 写域未知的任务按串行执行，避免并发写冲突 |"
    )
    lines.append("")
    lines.append("### A.2 逐任务执行包索引")
    lines.append("")
    lines.append(
        f"共 {pack_stats['total']} 个任务；DoR 可开工 {pack_stats['dor_ready']}，"
        f"DoD 可验收 {pack_stats['dod_ready']}，写域未声明 {pack_stats['scope_unknown']}，"
        f"缺验证契约 {pack_stats['verification_missing']}；"
        f"规格验收基线 {pack_stats['spec_acceptance_total']} 条。"
    )
    lines.append("")
    if pack_stats["spec_acceptance_total"] == 0:
        lines.append(
            "> 规格验收基线为 0：任务级“验收条件”是工具生成的执行提示，不能替代需求验收。"
            "在需求/设计阶段补出可复核验收前，任何任务都不能被判定为完成。"
        )
        lines.append("")
    lines.append(
        "| 任务 | 角色 | 波次 | DoR | DoD | 验证契约 | 完整执行包 |"
    )
    lines.append("| --- | --- | --- | --- | --- | --- | --- |")
    for task in plan.tasks:
        pack = _execution_pack(
            task, spec_acceptance_total=pack_stats["spec_acceptance_total"]
        )
        wave_label = wave_map.get(task.id, {}).get("id", "—")
        lines.append(
            f"| {task.id} | {_md_cell(task.role)} | {wave_label} | "
            f"{_md_cell(pack['dor'])} | {_md_cell(pack['dod'])} | "
            f"{_md_cell(pack['verification'])} | `tasks_md` §6 / {task.id} |"
        )
    lines.append("")
    lines.append(
        "> 本表只做执行入口索引，避免在编排文档中复制 158 份任务正文造成报告洪水；"
        "完整目标、输入、输出、验收条目、验证证据要求、依赖理由和规格原文以 "
        "`tasks_md` 第 6 章与 TaskPlan JSON 为准。`可验收` 只表示契约完整，"
        "不表示证据已经执行或通过。"
    )
    lines.append("")
    return "\n".join(lines)


def _depths(plan: OrchestrationPlan) -> dict[str, int]:
    """任务到根的层级；迭代实现，避免长链文档渲染递归爆栈。"""
    tasks = {task.id: task for task in plan.tasks}
    indegree = {task.id: 0 for task in plan.tasks}
    successors: dict[str, list[str]] = {task.id: [] for task in plan.tasks}
    for task in plan.tasks:
        for dep in task.depends_on:
            if dep not in tasks:
                raise ValueError(f"依赖图引用了不存在的任务：{dep}")
            indegree[task.id] += 1
            successors[dep].append(task.id)

    depth = {task.id: 0 for task in plan.tasks}
    queue = sorted([task_id for task_id, value in indegree.items() if value == 0])
    visited = 0
    while queue:
        current = queue.pop(0)
        visited += 1
        for nxt in sorted(successors.get(current, [])):
            depth[nxt] = max(depth[nxt], depth[current] + 1)
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                queue.append(nxt)
                queue.sort()
    if visited != len(tasks):
        raise ValueError("依赖图存在环")
    return depth


def _text_units(text: str) -> int:
    return sum(2 if ord(ch) > 127 else 1 for ch in text)


def _title_lines(text: str, limit: int = 26, max_lines: int = 2) -> list[str]:
    """把任务标题切成最多两行；按显示宽度计（中文 2 单位、ASCII 1 单位）。"""
    tokens = re.findall(r"[A-Za-z0-9_.-]+|[\u4e00-\u9fff]+|\s+|[^\s]", text)
    lines: list[str] = []
    current = ""
    units = 0
    truncated = False
    for token in tokens:
        if token.isspace():
            if current and not current.endswith(" "):
                current += " "
                units += 1
            continue
        token_units = _text_units(token)
        if token_units > limit:
            if current:
                lines.append(current)
                current = ""
                units = 0
                if len(lines) == max_lines:
                    truncated = True
                    break
            for char in token:
                char_units = _text_units(char)
                if units + char_units > limit:
                    lines.append(current)
                    current = char
                    units = char_units
                    if len(lines) == max_lines:
                        truncated = True
                        break
                else:
                    current += char
                    units += char_units
            if truncated:
                break
            continue
        if units + token_units > limit and current:
            lines.append(current)
            current = token
            units = token_units
            if len(lines) == max_lines:
                truncated = True
                break
        else:
            current += token
            units += token_units
    if len(lines) < max_lines and current:
        lines.append(current)
    if truncated and lines:
        last = lines[-1]
        while last and _text_units(last) > limit - 2:
            last = last[:-1]
        lines[-1] = last + "…"
    return lines or [""]


def _dag_svg(plan: OrchestrationPlan) -> tuple[str, int, int]:
    depth = _depths(plan)
    groups: dict[int, list[str]] = {}
    for task in plan.tasks:
        groups.setdefault(depth[task.id], []).append(task.id)

    node_w, node_h = 168, 68
    column_gap, row_gap = 20, 22
    left, top = 24, 28
    max_count = max(len(items) for items in groups.values())
    height = max(420, top * 2 + max_count * (node_h + row_gap))
    width = left * 2 + (max(depth.values()) + 1) * node_w + max(depth.values()) * column_gap

    positions: dict[str, tuple[float, float]] = {}
    for level, items in groups.items():
        count = len(items)
        block_height = count * node_h + (count - 1) * row_gap
        start_y = (height - block_height) / 2
        for index, task_id in enumerate(items):
            x = left + level * (node_w + column_gap)
            y = start_y + index * (node_h + row_gap)
            positions[task_id] = (x, y)

    critical_edges = {
        (plan.critical_path[index], plan.critical_path[index + 1])
        for index in range(len(plan.critical_path) - 1)
    }

    parts: list[str] = []
    parts.append(
        f'<svg id="dag" viewBox="0 0 {width} {height}" width="100%" height="auto" '
        f'role="img" aria-label="任务依赖图">'
    )
    parts.append(
        '<defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" '
        'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
        '<path d="M 0 0 L 10 5 L 0 10 z" fill="#94a3b8"/></marker>'
        '<marker id="arrow-critical" viewBox="0 0 10 10" refX="9" refY="5" '
        'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
        '<path d="M 0 0 L 10 5 L 0 10 z" fill="#dc2626"/></marker></defs>'
    )

    # 先画边，避免盖住节点。
    for edge in plan.edges:
        sx, sy = positions[edge.source]
        tx, ty = positions[edge.target]
        x1 = sx + node_w
        y1 = sy + node_h / 2
        x2 = tx
        y2 = ty + node_h / 2
        is_critical = (edge.source, edge.target) in critical_edges
        color = "#dc2626" if is_critical else "#cbd5e1"
        marker = "arrow-critical" if is_critical else "arrow"
        width_attr = 2.4 if is_critical else 1.4
        parts.append(
            f'<path class="edge" data-source="{edge.source}" data-target="{edge.target}" '
            f'd="M {x1:.1f} {y1:.1f} C {x1 + 24:.1f} {y1:.1f}, {x2 - 24:.1f} {y2:.1f}, {x2:.1f} {y2:.1f}" '
            f'stroke="{color}" stroke-width="{width_attr}" fill="none" marker-end="url(#{marker})" />'
        )

    for task in plan.tasks:
        x, y = positions[task.id]
        color = WORKSTREAM_COLORS.get(task.workstream, "#64748b")
        is_critical = task.id in plan.critical_path
        assignment = plan.assignment_by_task(task.id)
        lines = _title_lines(task.title)
        stroke = "#dc2626" if is_critical else "#ffffff"
        stroke_width = 2.5 if is_critical else 1
        title_svg = (
            f'<text x="12" y="32" fill="#ffffff" font-size="10" font-weight="600">{html.escape(lines[0])}</text>'
        )
        if len(lines) > 1:
            title_svg += (
                f'<text x="12" y="45" fill="#ffffff" font-size="10" font-weight="600">{html.escape(lines[1])}</text>'
            )
            meta_y = 60
        else:
            meta_y = 48
        parts.append(
            f'<g class="node" data-task="{task.id}" transform="translate({x:.1f},{y:.1f})" '
            f'style="cursor:pointer">'
            f'<rect width="{node_w}" height="{node_h}" rx="10" fill="{color}" '
            f'stroke="{stroke}" stroke-width="{stroke_width}" />'
            f'<text x="12" y="16" fill="#e2e8f0" font-size="9" font-weight="700">{task.id}</text>'
            f'{title_svg}'
            f'<text x="12" y="{meta_y}" fill="#e2e8f0" font-size="9">{html.escape(assignment.agent_id)} · {task.effort:.1f}d</text>'
            f"</g>"
        )
    parts.append("</svg>")
    return "".join(parts), width, height


def _gantt_svg(plan: OrchestrationPlan) -> tuple[str, int, int]:
    lanes = plan.agents
    lane_h = 46
    top = 44
    left = 150
    width = 1120
    chart_w = width - left - 60
    height = top + len(lanes) * lane_h + 30
    span = plan.makespan or 1.0
    scale = chart_w / span

    parts: list[str] = [
        f'<svg id="gantt" viewBox="0 0 {width} {height}" width="100%" height="auto" role="img" aria-label="Agent 甘特图">'
    ]

    # 天刻度
    tick = 0
    while tick <= span + 1e-6:
        x = left + tick * scale
        parts.append(f'<line x1="{x:.1f}" y1="{top - 18}" x2="{x:.1f}" y2="{height - 20}" stroke="#e2e8f0" stroke-width="1" />')
        parts.append(f'<text x="{x:.1f}" y="{top - 24}" fill="#94a3b8" font-size="10" text-anchor="middle">{tick}d</text>')
        tick += 1

    for index, agent in enumerate(lanes):
        y = top + index * lane_h
        parts.append(f'<text x="12" y="{y + 26}" fill="#334155" font-size="12" font-weight="600">{html.escape(agent.name)}</text>')
        parts.append(f'<line x1="{left}" y1="{y + lane_h}" x2="{width - 30}" y2="{y + lane_h}" stroke="#f1f5f9" stroke-width="1" />')

    for item in plan.assignments:
        agent_index = next(i for i, agent in enumerate(lanes) if agent.id == item.agent_id)
        y = top + agent_index * lane_h + 8
        x = left + item.start * scale
        w = max(6.0, item.duration * scale)
        task = plan.task_by_id(item.task_id)
        color = WORKSTREAM_COLORS.get(task.workstream, "#64748b")
        critical = task.id in plan.critical_path
        stroke = "#dc2626" if critical else color
        label = item.task_id if w >= 38 else ""
        parts.append(
            f'<g class="bar" data-task="{item.task_id}">'
            f'<rect x="{x:.1f}" y="{y}" width="{w:.1f}" height="28" rx="6" fill="{color}" '
            f'stroke="{stroke}" stroke-width="{2 if critical else 1}" opacity="0.92">'
            f'<title>{html.escape(task.title)}｜{item.agent_id}｜{item.start:.1f}-{item.finish:.1f}d</title></rect>'
            + (f'<text x="{x + 6:.1f}" y="{y + 19}" fill="#ffffff" font-size="11" font-weight="600">{label}</text>' if label else "")
            + "</g>"
        )

    parts.append("</svg>")
    return "".join(parts), width, height


def _embed_json_for_html(payload: object) -> str:
    """把计划 JSON 安全嵌入 <script type="application/json">。

    HTML 解析器会在文本中遇到 ``</script`` 时提前闭合脚本块，因此不能直接
    写入原始 JSON。把 <, >, & 和 U+2028/U+2029 转成 JSON 的 Unicode 转义，
    既保持 JSON.parse 可读，也避免脚本注入。
    """
    text = json.dumps(payload, ensure_ascii=False)
    return (
        text.replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def render_html(plan: OrchestrationPlan) -> str:
    dag, _, _ = _dag_svg(plan)
    gantt, _, _ = _gantt_svg(plan)
    data_json = _embed_json_for_html(plan.to_dict())

    rows: list[str] = []
    for item in plan.assignments:
        task = plan.task_by_id(item.task_id)
        critical = "是" if task.id in plan.critical_path else ""
        source = task.source_refs[0].section if task.source_refs else "—"
        rows.append(
            "<tr data-task='{tid}' data-workstream='{ws}'>"
            "<td><b>{tid}</b></td><td>{title}</td><td><span class='tag' style='--tag:{color}'>{ws}</span></td>"
            "<td>{agent}</td><td>{start:.1f}</td><td>{finish:.1f}</td><td>{effort:.1f}</td>"
            "<td>{critical}</td><td class='muted'>{source}</td></tr>".format(
                tid=html.escape(task.id), title=html.escape(task.title), ws=html.escape(task.workstream),
                color=WORKSTREAM_COLORS.get(task.workstream, "#64748b"), agent=html.escape(item.agent_id),
                start=item.start, finish=item.finish, effort=task.effort, critical=critical,
                source=html.escape(source),
            )
        )

    legend = "".join(
        f"<span class='legend-item'><i style='background:{WORKSTREAM_COLORS[name]}'></i>{name}</span>"
        for name in ordered_workstreams(plan.tasks)
    )

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(plan.project)} · 任务编排可视化</title>
<style>
  :root {{
    --bg:#f6f7fb; --card:#ffffff; --ink:#0f172a; --muted:#64748b;
    --line:#e2e8f0; --accent:#2563eb; --critical:#dc2626;
  }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; background:var(--bg); color:var(--ink);
    font-family:"Segoe UI","PingFang SC","Microsoft YaHei",system-ui,sans-serif; }}
  .wrap {{ max-width:1280px; margin:0 auto; padding:32px 24px 56px; }}
  header {{ display:flex; justify-content:space-between; gap:24px; align-items:flex-start; flex-wrap:wrap; }}
  h1 {{ font-size:26px; margin:0 0 8px; letter-spacing:.2px; }}
  .sub {{ color:var(--muted); font-size:13px; line-height:1.7; }}
  .chips {{ display:flex; gap:10px; flex-wrap:wrap; margin-top:18px; }}
  .chip {{ background:var(--card); border:1px solid var(--line); border-radius:999px;
    padding:8px 14px; font-size:12px; color:#334155; }}
  .chip b {{ color:var(--accent); font-size:14px; }}
  .card {{ background:var(--card); border:1px solid var(--line); border-radius:16px;
    box-shadow:0 1px 2px rgba(15,23,42,.04); padding:20px 22px; margin-top:22px; }}
  .card h2 {{ font-size:17px; margin:0 0 6px; }}
  .card .hint {{ color:var(--muted); font-size:12px; margin:0 0 14px; line-height:1.6; }}
  .legend {{ display:flex; gap:16px; flex-wrap:wrap; margin:10px 0 4px; font-size:12px; color:#475569; }}
  .legend-item {{ display:flex; align-items:center; gap:6px; }}
  .legend-item i {{ width:10px; height:10px; border-radius:3px; display:inline-block; }}
  .grid {{ display:grid; grid-template-columns:1.6fr 1fr; gap:18px; }}
  .dag-wrap {{ overflow-x:auto; padding:2px 0 4px; }}
  .detail {{ border-top:1px solid var(--line); margin-top:16px; padding-top:16px; min-height:120px; }}
  .detail h3 {{ margin:0 0 6px; font-size:16px; }}
  .detail .meta {{ color:var(--muted); font-size:12px; margin-bottom:10px; }}
  .detail ul {{ margin:8px 0 0 18px; padding:0; font-size:13px; line-height:1.7; color:#334155; }}
  .detail .quote {{ margin-top:12px; background:#f8fafc; border:1px solid var(--line);
    border-radius:10px; padding:10px 12px; font-size:12px; color:#475569; line-height:1.6; }}
  .toolbar {{ display:flex; gap:8px; flex-wrap:wrap; margin:8px 0 14px; }}
  .btn {{ border:1px solid var(--line); background:#fff; border-radius:8px; padding:6px 11px;
    font-size:12px; cursor:pointer; color:#334155; }}
  .btn.active {{ background:#eff6ff; border-color:#bfdbfe; color:#1d4ed8; }}
  table {{ width:100%; border-collapse:collapse; font-size:12.5px; }}
  thead th {{ text-align:left; color:#475569; font-weight:600; border-bottom:1px solid var(--line);
    padding:9px 8px; position:sticky; top:0; background:#fff; }}
  tbody td {{ border-bottom:1px solid #f1f5f9; padding:9px 8px; color:#334155; }}
  tbody tr:hover {{ background:#f8fafc; }}
  .tag {{ display:inline-block; padding:3px 8px; border-radius:999px; font-size:11px;
    color:var(--tag); background:color-mix(in srgb, var(--tag) 12%, white); }}
  .muted {{ color:var(--muted); }}
  .foot {{ margin-top:18px; color:var(--muted); font-size:12px; line-height:1.7; }}
  @media (max-width: 900px) {{ .grid {{ grid-template-columns:1fr; }} .detail {{ border-left:0; padding-left:0; border-top:1px solid var(--line); padding-top:16px; }} }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>{html.escape(plan.project)} · 任务编排可视化</h1>
      <div class="sub">输入规格：{html.escape(plan.spec_title)}<br>生成时间：{html.escape(plan.generated_at)}</div>
      <div class="chips">
        <span class="chip">任务 <b>{plan.metrics.get('task_count', 0)}</b></span>
        <span class="chip">makespan <b>{plan.makespan:.1f}d</b></span>
        <span class="chip">总工作量 <b>{plan.metrics.get('total_effort', 0):.1f}人日</b></span>
        <span class="chip">平均并行度 <b>{plan.metrics.get('avg_parallelism', 0):.2f}</b></span>
        <span class="chip">关键链 <b>{plan.critical_length:.1f}d</b></span>
      </div>
    </div>
  </header>

  <section class="card">
    <h2>任务依赖图（DAG）</h2>
    <p class="hint">节点颜色代表工作流，红色描边与红色连线是关键链。点击节点查看任务明细；悬停甘特条可看排期。</p>
    <div class="legend">{legend}</div>
    <div class="dag-wrap">{dag}</div>
    <div class="detail" id="detail">
      <h3>选择任务</h3>
      <div class="meta">点击上方任意节点</div>
      <p class="muted">这里会显示任务描述、验收条件、执行 Agent 与规格出处。</p>
    </div>
  </section>

  <section class="card">
    <h2>Agent 甘特图</h2>
    <p class="hint">每个泳道是一个 Agent；横轴为项目天数。红色描边表示关键链任务。</p>
    {gantt}
  </section>

  <section class="card">
    <h2>任务表</h2>
    <div class="toolbar" id="filters">
      <button class="btn active" data-filter="all">全部</button>
      {''.join(f'<button class="btn" data-filter="{html.escape(name)}">{html.escape(name)}</button>' for name in ordered_workstreams(plan.tasks))}
    </div>
    <div style="overflow:auto; max-height:460px;">
      <table>
        <thead><tr><th>ID</th><th>任务</th><th>工作流</th><th>Agent</th><th>开始</th><th>完成</th><th>工期</th><th>关键链</th><th>规格章节</th></tr></thead>
        <tbody id="task-body">{''.join(rows)}</tbody>
      </table>
    </div>
    <div class="foot">提示：修改设计规格后重新运行 CLI，本页会整体重算；不要手工编辑甘特图来“对齐”数据。</div>
  </section>
</div>

<script id="plan-data" type="application/json">{data_json}</script>
<script>
const PLAN = JSON.parse(document.getElementById('plan-data').textContent);
const byId = Object.fromEntries(PLAN.tasks.map(t => [t.id, t]));
const assignById = Object.fromEntries(PLAN.assignments.map(a => [a.task_id, a]));
const critical = new Set(PLAN.critical_path);

document.querySelectorAll('.node').forEach(node => {{
  node.addEventListener('click', () => {{
    const task = byId[node.dataset.task];
    if (!task) return;
    const a = assignById[task.id];
    const refs = (task.source_refs || []).map(r => `<div class="quote"><b>${{r.section}}</b>（第 ${{r.line}} 行）<br>${{r.derived ? '（派生说明，非规格原文）<br>' : ''}}${{escapeHtml(r.quote)}}</div>`).join('');
    document.getElementById('detail').innerHTML = `
      <h3>${{task.id}} · ${{escapeHtml(task.title)}}</h3>
      <div class="meta">${{escapeHtml(task.workstream)}} · ${{escapeHtml(task.role)}} · ${{task.effort.toFixed(1)}} 人日 · ${{task.priority}} · ${{a ? a.agent_id + ' · ' + a.start.toFixed(1) + '-' + a.finish.toFixed(1) + 'd' : ''}}</div>
      <p>${{escapeHtml(task.description)}}</p>
      <b>验收条件</b><ul>${{(task.acceptance || []).map(x => `<li>${{escapeHtml(x)}}</li>`).join('')}}</ul>
      <b>规格出处</b>${{refs}}
      <div class="quote"><b>交付物</b><br>${{escapeHtml(task.deliverable || '—')}}</div>`;
  }});
}});

function escapeHtml(value) {{
  return String(value ?? '').replace(/[&<>"']/g, ch => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[ch]));
}}

document.querySelectorAll('#filters .btn').forEach(btn => {{
  btn.addEventListener('click', () => {{
    document.querySelectorAll('#filters .btn').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    const filter = btn.dataset.filter;
    document.querySelectorAll('#task-body tr').forEach(row => {{
      row.style.display = (filter === 'all' || row.dataset.workstream === filter) ? '' : 'none';
    }});
  }});
}});
</script>
</body>
</html>
"""


def _write_text_atomic(path: Path, text: str) -> None:
    """先写同目录临时文件再原子替换，避免中断时留下半份产物。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def render_outputs(plan: OrchestrationPlan) -> dict[str, str]:
    """渲染四件套为内存中的字符串，不触碰文件系统。

    这是库调用和 HTTP 调用的共同序列化出口；``write_outputs`` 只负责把
    这些已经完整的文本原子写入磁盘，避免两个入口产生不同格式。
    """
    orchestration_payload = plan.to_dict()
    orchestration_payload["document_control"] = document_control(plan, "orchestration")
    return {
        "tasks_md": render_tasks_md(plan),
        "tasks_json": json.dumps(
            {
                "project": plan.project,
                "spec_title": plan.spec_title,
                "generated_at": plan.generated_at,
                "schema_version": plan.schema_version,
                "document_control": document_control(plan, "tasks"),
                "input_digest": plan.input_digest,
                "readiness": plan.readiness,
                "audit": plan.audit,
                "execution_waves": plan.execution_waves,
                "requirements": (plan.context or {}).get("requirements", []),
                "traceability": build_traceability(plan),
                "tasks": [task.to_dict() for task in plan.tasks],
                "warnings": plan.warnings,
            },
            ensure_ascii=False,
            indent=2,
        ),
        "orchestration_md": render_orchestration_md(plan),
        "orchestration_json": json.dumps(orchestration_payload, ensure_ascii=False, indent=2),
    }


def write_outputs(
    plan: OrchestrationPlan,
    out_dir: str | Path,
    *,
    visualize: bool = False,
) -> dict[str, Path]:
    """写出计划产物。

    默认只写四件套（tasks.md/json、orchestration.md/json）。可视化是独立的
    可选项，通过 ``plugins.visualization`` 延迟加载；核心生成链路不导入它。
    所有文本先渲染完成，再逐个原子写入；渲染失败不会产生半份文件。
    """
    out = Path(out_dir)
    paths = {
        "tasks_md": out / "tasks.md",
        "tasks_json": out / "tasks.json",
        "orchestration_md": out / "orchestration.md",
        "orchestration_json": out / "orchestration.json",
    }
    payloads = render_outputs(plan)
    if visualize:
        from .plugins.visualization import render_plan_html

        paths["plan_html"] = out / "plan.html"
        payloads["plan_html"] = render_plan_html(plan)

    for name, path in paths.items():
        _write_text_atomic(path, payloads[name])
    return paths
