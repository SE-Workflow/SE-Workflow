"""Spec2Plan 在 Studio 内的运行时适配。

职责边界：
- 任务分解与资源受限排期由 ``spec2plan`` 负责；
- 本文件只做两件事：把 TaskPlan 的排期回填到统一 plan，以及在网页编辑
  后把 plan 重新送回 spec2plan 重排并重建任务分解文档。

所有追溯字段（需求、验收、支撑、缺口、来源、设计模块）都从节点/TaskPlan
原样往返，避免“编辑一次就丢一次上下文”。
"""

from __future__ import annotations

from datetime import datetime

from .schema import finalize_plan

ENGINE = "spec2plan"
UI_SCHEMA_VERSION = "2.0.0"


def _service():
    import backend.features.task_planning.adapter  # noqa: F401  (确保 M5 engine 在 sys.path 上)

    from taskplan_service import handoff as handoff_module
    from taskplan_service import taskplan as taskplan_module

    return handoff_module, taskplan_module


def _models():
    import backend.features.task_planning.adapter  # noqa: F401

    from spec2plan.models import Agent, SourceRef, Task

    return Agent, SourceRef, Task


def is_spec2plan_plan(task_plan: dict | None) -> bool:
    if not isinstance(task_plan, dict):
        return False
    orchestration = task_plan.get("orchestration") or {}
    return str(orchestration.get("engine") or task_plan.get("meta", {}).get("engine")) == ENGINE


def snapshot(task_plan: dict) -> dict:
    """TaskPlan 内的编排快照；补充 stale=False 与生成时间。"""
    data = dict(task_plan.get("orchestration") or {})
    data.setdefault("engine", ENGINE)
    data.setdefault("stale", False)
    data.setdefault("generated_at", task_plan.get("created_at") or "")
    return data


def schedule_payload(task_plan: dict) -> dict:
    """finalize_plan 需要的排期结构（assignments 以 task_id 索引）。"""
    data = snapshot(task_plan)
    assignments = {
        str(item.get("task_id")): {
            "agent_id": item.get("agent"),
            "agent": item.get("agent"),
            "start": item.get("start"),
            "finish": item.get("finish"),
            "duration": item.get("duration"),
            "data_ready": item.get("data_ready"),
            "wait_kind": item.get("wait_kind"),
            "wait_reason": item.get("wait_reason"),
            "source": item.get("source") or ENGINE,
            "overridden": bool(item.get("overridden")),
        }
        for item in data.get("assignments") or []
        if item.get("task_id")
    }
    return {
        "assignments": assignments,
        "critical_path": list(data.get("critical_path") or []),
        "critical_links": list(data.get("critical_links") or []),
        "metrics": dict(data.get("metrics") or {}),
        "makespan": data.get("makespan"),
    }


def task_from_node(node: dict):
    """把 Studio 节点还原成 spec2plan Task（用于编辑后重排）。"""
    _, SourceRef, Task = _models()
    refs = []
    for item in node.get("source_refs") or []:
        if isinstance(item, dict):
            quote = str(item.get("quote") or "").strip()
            if not quote:
                # 空摘录不是出处；保留行号会导致审计把“空来源”当成真实
                # 追溯。直接丢弃，由校验显式报告缺口。
                continue
            refs.append(
                SourceRef(
                    section=str(item.get("section") or item.get("path") or ""),
                    heading_path=list(item.get("heading_path") or []),
                    line=int(item.get("line") or 0),
                    quote=quote,
                    derived=bool(item.get("derived")),
                )
            )
        # 字符串没有原文和行号，不能作为规格出处；不再合成“设计规格第 1 行”。
    acceptance = [
        str(item)
        for item in (node.get("acceptance_criteria") or node.get("completion_criteria") or [])
        if str(item).strip()
    ]
    if not acceptance:
        raw_acceptance = str(node.get("acceptance") or "").strip()
        if raw_acceptance:
            acceptance = [raw_acceptance]
    effort = float(node.get("effort") or 1.0)
    return Task(
        id=str(node["id"]),
        title=str(node.get("name") or node["id"]),
        description=str(node.get("description") or node.get("name") or ""),
        workstream=str(node.get("workstream") or node.get("module") or "核心实现"),
        role=str(node.get("engine_role") or node.get("owner_role") or "core-engineer"),
        effort=max(0.05, effort),
        priority=str(node.get("priority") or "P1"),
        stable_key=str(node.get("stable_key") or ""),
        depends_on=[str(item) for item in node.get("depends_on") or []],
        acceptance=acceptance,
        deliverable=str((node.get("deliverables") or [node.get("name") or ""])[0]),
        source_refs=refs,
        tags=list(node.get("tags") or []),
        requirement_ids=list(node.get("requirement_ids") or []),
        support_requirement_ids=list(node.get("support_requirement_ids") or []),
        verification_gap_requirement_ids=list(
            node.get("verification_gap_requirement_ids") or []
        ),
        verification_gap=bool(node.get("verification_gap"))
        or "verification-gap" in set(node.get("tags") or []),
        phase=str(node.get("phase") or "implementation"),
        quality_gate=str(node.get("quality_gate") or ""),
        input_contract=list(node.get("inputs") or []),
        output_contract=list(node.get("outputs") or []),
        verification_method=str(node.get("verification_method") or ""),
        verification_statement=str(node.get("verification_statement") or ""),
        verification_environment=str(node.get("verification_environment") or ""),
        verification_commands=list(node.get("verification_commands") or []),
        verification_probes=list(node.get("verification_probes") or []),
        evidence_required=list(node.get("evidence_required") or []),
        scope_paths=list(node.get("scope_paths") or []),
        scope_known=bool(node.get("scope_known")),
    )


def agent_models(task_plan: dict | None):
    """复用任务计划里记录的 Agent 能力，保证编辑前后容量口径一致。"""
    Agent = _models()[0]
    rows = ((task_plan or {}).get("orchestration") or {}).get("agents") or []
    agents = []
    for row in rows:
        if not isinstance(row, dict) or not row.get("id"):
            continue
        agents.append(
            Agent(
                id=str(row["id"]),
                name=str(row.get("name") or row["id"]),
                role=str(row.get("role") or "engineer"),
                capacity=max(1, int(row.get("capacity") or 1)),
                efficiency=float(row.get("efficiency") or 1.0),
                color=str(row.get("color") or "#64748b"),
                skills=[str(item) for item in row.get("skills") or []],
            )
        )
    return agents


def rebuild_taskplan(plan: dict):
    """根据当前节点重排，并重建 TaskPlan（保留来源与需求上下文）。"""
    import backend.features.task_planning.adapter  # noqa: F401  (确保 M5 engine 在 sys.path 上)

    handoff_module, taskplan_module = _service()
    task_plan = plan.get("task_decomposition") or {}
    raw_lifecycle = task_plan.get("lifecycle")
    lifecycle = raw_lifecycle if isinstance(raw_lifecycle, dict) else {}
    if lifecycle.get("frozen"):
        raise ValueError("TaskPlan 已冻结，不能重排；请先创建新修订版。")
    context_payload = ((task_plan.get("source") or {}).get("context")) or {}
    context = handoff_module.context_from_payload(context_payload)
    tasks = [task_from_node(node) for node in plan.get("nodes") or []]
    if not tasks:
        raise ValueError("当前方案没有可编排的任务")
    baseline = list(task_plan.get("tasks") or [])
    orchestrate, render_outputs = _orchestrate_api()
    # 审计读的是 context["requirements"]（id 字段），渲染读
    # requirements_context；两者都必须从完整 HandoffContext 补齐，
    # 否则“只改一个标题”就会让 audit/readiness 凭空消失。
    audit_context = dict(context_payload)
    audit_context["requirements"] = [
        {
            "id": requirement.requirement_id,
            "requirement_id": requirement.requirement_id,
            "title": requirement.name,
            "name": requirement.name,
            "text": requirement.description,
            "description": requirement.description,
            "kind": requirement.kind,
            "priority": requirement.priority,
            "module": requirement.module,
            "acceptance": list(requirement.acceptance),
        }
        for requirement in context.requirements
    ]
    audit_context["requirements_context"] = (
        list(context_payload.get("requirements_context") or [])
        or audit_context["requirements"]
    )
    audit_context["document_control"] = dict(
        audit_context.get("document_control")
        or {
            "spec_version": context.source_spec_version,
            "source_status": context.source_status,
            "source_encoding": context.source_encoding,
        }
    )
    audit_context["source_sha256"] = context.source_sha256
    audit_context["source_file"] = context.source_file
    readiness = dict((task_plan.get("meta") or {}).get("readiness") or {})
    if not readiness:
        readiness = dict((task_plan.get("orchestration") or {}).get("readiness") or {})
    if not readiness:
        readiness = dict(context_payload.get("readiness") or {})
    result = orchestrate(
        project=str((plan.get("requirement") or {}).get("raw") or context.project_name or "项目"),
        spec_title=str(task_plan.get("source", {}).get("document_id") or "设计规格"),
        tasks=tasks,
        agents=agent_models(task_plan) or None,
        context=audit_context,
        input_digest=str((task_plan.get("meta") or {}).get("input_digest") or ""),
        readiness=readiness or None,
    )
    documents = render_outputs(result)
    rebuilt = taskplan_module.build_task_plan(
        result,
        context,
        plan_id=str(task_plan.get("plan_id") or ""),
        documents=documents,
        created_at=task_plan.get("created_at") or "",
        revision=int(task_plan.get("revision") or 1),
    )
    _apply_node_overrides(rebuilt, plan)
    _merge_baseline(rebuilt, baseline, plan)
    rebuilt["plan_version"] = int(task_plan.get("plan_version") or 1)
    rebuilt["revision"] = int(task_plan.get("revision") or 1) + 1
    old_lifecycle = dict(task_plan.get("lifecycle") or {})
    old_lifecycle["frozen"] = bool(old_lifecycle.get("frozen"))
    old_lifecycle.setdefault("state", "draft")
    old_lifecycle.setdefault("transitions", [])
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    transitions = list(old_lifecycle.get("transitions") or []) + [
        {
            "state": old_lifecycle.get("state") or "draft",
            "at": now,
            "note": f"编辑后重排，revision {rebuilt['revision']}",
        }
    ]
    old_approval = (task_plan.get("validation_result") or {}).get("approval")
    new_approval = (rebuilt.get("validation_result") or {}).get("approval")
    if isinstance(old_approval, dict) and not isinstance(new_approval, dict):
        transitions.append(
            {
                "state": old_lifecycle.get("state") or "draft",
                "at": now,
                "kind": "approval",
                "decision": "invalidated",
                "reviewer": str(old_approval.get("reviewer") or ""),
                "note": "编辑重排：上一修订版的人工放行失效，需重新审批",
            }
        )
    old_lifecycle["transitions"] = transitions
    rebuilt["lifecycle"] = old_lifecycle
    rebuilt["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    taskplan_module.refresh_delivery_manifest(rebuilt)
    return rebuilt, result, documents


_BASELINE_DETAIL_KEYS = (
    "stable_key",
    "full_title",
    "objective",
    "steps",
    "completion_criteria",
    "estimate_low",
    "estimate_high",
    "risks",
    "evidence_required",
    "agent_hint",
    "requirement_roles",
    "support_requirement_ids",
    "verification_gap_requirement_ids",
    "verification_gap",
    "verification_method",
    "verification_statement",
    "verification_environment",
    "verification_commands",
    "verification_probes",
    "evidence_required",
    "scope_paths",
    "scope_known",
    "write_scope",
    "status",
)


def _node_override_targets(node: dict) -> set[str]:
    """节点上显式编辑过的字段，重排合并时不得被基线回退。"""
    mapping = {
        "acceptance": ("objective", "completion_criteria"),
        "verification_commands": ("verification_commands",),
        "verification_probes": ("verification_probes",),
        "verification_statement": ("verification_statement",),
        "verification_method": ("verification_method",),
        "verification_environment": ("verification_environment",),
        "evidence_required": ("evidence_required",),
        "scope_paths": ("scope_paths", "write_scope"),
    }
    targets: set[str] = set()
    for source, keys in mapping.items():
        value = node.get(source)
        if value not in (None, "", [], {}):
            targets.update(keys)
    return targets


def _merge_baseline(rebuilt: dict, baseline: list[dict], plan: dict | None = None) -> None:
    """未编辑的任务保留原有规划细节（步骤、估算区间、风险、Agent 提示）。

    网页编辑器只暴露标题/描述/模块等少量字段；如果重排时把其余字段
    按通用模板重写，用户只改一个任务名也会让整份计划的审计细节退化。
    但节点上显式编辑过的验收/验证字段优先于基线，不能被回退。
    """
    nodes = {
        str(node.get("id")): node for node in (plan or {}).get("nodes") or []
    }
    by_id = {str(item.get("task_id")): item for item in baseline if item.get("task_id")}
    for task in rebuilt.get("tasks") or []:
        base = by_id.get(str(task.get("task_id")))
        if not base:
            continue
        node = nodes.get(str(task.get("task_id")))
        skipped = _node_override_targets(node) if node else set()
        unchanged_title = str(task.get("title") or "") == str(base.get("title") or "")
        for key in _BASELINE_DETAIL_KEYS:
            if key in skipped:
                continue
            value = base.get(key)
            if value in (None, "", [], {}):
                continue
            if unchanged_title or task.get(key) in (None, "", [], {}):
                task[key] = value


def _orchestrate_api():
    import backend.features.task_planning.adapter  # noqa: F401

    from spec2plan.orchestrate import orchestrate
    from spec2plan.render import render_outputs

    return orchestrate, render_outputs


def _apply_node_overrides(task_plan: dict, plan: dict) -> None:
    """网页上可编辑的标题/模块/描述优先于重新解析的结果。"""
    nodes = {str(node.get("id")): node for node in plan.get("nodes") or []}
    modules = task_plan.get("modules") or []
    packages = task_plan.get("work_packages") or []
    for task in task_plan.get("tasks") or []:
        node = nodes.get(task["task_id"])
        if not node:
            continue
        for source, target in (
            ("name", "title"),
            ("description", "description"),
            ("acceptance", "objective"),
            ("priority", "priority"),
            ("agent", "owner_role"),
        ):
            value = node.get(source)
            if value:
                task[target] = str(value)
        module_name = str(node.get("module") or "").strip()
        if not module_name:
            continue
        current = next(
            (item for item in modules if item["module_id"] == task["module_id"]), None
        )
        if current and current.get("title") == module_name:
            continue
        existing = next((item for item in modules if item.get("title") == module_name), None)
        if existing is None:
            existing = {
                "module_id": f"MOD-EDIT-{len(modules) + 1:02d}",
                "title": module_name,
                "objective": f"承接网页编辑新增的「{module_name}」任务。",
                "responsibilities": [f"负责 {module_name} 范围内的任务"],
                "deliverables": [f"{module_name} 交付物"],
                "design_id": "",
                "order": len(modules),
            }
            modules.append(existing)
        task["module_id"] = existing["module_id"]
        package = next(
            (
                item
                for item in packages
                if item["module_id"] == existing["module_id"]
                and item.get("phase") == task.get("phase")
            ),
            None,
        )
        if package is None:
            package = {
                "work_package_id": f"WP-{existing['module_id']}-{str(task.get('phase') or 'TASK').upper()}",
                "module_id": existing["module_id"],
                "title": f"{module_name} · {task.get('phase') or '任务'}",
                "objective": f"完成 {module_name} 的阶段工作。",
                "scope": [f"{module_name} 阶段任务"],
                "deliverables": [f"{module_name} 交付物"],
                "phase": task.get("phase"),
            }
            packages.append(package)
        task["work_package_id"] = package["work_package_id"]


def apply(plan: dict) -> dict:
    """用 M5 快照回填统一 plan（不改变节点/边）。"""
    task_plan = plan.get("task_decomposition") or {}
    payload = schedule_payload(task_plan)
    if not payload["assignments"]:
        raise ValueError("TaskPlan 缺少编排快照")
    meta = dict(plan.get("meta") or {})
    meta.update(
        {
            "engine": ENGINE,
            "engine_label": "Spec2Plan 任务分解与编排",
            "model": "spec2plan",
            "orchestrator": {
                "name": "spec2plan",
                "version": str((task_plan.get("meta") or {}).get("schema_version") or ""),
                "mode": "deterministic",
                "policy": "resource-aware",
                "metrics": payload.get("metrics") or {},
                "warnings": list((task_plan.get("meta") or {}).get("warnings") or []),
            },
            "task_plan_id": task_plan.get("plan_id"),
            "task_plan_version": task_plan.get("plan_version"),
            "source_project_id": task_plan.get("source_project_id"),
            "source_requirement_version": task_plan.get("source_requirement_version"),
            "edited": bool(meta.get("edited")),
            "generated_at": task_plan.get("created_at") or meta.get("generated_at"),
        }
    )
    # 门禁字段与 validation_result 同源：编辑重排/放行后 meta 不得保留
    # 上一修订版的旧门禁，否则“validation blocked、meta ready”双账本。
    import backend.features.task_planning.adapter  # noqa: F401

    from taskplan_service.taskplan import gate_meta_fields

    meta.update(gate_meta_fields(task_plan.get("validation_result")))
    meta["revision"] = int(task_plan.get("revision") or meta.get("revision") or 1)
    final = finalize_plan(
        requirement=plan.get("requirement") or "",
        nodes=plan.get("nodes") or [],
        edges=plan.get("edges") or [],
        stages=plan.get("stages") or [],
        meta=meta,
        warnings=list(plan.get("warnings") or []),
        parallel_groups=plan.get("parallel_groups") or [],
        schedule=payload,
    )
    plan.clear()
    plan.update(final)
    plan["task_decomposition"] = task_plan
    plan["orchestration"] = _ui_snapshot(task_plan, plan)
    plan["agent_document"] = _agent_document(task_plan, plan)
    return plan


def _ui_snapshot(task_plan: dict, plan: dict) -> dict:
    """把 M5 快照补成结果页/报告页都能直接读的结构。

    M5 快照本身只记录 task_id / agent / start / finish；结果页和
    orchestration-report 读取的是 ``agent_id``、``edges``、``stages``、
    ``timeline``。这里补齐而不是另存一份，避免两套排期各说各话。
    """
    data = snapshot(task_plan)
    data["stale"] = False
    data["policy"] = "spec2plan-resource-aware"
    data["taskplan_schema_version"] = str(task_plan.get("schema_version") or "")
    data["schema_version"] = str(
        (task_plan.get("generator") or {}).get("pipeline_schema_version")
        or (task_plan.get("meta") or {}).get("schema_version")
        or "1.0.0"
    )
    # UI 版本由本适配层自己维护；不再从旧的 agent_orchestrator 常量导入，
    # 避免 M5 的界面契约被旧编排包反向耦合。
    data["ui_schema_version"] = UI_SCHEMA_VERSION
    data["edges"] = [
        {
            "from": str(edge.get("from") or edge.get("source")),
            "to": str(edge.get("to") or edge.get("target")),
            "kind": "dependency",
            "label": str(edge.get("label") or ""),
            "critical": False,
        }
        for edge in plan.get("edges") or []
        if edge.get("from") and edge.get("to")
    ]
    assignments = []
    timeline: dict[str, list[dict]] = {}
    for item in data.get("assignments") or []:
        agent = str(item.get("agent") or item.get("agent_id") or "")
        row = dict(item)
        row["agent"] = agent
        row["agent_id"] = agent
        row["score"] = {}
        row["source"] = row.get("source") or ENGINE
        row["owner_role"] = row.get("owner_role") or ""
        row["requirement_ids"] = list(row.get("requirement_ids") or [])
        row["acceptance_ids"] = list(row.get("acceptance_ids") or [])
        assignments.append(row)
        timeline.setdefault(agent, []).append(
            {
                "task_id": row.get("task_id"),
                "start": row.get("start") or 0.0,
                "finish": row.get("finish") or 0.0,
                "data_ready": row.get("data_ready") or 0.0,
                "wait_reason": row.get("wait_reason") or "",
                "wait_kind": row.get("wait_kind") or "",
            }
        )
    data["assignments"] = assignments
    data["timeline"] = timeline
    levels = ((task_plan.get("dependencies") or {}).get("levels")) or {}
    stages: dict[int, list[dict]] = {}
    for row in assignments:
        level = int(levels.get(row["task_id"], 0))
        stages.setdefault(level, []).append(row)
    data["stages"] = [
        {
            "level": level,
            "name": f"阶段 {level + 1}",
            "parallel": len(rows) > 1,
            "node_ids": [row["task_id"] for row in rows],
            "nodes": [row["task_id"] for row in rows],
            "start": min((row.get("start") or 0.0) for row in rows),
            "finish": max((row.get("finish") or 0.0) for row in rows),
            "peak": len(rows),
            "waiting": sum(
                1
                for row in rows
                if float(row.get("start") or 0.0)
                > float(row.get("data_ready") or 0.0) + 1e-6
            ),
        }
        for level, rows in sorted(stages.items())
    ]
    raw_meta = data.get("meta")
    data["meta"] = {
        **(raw_meta if isinstance(raw_meta, dict) else {}),
        "mode": "spec2plan",
        "engine": ENGINE,
        "agent_profiles": list(data.get("agents") or []),
    }
    return data


def _agent_document(task_plan: dict, plan: dict) -> dict:
    markdown = (task_plan.get("documents") or {}).get("orchestration_md") or ""
    if not markdown:
        from .agent_document import generate_agent_document

        return generate_agent_document(plan)
    return {
        "format": "markdown",
        "source": ENGINE,
        "markdown": markdown,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "stale": False,
        "editable": True,
    }


def resequence(plan: dict) -> dict:
    """网页编辑后：重排 → 重建任务分解 → 回填 plan。"""
    rebuilt, _, _ = rebuild_taskplan(plan)
    candidate = dict(plan)
    candidate["task_decomposition"] = rebuilt
    meta = dict(candidate.get("meta") or {})
    meta["edited"] = True
    meta["edited_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    meta["revision"] = int(rebuilt.get("revision") or meta.get("revision") or 1)
    meta["lifecycle"] = dict(rebuilt.get("lifecycle") or {})
    candidate["meta"] = meta
    return apply(candidate)
