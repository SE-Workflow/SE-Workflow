"""Agent 编排文档生成。

编排完成后，把每个子 Agent 的工作任务整理成一份可读、可编辑的 Markdown 文档：
- 项目与编排概览；
- 执行阶段；
- 按 Agent 分组的任务清单（依赖、计划时间、验收标准、下游交接）；
- 实际关键链、并行组、风险提示。

文档保存在 ``plan["agent_document"]``，前端可编辑后通过 API 保存。
"""

from __future__ import annotations

from datetime import datetime

from .schema import plan_design_handoff

DOCUMENT_VERSION = 2


def needs_agent_document(plan: dict) -> bool:
    document = plan.get("agent_document")
    if not isinstance(document, dict) or not document.get("markdown"):
        return True
    return not document.get("edited") and (
        document.get("stale")
        or (bool(plan_design_handoff(plan)) and document.get("version") != DOCUMENT_VERSION)
    )

def _line(value: object) -> str:
    return str(value or "").replace("\n", " ").strip()


def _task_window(node: dict) -> str:
    start = node.get("scheduled_start")
    finish = node.get("scheduled_finish")
    if start is None or finish is None:
        start = node.get("earliest_start")
        finish = node.get("earliest_finish")
        prefix = "CPM 估算"
    else:
        prefix = "HEFT"
    if start is None or finish is None:
        return "未排期"
    return f"{prefix} 第 {start}–{finish} 天"


def _agent_tasks(plan: dict, agent_id: str) -> list[dict]:
    return [node for node in plan.get("nodes") or [] if node.get("agent") == agent_id]


def _handoff_text(plan: dict, node: dict) -> str:
    """列出该任务的后继 Agent，帮助子 Agent 明确交接对象。"""
    nodes = {item.get("id"): item for item in plan.get("nodes") or []}
    handoffs: list[str] = []
    for successor_id in node.get("successors") or []:
        successor = nodes.get(successor_id)
        if not successor:
            continue
        name = successor.get("agent_name") or successor.get("agent") or "未知 Agent"
        if name not in handoffs:
            handoffs.append(name)
    return "、".join(handoffs) if handoffs else "无（收口任务）"


def generate_agent_document(plan: dict) -> dict:
    """根据当前 plan 生成 Agent 编排任务文档。"""
    requirement = plan.get("requirement") or {}
    raw = _line(requirement.get("raw") if isinstance(requirement, dict) else requirement)
    summary = _line(requirement.get("summary") if isinstance(requirement, dict) else "")
    stats = plan.get("stats") or {}
    stages = plan.get("stages") or []
    agents = plan.get("agents") or []
    critical_path = plan.get("critical_path") or []
    nodes = plan.get("nodes") or []
    nodes_by_id = {node.get("id"): node for node in nodes}
    parallel_groups = plan.get("parallel_groups") or []
    design = plan_design_handoff(plan)
    design_label = (
        f"> 来源设计：{_line(design.get('design_artifact_id'))}（v{_line(design.get('design_version'))}）"
        if design.get("design_artifact_id") and design.get("design_version") else None
    )

    lines: list[str] = [
        "# Agent 编排任务文档",
        "",
        f"> 需求：{raw or '未填写'}",
        f"> 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"> 编排概览：{summary or '按任务依赖与 Agent 能力编排'}",
        *([design_label] if design_label else []),
        "",
        "## 一、整体编排",
        "",
        f"- 任务总数：{stats.get('nodes', len(nodes))}",
        f"- 依赖连线：{stats.get('edges', len(plan.get('edges') or []))}",
        f"- 参与 Agent：{stats.get('agents', len(agents))}",
        f"- 执行阶段：{stats.get('stages', len(stages))}",
        f"- 总工作量：{stats.get('total_effort', 0)} 人天",
        f"- HEFT 工期：{stats.get('schedule_makespan') or stats.get('critical_days', 0)} 天",
        f"- CPM 估算工期：{stats.get('cpm_makespan') or stats.get('critical_days', 0)} 天",
        f"- 关键链：{' → '.join(critical_path) if critical_path else '无'}",
        "",
        "### 执行阶段",
        "",
    ]
    for stage in stages:
        members = [nodes_by_id[item] for item in stage.get("node_ids", []) if item in nodes_by_id]
        agent_names = sorted({node.get("agent_name") or node.get("agent", "") for node in members})
        stage_name = _line(stage.get("name")) or f"阶段 {int(stage.get('level', 0)) + 1}"
        label = stage_name if stage_name.startswith("阶段") else f"阶段 {int(stage.get('level', 0)) + 1} · {stage_name}"
        lines.append(
            f"- {label}：{len(members)} 个任务，{'、'.join(agent_names) or '无 Agent'}"
        )
    if not stages:
        lines.append("- 暂无阶段划分")
    lines.extend(["", "### 并行组", ""])
    if parallel_groups:
        for group in parallel_groups:
            lines.append(
                f"- {group.get('name', '可并行组')}：{'、'.join(group.get('node_ids') or [])}"
            )
    else:
        lines.append("- 暂无可并行组")

    lines.extend(["", "## 二、子 Agent 工作任务", ""])
    if not agents:
        lines.append("- 暂无 Agent 指派")
    for agent in agents:
        agent_id = agent.get("id") or ""
        tasks = _agent_tasks(plan, agent_id)
        lines.extend(
            [
                f"### {agent.get('icon', '•')} {agent.get('name', agent_id)}",
                "",
                f"- Agent ID：`{agent_id}`",
                f"- 职责：{agent.get('role', '未填写')}",
                f"- 承担任务：{len(tasks)} 个 · 合计 {agent.get('effort', 0)} 人天",
                "",
            ]
        )
        if not tasks:
            lines.append("- 暂无任务")
            lines.append("")
            continue
        for node in tasks:
            node_id = node.get("id", "")
            lines.extend(
                [
                    f"#### {node_id} · {node.get('name', '未命名任务')}",
                    "",
                    f"- 所属模块／阶段：{node.get('module', '通用')} / {node.get('stage', '未分阶段')}",
                    f"- 优先级：{node.get('priority', 'P1')}",
                    f"- 工作量：{node.get('effort', 0)} 人天",
                    f"- 计划时间：{_task_window(node)}",
                    f"- 指派依据：{node.get('assignment_source') or '未记录'} · 评分 {node.get('assignment_score') if node.get('assignment_score') is not None else '—'}",
                    f"- 业务角色：{node.get('owner_role') or '未记录'}",
                    f"- 需求追溯：{'、'.join(node.get('requirement_ids') or []) or '无'}",
                    f"- 设计追溯：{'、'.join(node.get('design_ids') or []) or '无'}",
                    f"- 验收追溯：{'、'.join(node.get('acceptance_ids') or []) or '无'}",
                    f"- 等待原因：{node.get('wait_reason') or '无'}",
                    f"- 前置依赖：{'、'.join(node.get('depends_on') or []) or '无'}",
                    f"- 下游交接：{_handoff_text(plan, node)}",
                    f"- 任务说明：{node.get('description', '无')}",
                    f"- 验收标准：{node.get('acceptance', '无')}",
                    f"- 是否关键链：{'是' if node.get('critical') else '否'}",
                    "",
                ]
            )

    lines.extend(
        [
            "## 三、协作与验收要求",
            "",
            "1. 每个子 Agent 只负责本文档列出的任务，跨 Agent 交接必须以前置任务的交付物为准。",
            "2. 每个任务完成前必须逐条核对「验收标准」，不能只以“代码写完”作为完成。",
            "3. 若上游交付物与当前任务要求冲突，先按编排阶段顺序反馈，不得自行修改上游任务范围。",
            "4. 执行过程中出现无法自行解决的矛盾时，记录问题、可选方案与影响范围，交由人工决定。",
            "",
            "## 四、风险与待确认事项",
            "",
        ]
    )
    warnings = plan.get("warnings") or []
    if warnings:
        lines.extend(f"- {item}" for item in warnings)
    else:
        lines.append("- 暂无系统提示；执行前请确认需求范围、外部依赖与验收口径。")
    lines.append("")

    return {
        "version": DOCUMENT_VERSION,
        "markdown": "\n".join(lines),
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "edited": False,
        "stale": False,
    }
