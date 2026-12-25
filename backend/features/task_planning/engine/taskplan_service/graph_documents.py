"""Task planning artifacts are reproducible projections of a single validated TaskPlan."""

from __future__ import annotations

import hashlib
import html
import json
import re

from .design_input import require, digest
from .graph_contract import TaskPlan, Graph, parse, structure, trace, estimates, team_options
from .graph_schedule import GENERATOR, schedule
from .graph_diagnostics import diagnose_graph
from .stage_flow import build_stage_flow
from .legacy_stage_flow import legacy_flow


def clean(value):
    if isinstance(value, list):
        return "、".join(map(clean, value)) or "无"
    return (
        html.escape(str(value), quote=False)
        .replace("|", "&#124;")
        .replace("\n", " ")
        .replace("\r", " ")
    )


def _artifact(plan, body):
    body = "\n\n".join(body) + "\n"
    sha = hashlib.sha256(body.encode()).hexdigest()
    meta = plan["metadata"]
    fields = [
        "plan_id",
        "plan_version",
        "source_version",
        "generator_version",
        "generated_at",
        "origin",
    ]
    header = [
        "---",
        *(k + ": " + json.dumps(meta[k], ensure_ascii=False) for k in fields),
        f"content_hash: sha256:{sha}",
        "---",
        "",
    ]
    return "\n".join(header) + "\n" + body, sha


def edges(plan):
    result = []
    for e in plan["dependencies"]:
        mapping = f"映射依据：{clean(e['handoff_mapping'])} · " if e.get("handoff_mapping") else ""
        result.append(
            f"- {e['source_task_id']} → {e['target_task_id']} ({e['dependency_type']}) · "
            f"{clean(e['predecessor_deliverable'])} → {clean(e['successor_input'])} · "
            f"{mapping}{clean(e['dependency_reason'])} · {_refs(e)}"
        )
    return "\n".join(result) or "没有任务间依赖。"


def _refs(item):
    return " / ".join(
        f"{clean(r['source_file'])} L{r['line']} · {clean(r['heading_path'])} 「{clean(r['quote'])}」"
        for r in item["source_refs"]
    )


def _risks(plan):
    return "\n".join(
        [
            f"- {t['task_id']} {clean(t['risks'])}，假设 {clean(t['assumptions'])}"
            for t in plan["tasks"]
        ]
        + [f"- {clean(x)}" for x in plan["validation_result"]["warnings"]]
    )


def tasks_md(plan):
    s = plan["source"]
    tasks = {t["task_id"]: t for t in plan["tasks"]}
    out = [
        "# Tasks",
        "## 1. 项目总体任务",
        f"### 1.1 项目目标\n{clean(s['goal'])}",
        f"### 1.2 项目范围\n{clean(s['scope'])}",
        f"### 1.3 需求来源\n{clean(sorted(s['files']))} · {s['sha256']}",
        "### 1.4 总体交付物\n" + clean([d for t in tasks.values() for d in t["deliverables"]]),
        "## 2. 模块任务分解",
    ]
    order = plan["schedule"]["order"]
    for i, m in enumerate(plan["modules"], 1):
        out.append(f"### 2.{i} {m['module_id']} {clean(m['name'])}")
        for j, w in enumerate(
            [x for x in plan["work_packages"] if x["module_id"] == m["module_id"]], 1
        ):
            out.append(f"#### 2.{i}.{j} {w['work_package_id']} {clean(w['name'])}")
            group = [tid for tid in order if tasks[tid]["work_package_id"] == w["work_package_id"]]
            for k, tid in enumerate(group, 1):
                t = tasks[tid]
                before = [
                    e["source_task_id"] for e in plan["dependencies"] if e["target_task_id"] == tid
                ]
                before = list(dict.fromkeys(before))
                lines = [
                    f"- [ ] 2.{i}.{j}.{k} {tid} {clean(t['task_name'])} · 验证 {clean(t['verification_method'])}",
                    f"    - {t['priority']} · {clean(t['task_phase'])} · {clean(t['task_type'])} · {clean(t['task_description'])}",
                    f"    - 输入 {clean(t['task_inputs'])} / 输出 {clean(t['task_outputs'])}",
                    f"    - 交付 {clean(t['deliverables'])} / 前置 {clean(before)}",
                    f"    - {t['estimated_effort_person_days']} 人日 · {t['owner_role']} · {t['suggested_agent']}",
                    f"    - 技能 {clean(t['required_skills'])} / 资源 {clean(t['resource_requirements'])}",
                    f"    - 关联 {clean(t['requirement_ids'] + t['design_ids'] + t['acceptance_ids'])}",
                    f"    - 验收 {clean(t['acceptance_criteria'])}",
                    f"    - 原文 {_refs(t)}",
                    f"    - 风险 {clean(t['risks'])}",
                ]
                out.append("\n".join(lines))
    out.extend(
        [
            "## 3. 任务依赖关系",
            edges(plan),
            "## 4. 需求追溯矩阵",
            "|任务|需求|设计|验收|\n|---|---|---|---|\n"
            + "\n".join(
                f"|{t['task_id']}|{clean(t['requirement_ids'])}|{clean(t['design_ids'])}|{clean(t['acceptance_ids'])}|"
                for t in plan["traceability_matrix"]
            ),
            "## 5. 任务工期估算",
            "乐观 / 最可能 / 悲观，单位为人日。实际工期见编排文档。",
        ]
    )
    for tid, t in tasks.items():
        out.append(
            f"- {tid} {t['optimistic_effort']} / {t['most_likely_effort']} / {t['pessimistic_effort']} · "
            f"预计 {t['estimated_effort_person_days']} 人日 · 置信度 {t['estimate_confidence']} · {clean(t['estimate_basis'])}"
        )
    out.append("## 6. 任务验收标准")
    for rid, q in sorted(s["requirements"].items()):
        for aid, condition in sorted(q["acceptance"].items()):
            out.append(f"- {clean(rid)} / {clean(aid)} · {clean(condition)}")
    out += ["## 7. 风险与待确认事项", _risks(plan)]
    return _artifact(plan, out)


def _stage_coverage(plan):
    flow = plan.get("stage_flow")
    if flow is None:
        return []
    if flow.get("version") == 1:
        stages = [n for n in flow["nodes"] if n["kind"] != "task"]
        labels = {n["stage_key"]: n["label"] for n in stages}
        members = {key: [] for key in labels}
        for node in flow["nodes"]:
            if node["kind"] == "task":
                members[node["stage_key"]].append(node["node_id"])
        rows = [
            f"|{n['order']}. {clean(n['label'])}|{clean([labels[k] for k in n['predecessors']])}|"
            f"{clean(members[n['stage_key']]) if not n['summary_only'] else '无具体规格任务'}|"
            for n in stages
        ]
    else:
        labels = {n["stage_key"]: n["label"] for n in flow["stages"]}
        rows = [
            f"|{n['order']}. {clean(n['label'])}|{clean([labels[k] for k in n['depends_on']])}|"
            f"{clean(n['task_ids']) if n['task_count'] else '规格未覆盖'} · {n['total_effort_person_days']:g} 人日|"
            for n in flow["stages"]
        ]
    return [
        "### 研发全生命周期覆盖",
        "标准前置仅表示阶段关系。实际交接和排期以任务 DAG 为准，摘要阶段不增加人日。",
        "|阶段|标准前置|规格任务|\n|---|---|---|\n" + "\n".join(rows),
        *[f"- {clean(warning)}" for warning in flow.get("warnings", [])],
    ]


def _adjudication(review):
    decision = review.get("adjudication")
    if not decision:
        return []
    labels = {
        "dismiss": "驳回误报",
        "downgrade_to_warning": "降级为提醒",
        "accept_risk": "接受风险",
    }
    messages = {i["item_id"]: i["message"] for i in review["items"] + review["filtered_items"]}
    return [
        f"人工审查裁决 · v{decision['revision']} · {clean(decision['actor'])} · {clean(decision['at'])} · {clean(decision['reason'])}",
        *[
            f"- [{clean(d['item_id'])}] {labels[d['disposition']]} · {clean(messages[d['item_id']])} · 依据 {clean(d['rationale'])}"
            for d in decision["decisions"]
        ],
    ]


def _executor(slot):
    if slot.get("delegated"):
        return f"主责 {slot['owner_role']} · 实际执行 {slot['agent_id']}（技能分担）"
    return slot["agent_id"]


def orchestration_md(plan):
    s, r = plan["schedule"], plan["resource_plan"]
    cal = s["calendar"]
    tasks = {t["task_id"]: t for t in plan["tasks"]}
    out = [
        "# Task Orchestration",
        "## 1. 编排总体说明",
        f"{len(tasks)} 项任务 · {s['total_person_days']} 人日 · {s['makespan']} 工作日 · {s['calendar_days']} 自然日 · 预计完成 {s['completion_date']}",
        "## 2. 编排依据",
        f"来源 {plan['source']['sha256']} · {cal['start_date']} 起，工作日 {clean(cal['workdays'])}（周一为 0），假日 {clean(cal['holidays'])}。人日除以槽位效率得工作日。",
        "## 3. 任务依赖 DAG",
        "```mermaid\nflowchart LR\n"
        + "\n".join(
            [f'    n_{k}["{k}"]' for k in tasks]
            + [
                f"    n_{e['source_task_id']} --> n_{e['target_task_id']}"
                for e in plan["dependencies"]
            ]
        )
        + "\n```",
        "## 4. 任务阶段划分",
        *(
            f"- {clean(k)} · {clean(s['phases'][k])}"
            for k in dict.fromkeys(tasks[t]["task_phase"] for t in s["order"])
        ),
        *_stage_coverage(plan),
        "## 5. Agent 角色分配",
    ]
    for k, t in tasks.items():
        out.append(
            f"- {k} → {t['suggested_agent']} · {t['owner_role']} · {clean(t['role_assignment_reason'])} · {clean(t['required_skills'])}"
        )
    out += [
        "## 6. 任务执行顺序",
        "拓扑序 " + " → ".join(s["order"]),
        "## 7. 并行任务分组",
        "\n".join(f"- {clean(g)}" for g in s["parallel"]) or "无实际重叠时段。",
        "## 8. 任务工期与资源排期",
        "|任务|Agent / 槽位|人日|开始至完成|工作日偏移|等待|\n|---|---|---|---|---|---|\n"
        + "\n".join(
            f"|{a['task_id']}|{_executor(a)} / {a['slot']}|{tasks[a['task_id']]['estimated_effort_person_days']}|{a['start_date']} 至 {a['finish_date']}|{a['start']} → {a['finish']}|{a['wait']}|"
            for a in s["assignments"]
        ),
        "## 9. 关键路径分析",
        " → ".join(plan["critical_path"])
        + f" · 逻辑关键路径 {s['critical_length']} 工作日，资源等待另计。",
        "## 10. Agent 交接关系",
        edges(plan),
        "## 11. 资源冲突与瓶颈",
        f"瓶颈 {clean(r['bottlenecks'])} / 冲突 {clean(r['conflicts'])}",
    ]
    if s.get("scheduler_strategy"):
        out.append(f"选用排期策略 {clean(s['scheduler_strategy'])}")
    for sim in r.get("bottleneck_simulations", []):
        out.append(
            f"- {clean(sim['agent_id'])} 并发 {sim['current_capacity']} → {sim['simulated_capacity']}，"
            f"工期 {sim['current_makespan']} → {sim['simulated_makespan']} 工作日，"
            f"预计节省 {sim['saved_workdays']} 工作日。{clean(sim['assumption'])}"
        )
    for sim in r.get("combined_bottleneck_simulations", []):
        changes = "、".join(
            f"{clean(a['agent_id'])} 并发 {a['current_capacity']} → {a['simulated_capacity']}"
            for a in sim["adjustments"]
        )
        out.append(
            f"- 双角色组合扩容（{changes}），"
            f"工期 {sim['current_makespan']} → {sim['simulated_makespan']} 工作日，"
            f"预计节省 {sim['saved_workdays']} 工作日，"
            f"比最优单角色扩容多节省 {sim['extra_saved_vs_best_single']} 工作日。"
            f"{clean(sim['assumption'])}"
        )
    for k, agent in sorted(r["agents"].items()):
        out.append(
            f"- {k} · 并发 {agent['capacity']} · 效率 {agent['efficiency']} · 占用 {r['utilization'][k]:.1%}"
        )
    c = plan["confirmation"]
    a = plan["approval"]
    out += [
        "## 12. 风险和异常处理",
        _risks(plan),
        "出现阻塞后暂停，修订并重新审查。",
        "## 13. 人工审批节点",
        *_adjudication(plan["review_result"]),
        f"任务图确认人 {clean(c['actor'])} · {c['at']} · {clean(c['reason'])}",
        f"发布审批 {clean(a['actor'])} · {a['at']} · {clean(a['reason'])}"
        if a
        else "待人工审批，尚未发布。",
        "## 14. 回退机制",
        "指定历史修订和目标阶段并确认，将在新版本恢复输入，重验并重新审批。保留原版本。",
        "## 15. 最终交付清单",
        *(f"- {tid} · {clean(t['deliverables'])}" for tid, t in tasks.items()),
    ]
    return _artifact(plan, out)


RENDERERS = {"tasks_md": tasks_md, "orchestration_md": orchestration_md}


def render(plan, key):
    text, sha = RENDERERS[key](plan)
    plan["documents"][key] = text
    plan["documents"]["hashes"][key] = sha
    return {"sha256": sha, "tasks": len(plan["tasks"])}


def verify(plan):
    parse(TaskPlan, plan)
    s, m = plan["source"], plan["metadata"]
    current = m["generator_version"] == GENERATOR
    frozen = plan["lifecycle"]["state"] in ("published", "test_approved")
    require(
        frozen == plan["lifecycle"]["frozen"] == (plan["approval"] is not None),
        "发布审批状态不一致",
    )
    require(
        plan["confirmation"]["revision"] == m["plan_version"]
        and (not frozen or plan["approval"]["revision"] == m["plan_version"]),
        "审批版本与计划不一致",
    )
    require(
        m["origin"] != "test" or plan["lifecycle"]["state"] != "published", "模拟数据禁止正式发布"
    )
    require(
        any(
            c["purpose"] in ("task_graph_generation", "task_graph_revision")
            and c["status"] == "passed"
            for c in m["calls"]
        ),
        "缺少生成模型调用记录",
    )
    graph = structure({k: plan[k] for k in Graph.model_fields})
    require(m["graph_hash"] == digest(graph), "任务图指纹不匹配")
    require(
        m["source_version"] == s["source_version"]
        and m["source_hash"] == s["sha256"] == digest(s["files"]),
        "规格版本或原文指纹不匹配",
    )
    require(
        trace(graph, s, legacy=not current) == plan["traceability_matrix"]
        and digest(graph) == m["graph_hash"],
        "追溯矩阵或引用定位不一致",
    )
    agents = plan["resource_plan"]["agents"]
    if current:
        excluded = plan["resource_plan"].get("excluded_agent_roles", {})
        require(not agents.keys() & excluded.keys(), "排除角色与排期人员重叠")
        agents = {**agents, **{k: {"role": role} for k, role in excluded.items()}}
    estimates(graph, agents, source=s, legacy=not current)
    result = schedule(
        graph,
        agents,
        plan["schedule"]["calendar"],
        s["options"].get("scope_map"),
        strategy_mode=m["generator_version"],
        **(team_options(s) if current else {}),
        enable_skill_sharing=s["options"].get("enable_skill_sharing", False),
    )
    require(
        result == (plan["schedule"], plan["critical_path"], plan["resource_plan"]),
        "资源、关键路径或排期与任务图不一致",
    )
    flow = plan.get("stage_flow")
    if flow is not None:
        expected = (
            legacy_flow(graph)
            if flow.get("version") == 1
            else build_stage_flow(graph, plan["schedule"])
        )
        if flow != expected and flow.get("version") != 1 and plan.get("diagnostics") is None:
            # Pre-diagnostics snapshots used the same projection schema without graph context.
            expected = build_stage_flow(graph, plan["schedule"], contextual=False)
        require(flow == expected, "研发阶段图与任务图或排期不一致")
    if plan.get("diagnostics") is not None:
        report = diagnose_graph(
            graph,
            stage_flow=flow,
            schedule=plan["schedule"],
            source=s,
            _legacy_metrics="independent_qa_effort_ratio" not in plan["diagnostics"]["metrics"],
        )
        # Compare pre-audit snapshots against the exact diagnostics available at that time.
        if "handoff_audit" not in plan["diagnostics"] and not any(
            e.get("handoff_mapping") for e in graph["dependencies"]
        ):
            del report["handoff_audit"]
            report["metrics"] = {
                k: v for k, v in report["metrics"].items() if not k.startswith("handoff_")
            }
            report["warnings"] = [
                i for i in report["warnings"] if i["code"] != "HANDOFF_UNEXPLAINED"
            ]
        require(
            report["passed"] and report == plan["diagnostics"], "图诊断与任务图不一致或存在阻塞项"
        )
    review = plan["review_result"]
    decisions = [
        h
        for h in plan["lifecycle"]["history"]
        if h.get("action") == "adjudicate" and h.get("revision") == m["plan_version"]
    ]
    if decisions or review.get("adjudication"):
        decision = review.get("adjudication")
        require(
            len(decisions) == 1
            and decision
            and decision["revision"] == m["plan_version"]
            and all(decisions[0].get(k) == v for k, v in decision.items())
            and decisions[0].get("review_hash") == digest(review)
            and decisions[0].get("after") == m["graph_hash"],
            "人工审查裁决与版本记录不一致",
        )
    require(all(i["severity"] == "warning" for i in review.get("items", [])), "存在未决审查项")
    require(
        review["passed"] and not review["blockers"] and plan["validation_result"]["passed"],
        "审查未通过",
    )
    for key, renderer in RENDERERS.items():
        require(
            renderer(plan) == (plan["documents"][key], plan["documents"]["hashes"][key]),
            f"{key} 与 TaskPlan 不一致",
        )
    boxes = re.findall(r"^- \[ \] [\d.]+ (\S+) ", plan["documents"]["tasks_md"], re.M)
    require(
        sorted(boxes) == sorted(t["task_id"] for t in graph["tasks"]), "tasks.md 任务遗漏或重复"
    )
    return {"tasks": len(boxes), "dependencies": len(graph["dependencies"]), "documents": 2}
