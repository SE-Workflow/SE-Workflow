"""把模块 1 的设计交接编排成 M5 可解析的设计规格文档。

为什么要重新编排，而不是直接把 ``design_content`` 丢给解析器：

1. ``design_content`` 用 ``### DES-001`` 作为模块标题。通用解析器会把
   ``DES-001`` 当成需求 ID，导致追溯键从 FR-xxx 漂移成 DES-xxx。
2. 设计正文里的 “关联需求” 列表是 ``- FR-001``，会被当成新的需求条目，
   与真正的需求表重复。
3. 模块 1 已经给出了结构化需求、验收用例和追溯表，这些是比正文更可靠的
   事实源，应该显式写进规格，而不是让解析器猜。

因此这里生成一份“需求 + 设计概要 + 约束”规格：需求条目只来自审批过的
需求表，设计模块以表格呈现，避免触发需求抽取。
"""

from __future__ import annotations

import re
from typing import Any

from .contracts import DesignModule, HandoffContext, RequirementFact

_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_REQ_LIKE = re.compile(r"^[-*+]\s*\[?[A-Za-z][A-Za-z0-9]*[-_]\d+")


def _clean(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _cell(value: object) -> str:
    return _clean(value).replace("|", "\\|")


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [_clean(value)] if _clean(value) else []
    if isinstance(value, (list, tuple)):
        return [item for item in (_clean(item) for item in value) if item]
    return [_clean(value)] if _clean(value) else []


_SCOPE_KEYS = (
    "scope_paths",
    "write_scope",
    "affected_files",
    "file_paths",
    "files",
)


def _scope_paths(raw: dict[str, Any]) -> list[str]:
    """读取结构化工件里显式声明的写作用域，不做路径猜测。"""
    values: list[str] = []
    for key in _SCOPE_KEYS:
        for item in _as_list(raw.get(key)):
            path = item.strip().strip("`'\"")
            if path and path not in values:
                values.append(path)
    return values[:32]


def split_sections(markdown: str) -> dict[str, str]:
    """按二级标题切分设计正文；返回标题 → 正文（不含标题行）。"""
    sections: dict[str, list[str]] = {}
    current = ""
    for line in str(markdown or "").splitlines():
        match = _HEADING.match(line)
        if match and len(match.group(1)) == 2:
            current = _clean(match.group(2))
            sections.setdefault(current, [])
            continue
        if current:
            sections[current].append(line)
    return {name: "\n".join(lines).strip() for name, lines in sections.items()}


def _prose(body: str) -> list[str]:
    """只保留叙述性段落，丢掉需求引用、表格和空行。"""
    paragraphs: list[str] = []
    buffer: list[str] = []
    for raw in str(body or "").splitlines():
        line = raw.rstrip()
        stripped = line.strip()
        if (
            not stripped
            or stripped.startswith("|")
            or stripped.startswith("```")
            or stripped.startswith("<!--")
            or _REQ_LIKE.match(stripped)
        ):
            if buffer:
                paragraphs.append(" ".join(buffer).strip())
                buffer = []
            continue
        buffer.append(stripped.lstrip("#").strip())
    if buffer:
        paragraphs.append(" ".join(buffer).strip())
    return [item for item in paragraphs if len(item) >= 8]


def _requirement_facts(spec: dict[str, Any] | None) -> list[RequirementFact]:
    if not isinstance(spec, dict):
        return []
    result: list[RequirementFact] = []
    for raw in spec.get("requirements") or []:
        if not isinstance(raw, dict):
            continue
        requirement_id = _clean(raw.get("requirement_id") or raw.get("id"))
        if not requirement_id:
            continue
        raw_details = raw.get("details")
        details = raw_details if isinstance(raw_details, dict) else {}
        acceptance: list[dict[str, Any]] = []
        for item in raw.get("tests") or []:
            if not isinstance(item, dict):
                continue
            text = _clean(item.get("criterion") or item.get("text"))
            if not text:
                continue
            entry: dict[str, Any] = {
                "id": _clean(item.get("test_id") or item.get("id")),
                "text": text,
            }
            for field_name in ("method", "environment", "commands", "probes"):
                value = item.get(field_name)
                if value not in (None, "", []):
                    entry[field_name] = value
            acceptance.append(entry)
        if not acceptance:
            for index, text in enumerate(_as_list(details.get("acceptance")), start=1):
                acceptance.append({"id": f"AC-{requirement_id}-{index:02d}", "text": text})
        result.append(
            RequirementFact(
                requirement_id=requirement_id,
                name=_clean(details.get("name") or raw.get("title") or requirement_id),
                description=_clean(details.get("description") or raw.get("description")),
                module=_clean(details.get("module")),
                priority=_clean(details.get("priority") or "P1").upper(),
                kind=_clean(details.get("kind") or requirement_id.split("-")[0]),
                acceptance=acceptance,
                preconditions=_as_list(details.get("preconditions")),
                inputs=_as_list(details.get("inputs")),
                outputs=_as_list(details.get("outputs")),
                normal_flow=_as_list(details.get("normal_flow")),
                business_rules=_as_list(details.get("business_rules")),
                error_handling=_as_list(details.get("error_handling")),
                boundaries=_as_list(details.get("boundaries")),
                scope_paths=_scope_paths({**raw, **details}),
            )
        )
    return result


def build_context(
    *,
    handoff: dict[str, Any] | None,
    spec: dict[str, Any] | None,
    project_name: str = "",
    run_id: str = "",
) -> HandoffContext:
    """从模块 1 的交接数据构造 M5 输入上下文。

    ``handoff`` 缺失时（兼容旧的非核心流程）退化为“只有需求表”的输入：
    仍然能生成任务分解与编排，只是没有设计模块追溯。
    """
    handoff = handoff if isinstance(handoff, dict) else {}
    spec = spec if isinstance(spec, dict) else {}
    raw_overview = spec.get("overview")
    overview = raw_overview if isinstance(raw_overview, dict) else {}

    modules: list[DesignModule] = []
    design_derived = False
    for raw in handoff.get("design_modules") or []:
        if not isinstance(raw, dict):
            continue
        design_id = _clean(raw.get("design_id") or raw.get("id"))
        if not design_id:
            continue
        modules.append(
            DesignModule(
                design_id=design_id,
                name=_clean(raw.get("name") or raw.get("title") or design_id),
                requirement_ids=_as_list(raw.get("requirement_ids")),
                responsibilities=_as_list(raw.get("responsibilities")),
                interfaces=_as_list(raw.get("interfaces")),
                depends_on=_as_list(raw.get("depends_on")),
                acceptance=_as_list(raw.get("acceptance")),
                scope_paths=_scope_paths(raw),
            )
        )

    requirements = _requirement_facts(spec)
    traceability: dict[str, list[str]] = {}
    for key, value in (handoff.get("traceability") or {}).items():
        design_ids = _as_list(value)
        if design_ids:
            traceability[_clean(key)] = design_ids

    if not modules and requirements:
        # 兼容旧输入：用需求自带的 module 字段合成 WBS 分组，保证模块层可读。
        # 这不是已审批的设计追溯，单独打标，任务上不再生成 design_ids。
        design_derived = True
        by_name: dict[str, DesignModule] = {}
        for requirement in requirements:
            name = requirement.module or "通用功能"
            module = by_name.get(name)
            if module is None:
                module = DesignModule(
                    design_id=f"DES-{len(by_name) + 1:03d}",
                    name=name,
                )
                by_name[name] = module
            module.requirement_ids.append(requirement.requirement_id)
            for path in requirement.scope_paths:
                if path not in module.scope_paths:
                    module.scope_paths.append(path)
            traceability.setdefault(requirement.requirement_id, [module.design_id])
        modules = list(by_name.values())

    design_content = str(handoff.get("design_content") or "")
    return HandoffContext(
        project_name=_clean(project_name or overview.get("product_name") or spec.get("project_name") or "未命名项目"),
        run_id=_clean(run_id or spec.get("project_id")),
        requirement_version=int(handoff.get("requirements_version") or spec.get("version") or 1),
        design_version=int(handoff.get("design_version") or 1),
        design_artifact_id=_clean(handoff.get("design_artifact_id")),
        requirements_artifact_id=_clean(handoff.get("requirements_artifact_id")),
        design_digest=_clean(handoff.get("design_digest")),
        design_approval_id=_clean(handoff.get("design_approval_id")),
        run_mode=_clean(handoff.get("run_mode") or spec.get("run_mode") or "core"),
        core_value=_clean(overview.get("core_value")),
        goals=_as_list(overview.get("goals") or spec.get("goals")),
        non_goals=_as_list(overview.get("non_goals") or spec.get("non_goals")),
        target_users=_as_list(overview.get("target_users")),
        scope_in=_as_list(overview.get("scope_in")),
        scope_out=_as_list(overview.get("scope_out")),
        constraints=list(
            dict.fromkeys(
                [
                    *_as_list(spec.get("constraints")),
                    *_as_list(handoff.get("constraints")),
                ]
            )
        ),
        design_modules=modules,
        traceability=traceability,
        requirements=requirements,
        design_sections=split_sections(design_content),
        design_content=design_content,
        design_derived=design_derived,
        # 有设计交接/批准记录才是 approved；旧的非核心流程没有这个事实，
        # 保持 unknown，不能把草稿规格伪装成已批准。
        source_status=(
            "approved"
            if _clean(handoff.get("design_approval_id")) and not design_derived
            else "unknown"
        ),
        source_sha256=_clean(handoff.get("design_digest")),
        source_file=(
            f"{_clean(handoff.get('design_artifact_id'))}.md"
            if _clean(handoff.get("design_artifact_id"))
            else f"SDD-{_clean(run_id or spec.get('project_id'))[:8] or 'unknown'}-"
            f"V{max(1, int(handoff.get('design_version') or 1)):03d}.md"
        ),
        source_spec_version=f"V{max(1, int(handoff.get('requirements_version') or 1))}",
    )


def _requirement_from_payload(raw: dict[str, Any]) -> RequirementFact:
    acceptance: list[dict[str, Any]] = []
    for item in raw.get("acceptance") or []:
        if not isinstance(item, dict) or not _clean(item.get("text")):
            continue
        entry: dict[str, Any] = {
            "id": _clean(item.get("id")),
            "text": _clean(item.get("text")),
        }
        for field_name in ("method", "environment", "commands", "probes"):
            value = item.get(field_name)
            if value not in (None, "", []):
                entry[field_name] = value
        acceptance.append(entry)
    return RequirementFact(
        requirement_id=_clean(raw.get("requirement_id")),
        name=_clean(raw.get("name")),
        description=_clean(raw.get("description")),
        module=_clean(raw.get("module")),
        priority=_clean(raw.get("priority") or "P1"),
        kind=_clean(raw.get("kind") or "FR"),
        acceptance=acceptance,
        preconditions=_as_list(raw.get("preconditions")),
        inputs=_as_list(raw.get("inputs")),
        outputs=_as_list(raw.get("outputs")),
        normal_flow=_as_list(raw.get("normal_flow")),
        business_rules=_as_list(raw.get("business_rules")),
        error_handling=_as_list(raw.get("error_handling")),
        boundaries=_as_list(raw.get("boundaries")),
        scope_paths=_scope_paths(raw),
    )


def _module_from_payload(raw: dict[str, Any]) -> DesignModule:
    return DesignModule(
        design_id=_clean(raw.get("design_id")),
        name=_clean(raw.get("name")),
        requirement_ids=_as_list(raw.get("requirement_ids")),
        responsibilities=_as_list(raw.get("responsibilities")),
        interfaces=_as_list(raw.get("interfaces")),
        depends_on=_as_list(raw.get("depends_on")),
        acceptance=_as_list(raw.get("acceptance")),
        scope_paths=_scope_paths(raw),
    )


def context_to_payload(context: HandoffContext) -> dict[str, Any]:
    """HandoffContext → 可持久化的完整上下文（编辑重排的唯一事实源）。"""
    return {
        "project_name": context.project_name,
        "run_id": context.run_id,
        "requirement_version": context.requirement_version,
        "design_version": context.design_version,
        "design_artifact_id": context.design_artifact_id,
        "requirements_artifact_id": context.requirements_artifact_id,
        "design_digest": context.design_digest,
        "design_approval_id": context.design_approval_id,
        "run_mode": context.run_mode,
        "core_value": context.core_value,
        "goals": list(context.goals),
        "non_goals": list(context.non_goals),
        "target_users": list(context.target_users),
        "scope_in": list(context.scope_in),
        "scope_out": list(context.scope_out),
        "constraints": list(context.constraints),
        "design_modules": [
            {
                "design_id": module.design_id,
                "name": module.name,
                "requirement_ids": list(module.requirement_ids),
                "responsibilities": list(module.responsibilities),
                "interfaces": list(module.interfaces),
                "depends_on": list(module.depends_on),
                "acceptance": list(module.acceptance),
                "scope_paths": list(module.scope_paths),
            }
            for module in context.design_modules
        ],
        "traceability": {
            key: list(value) for key, value in context.traceability.items()
        },
        "requirements_context": [
            {
                "requirement_id": requirement.requirement_id,
                "name": requirement.name,
                "description": requirement.description,
                "module": requirement.module,
                "priority": requirement.priority,
                "kind": requirement.kind,
                "acceptance": list(requirement.acceptance),
                "preconditions": list(requirement.preconditions),
                "inputs": list(requirement.inputs),
                "outputs": list(requirement.outputs),
                "normal_flow": list(requirement.normal_flow),
                "business_rules": list(requirement.business_rules),
                "error_handling": list(requirement.error_handling),
                "boundaries": list(requirement.boundaries),
                "scope_paths": list(requirement.scope_paths),
            }
            for requirement in context.requirements
        ],
        "design_sections": dict(context.design_sections),
        "design_content": context.design_content,
        "design_derived": context.design_derived,
        "source_status": context.source_status,
        "source_sha256": context.source_sha256,
        "source_file": context.source_file,
        "source_encoding": context.source_encoding,
        "source_spec_version": context.source_spec_version,
        "source_metadata": dict(context.source_metadata),
        "design_handoff": (
            {
                "workflow_id": context.run_id,
                "requirements_version": context.requirement_version,
                "design_version": context.design_version,
                "design_artifact_id": context.design_artifact_id,
                "design_digest": context.design_digest,
                "design_approval_id": context.design_approval_id,
                "run_mode": context.run_mode,
            }
            if context.design_artifact_id and not context.design_derived
            else {}
        ),
    }


def context_from_payload(payload: dict[str, Any] | None) -> HandoffContext:
    """从已保存的 TaskPlan.source.context 完整还原上下文（编辑后重排）。"""
    payload = payload if isinstance(payload, dict) else {}
    raw_handoff = payload.get("design_handoff")
    handoff = raw_handoff if isinstance(raw_handoff, dict) else {}
    raw_requirements = payload.get("requirements_context") or payload.get("requirements") or []
    requirements = []
    for raw in raw_requirements:
        if not isinstance(raw, dict):
            continue
        # 兼容旧 TaskPlan：旧版 source.context 可能写 requirements 数组且
        # 使用 id/title/text 字段；不能因为字段名变化丢失需求上下文。
        item = dict(raw)
        item.setdefault("requirement_id", item.get("id"))
        item.setdefault("name", item.get("title"))
        item.setdefault("description", item.get("text"))
        if item.get("requirement_id"):
            requirements.append(_requirement_from_payload(item))
    modules = [
        _module_from_payload(raw)
        for raw in payload.get("design_modules") or []
        if isinstance(raw, dict) and raw.get("design_id")
    ]
    design_sections = payload.get("design_sections")
    if not isinstance(design_sections, dict):
        design_sections = {}
    design_content = str(payload.get("design_content") or "")
    if not design_sections and design_content:
        design_sections = split_sections(design_content)
    return HandoffContext(
        project_name=_clean(payload.get("project_name") or handoff.get("project_name")),
        run_id=_clean(payload.get("run_id") or handoff.get("workflow_id")),
        requirement_version=int(payload.get("requirement_version") or handoff.get("requirements_version") or 1),
        design_version=int(payload.get("design_version") or handoff.get("design_version") or 1),
        design_digest=_clean(payload.get("design_digest") or handoff.get("design_digest")),
        design_artifact_id=_clean(payload.get("design_artifact_id") or handoff.get("design_artifact_id")),
        requirements_artifact_id=_clean(payload.get("requirements_artifact_id")),
        design_approval_id=_clean(payload.get("design_approval_id") or handoff.get("design_approval_id")),
        run_mode=_clean(payload.get("run_mode") or handoff.get("run_mode") or "core"),
        core_value=_clean(payload.get("core_value")),
        goals=_as_list(payload.get("goals")),
        non_goals=_as_list(payload.get("non_goals")),
        target_users=_as_list(payload.get("target_users")),
        scope_in=_as_list(payload.get("scope_in")),
        scope_out=_as_list(payload.get("scope_out")),
        constraints=_as_list(payload.get("constraints")),
        design_modules=modules,
        traceability={
            _clean(key): _as_list(value)
            for key, value in (payload.get("traceability") or {}).items()
            if _as_list(value)
        },
        requirements=requirements,
        design_sections={_clean(key): str(value) for key, value in design_sections.items()},
        design_content=design_content,
        design_derived=bool(payload.get("design_derived")),
        source_status=_clean(payload.get("source_status") or "unknown"),
        source_sha256=_clean(payload.get("source_sha256")),
        source_file=_clean(payload.get("source_file")),
        source_encoding=_clean(payload.get("source_encoding") or "utf-8"),
        source_spec_version=_clean(payload.get("source_spec_version") or "unversioned"),
        source_metadata=(
            dict(raw_source_metadata)
            if isinstance((raw_source_metadata := payload.get("source_metadata")), dict)
            else {}
        ),
    )


def compose_spec(context: HandoffContext) -> str:
    """生成 M5 的设计规格文档（需求条目只用审批事实，模块用表格）。"""
    spec_number = (
        context.design_artifact_id
        or (context.source_file.rsplit(".", 1)[0] if context.source_file else "")
        or f"SPEC-{max(1, context.design_version):03d}"
    )
    lines: list[str] = [
        f"# {context.project_name} 软件设计规格",
        "",
        f"| spec-number | {_cell(spec_number)} |",
        f"| title | {_cell(context.project_name)} · 软件设计规格 |",
        f"| status | {_cell(context.source_status or 'unknown')} |",
        f"| requirement-version | V{max(1, context.requirement_version)} |",
        f"| design-version | V{max(1, context.design_version)} |",
    ]
    if context.design_digest:
        lines.append(f"| design-digest | {_cell(context.design_digest[:32])} |")
    if context.design_artifact_id:
        lines.append(f"| design-artifact | {_cell(context.design_artifact_id)} |")
    lines.extend(["", "## 1. 目标与范围", ""])

    goal_parts = [context.core_value] if context.core_value else []
    if context.target_users:
        goal_parts.append("目标用户：" + "、".join(context.target_users) + "。")
    if context.scope_in:
        goal_parts.append("范围内：" + "；".join(context.scope_in) + "。")
    if not goal_parts:
        if str(context.source_status or "").strip().lower() == "approved":
            goal_parts.append(f"按 {context.project_name} 的已审批需求完成设计与交付。")
        else:
            goal_parts.append(
                f"按 {context.project_name} 的设计规格完成任务分解与交付准备"
                "（规格审批状态未确认）。"
            )
    lines.append(" ".join(part if part.endswith("。") else part + "。" for part in goal_parts))
    lines.extend(["", "## 2. 需求条目", ""])

    if not context.requirements:
        raise ValueError("设计交接中没有需求条目，无法生成任务分解。")
    for requirement in context.requirements:
        summary = requirement.description or requirement.name
        lines.append(f"- {requirement.requirement_id} {requirement.name}：{summary}")
        for item in requirement.acceptance:
            lines.append(f"  - 验收：{item['text']}")
    lines.extend(["", "## 3. 设计概要", ""])
    lines.append("| 设计编号 | 模块 | 职责 | 接口 | 关联需求 |")
    lines.append("| --- | --- | --- | --- | --- |")
    for module in context.design_modules:
        duty = "；".join(module.responsibilities or module.acceptance) or module.name
        lines.append(
            "| {id} | {name} | {duty} | {interfaces} | {reqs} |".format(
                id=_cell(module.design_id),
                name=_cell(module.name),
                duty=_cell(duty),
                interfaces=_cell("；".join(module.interfaces) or "—"),
                reqs=_cell("、".join(module.requirement_ids) or "—"),
            )
        )

    architecture = _prose(context.design_sections.get("系统架构与技术选型", ""))
    if not architecture:
        architecture = _prose(context.design_sections.get("架构", ""))
    lines.extend(["", "## 4. 架构与约束", ""])
    lines.append("| 项 | 内容 |")
    lines.append("| --- | --- |")
    lines.append(f"| 核心价值 | {_cell(context.core_value or context.project_name)} |")
    if architecture:
        lines.append(f"| 系统架构 | {_cell('；'.join(architecture[:3]))} |")
    if context.scope_in:
        lines.append(f"| 范围 | {_cell('；'.join(context.scope_in))} |")
    for index, constraint in enumerate(context.constraints[:12], start=1):
        lines.append(f"| 约束 C{index:02d} | {_cell(constraint)} |")

    design_facets = [
        ("数据模型与存储", "数据模型"),
        ("API 与接口", "接口契约"),
        ("核心逻辑与状态", "核心逻辑"),
        ("页面与交互", "页面交互"),
        ("权限与安全", "安全约束"),
        ("测试与验收", "测试策略"),
        ("部署与运行", "部署运行"),
    ]
    facet_rows: list[tuple[str, str]] = []
    for heading, label in design_facets:
        body = _prose(context.design_sections.get(heading, ""))
        if body:
            facet_rows.append((label, "；".join(body[:3])))
    if facet_rows:
        lines.extend(["", "## 5. 设计约束与接口", ""])
        lines.append("| 设计面 | 约束 / 接口 |")
        lines.append("| --- | --- |")
        for label, body in facet_rows:
            lines.append(f"| {label} | {_cell(body)} |")

    flow = _prose(context.design_sections.get("核心业务流程", ""))
    errors = _prose(context.design_sections.get("异常处理", ""))
    if flow or errors:
        lines.extend(["", "## 6. 关键流程与异常", ""])
        lines.append("| 项 | 内容 |")
        lines.append("| --- | --- |")
        if flow:
            lines.append(f"| 核心流程 | {_cell('；'.join(flow[:3]))} |")
        if errors:
            lines.append(f"| 异常处理 | {_cell('；'.join(errors[:3]))} |")

    if context.scope_out:
        lines.extend(["", "## 7. 非目标", ""])
        for item in context.scope_out[:12]:
            lines.append(f"- {item}")
    return "\n".join(lines).strip() + "\n"
