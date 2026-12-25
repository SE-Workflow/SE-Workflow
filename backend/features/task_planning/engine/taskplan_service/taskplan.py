"""OrchestrationPlan → TaskPlan（任务分解 / 任务编排文档的机器可读形态）。

TaskPlan 是模块 5 对外的唯一交付契约，字段分层如下：

- WBS：modules → work_packages → tasks
- 追溯：requirement_ids / acceptance_ids / support_requirement_ids /
  verification_gap_requirement_ids / design_traceability
- 排期：dependencies（levels/critical） + orchestration（资源受限排期）
- 质量：validation_result（覆盖率、可追溯性、验证证据缺口）
- 文档：documents（tasks_md / tasks_json / orchestration_md / orchestration_json）

所有覆盖率都由“任务角色”计算，不用标题猜测：实现任务才算需求覆盖，
验证任务才算验收覆盖，设计/文档/发布任务只算支撑覆盖。
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from html import unescape
from pathlib import Path
from typing import Any, Iterable

from .contracts import HandoffContext
from .handoff import compose_spec, context_to_payload
from .taskplan_schema import (
    GENERATOR_NAME,
    GENERATOR_VERSION,
    TASKPLAN_SCHEMA_VERSION,
)

ROLE_LABELS = {
    "api-engineer": "后端接口工程师",
    "core-engineer": "后端核心工程师",
    "data-engineer": "数据工程师",
    "cli-engineer": "前端交互工程师",
    "security-engineer": "安全工程师",
    "test-engineer": "测试工程师",
    "docs-engineer": "文档工程师",
    "release-manager": "运维发布工程师",
    "project-lead": "项目负责人",
}

PHASE_LABELS = {
    "design": "设计与契约",
    "implementation": "实现",
    "verification": "验证",
    "delivery": "交付与发布",
}

PHASE_SHORT = {
    "design": "DESIGN",
    "implementation": "IMPL",
    "verification": "VERIFY",
    "delivery": "DELIVER",
}

WORKSTREAM_MODULES = {
    "接口与契约": ("MOD-API", "接口与契约"),
    "核心实现": ("MOD-CORE", "核心实现"),
    "数据与存储": ("MOD-DATA", "数据与存储"),
    "CLI 与 UX": ("MOD-UX", "交互与客户端"),
    "安全与合规": ("MOD-SEC", "安全与合规"),
    "测试与验证": ("MOD-TEST", "测试与验证"),
    "文档与可观测性": ("MOD-DOC", "文档与可观测性"),
    "发布与交付": ("MOD-REL", "发布与交付"),
}

ROLE_AGENT_HINT = {
    "api-engineer": "backend",
    "core-engineer": "backend",
    "data-engineer": "data",
    "cli-engineer": "frontend",
    "security-engineer": "security",
    "test-engineer": "qa",
    "docs-engineer": "pm",
    "release-manager": "devops",
    "project-lead": "pm",
}


def _clean(value: object) -> str:
    return " ".join(str(value or "").split()).strip()


def _short_title(title: str, *, limit: int = 56) -> str:
    """标题里只保留“做什么”，把验收正文留在描述里。

    TaskPlan 的标题是下游派工索引，默认压到 56 字符以内；完整需求文本
    仍保留在 description、requirement_ids 和 source_refs，不会因标题省略而丢失。
    """
    text = _clean(title)
    for marker in ("；验收：", "; 验收：", "；验证：", "；测试报告"):
        if marker in text:
            text = text.split(marker, 1)[0]
    if limit and len(text) > limit:
        return text[: limit - 1].rstrip("，、；:： ") + "…"
    return text


def _task_role(task: Any) -> str:
    """返回 implements / verifies / supports / verification_gap。

    角色必须优先读取任务上的显式分组字段，不能用 requirement_ids 猜：
    支撑任务和验证缺口任务也可能携带需求号，猜错会虚增覆盖率。
    """
    tags = set(getattr(task, "tags", []) or [])
    phase = str(getattr(task, "phase", "") or "")
    if getattr(task, "verification_gap", False) or getattr(
        task, "verification_gap_requirement_ids", None
    ) or "verification-gap" in tags:
        return "verification_gap"
    if tags & {"req-derived:docs", "kind:docs", "support", "documentation"}:
        return "supports"
    if phase == "verification":
        return "verifies"
    if phase == "implementation" and getattr(task, "requirement_ids", None):
        return "implements"
    if getattr(task, "support_requirement_ids", None):
        return "supports"
    return "supports"


def _module_plan(context: HandoffContext, tasks: list[Any]) -> tuple[list[dict], list[dict]]:
    """按设计模块建 WBS；没有设计模块时按工程工作流建。"""
    modules: list[dict] = []
    packages: list[dict] = []

    if context.design_modules:
        modules.append(
            {
                "module_id": "DES-000",
                "title": "总体设计与验收基线",
                "objective": "冻结架构、接口、数据契约与验收基线，为各设计模块提供共同前提。",
                "responsibilities": ["总体架构与接口契约", "验收基线与质量门", "跨模块依赖协调"],
                "deliverables": ["设计基线", "接口契约", "验收基线"],
                "design_id": "",
                "order": 0,
            }
        )
        for index, module in enumerate(context.design_modules, start=1):
            modules.append(
                {
                    "module_id": module.design_id,
                    "title": module.name,
                    "objective": (module.responsibilities or [module.name])[0],
                    "responsibilities": module.responsibilities or [module.name],
                    "deliverables": module.acceptance or [f"{module.name} 交付物"],
                    "design_id": module.design_id,
                    "requirement_ids": list(module.requirement_ids),
                    "order": index,
                }
            )
        modules.append(
            {
                "module_id": "OPS-001",
                "title": "交付与发布",
                "objective": "完成安装、配置、追溯文档与发布验收，形成可交付基线。",
                "responsibilities": ["交付文档与追溯索引", "发布准备与回滚"],
                "deliverables": ["交付文档", "发布清单", "回滚说明"],
                "design_id": "",
                "order": len(modules),
            }
        )
    else:
        used: list[str] = []
        for task in tasks:
            if task.workstream not in used:
                used.append(task.workstream)
        if any(task.phase == "design" for task in tasks) and "设计与契约" not in used:
            used.insert(0, "设计与契约")
        for index, workstream in enumerate(used):
            module_id, title = WORKSTREAM_MODULES.get(
                workstream, (f"MOD-{index + 1:03d}", workstream or "通用实现")
            )
            modules.append(
                {
                    "module_id": module_id,
                    "title": title,
                    "objective": f"交付 {title} 范围内的任务与证据。",
                    "responsibilities": [f"负责 {title} 的实现、验证与交接"],
                    "deliverables": [f"{title} 交付物"],
                    "design_id": "",
                    "order": index,
                }
            )

    module_ids = {module["module_id"] for module in modules}
    for module in modules:
        phases: list[str] = []
        for task in tasks:
            if _module_for_task(task, context, modules) != module["module_id"]:
                continue
            if task.phase not in phases:
                phases.append(task.phase)
        for phase in phases:
            packages.append(
                {
                    "work_package_id": f"WP-{module['module_id']}-{PHASE_SHORT.get(phase, phase.upper())}",
                    "module_id": module["module_id"],
                    "title": f"{module['title']} · {PHASE_LABELS.get(phase, phase)}",
                    "objective": f"完成 {module['title']} 的{PHASE_LABELS.get(phase, phase)}工作。",
                    "scope": [f"{module['title']} 范围内 {PHASE_LABELS.get(phase, phase)}任务"],
                    "deliverables": list(module["deliverables"]),
                    "phase": phase,
                }
            )
    # 防御：任务指向了不存在的模块时，补一个兜底模块，避免前端 WBS 丢任务。
    for task in tasks:
        if _module_for_task(task, context, modules) not in module_ids:
            modules.append(
                {
                    "module_id": "MOD-MISC",
                    "title": "其他任务",
                    "objective": "承接未能归属到设计模块的通用任务。",
                    "responsibilities": ["通用工程任务"],
                    "deliverables": ["通用交付物"],
                    "design_id": "",
                    "order": len(modules),
                }
            )
            module_ids.add("MOD-MISC")
            break
    return modules, packages


def _module_for_task(task: Any, context: HandoffContext, modules: list[dict]) -> str:
    phase = str(getattr(task, "phase", "") or "")
    if context.design_modules:
        if phase == "design":
            return "DES-000"
        if phase == "delivery":
            return "OPS-001"
        for requirement_id in getattr(task, "requirement_ids", []) or []:
            module_id = context.module_for_requirement(requirement_id)
            if module_id:
                return module_id
        return "OPS-001" if phase == "verification" else "DES-000"
    known = {module["module_id"] for module in modules}
    module_id, _ = WORKSTREAM_MODULES.get(
        str(getattr(task, "workstream", "") or ""),
        ("MOD-CORE", "核心实现"),
    )
    if phase == "design" and "MOD-DESIGN" in known:
        return "MOD-DESIGN"
    return module_id if module_id in known else (next(iter(known), "MOD-CORE"))


def _design_ids(task: Any, context: HandoffContext) -> list[str]:
    if context.design_derived:
        return []
    result: list[str] = []
    for requirement_id in getattr(task, "requirement_ids", []) or []:
        for design_id in context.traceability.get(requirement_id, []):
            if design_id not in result:
                result.append(design_id)
    return result


def _scope_for_task(
    task: Any, context: HandoffContext, module_id: str = ""
) -> list[str]:
    """把设计模块/需求显式声明的写作用域合并到任务。

    只合并结构化工件中的事实：设计模块 ``scope_paths``、需求
    ``scope_paths``、任务已有的 ``scope_paths``。不按模块名、需求标题或
    自然语言猜路径；没有声明就保持 ``scope_known=False``。
    """
    paths = [
        str(path).strip()
        for path in (getattr(task, "scope_paths", None) or [])
        if str(path).strip()
    ]
    module_by_id = {module.design_id: module for module in context.design_modules}
    requirement_by_id = {
        requirement.requirement_id: requirement
        for requirement in context.requirements
    }
    direct_module = module_by_id.get(module_id)
    if direct_module:
        paths.extend(path for path in direct_module.scope_paths if path not in paths)
    for design_id in _design_ids(task, context):
        module = module_by_id.get(design_id)
        if module:
            paths.extend(path for path in module.scope_paths if path not in paths)
    for requirement_id in getattr(task, "requirement_ids", []) or []:
        requirement = requirement_by_id.get(str(requirement_id))
        if requirement:
            paths.extend(path for path in requirement.scope_paths if path not in paths)
    if paths:
        task.scope_paths = list(dict.fromkeys(paths))[:32]
        task.scope_known = True
    return list(getattr(task, "scope_paths", None) or [])


def apply_context_scopes(plan: Any, context: HandoffContext) -> None:
    """在渲染编排文档前把结构化写域写入任务。

    render_outputs 早于 build_task_plan；如果只在 build_task_plan 内应用，
    编排文档会继续显示“写域未声明”，与 TaskPlan 不一致。
    """
    for task in getattr(plan, "tasks", None) or []:
        _scope_for_task(task, context)


def _levels(tasks: list[Any]) -> dict[str, int]:
    """任务层级（根为 0）；Kahn 迭代，长链不会递归爆栈。"""
    by_id = {task.id: task for task in tasks}
    indegree: dict[str, int] = {}
    successors: dict[str, list[str]] = {task.id: [] for task in tasks}
    for task in tasks:
        deps = [dep for dep in task.depends_on if dep in by_id]
        indegree[task.id] = len(deps)
        for dep in deps:
            successors[dep].append(task.id)
    levels: dict[str, int] = {task.id: 0 for task in tasks}
    queue = sorted([task_id for task_id, value in indegree.items() if value == 0])
    visited = 0
    while queue:
        current = queue.pop(0)
        visited += 1
        for nxt in sorted(successors.get(current, [])):
            levels[nxt] = max(levels[nxt], levels[current] + 1)
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                queue.append(nxt)
                queue.sort()
    if visited != len(tasks):
        # 保持旧行为：有环时仍返回已有层级，但由校验/审计显式报告；
        # 不在这里抛错，避免编辑中的半成品计划无法保存。
        pass
    return levels


def _hours(effort: float) -> float:
    """人日 → 人时；只做单位转换与半小时显示取整，不改变任务实际工期。"""
    return round(max(0.05, float(effort or 0.05) * 8) * 2) / 2


def _orchestration_payload(plan: Any) -> dict:
    """把 M5 排期转成 Studio 结果页消费的快照结构。"""
    tasks = {task.id: task for task in plan.tasks}
    finish_by_task = {item.task_id: item.finish for item in plan.assignments}
    assignments = []
    for item in plan.assignments:
        task = tasks.get(item.task_id)
        deps = [dep for dep in (task.depends_on if task else []) if dep in finish_by_task]
        data_ready = max((finish_by_task[dep] for dep in deps), default=0.0)
        waiting = item.start > data_ready + 1e-6
        assignments.append(
            {
                "task_id": item.task_id,
                "agent": item.agent_id,
                "start": round(item.start, 3),
                "finish": round(item.finish, 3),
                "duration": round(item.duration, 3),
                "data_ready": round(data_ready, 3),
                "wait_kind": "resource" if waiting else "",
                "wait_reason": (
                    f"等待 {item.agent_id} 空闲槽位" if waiting else ""
                ),
                "source": "spec2plan",
                "overridden": False,
            }
        )
    critical_links = [
        {"from": source, "to": target}
        for source, target in zip(plan.critical_path, plan.critical_path[1:])
    ]
    return {
        "engine": "spec2plan",
        "policy": "spec2plan-resource-aware",
        "parallelization": {
            "policy": "resource-aware",
            "dependency_strategy": "semantic-prerequisites-only",
            "wave_count": len(list(plan.execution_waves or [])),
            "max_parallelism": max(
                (
                    len(list(wave.get("tasks") or []))
                    for wave in (plan.execution_waves or [])
                    if isinstance(wave, dict)
                ),
                default=1,
            ),
            "note": "依赖只表达真实写域/契约/验证前置，不以线性顺序替代可并行工作。",
        },
        "generated_at": plan.generated_at,
        "assignments": assignments,
        "critical_path": list(plan.critical_path),
        "critical_links": critical_links,
        "makespan": round(plan.makespan, 3),
        "metrics": dict(plan.metrics or {}),
        "agents": [agent.to_dict() for agent in plan.agents],
        "warnings": list(plan.warnings or []),
        "audit": dict(plan.audit or {}),
        "readiness": dict(plan.readiness or {}),
        "quality_gates": list(plan.quality_gates or []),
        "execution_waves": list(plan.execution_waves or []),
        "topology": dict(getattr(plan, "topology", {}) or {}),
        "schema_version": plan.schema_version,
        "stale": False,
    }


def build_task_plan(
    plan: Any,
    context: HandoffContext,
    *,
    plan_id: str,
    documents: dict[str, str],
    created_at: str = "",
    revision: int = 1,
) -> dict:
    """把一次 M5 生成结果组装成 TaskPlan。"""
    modules, packages = _module_plan(context, plan.tasks)
    module_map = {module["module_id"]: module for module in modules}
    package_by_key = {
        (package["module_id"], package.get("phase")): package for package in packages
    }
    acceptance_index = context.acceptance_index()
    levels = _levels(plan.tasks)
    now = created_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    tasks: list[dict] = []
    for task in plan.tasks:
        role = _task_role(task)
        module_id = _module_for_task(task, context, modules)
        _scope_for_task(task, context, module_id)
        package = package_by_key.get((module_id, task.phase))
        if package is None:
            package = {
                "work_package_id": f"WP-{module_id}-{PHASE_SHORT.get(task.phase, 'TASK')}",
                "module_id": module_id,
                "phase": task.phase,
            }
            packages.append(
                {
                    **package,
                    "title": f"{module_map.get(module_id, {}).get('title', module_id)} · {PHASE_LABELS.get(task.phase, task.phase)}",
                    "objective": "承接该模块的阶段任务。",
                    "scope": ["该模块阶段任务"],
                    "deliverables": ["阶段交付物"],
                }
            )
            package_by_key[(module_id, task.phase)] = package

        requirement_ids = [str(item) for item in (task.requirement_ids or [])]
        support_ids = [str(item) for item in (getattr(task, "support_requirement_ids", []) or [])]
        gap_ids = [str(item) for item in (getattr(task, "verification_gap_requirement_ids", []) or [])]
        if role == "verification_gap":
            # 缺口任务只能进入缺口分组，绝不能被算作直接验证。
            gap_ids = list(dict.fromkeys(gap_ids + requirement_ids))
            direct_ids: list[str] = []
            support_ids = []
        elif support_ids or gap_ids:
            # 编辑往返后显式分组优先；任务自己的 requirement_ids 是直接绑定。
            direct_ids = [
                item
                for item in requirement_ids
                if item not in support_ids and item not in gap_ids
            ]
        elif role in {"implements", "verifies"}:
            direct_ids = requirement_ids
            support_ids = []
            gap_ids = []
        else:
            direct_ids = []
            support_ids = requirement_ids
            gap_ids = []

        # 验收 ID 先留空，等全部任务生成后再按“需求 → 验证任务”分配。
        # 每个验证任务只拿到自己实际负责的验收，避免同一需求的全部验收
        # 被复制到每一个验证任务，造成虚假的全覆盖。
        acceptance_ids: list[str] = []

        refs = [
            {
                "section": ref.section,
                "path": ref.section,
                "line": ref.line,
                "quote": ref.quote,
                "derived": bool(getattr(ref, "derived", False)),
            }
            for ref in (task.source_refs or [])
        ]
        acceptance = list(task.acceptance or [])
        deliverable = _clean(task.deliverable) or f"{task.title} 交付物"
        steps = _steps_for(task, role, refs, acceptance)
        tasks.append(
            {
                "task_id": task.id,
                "stable_key": task.stable_key,
                "module_id": module_id,
                "work_package_id": package["work_package_id"],
                "title": _short_title(task.title),
                "full_title": task.title,
                "description": task.description,
                "objective": (acceptance[0] if acceptance else f"完成「{task.title}」"),
                "requirement_ids": direct_ids,
                "acceptance_ids": acceptance_ids,
                "support_requirement_ids": support_ids,
                "verification_gap_requirement_ids": gap_ids,
                "verification_gap": role == "verification_gap",
                "requirement_roles": {
                    **{requirement_id: role for requirement_id in direct_ids},
                    **{requirement_id: "supports" for requirement_id in support_ids},
                    **{
                        requirement_id: "verification_gap"
                        for requirement_id in gap_ids
                    },
                },
                "phase": task.phase,
                "tags": list(task.tags or []),
                "source_refs": refs,
                "design_ids": _design_ids(task, context),
                "steps": steps,
                "inputs": list(task.input_contract or [])
                or [f"规格出处：{refs[0]['section']}" if refs else "待补充规格出处"],
                "outputs": list(task.output_contract or []) or [deliverable],
                "deliverables": [deliverable],
                "dependencies": [str(item) for item in (task.depends_on or [])],
                "owner_role": ROLE_LABELS.get(task.role, task.role),
                "engine_role": task.role,
                "agent_hint": ROLE_AGENT_HINT.get(task.role, ""),
                "priority": task.priority,
                "estimated_effort": _hours(task.effort),
                "estimated_effort_days": round(float(task.effort or 0.0), 4),
                "estimate_low": _hours(task.estimate_low or task.effort),
                "estimate_high": _hours(task.estimate_high or task.effort),
                "effort_days": round(float(task.effort or 0), 4),
                "completion_criteria": acceptance,
                "acceptance_criteria": acceptance,
                "quality_gate": task.quality_gate,
                "verification_method": task.verification_method,
                "verification_statement": task.verification_statement,
                "verification_environment": task.verification_environment,
                "verification_commands": list(task.verification_commands or []),
                "verification_probes": list(task.verification_probes or []),
                "evidence_required": list(task.evidence_required or []),
                "scope_paths": list(task.scope_paths or []),
                "scope_known": bool(task.scope_known),
                "write_scope": (
                    "、".join(task.scope_paths) if task.scope_known else ""
                ),
                "risks": [task.risk] if getattr(task, "risk", "") else [],
                "status": "todo",
                "level": levels.get(task.id, 0),
            }
        )

    levels_map = {task["task_id"]: task["level"] for task in tasks}
    edges = [
        {"source": dep, "target": task["task_id"], "kind": "dependency"}
        for task in tasks
        for dep in task["dependencies"]
        if dep in levels_map
    ]
    _bind_acceptance_ids(tasks, acceptance_index)
    validation = _validate(context, plan, tasks, acceptance_index)
    traceability = _traceability(context, tasks, acceptance_index)
    design_traceability = {
        task["task_id"]: task["design_ids"] for task in tasks if task["design_ids"]
    }

    pipeline_context = getattr(plan, "context", {}) or {}
    document_control = (
        dict(pipeline_context.get("document_control") or {})
        if isinstance(pipeline_context.get("document_control"), dict)
        else {}
    )
    source_context = context_to_payload(context)
    source_context.update(
        {
            "source_sha256": (
                context.source_sha256
                or str(pipeline_context.get("source_sha256") or "")
            ),
            "source_file": (
                context.source_file
                or str(pipeline_context.get("source_file") or "")
            ),
            "source_encoding": (
                context.source_encoding
                or str(pipeline_context.get("source_encoding") or "utf-8")
            ),
            "source_spec_version": (
                document_control.get("spec_version")
                or context.source_spec_version
                or "unversioned"
            ),
            "source_status": (
                context.source_status
                if context.source_status not in ("", "unknown")
                else document_control.get("source_status")
                or "unknown"
            ),
            "source_metadata": (
                dict(pipeline_source_metadata)
                if isinstance(
                    (pipeline_source_metadata := pipeline_context.get("source_metadata")),
                    dict,
                )
                else dict(context.source_metadata)
            ),
            "document_control": document_control,
            "readiness": dict(getattr(plan, "readiness", {}) or {}),
            "goals": list(getattr(context, "goals", []) or [])
            or list(pipeline_context.get("goals") or []),
            "non_goals": list(getattr(context, "non_goals", []) or [])
            or list(pipeline_context.get("non_goals") or []),
        }
    )

    source_status = str(source_context.get("source_status") or "unknown")
    source_sha256 = str(source_context.get("source_sha256") or "")
    source_file = str(source_context.get("source_file") or "")
    if context.design_artifact_id and not context.design_derived:
        document_id = context.design_artifact_id
    elif source_file:
        # 同名设计文件可能来自不同设计；用来源哈希短后缀保证可区分，
        # 同时保留可读的文件名前缀。
        stem = Path(source_file).stem
        document_id = f"{stem}-{source_sha256[:8]}" if source_sha256 else stem
    else:
        document_id = f"SPEC-{plan_id}"
    if not source_file:
        source_file = f"{document_id}.md"
    source_version = str(
        source_context.get("source_spec_version")
        or context.source_spec_version
        or "unversioned"
    )

    payload = {
        "schema_version": TASKPLAN_SCHEMA_VERSION,
        "generator": {
            "mode": "legacy-preview",
            "name": GENERATOR_NAME,
            "version": GENERATOR_VERSION,
            "pipeline_schema_version": str(getattr(plan, "schema_version", "") or ""),
            "generated_at": now,
        },
        "lifecycle": {
            "state": "draft",
            "frozen": False,
            "frozen_at": "",
            "transitions": [
                {"state": "draft", "at": now, "note": "由任务分解与编排模块生成"}
            ],
        },
        "plan_id": plan_id,
        "plan_version": 1,
        "revision": revision,
        "status": "draft",
        "summary": _summary(context, plan, tasks),
        "created_at": now,
        "updated_at": now,
        "connection_name": "SE Workflow Studio · Spec2Plan",
        "source_project_id": context.run_id,
        "source_requirement_version": context.requirement_version,
        "source_requirement_hash": source_sha256,
        "design_digest": context.design_digest,
        "source": {
            "project_id": context.run_id,
            "project_name": context.project_name,
            "document_id": document_id,
            "filename": source_file,
            "version": source_version,
            "status": source_status,
            "source_requirement_hash": source_sha256,
            "approval_id": context.design_approval_id,
            "summary": _summary(context, plan, tasks),
            "requirements": [
                {
                    "id": requirement.requirement_id,
                    "title": requirement.name,
                    "kind": requirement.kind,
                    "description": requirement.description,
                    "acceptance": acceptance_index.get(requirement.requirement_id, []),
                }
                for requirement in context.requirements
            ],
            "context": source_context,
        },
        "modules": modules,
        "work_packages": packages,
        "tasks": tasks,
        "dependencies": {
            "nodes": [task["task_id"] for task in tasks],
            "edges": edges,
            "levels": levels_map,
            "critical_path": list(plan.critical_path),
            "critical_hours": round(float(plan.critical_length or 0) * 8, 1),
            "makespan_days": round(float(plan.makespan or 0), 2),
        },
        "validation_result": validation,
        "traceability_matrix": traceability,
        "design_traceability": design_traceability,
        "risks": [item for item in (plan.risks or [])][:20],
        "assumptions": list(plan.assumptions or [])[:20],
        "documents": documents,
        "orchestration": _orchestration_payload(plan),
        "meta": {
            "engine": "spec2plan",
            "engine_label": "Spec2Plan 任务分解与编排",
            "schema_version": plan.schema_version,
            "taskplan_schema_version": TASKPLAN_SCHEMA_VERSION,
            "generator": {
                "name": GENERATOR_NAME,
                "version": GENERATOR_VERSION,
            },
            "input_digest": plan.input_digest,
            "spec_title": plan.spec_title,
            "audit": plan.audit,
            "readiness": plan.readiness,
            "quality_gates": plan.quality_gates,
            "execution_waves": plan.execution_waves,
            "warnings": list(plan.warnings or []),
        },
    }
    payload["delivery"] = _delivery_manifest(payload)
    return payload


def _delivery_manifest(payload: dict[str, Any]) -> dict[str, Any]:
    """固定交付包：三件套 + 机器契约的哈希与版本。

    ``taskplan_json`` 是当前 TaskPlan（不含 delivery 自身）的规范 JSON 哈希；
    其余工件取 documents 中的原始文本。哈希只证明交付内容一致，不证明
    审计通过、验证已执行或可发布。
    """
    canonical = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    documents = payload.get("documents") or {}
    entries: list[dict[str, Any]] = [
        {
            "name": "taskplan_json",
            "media_type": "application/json",
            "sha256": hashlib.sha256(canonical).hexdigest(),
            "bytes": len(canonical),
        }
    ]
    media_types = {
        "tasks_md": "text/markdown",
        "tasks_json": "application/json",
        "orchestration_md": "text/markdown",
        "orchestration_json": "application/json",
    }
    for name in ("tasks_md", "orchestration_md", "tasks_json", "orchestration_json"):
        text = documents.get(name)
        if not isinstance(text, str):
            continue
        raw = text.encode("utf-8")
        entries.append(
            {
                "name": name,
                "media_type": media_types[name],
                "sha256": hashlib.sha256(raw).hexdigest(),
                "bytes": len(raw),
            }
        )
    required = ["taskplan_json", "tasks_md", "orchestration_md"]
    present = {entry["name"] for entry in entries}
    missing = [name for name in required if name not in present]
    bundle_source = "\n".join(
        f"{entry['name']}:{entry['sha256']}" for entry in entries
    ).encode("utf-8")
    generator = payload.get("generator") or {}
    return {
        "schema_version": "taskplan-delivery/v1",
        "required": required,
        "artifacts": entries,
        "complete": not missing,
        "missing": missing,
        "bundle_sha256": hashlib.sha256(bundle_source).hexdigest(),
        "plan_id": payload.get("plan_id", ""),
        "plan_version": payload.get("plan_version", 1),
        "taskplan_schema_version": payload.get("schema_version", ""),
        "generator": {
            "name": generator.get("name", ""),
            "version": generator.get("version", ""),
        },
        "source_requirement_hash": payload.get("source_requirement_hash", ""),
        "execution_entry": "TaskPlan JSON + tasks_md §6 + orchestration_md",
        "limitations": [
            "哈希只证明交付内容一致，不证明审计通过或验证已执行。",
            "required 三件套缺失时 complete=false，不得进入执行。",
        ],
    }


def refresh_delivery_manifest(task_plan: dict[str, Any]) -> dict[str, Any]:
    """在编辑/重排/覆盖字段后重建交付清单，避免哈希停留在旧任务。"""
    payload = {key: value for key, value in task_plan.items() if key != "delivery"}
    task_plan["delivery"] = _delivery_manifest(payload)
    return task_plan


def gate_meta_fields(validation: dict[str, Any] | None) -> dict[str, Any]:
    """门禁字段的唯一写点：meta 与 validation_result 必须同源同值。

    桥接、编辑重排、人工放行、导入重算都经由此函数写 meta，避免
    “validation 说 blocked、meta 说 ready” 的双账本。
    """
    validation = validation if isinstance(validation, dict) else {}
    ready = validation.get("execution_ready")
    if ready is True:
        gate = "ready"
    elif ready is False:
        gate = "blocked"
    else:
        gate = "legacy" if validation else "missing"
    approval = validation.get("approval")
    if (
        isinstance(approval, dict)
        and approval.get("decision") == "approved"
        and ready is True
    ):
        gate = "approved"
    return {
        "execution_ready": ready,
        "execution_gate": gate,
        "acceptance_total": int(validation.get("acceptance_total") or 0),
        "acceptance_covered": int(validation.get("acceptance_covered") or 0),
        "audit_status": validation.get("audit_status"),
        "release_status": validation.get("release_status"),
        "readiness_status": validation.get("readiness_status"),
        "approval": approval if isinstance(approval, dict) else None,
    }


def _task_model_from_dict(item: dict[str, Any], module_titles: dict[str, str]):
    """把 TaskPlan 任务字典还原成 spec2plan Task，供服务端重算审计使用。"""
    from spec2plan.models import SourceRef, Task

    refs = []
    for ref in item.get("source_refs") or []:
        if not isinstance(ref, dict):
            continue
        quote = str(ref.get("quote") or "").strip()
        if not quote:
            continue
        refs.append(
            SourceRef(
                section=str(ref.get("section") or ""),
                heading_path=list(ref.get("heading_path") or []),
                line=int(ref.get("line") or 0),
                quote=quote,
                derived=bool(ref.get("derived")),
            )
        )
    acceptance = [
        str(value)
        for value in (item.get("acceptance_criteria") or item.get("completion_criteria") or [])
        if str(value).strip()
    ]
    return Task(
        id=str(item["task_id"]),
        title=str(item.get("full_title") or item.get("title") or item["task_id"]),
        description=str(item.get("description") or ""),
        workstream=module_titles.get(str(item.get("module_id")), str(item.get("module_id") or "核心实现")),
        role=str(item.get("engine_role") or "core-engineer"),
        effort=float(item.get("estimated_effort_days") or item.get("effort_days") or 1.0),
        priority=str(item.get("priority") or "P1"),
        stable_key=str(item.get("stable_key") or ""),
        depends_on=[str(value) for value in item.get("dependencies") or []],
        acceptance=acceptance,
        deliverable=str((item.get("deliverables") or [""])[0]),
        source_refs=refs,
        tags=list(item.get("tags") or []),
        requirement_ids=list(item.get("requirement_ids") or []),
        support_requirement_ids=list(item.get("support_requirement_ids") or []),
        verification_gap_requirement_ids=list(item.get("verification_gap_requirement_ids") or []),
        verification_gap=bool(item.get("verification_gap")),
        phase=str(item.get("phase") or "implementation"),
        quality_gate=str(item.get("quality_gate") or ""),
        input_contract=list(item.get("inputs") or []),
        output_contract=list(item.get("outputs") or []),
        verification_method=str(item.get("verification_method") or ""),
        verification_statement=str(item.get("verification_statement") or ""),
        verification_environment=str(item.get("verification_environment") or ""),
        verification_commands=list(item.get("verification_commands") or []),
        verification_probes=list(item.get("verification_probes") or []),
        evidence_required=list(item.get("evidence_required") or []),
        scope_paths=list(item.get("scope_paths") or []),
        scope_known=bool(item.get("scope_known")),
    )


def recompute_validation(
    task_plan: dict[str, Any],
    *,
    approval: dict[str, Any] | None = None,
    note: str = "",
) -> dict[str, Any]:
    """服务端重算审计结论；客户端随包携带的 validation_result 一律不采信。

    导入/冻结等入口拿到的是外部 JSON，其 ``execution_ready``、``approval``
    可能是伪造或过期的。这里用任务与 source.context 重新跑编排与校验，
    把结论写回 validation_result / meta / delivery，并可选记录 lifecycle。
    ``approval`` 只允许传入服务端已记录的人工放行（如冻结保留），导入传 None。
    """
    from spec2plan.orchestrate import orchestrate

    from .handoff import context_from_payload

    context_payload = ((task_plan.get("source") or {}).get("context")) or {}
    if not isinstance(context_payload, dict) or not context_payload:
        raise ValueError("导入/重算需要 source.context（模块 1 交接上下文）；缺失时无法服务端复核审计。")
    context = context_from_payload(context_payload)
    module_titles = {
        str(module.get("module_id")): str(module.get("title") or module.get("module_id"))
        for module in task_plan.get("modules") or []
        if isinstance(module, dict)
    }
    models = [
        _task_model_from_dict(item, module_titles)
        for item in task_plan.get("tasks") or []
        if isinstance(item, dict) and str(item.get("task_id") or "").strip()
    ]
    if not models:
        raise ValueError("TaskPlan 没有可复核的任务，不能重算审计。")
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
    raw_meta = task_plan.get("meta")
    meta = raw_meta if isinstance(raw_meta, dict) else {}
    readiness = dict(meta.get("readiness") or {}) or dict(context_payload.get("readiness") or {})
    result = orchestrate(
        project=str(context.project_name or task_plan.get("source_project_id") or "项目"),
        spec_title=str((task_plan.get("source") or {}).get("document_id") or "设计规格"),
        tasks=models,
        agents=None,
        context=audit_context,
        input_digest=str(meta.get("input_digest") or context.design_digest or ""),
        readiness=readiness or None,
    )
    validation = _validate(
        context,
        result,
        list(task_plan.get("tasks") or []),
        context.acceptance_index(),
        approval=approval,
    )
    task_plan["validation_result"] = validation
    task_plan["approval"] = validation.get("approval")
    task_plan.setdefault("meta", {}).update(gate_meta_fields(validation))
    if note:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        lifecycle = dict(task_plan.get("lifecycle") or {})
        lifecycle["transitions"] = list(lifecycle.get("transitions") or []) + [
            {
                "state": str(lifecycle.get("state") or task_plan.get("status") or "draft"),
                "at": now,
                "note": note,
            }
        ]
        task_plan["lifecycle"] = lifecycle
    task_plan["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    refresh_delivery_manifest(task_plan)
    return validation


def approve_taskplan(
    task_plan: dict[str, Any],
    *,
    reviewer: str,
    scope: str,
    note: str = "",
    basis: str = "",
) -> dict[str, Any]:
    """记录人工放行，把“结构通过但审计/就绪 conditional”的计划转为可执行。

    放行不是绕过结构门禁：只有 ``passed=true``、``release_status=ready`` 且
    审计/就绪不是 blocked 的计划才能审批。审批记录 reviewer、scope、
    timestamp 与依据，并写入 validation_result 和 delivery 清单。
    """
    reviewer = str(reviewer or "").strip()
    scope = str(scope or "").strip()
    if not reviewer:
        raise ValueError("人工放行必须记录 reviewer。")
    if not scope:
        raise ValueError("人工放行必须记录 scope（放行范围/批次/风险接受范围）。")
    lifecycle = dict(task_plan.get("lifecycle") or {})
    if lifecycle.get("frozen"):
        raise ValueError("计划已冻结，人工放行不能修改冻结修订版；请先创建新修订版。")
    validation = task_plan.get("validation_result")
    if not isinstance(validation, dict):
        raise ValueError("TaskPlan 缺少 validation_result，不能人工放行。")
    if validation.get("passed") is not True:
        raise ValueError("TaskPlan 结构校验未通过，不能人工放行。")
    if str(validation.get("release_status") or "") != "ready":
        raise ValueError("发布基线未 ready，不能人工放行。")
    audit_status = str(validation.get("audit_status") or "")
    readiness_status = str(validation.get("readiness_status") or "")
    if audit_status == "blocked" or readiness_status == "blocked":
        raise ValueError("审计或规格就绪为 blocked，不能由人工绕过。")
    if int(validation.get("acceptance_total") or 0) <= 0:
        raise ValueError("TaskPlan 没有需求级验收，不能人工放行。")
    approved_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    approval = {
        "decision": "approved",
        "reviewer": reviewer,
        "scope": scope,
        "approved_at": approved_at,
        "note": str(note or "").strip(),
        "basis": str(basis or "").strip(),
        "previous_execution_ready": bool(validation.get("execution_ready")),
        "audit_status": audit_status,
        "readiness_status": readiness_status,
        "release_status": "ready",
    }
    validation = dict(validation)
    validation["approval"] = approval
    validation["execution_ready"] = True
    gate = dict(validation.get("execution_gate") or {})
    gate.update(
        {
            "ready": True,
            "approved_by_human": True,
            "requires_human_approval": False,
            "approval_scope": scope,
        }
    )
    validation["execution_gate"] = gate
    task_plan["validation_result"] = validation
    task_plan["approval"] = approval
    task_plan["updated_at"] = approved_at
    # 放行是一次修订：revision 必须前进，乐观锁与下游缓存才能感知变化。
    task_plan["revision"] = int(task_plan.get("revision") or 1) + 1
    task_plan.setdefault("meta", {}).update(gate_meta_fields(validation))
    lifecycle = dict(task_plan.get("lifecycle") or {})
    lifecycle["transitions"] = list(lifecycle.get("transitions") or []) + [
        {
            "state": str(lifecycle.get("state") or task_plan.get("status") or "draft"),
            "at": approved_at,
            "kind": "approval",
            "decision": "approved",
            "reviewer": reviewer,
            "scope": scope,
            "note": f"人工放行：reviewer={reviewer}；scope={scope}"
            + (f"；basis={str(basis).strip()}" if str(basis or "").strip() else ""),
        }
    ]
    task_plan["lifecycle"] = lifecycle
    return refresh_delivery_manifest(task_plan)


def audit_imported_taskplan(task_plan: dict[str, Any]) -> dict[str, Any]:
    """导入入口的服务端审计：有 context 就重算；无 context 显式降级 legacy。

    客户端随包携带的 validation_result/approval 一律不采信。缺少
    source.context 的老快照无法复核，只能标记为未验证且禁止执行，
    而不是沿用客户端自述的“通过/可执行”。
    """
    try:
        context_payload = ((task_plan.get("source") or {}).get("context")) or {}
        if context_payload and (
            context_payload.get("requirements")
            or context_payload.get("requirements_context")
        ):
            return recompute_validation(
                task_plan,
                approval=None,
                note="导入重算：客户端审计结论与人工放行不采信，如需放行请在服务端重新审批",
            )
    except ValueError as exc:
        if "source.context" not in str(exc) and "没有需求条目" not in str(exc):
            raise
    validation = {
        "passed": False,
        "execution_ready": False,
        "audit_status": "unverified",
        "release_status": "blocked",
        "readiness_status": "unknown",
        "acceptance_total": 0,
        "acceptance_covered": 0,
        "checks": [],
        "issues": [
            "导入计划缺少 source.context，服务端无法复核审计；作为 legacy 快照保留，禁止直接执行。"
        ],
        "legacy_unverified": True,
    }
    task_plan["validation_result"] = validation
    task_plan["approval"] = None
    task_plan.setdefault("meta", {}).update(gate_meta_fields(validation))
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lifecycle = dict(task_plan.get("lifecycle") or {})
    lifecycle["transitions"] = list(lifecycle.get("transitions") or []) + [
        {
            "state": str(lifecycle.get("state") or task_plan.get("status") or "draft"),
            "at": now,
            "note": "导入降级：缺少 source.context，标记 legacy 未验证，禁止直接执行",
        }
    ]
    task_plan["lifecycle"] = lifecycle
    task_plan["updated_at"] = now
    refresh_delivery_manifest(task_plan)
    return validation


def approval_history(task_plan: dict[str, Any]) -> list[dict[str, Any]]:
    """人工放行/失效的审计 trail：只取 lifecycle 中 kind=approval 的记录。"""
    raw_lifecycle = task_plan.get("lifecycle")
    lifecycle = raw_lifecycle if isinstance(raw_lifecycle, dict) else {}
    return [
        dict(item)
        for item in lifecycle.get("transitions") or []
        if isinstance(item, dict) and item.get("kind") == "approval"
    ]


def verify_delivery_manifest(task_plan: dict[str, Any]) -> dict[str, Any]:
    """校验交付三件套的哈希、版本和完整性；只做完整性校验。

    返回 ``valid`` 表示文件没有被替换或漏交，不表示审计/验证已通过。
    """
    errors: list[str] = []
    delivery = task_plan.get("delivery")
    if not isinstance(delivery, dict):
        return {"valid": False, "errors": ["缺少 delivery 交付清单"], "complete": False}
    required = delivery.get("required") or []
    artifacts = {
        str(entry.get("name")): entry
        for entry in (delivery.get("artifacts") or [])
        if isinstance(entry, dict) and entry.get("name")
    }
    missing = [name for name in required if name not in artifacts]
    if missing:
        errors.append("交付清单缺少：" + "、".join(missing))
    if not delivery.get("complete") and not missing:
        errors.append("delivery.complete=false，但 required 工件均已存在")
    if delivery.get("plan_id") != task_plan.get("plan_id"):
        errors.append("delivery.plan_id 与 TaskPlan.plan_id 不一致")
    if delivery.get("plan_version") != task_plan.get("plan_version"):
        errors.append("delivery.plan_version 与 TaskPlan.plan_version 不一致")
    if delivery.get("taskplan_schema_version") != task_plan.get("schema_version"):
        errors.append("delivery.taskplan_schema_version 与 schema_version 不一致")
    generator = task_plan.get("generator") or {}
    recorded_generator = delivery.get("generator") or {}
    if recorded_generator != {
        "name": generator.get("name", ""),
        "version": generator.get("version", ""),
    }:
        errors.append("delivery.generator 与 TaskPlan.generator 不一致")

    documents = task_plan.get("documents") or {}
    for name, entry in artifacts.items():
        expected = str(entry.get("sha256") or "")
        if name == "taskplan_json":
            payload = {key: value for key, value in task_plan.items() if key != "delivery"}
            raw = json.dumps(
                payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            ).encode("utf-8")
        else:
            text = documents.get(name)
            if not isinstance(text, str):
                errors.append(f"交付工件 {name} 在 documents 中不存在")
                continue
            raw = text.encode("utf-8")
        actual = hashlib.sha256(raw).hexdigest()
        if expected != actual:
            errors.append(f"交付工件 {name} 哈希不匹配")
        if entry.get("bytes") not in (None, len(raw)):
            errors.append(f"交付工件 {name} 字节数不一致")
    return {
        "valid": not errors,
        "complete": bool(delivery.get("complete")) and not missing,
        "errors": errors,
        "required": required,
        "artifacts": sorted(artifacts),
    }


def _steps_for(task: Any, role: str, refs: list[dict], acceptance: list[str]) -> list[str]:
    source = refs[0]["section"] if refs else "设计规格"
    if role == "verifies":
        return [
            f"确认 {source} 中的验证语句、环境与输入数据。",
            str(task.verification_statement or "执行规格给出的验证语句。"),
            "记录实际结果、证据位置与偏差，失败项登记责任人和截止日期。",
        ]
    if role == "verification_gap":
        return [
            f"复核 {source} 中缺失验证契约的原因。",
            "补齐可执行命令、测试文件或人工验收步骤，并绑定到对应需求。",
            "在质量门评审中确认补齐结果；未补齐前不得声称已验证。",
        ]
    steps = [f"阅读 {source}，确认边界、前置依赖与验收口径。"]
    if task.description:
        steps.append(task.description)
    if task.deliverable:
        steps.append(f"产出「{task.deliverable}」，并完成自检与交接说明。")
    else:
        steps.append("产出可复核交付物，并完成自检与交接说明。")
    if acceptance:
        steps.append(f"按验收条件核对：{acceptance[0]}")
    return steps


def _bind_acceptance_ids(
    tasks: list[dict],
    acceptance_index: dict[str, list[dict[str, str]]],
) -> None:
    """把每条验收分配到确实覆盖该需求的验证任务。

    旧实现把需求的全部验收 ID 复制给每一个验证任务，结果是任意一个验证
    任务都能“证明”该需求的全部验收，覆盖矩阵会虚高。这里按需求收集
    验证任务，优先按任务文本匹配，匹配不到时确定性地分散到任务列表，
    保证每条验收至少且只在一个直接验证任务上出现。
    """
    verifiers: dict[str, list[dict]] = {}
    for task in tasks:
        if task.get("phase") != "verification" or task.get("verification_gap"):
            continue
        for requirement_id in task.get("requirement_ids") or []:
            verifiers.setdefault(requirement_id, []).append(task)
    for requirement_id, candidates in verifiers.items():
        candidates.sort(key=lambda row: (row.get("level", 0), row["task_id"]))
        items = acceptance_index.get(requirement_id) or []
        for index, item in enumerate(items):
            target = _best_acceptance_task(candidates, item, index)
            identifier = str(item.get("id") or "")
            if identifier and identifier not in target["acceptance_ids"]:
                target["acceptance_ids"].append(identifier)


def _best_acceptance_task(
    candidates: list[dict], item: dict[str, str], offset: int
) -> dict:
    """选择验收条目最可能归属的验证任务；无文本证据时按序号分散。"""
    text = " ".join(
        str(item.get("text") or "").lower().split()
    )
    if text:
        scored: list[tuple[int, str, dict]] = []
        for task in candidates:
            haystack = " ".join(
                [
                    str(task.get("full_title") or ""),
                    str(task.get("title") or ""),
                    str(task.get("description") or ""),
                    str(task.get("verification_statement") or ""),
                    " ".join(str(value) for value in task.get("acceptance_criteria") or []),
                ]
            ).lower()
            score = 0
            if text in haystack:
                score = 2
            else:
                tokens = [token for token in text.split() if len(token) >= 2]
                score = sum(1 for token in tokens if token in haystack)
            scored.append((score, str(task["task_id"]), task))
        scored.sort(key=lambda row: (-row[0], row[1]))
        if scored and scored[0][0] > 0:
            return scored[0][2]
    return candidates[offset % len(candidates)]


def _normalize_source_text(value: str) -> str:
    """用于来源摘录完整性核对：只折叠空白，不改写字符。"""
    return " ".join(str(value or "").split())


def _canonical_source_text(value: str) -> str:
    """核对来源时忽略 Markdown 装饰，保留可读文字与顺序。"""
    text = _normalize_source_text(unescape(value))
    # 图片链接先于普通链接处理，避免把 alt 文本和 URL 混在一起。
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\[[^\]]*\]", r"\1", text)
    text = re.sub(r"<a\s+[^>]*>(.*?)</a>", r"\1", text, flags=re.IGNORECASE)
    text = re.sub(r"<a\s+name=[\"'][^\"']*[\"']\s*></a>", "", text, flags=re.IGNORECASE)
    text = (
        text.replace("\\|", "|")
        .replace("\\_", "_")
        .replace("\\*", "*")
        .replace("`", "")
        .replace("**", "")
        .replace("__", "")
    )
    text = re.sub(r"(?<!\S)[-*+]\s+", "", text)
    return " ".join(text.split())


def _source_ref_is_grounded(
    quote: str,
    *,
    normalized_spec: str,
    design_content: str,
    canonical: bool = False,
) -> bool:
    """来源摘录必须能在规范化规格或原始设计正文中找到。

    ``canonical=True`` 表示调用方已经预计算过规范化文本，避免逐条来源
    重复扫描整份规格（长规格可能上百个任务、数千条来源）。
    """
    cleaned = _canonical_source_text(quote)
    if not cleaned:
        return False
    spec_text = normalized_spec if canonical else _canonical_source_text(normalized_spec)
    if cleaned in spec_text:
        return True
    if not design_content:
        return False
    design_text = (
        design_content if canonical else _canonical_source_text(design_content)
    )
    return cleaned in design_text


def _validate(
    context: HandoffContext,
    plan: Any,
    tasks: list[dict],
    acceptance_index: dict[str, list[dict[str, str]]],
    *,
    approval: dict[str, Any] | None = None,
) -> dict:
    requirement_ids = [item.requirement_id for item in context.requirements]
    # 来源必须回到原始输入。``compose_spec`` 会重新拼装设计章节，若拿它
    # 当 ground truth，模块自己生成的“设计概要”会变成可自证的规格出处。
    # 只有调用方没有保留原始正文（少量纯结构化测试）时，才退回 compose。
    source_document = str(getattr(context, "design_content", "") or "")
    normalized_spec = _normalize_source_text(source_document or compose_spec(context))
    implemented = {
        requirement_id
        for task in tasks
        for requirement_id in task["requirement_ids"]
        if task["phase"] == "implementation"
    }

    acceptance_total = sum(len(items) for items in acceptance_index.values())
    requirements_without_acceptance = [
        requirement_id
        for requirement_id in requirement_ids
        if not acceptance_index.get(requirement_id)
    ]
    acceptance_id_owner: dict[str, str] = {}
    acceptance_id_collisions: list[dict[str, str]] = []
    for requirement_id, items in acceptance_index.items():
        for item in items:
            identifier = str(item.get("id") or "").strip()
            if not identifier:
                continue
            previous = acceptance_id_owner.get(identifier)
            if previous and previous != requirement_id:
                acceptance_id_collisions.append(
                    {
                        "acceptance_id": identifier,
                        "first_requirement_id": previous,
                        "second_requirement_id": requirement_id,
                    }
                )
            else:
                acceptance_id_owner[identifier] = requirement_id
    accepted = 0
    uncovered_acceptance: list[dict] = []
    for requirement_id, items in acceptance_index.items():
        verifying_tasks = {
            task["task_id"]: task
            for task in tasks
            if task["phase"] == "verification"
            and not task["verification_gap"]
            and requirement_id in (task.get("requirement_ids") or [])
        }
        for item in items:
            # 强制“需求 → 验收 → 直接验证任务”的三段绑定：
            # 1) 任务必须直接覆盖该需求；
            # 2) 任务必须是验证阶段且不是缺口任务；
            # 3) acceptance_id 必须属于该需求，不能借用同名/同 ID 的其他需求验收。
            covered = any(
                item["id"] in (task.get("acceptance_ids") or [])
                and item.get("requirement_id") == requirement_id
                and requirement_id in (task.get("requirement_ids") or [])
                for task in verifying_tasks.values()
            )
            if covered:
                accepted += 1
            else:
                uncovered_acceptance.append(
                    {"requirement_id": requirement_id, **item}
                )

    uncovered_requirements = [
        requirement_id
        for requirement_id in requirement_ids
        if requirement_id not in implemented
    ]
    orphan_impl = [
        task["task_id"]
        for task in tasks
        if task["phase"] == "implementation" and not task["requirement_ids"]
    ]
    missing_source = [task["task_id"] for task in tasks if not task["source_refs"]]
    non_explicit = [
        item
        for item in plan.tasks
        if not any(ref.quote.strip() for ref in (item.source_refs or []))
    ]
    design_content = str(getattr(context, "design_content", "") or "")
    canonical_spec_text = _canonical_source_text(normalized_spec)
    # design_content 只在它是原始输入时才作为第二 ground truth；这里与
    # normalized_spec 使用同一份原始文本，绝不能再把 compose_spec 拼出的
    # 合成设计章节当作原文。
    canonical_design_text = (
        _canonical_source_text(design_content) if design_content else ""
    )
    unverified_source_refs: list[dict[str, str]] = []
    derived_source_refs = 0
    for task in tasks:
        task_tags = set(task.get("tags") or [])
        for ref in task.get("source_refs") or []:
            if (
                ref.get("derived")
                and "derived-delivery" in task_tags
                and str(ref.get("quote") or "").startswith("派生交付任务：")
            ):
                derived_source_refs += 1
                continue
            quote = str(ref.get("quote") or "").strip()
            if quote and not _source_ref_is_grounded(
                quote,
                normalized_spec=canonical_spec_text,
                design_content=canonical_design_text,
                canonical=True,
            ):
                unverified_source_refs.append(
                    {"task_id": str(task["task_id"]), "quote": quote[:160]}
                )
    automated = [
        task["task_id"]
        for task in tasks
        if task["phase"] == "verification"
        and not task["verification_gap"]
        and (task["verification_commands"] or task["verification_probes"])
    ]
    gap_tasks = [task["task_id"] for task in tasks if task["verification_gap"]]

    # 结构门禁：依赖必须存在且无环；WBS-05 不能再固定写 pass。
    task_ids = {task["task_id"] for task in tasks}
    dependency_errors: list[str] = []
    dependency_edges = 0
    indegree = {task_id: 0 for task_id in task_ids}
    successors: dict[str, list[str]] = {task_id: [] for task_id in task_ids}
    for task in tasks:
        for dep in task.get("dependencies") or []:
            if dep not in task_ids:
                dependency_errors.append(f"{task['task_id']} 依赖不存在的 {dep}")
                continue
            dependency_edges += 1
            indegree[task["task_id"]] += 1
            successors.setdefault(dep, []).append(task["task_id"])
    if len(tasks) > 1 and dependency_edges == 0:
        # 多任务计划没有任何依赖边时，拓扑排序会“空通过”，但无法证明
        # 阶段顺序或交接关系；WBS-05 不能对这种空图给 pass。
        dependency_errors.append("多任务计划没有任何依赖边，无法证明任务顺序与阶段交接")
    queue = [task_id for task_id, value in indegree.items() if value == 0]
    visited = 0
    while queue:
        current = queue.pop(0)
        visited += 1
        for nxt in successors.get(current, []):
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                queue.append(nxt)
    if visited != len(task_ids):
        dependency_errors.append("依赖图存在环，无法形成合法阶段")
    dependency_ok = not dependency_errors

    audit = dict(getattr(plan, "audit", {}) or {})
    readiness = dict(getattr(plan, "readiness", {}) or {})
    release_baseline = dict(audit.get("release_baseline") or {})
    audit_status = str(audit.get("status") or "")
    readiness_status = str(readiness.get("status") or "")
    release_status = str(release_baseline.get("status") or "")
    audit_score = audit.get("score")
    readiness_score = readiness.get("score")

    issues: list[str] = []
    blocking: list[str] = []
    if uncovered_requirements:
        blocking.append(
            f"{len(uncovered_requirements)} 条需求没有实现任务：{'、'.join(uncovered_requirements[:6])}"
        )
    if acceptance_total == 0:
        issues.append("输入规格没有验收条件，无法证明需求可验收；请回到需求/设计阶段补充。")
    if requirements_without_acceptance:
        issues.append(
            f"{len(requirements_without_acceptance)} 条需求没有显式验收，保持缺口："
            + "、".join(requirements_without_acceptance[:6])
        )
    if acceptance_total and accepted < acceptance_total:
        issues.append(
            f"{acceptance_total - accepted}/{acceptance_total} 条验收没有对应验证任务。"
        )
    if acceptance_id_collisions:
        blocking.append(
            f"{len(acceptance_id_collisions)} 个验收 ID 被多个需求复用，覆盖矩阵无法唯一追溯"
        )
    if orphan_impl:
        issues.append(f"{len(orphan_impl)} 个实现任务没有绑定需求：{'、'.join(orphan_impl[:6])}")
    if missing_source:
        blocking.append(f"{len(missing_source)} 个任务缺少规格出处：{'、'.join(missing_source[:6])}")
    if unverified_source_refs:
        blocking.append(
            f"{len(unverified_source_refs)} 条规格出处无法在输入规格或规范化规格中定位"
        )
    if non_explicit:
        issues.append(f"{len(non_explicit)} 个任务的出处缺原文摘录，人工核对成本高。")
    if gap_tasks:
        issues.append(
            f"{len(gap_tasks)} 个验证缺口任务待补齐验证契约：{'、'.join(gap_tasks[:6])}"
        )
    if not automated and acceptance_total:
        issues.append("当前没有可执行验证命令/探针；验收依赖手工步骤，执行阶段需人工取证。")

    requirement_coverage = (
        round(len(implemented) / len(requirement_ids) * 100, 1) if requirement_ids else 0.0
    )
    acceptance_coverage = (
        round(accepted / acceptance_total * 100, 1) if acceptance_total else 0.0
    )
    source_ok = not missing_source and not non_explicit and not unverified_source_refs
    passed = (
        not blocking
        and source_ok
        and dependency_ok
        and requirement_coverage == 100.0
        and acceptance_total > 0
        and acceptance_coverage == 100.0
        and not requirements_without_acceptance
    )
    approved_by_human = bool(
        isinstance(approval, dict)
        and str(approval.get("decision") or "") == "approved"
        and str(approval.get("reviewer") or "").strip()
        and str(approval.get("scope") or "").strip()
        and str(approval.get("approved_at") or "").strip()
    )
    execution_ready = bool(
        passed
        and release_status == "ready"
        and (
            (
                audit_status == "ready"
                and readiness_status in {"ready", "approved"}
            )
            or approved_by_human
        )
    )

    checks = [
        {
            "id": "WBS-01",
            "label": "需求实现覆盖",
            "status": "pass" if not uncovered_requirements else "fail",
            "detail": f"{len(implemented)}/{len(requirement_ids)} 条需求有实现任务。",
        },
        {
            "id": "WBS-02",
            "label": "验收验证覆盖",
            "status": "fail" if acceptance_id_collisions or requirements_without_acceptance else (
                "pass" if acceptance_total and accepted == acceptance_total else (
                    "warn" if acceptance_total else "fail"
                )
            ),
            "detail": (
                f"{accepted}/{acceptance_total} 条验收有验证任务；"
                f"{len(acceptance_id_collisions)} 个验收 ID 冲突。"
            ),
        },
        {
            "id": "WBS-03",
            "label": "任务规格出处",
            "status": "pass" if source_ok else "fail",
            "detail": (
                f"{len(tasks) - len(missing_source)}/{len(tasks)} 个任务可回溯到规格章节与行号；"
                f"{len(non_explicit)} 个任务缺原文摘录，"
                f"{len(unverified_source_refs)} 条摘录无法在规格中定位，"
                f"{derived_source_refs} 条为显式派生说明。"
            ),
        },
        {
            "id": "WBS-04",
            "label": "验证证据",
            "status": "pass" if automated else "warn",
            "detail": f"{len(automated)} 个验证任务带可执行命令/探针。",
        },
        {
            "id": "WBS-05",
            "label": "依赖与阶段",
            "status": "pass" if dependency_ok else "fail",
            "detail": (
                f"依赖图校验通过，{dependency_edges} 条依赖边，"
                f"{len(tasks)} 个任务全部纳入阶段。"
                if dependency_ok else "；".join(dependency_errors[:3])
            ),
        },
        {
            "id": "GATE-01",
            "label": "审计与发布门禁",
            "status": "pass" if execution_ready else (
                "fail" if audit_status == "blocked" or release_status == "blocked" else "warn"
            ),
            "detail": (
                f"审计 {audit_status or '未执行'}（{audit_score if audit_score is not None else '—'}）；"
                f"发布基线 {release_status or '未执行'}；"
                f"规格就绪 {readiness_status or '未执行'}（{readiness_score if readiness_score is not None else '—'}）。"
            ),
        },
    ]

    score = (
        requirement_coverage * 0.4
        + acceptance_coverage * 0.35
        + (100.0 if source_ok else 40.0) * 0.15
        + (100.0 if automated else 50.0) * 0.10
    )
    return {
        "passed": bool(passed),
        "structural_passed": bool(passed),
        "execution_ready": execution_ready,
        "execution_gate": {
            "ready": bool(execution_ready),
            "requires_human_approval": bool(
                passed
                and release_status == "ready"
                and audit_status != "ready"
                and readiness_status not in {"ready", "approved"}
            ),
            "approved_by_human": approved_by_human,
        },
        "approval": approval,
        "score": round(score, 1),
        "audit_status": audit_status,
        "audit_score": audit_score,
        "readiness_status": readiness_status,
        "readiness_score": readiness_score,
        "release_baseline": release_baseline,
        "release_status": release_status,
        "requirement_coverage": requirement_coverage,
        "acceptance_coverage": acceptance_coverage,
        "requirements_total": len(requirement_ids),
        "requirements_covered": len(implemented),
        "acceptance_total": acceptance_total,
        "acceptance_covered": accepted,
        "requirements_without_acceptance": requirements_without_acceptance,
        "acceptance_id_collisions": acceptance_id_collisions,
        "automated_evidence_tasks": automated,
        "verification_gap_tasks": gap_tasks,
        "uncovered_requirements": uncovered_requirements,
        "uncovered_acceptance": uncovered_acceptance,
        "unverified_source_refs": unverified_source_refs,
        "derived_source_refs": derived_source_refs,
        "dependency_errors": dependency_errors,
        "checks": checks,
        "issues": issues,
        "blocking": blocking,
        "guidance": (
            "计划可进入执行。"
            if execution_ready
            else (
                "先关闭结构阻塞项；验收缺口需补验证契约，不能用支撑任务充数。"
                if not passed
                else "结构校验通过，但审计/发布门禁或验证证据未达到执行基线；"
                "请按 GATE-01 与验证证据缺口补齐后再进入执行。"
            )
        ),
    }


def _traceability(
    context: HandoffContext,
    tasks: list[dict],
    acceptance_index: dict[str, list[dict[str, str]]],
) -> list[dict]:
    rows = []
    for requirement in context.requirements:
        requirement_id = requirement.requirement_id
        direct = [
            {
                "task_id": task["task_id"],
                "title": task["title"],
                "role": "implements" if task["phase"] == "implementation" else "verifies",
            }
            for task in tasks
            if requirement_id in task["requirement_ids"]
            and task["phase"] in {"implementation", "verification"}
        ]
        support = [
            task["task_id"]
            for task in tasks
            if requirement_id in task["support_requirement_ids"]
        ]
        gap = [
            task["task_id"]
            for task in tasks
            if requirement_id in task["verification_gap_requirement_ids"]
        ]
        acceptance = [
            {
                **item,
                "covered": any(
                    item["id"] in (task.get("acceptance_ids") or [])
                    and item.get("requirement_id") == requirement_id
                    and requirement_id in (task.get("requirement_ids") or [])
                    for task in tasks
                    if task["task_id"] in {
                        row["task_id"]
                        for row in direct
                        if row["role"] == "verifies"
                    }
                ),
            }
            for item in acceptance_index.get(requirement_id, [])
        ]
        rows.append(
            {
                "requirement_id": requirement_id,
                "title": requirement.name,
                "module": requirement.module,
                "priority": requirement.priority,
                "tasks": direct,
                "support_tasks": support,
                "verification_gap_tasks": gap,
                "acceptance": acceptance,
                "covered": any(task["role"] == "implements" for task in direct),
            }
        )
    return rows


def _summary(context: HandoffContext, plan: Any, tasks: list[dict]) -> str:
    phases: dict[str, int] = {}
    for task in tasks:
        phases[task["phase"]] = phases.get(task["phase"], 0) + 1
    phase_text = "、".join(
        f"{PHASE_LABELS.get(phase, phase)} {count}"
        for phase, count in sorted(
            phases.items(),
            key=lambda item: list(PHASE_LABELS).index(item[0])
            if item[0] in PHASE_LABELS else len(PHASE_LABELS),
        )
    )
    source_label = (
        context.source_file
        or context.design_artifact_id
        or context.project_name
        or "输入规格"
    )
    return (
        f"依据 {source_label} 的设计/需求上下文，"
        f"把 {len(context.requirements)} 条需求分解为 {len(tasks)} 个任务（{phase_text}），"
        f"资源受限工期 {plan.makespan:.1f} 人日，关键链 {' → '.join(plan.critical_path[:6])}"
        f"{' 等' if len(plan.critical_path) > 6 else ''}。"
    )


def requirement_ids_of(tasks: Iterable[dict]) -> set[str]:
    result: set[str] = set()
    for task in tasks:
        result.update(task.get("requirement_ids") or [])
        result.update(task.get("support_requirement_ids") or [])
        result.update(task.get("verification_gap_requirement_ids") or [])
    return result
