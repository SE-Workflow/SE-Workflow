import re

STATUS = {"draft": "草稿", "changes_requested": "已退回", "reviewed": "已审核", "published": "已发布",
          "todo": "待开始", "in_progress": "进行中", "done": "已完成", "blocked": "受阻"}


def safe(value):
    value = " ".join(str(value).splitlines())
    return re.sub(r"([\\`*_<>\[\]#|~])", r"\\\1", value)


def joined(items):
    return "、".join(safe(x) for x in items) or "无"


def source_notes(context, key, fields):
    entries = context.get(key)
    if not isinstance(entries, list):
        return []
    return [" · ".join(str(entry[field]) for field in fields if entry.get(field))
            if isinstance(entry, dict) else entry for entry in entries]


def render(plan):
    source = plan["source"]
    modules, packages, tasks = plan["modules"], plan["work_packages"], plan["tasks"]
    graph, checks = plan["dependencies"], plan["validation_result"]
    lines = ["# 项目任务分解计划", "", "## 1. 文档基本信息", "",
             f"- 项目名称：{safe(source['project_name'])}", f"- 来源连接：{safe(plan['connection_name'])}",
             f"- 来源项目 ID：{safe(plan['source_project_id'])}", f"- 原始需求文件：{safe(source['filename'])}",
             f"- 需求版本：{safe(source['version'] or '未提供正式版本号')}", f"- 文件 SHA-256：{plan['source_requirement_hash']}",
             f"- 任务计划版本：V{plan['plan_version']} / R{plan['revision']}", f"- 生成时间：{plan['created_at']}",
             f"- 文档状态：{STATUS[plan['status']]}", "", "## 2. 项目任务分解概述", ""]
    if handoff := source["context"].get("design_handoff"):
        lines[8:8] = [f"- 设计规格：{safe(handoff['design_artifact_id'])}",
                      f"- 设计版本指纹：{safe(handoff['design_digest'])}"]
        if handoff.get("run_mode") == "mock":
            lines.insert(1, "\n**Mock · 离线模拟任务计划**")
    goals = source["context"].get("background", {}).get("goals", []) if isinstance(source["context"].get("background"), dict) else []
    lines += [f"- 项目目标：{joined(goals) if isinstance(goals, list) and goals else safe(source['summary'])}",
              f"- 分解目的：{safe(plan['summary'])}", f"- 分解依据：{safe(source['filename'])} 的已审批需求和验收条目。",
              "- 分解原则：按交付模块、工作包和可验收任务逐层分解，使用来源编号追溯交付结果。",
              f"- 整体结构：{len(modules)} 个模块，{len(packages)} 个工作包，{len(tasks)} 项可执行任务。",
              "", "## 3. WBS 总体结构", ""]
    for m in modules:
        lines.append(f"- **{safe(m['module_id'])} · {safe(m['title'])}**")
        for p in (p for p in packages if p["module_id"] == m["module_id"]):
            lines.append(f"  - {safe(p['work_package_id'])} · {safe(p['title'])}")
            lines.extend(f"    - {safe(t['task_id'])} · {safe(t['title'])}" for t in tasks
                         if t["work_package_id"] == p["work_package_id"] and t["module_id"] == m["module_id"])
    lines += ["", "## 4. 交付模块详细说明", ""]
    for m in modules:
        related = [t for t in tasks if t["module_id"] == m["module_id"]]
        lines += [f"### {m['module_id']} · {safe(m['title'])}", "", f"- 目标：{safe(m['objective'])}",
                  f"- 职责：{joined(m['responsibilities'])}",
                  f"- 关联需求：{joined(dict.fromkeys(r for t in related for r in t['requirement_ids']))}",
                  f"- 工作包：{joined(p['work_package_id'] for p in packages if p['module_id'] == m['module_id'])}",
                  f"- 最终交付成果：{joined(m['deliverables'])}", ""]
    lines += ["## 5. 工作包详细说明", ""]
    for p in packages:
        related = [t for t in tasks if t["work_package_id"] == p["work_package_id"]]
        lines += [f"### {p['work_package_id']} · {safe(p['title'])}", "", f"- 所属模块：{safe(p['module_id'])}",
                  f"- 目标：{safe(p['objective'])}", f"- 工作内容：{joined(p['scope'])}",
                  f"- 关联需求：{joined(dict.fromkeys(r for t in related for r in t['requirement_ids']))}",
                  f"- 预期交付物：{joined(p['deliverables'])}", f"- 包含任务：{joined(t['task_id'] for t in related)}", ""]
    lines += ["## 6. 可执行任务详细说明", ""]
    for t in tasks:
        lines += [f"### {t['task_id']} · {safe(t['title'])}", "",
                  f"- 所属模块 / 工作包：{safe(t['module_id'])} / {safe(t['work_package_id'])}",
                  f"- 目标：{safe(t['objective'])}", f"- 描述：{safe(t['description'])}",
                  f"- 关联需求：{joined(t['requirement_ids'])}", f"- 关联验收编号：{joined(t['acceptance_ids'])}",
                  f"- 前置依赖：{joined(t['dependencies'])}", f"- 建议角色：{safe(t['owner_role'])}",
                  f"- 优先级：{t['priority']}", f"- 预计工作量：{t['estimated_effort']:g} 人时",
                  f"- 当前状态：{STATUS[t['status']]}", ""]
        if refs := plan.get("design_traceability", {}).get(t["task_id"]):
            lines += [f"- 关联设计：{joined(refs)}", ""]
        for field, label in (("steps", "具体实施步骤"), ("inputs", "前置输入"), ("outputs", "预期输出"),
                             ("deliverables", "交付物"), ("completion_criteria", "完成标准"),
                             ("acceptance_criteria", "验收条件"), ("risks", "潜在风险")):
            lines += [f"**{label}**", ""]
            lines.extend([f"{str(i) + '.' if field == 'steps' else '-'} {safe(v)}" for i, v in enumerate(t[field], 1)] or ["无"])
            lines.append("")
    lines += ["## 7. 任务依赖关系分析", "", "前置任务完成后才可开始后续任务。关键路径按预计人时累计，不计资源争用。", "",
              "| 任务 | 前置任务 | 后续任务 |", "| --- | --- | --- |"]
    for t in tasks:
        k = t["task_id"]
        lines.append(f"| {safe(k)} | {joined(t['dependencies'])} | {joined(graph['successors'].get(k, []))} |")
    lines += ["", "- 执行顺序（拓扑排序）：" + (" → ".join(graph["order"]) or "无有效排序"),
              "- 关键依赖路径：" + (" → ".join(graph["critical_path"]) or "尚不能确定"),
              f"- 路径累计：{graph['critical_hours']:g} 人时", "", "## 8. 需求追溯矩阵", "",
              "| 原始需求 | 名称 | 模块 | 工作包 | 任务 | 来源验收标准 | 任务验收条件 |", "| --- | --- | --- | --- | --- | --- | --- |"]
    for r in plan["traceability_matrix"]:
        for t in r["tasks"] or [None]:
            criteria = [f"{a['id']} {a['text']}" for a in r["acceptance"] if t and a["id"] in t["acceptance_ids"]]
            cells = [safe(r["requirement_id"]), safe(r["title"]), safe(t["module_id"]) if t else "—",
                     safe(t["work_package_id"]) if t else "—", safe(t["task_id"]) if t else "未覆盖",
                     joined(criteria), joined(t["acceptance_criteria"]) if t else "—"]
            lines.append("| " + " | ".join(cells) + " |")
        for a in r["acceptance"]:
            if not a["covered"]:
                lines.append(f"| {safe(r['requirement_id'])} | {safe(r['title'])} | — | — | 未覆盖 | {safe(a['id'])} {safe(a['text'])} | — |")
    lines += ["", "## 9. 任务验收清单", ""]
    for t in tasks:
        lines.extend(f"- [ ] {safe(t['task_id'])} · {safe(a)}" for a in t["acceptance_criteria"])
    lines += ["", "## 10. 风险与待确认事项", "", f"- 质量校验：{'通过' if checks['passed'] else '待修正'}",
              f"- 需求覆盖率：{checks['requirement_coverage']}%", f"- 任务完整度：{checks['task_completeness']}%"]
    context = source["context"]
    for label, values in (("项目与技术风险", plan["risks"]),
                          ("来源规格风险", source_notes(context, "risks", ("description", "mitigation"))),
                          ("来源待确认事项", source_notes(context, "open_issues", ("issue_id", "summary", "decision_owner"))),
                          ("任务风险", [f"{t['task_id']} · {r}" for t in tasks for r in t["risks"]]),
                          ("依赖风险", graph["issues"]), ("待确认假设", plan["assumptions"]), ("待修正项", checks["issues"])):
        lines.append(f"- {label}：{joined(values)}")
    lines += ["- 工时估计：评审时需结合执行人员与可用工时确认。", "", "## 11. 任务计划版本记录", "",
              "| 版本 | 需求版本 | 生成时间 | 修改原因 | 审核状态 |", "| --- | --- | --- | --- | --- |"]
    for row in plan["history"]:
        lines.append(f"| V{row['version']} | {safe(row['source_version'] or '未提供')} | {row['created_at']} | {safe(row['reason'])} | {STATUS[row['status']]} |")
    for e in plan["events"]:
        lines.append(f"\n- {e['at']} · {safe(e['actor'])} · {STATUS[e['status']]} · {safe(e['note'])}")
    return "\n".join(lines).strip() + "\n"
