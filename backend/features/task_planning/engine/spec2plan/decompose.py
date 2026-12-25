"""通用任务分解器：把 ``SpecAnalysis`` 中的工作单元翻译成可执行任务。

设计原则：
- 不绑定具体项目。任务来自规格章节、代码块、需求条目、测试/文档/发布章节；
- 每条任务保留规格出处，确保可追溯；
- 依赖只表达真实产出依赖：同章节实现串行、实现先于测试、测试先于发布；
- 所有规则可解释，方便在迭代中调整，而不是依赖大模型“猜”任务。
"""

from __future__ import annotations

import math
import re

from .analysis import (
    Requirement,
    SpecAnalysis,
    WorkUnit,
    _narrative_topic,
    _short_title,
)
from .models import SourceRef, Task, validate_tasks
from .taxonomy import classify_requirement_action, role_for_workstream

MAX_TASK_EFFORT = 10.0


def _semantic_requirement_kind(text: str) -> tuple[str, str]:
    """从需求正文的动作判断它应交付什么，而不是沿用承载章节的分类。

    SRS 常把“行为需求 + 验证方法”写在同一段，例如
    ``...generate bundles... Test This requirement is verified when...``；
    如果直接对全文做关键词分类，行为需求会被误判成测试任务。这里只认
    句首的明确动作：Add tests / Update docs 才算测试或文档需求。
    """
    workstream = classify_requirement_action(text)
    if workstream == "测试与验证":
        return "test", workstream
    if workstream == "文档与可观测性":
        return "docs", workstream
    return "requirement", "核心实现"

MAX_PACKAGE_REQUIREMENTS = 8


def _split_oversized_units(units: list[WorkUnit], max_effort: float = MAX_TASK_EFFORT) -> list[WorkUnit]:
    """把超限工作包按需求边界均分。

    两个上限任一触发即拆：单包 10 人日、单包 8 条需求。只有存在明确需求
    ID 时才拆；没有需求边界的工作包不能靠标题猜测子任务，保留原样并继续
    在风险栏提示“需拆分”。拆出的子包共享原章节出处，但各自只覆盖一部分
    需求，stable_key 增加 part 后缀。
    """
    result: list[WorkUnit] = []
    for unit in units:
        if len(unit.requirement_ids) < 2 or (
            unit.effort <= max_effort
            and len(unit.requirement_ids) <= MAX_PACKAGE_REQUIREMENTS
        ):
            result.append(unit)
            continue
        parts = max(
            math.ceil(unit.effort / max_effort),
            math.ceil(len(unit.requirement_ids) / MAX_PACKAGE_REQUIREMENTS),
        )
        parts = min(parts, len(unit.requirement_ids))
        req_ids = list(unit.requirement_ids)
        base, remainder = divmod(len(req_ids), parts)
        offset = 0
        part_effort = round(unit.effort / parts, 2)
        for index in range(parts):
            size = base + (1 if index < remainder else 0)
            chunk = req_ids[offset : offset + size]
            offset += size
            if not chunk:
                continue
            effort = (
                round(unit.effort - part_effort * (parts - 1), 2)
                if index == parts - 1
                else part_effort
            )
            reasons = []
            if unit.effort > max_effort:
                reasons.append(f"原工作包 {unit.effort:g} 人日超过 {max_effort:g} 人日上限")
            if len(unit.requirement_ids) > MAX_PACKAGE_REQUIREMENTS:
                reasons.append(
                    f"原工作包含 {len(unit.requirement_ids)} 条需求，超过单包 "
                    f"{MAX_PACKAGE_REQUIREMENTS} 条上限"
                )
            basis = f"{unit.estimate_basis}；" + "，".join(reasons) + f"，按需求批次拆为 {parts} 份。"
            result.append(
                WorkUnit(
                    key=f"{unit.key}::part{index + 1}",
                    title=f"{unit.title}（第 {index + 1}/{parts} 部分）",
                    description=(
                        f"{unit.description}\n\n本分包只覆盖需求 {'、'.join(chunk)}；"
                        "其余需求由同一工作包的其他分包承担。"
                    ),
                    workstream=unit.workstream,
                    role=unit.role,
                    kind=unit.kind,
                    priority=unit.priority,
                    effort=effort,
                    sources=list(unit.sources),
                    requirement_ids=chunk,
                    symbols=list(unit.symbols),
                    item_count=len(chunk),
                    section_key=unit.section_key,
                    section_uid=unit.section_uid,
                    section_line=unit.section_line,
                    sequence_group=unit.sequence_group,
                    tags=list(unit.tags) + ["split-package"],
                    phase=unit.phase,
                    milestone=unit.milestone,
                    quality_gate=unit.quality_gate,
                    estimate_basis=basis,
                    estimate_confidence=unit.estimate_confidence,
                    risk_note=unit.risk_note,
                    scope_paths=list(unit.scope_paths),
                    verification_method=unit.verification_method,
                    verification_statement=unit.verification_statement,
                    verification_environment=unit.verification_environment,
                    verification_commands=list(unit.verification_commands),
                    verification_probes=list(unit.verification_probes),
                    evidence_required=list(unit.evidence_required),
                )
            )
    return result


def _task_id_key(value: str) -> tuple[str, int]:
    """按 T1/T2/.../T10 的自然顺序排序，避免 T100 排在 T11 前面。"""
    match = re.fullmatch(r"([A-Za-z]+)(\d+)", value)
    if match:
        return match.group(1), int(match.group(2))
    return value, 10**9


def _acceptance(unit: WorkUnit) -> list[str]:
    """只使用分析层从规格文本生成的验收条件。

    规格没有给出可验收语句时返回空列表，由 TaskPlan 校验显式标缺口；
    不能用“按规格完成”这类模板句伪装成验收证据。
    """
    return list(unit.acceptance)


def _deliverable(unit: WorkUnit) -> str:
    if unit.kind == "design":
        return "设计文档/接口契约 + 评审记录"
    if unit.kind == "requirement":
        return "代码/配置变更 + 逐条需求测试证据"
    if unit.kind == "test":
        if "verification" in unit.tags:
            return "验证用例/证据包 + 验证报告"
        return "测试用例 + 测试报告"
    if unit.kind == "docs":
        return "交付文档 + 需求追溯索引"
    if unit.kind == "release":
        return "发布检查清单 + 验收/回滚记录"
    if unit.kind == "observability":
        return "指标/事件/condition 实现 + 观测验证记录"
    return "工作项交付物"


def _task_tags(unit: WorkUnit, spec_type: str) -> list[str]:
    tags = [f"kind:{unit.kind}", f"workstream:{unit.workstream}", f"spec:{spec_type}"]
    tags.extend(f"req:{req_id}" for req_id in unit.requirement_ids)
    tags.extend(tag for tag in unit.tags if tag not in tags)
    return tags


def _source_refs(unit: WorkUnit) -> list[SourceRef]:
    return [
        SourceRef(
            section=source.section,
            heading_path=list(source.heading_path),
            line=source.line,
            quote=source.quote,
            derived=bool(getattr(source, "derived", False)),
        )
        for source in unit.sources
    ]


def _milestone_for(phase: str) -> str:
    return {
        "design": "M1 设计/契约冻结",
        "implementation": "M2 实现完成",
        "verification": "M3 验证通过",
        "delivery": "M4 发布就绪",
    }.get(phase, "M2 实现完成")


def _estimate_band(effort: float, confidence: str) -> tuple[float, float]:
    """按置信度给出透明的乐观/悲观区间，不冒充统计置信区间。"""
    factors = {
        "high": (0.9, 1.1),
        "medium": (0.8, 1.3),
        "low": (0.6, 1.8),
    }.get(confidence, (0.8, 1.3))
    return round(effort * factors[0], 2), round(effort * factors[1], 2)


def _fill_task_contracts(pairs: list[tuple[WorkUnit, Task]]) -> None:
    """为每个任务补齐输入/输出契约和计划理由。

    这些字段不是从标题猜测“应该改哪些文件”，而是把已有依赖、交付物、
    验收条件和规格出处整理成执行者可直接消费的契约。写作用域由
    ``scope_paths`` 单独承载，只有规格显式出现路径时才填充。
    """
    for unit, task in pairs:
        source = task.source_refs[0] if task.source_refs else None
        source_text = (
            "派生交付任务：输入规格未提供独立章节，按通用交付基线补足（非规格原文）"
            if source and source.derived
            else (
                f"设计规格第 {source.line} 行「{source.section}」的原文与约束"
                if source else "设计规格中的对应章节"
            )
        )
        inputs: list[str] = []
        if task.depends_on:
            inputs.append("上游任务交付物：" + "、".join(task.depends_on))
        inputs.append(source_text)
        if task.requirement_ids:
            inputs.append("覆盖需求：" + "、".join(task.requirement_ids))
        task.input_contract = inputs

        outputs = [
            f"交付物：{task.deliverable or '可复核的实现/评审产物'}",
            (
                f"验收证据：{task.acceptance[0]}"
                if task.acceptance
                else "验收证据：待补充（输入未给出显式验收）"
            ),
        ]
        if task.quality_gate:
            outputs.append(f"质量门：{task.quality_gate}")
        task.output_contract = outputs

        kind = next((tag.split(":", 1)[1] for tag in task.tags if tag.startswith("kind:")), unit.kind)
        rationale = (
            f"按 {kind} 工作流拆分，来源为「{source.section if source else unit.section_key}」"
            f"第 {source.line if source else unit.section_line} 行；"
            f"{len(task.requirement_ids)} 条需求；{task.phase} 阶段。"
        )
        if task.depends_on:
            rationale += "依赖 " + "、".join(task.depends_on) + " 的真实产出。"
        else:
            rationale += "无前置依赖，可在规格就绪门通过后启动。"
        task.planning_rationale = rationale


def _uniquify_task_titles(pairs: list[tuple[WorkUnit, Task]]) -> None:
    """给重复标题补上内容主题或序号，避免计划里出现多个同名任务。

    任务 ID 已经唯一；这里只解决人工阅读和看板去重问题，不改变 stable_key、
    依赖或追溯关系。优先用任务描述中的动作主题，取不到时才追加“第 N 处”。
    """
    by_title: dict[str, list[tuple[WorkUnit, Task]]] = {}
    for pair in pairs:
        by_title.setdefault(pair[1].title, []).append(pair)
    for title, group in by_title.items():
        if len(group) <= 1:
            continue
        for index, (_, task) in enumerate(group[1:], start=2):
            description = re.sub(r"https?://\S+", "", task.description)
            topic = _narrative_topic(description)
            if not topic:
                topic = _short_title(description, 32)
            if (
                not topic
                or topic.endswith("…")
                or re.match(r"^(?:tests?|test cases?)\s*[:：]", topic, re.IGNORECASE)
                or "http" in topic.lower()
            ):
                topic = ""
            suffix = f"（{topic}）" if topic and topic not in title else f"（第 {index} 处）"
            task.title = f"{title}{suffix}"


def _fill_task_risks(pairs: list[tuple[WorkUnit, Task]]) -> None:
    """为没有规格级风险说明的任务补一个可复核的执行风险评估。

    风险评估只使用任务自身已有事实：工期、依赖数、写域是否明确、需求是否
    已绑定可执行验证证据。它不是从标题臆测技术风险，也不会覆盖规格原文
    已经写明的风险。
    """
    for _, task in pairs:
        if task.risk:
            continue
        reasons: list[str] = []
        level = "低"
        if task.effort >= 10:
            level = "高"
            reasons.append(f"单任务 {task.effort:g} 人日，超过 10 人日上限，需拆分或指定备份负责人。")
        elif task.effort >= 5:
            level = "中"
            reasons.append(f"单任务 {task.effort:g} 人日，接近单周上限，需在阶段门检查进度。")
        if len(task.depends_on) >= 3:
            if level == "低":
                level = "中"
            reasons.append(f"有 {len(task.depends_on)} 个前置依赖，任一延迟会传导到后续任务。")
        if (
            task.phase in {"design", "implementation"}
            and not task.scope_known
        ):
            if task.phase == "implementation" or task.depends_on:
                if level == "低":
                    level = "中"
                reasons.append("规格未给出可识别写域，开工前需确认受影响模块/文件，避免并行冲突。")
            else:
                reasons.append("设计任务尚无明确写域；本任务不直接改代码，但评审前需确认落地边界。")
        if task.phase == "verification" and not (task.verification_commands or task.verification_probes):
            level = "高"
            reasons.append("验证任务缺可执行命令/探针，当前只能登记为验证缺口，不能当作已执行证据。")
        elif task.requirement_ids and not (task.verification_commands or task.verification_probes):
            if level == "低":
                level = "中"
            reasons.append(
                "需求 " + "、".join(task.requirement_ids[:3])
                + " 未绑定可执行验证命令/探针，完成前不能作为发布证据。"
            )
        if not reasons:
            reasons.append("范围与依赖明确，按任务级质量门提交交付物和证据。")
        task.risk = f"{level}风险：" + "；".join(reason.rstrip("。") for reason in reasons) + "。"


def _build_tasks(spec: SpecAnalysis) -> list[tuple[WorkUnit, Task]]:
    pairs: list[tuple[WorkUnit, Task]] = []
    for index, unit in enumerate(_split_oversized_units(spec.units), start=1):
        low, high = _estimate_band(unit.effort, unit.estimate_confidence)
        task = Task(
            id=f"T{index:02d}",
            stable_key=unit.key,
            title=_short_title(unit.title, 52),
            description=unit.description,
            workstream=unit.workstream,
            role=unit.role,
            effort=unit.effort,
            priority=unit.priority,
            acceptance=_acceptance(unit),
            deliverable=_deliverable(unit),
            source_refs=_source_refs(unit),
            tags=_task_tags(unit, spec.spec_type),
            requirement_ids=list(unit.requirement_ids),
            risk=unit.risk_note,
            phase=unit.phase,
            milestone=unit.milestone or _milestone_for(unit.phase),
            quality_gate=unit.quality_gate,
            estimate_basis=unit.estimate_basis,
            estimate_confidence=unit.estimate_confidence,
            estimate_low=low,
            estimate_high=high,
            scope_paths=list(unit.scope_paths),
            scope_known=bool(unit.scope_paths),
            verification_method=unit.verification_method,
            verification_statement=unit.verification_statement,
            verification_environment=unit.verification_environment,
            verification_commands=list(unit.verification_commands),
            verification_probes=list(unit.verification_probes),
            evidence_required=list(unit.evidence_required),
        )
        pairs.append((unit, task))
    return pairs


def _add_dep(task: Task, dep_id: str, reason: str) -> None:
    if dep_id == task.id:
        return
    if dep_id not in task.depends_on:
        task.depends_on.append(dep_id)
    task.dependency_rationale.setdefault(dep_id, reason)


def _is_test_kind(unit: WorkUnit, *keywords: str) -> bool:
    title = unit.title.lower()
    return any(keyword in title for keyword in keywords)


def _scope_from_tags(unit: WorkUnit) -> str:
    for tag in unit.tags:
        if tag.startswith("design-scope:"):
            return tag.split(":", 1)[1]
    return ""


_TEST_TOKEN_STOPWORDS = {
    "test", "tests", "testing", "unit", "units", "integration", "e2e",
    "end", "to", "validation", "verify", "verification", "performance",
    "benchmark", "success", "case", "cases", "scenario", "scenarios", "one",
    "two", "multiple", "with", "without", "for", "the", "and", "of", "on",
    "in", "from", "by", "is", "are", "be", "as", "at", "or", "if", "when",
    "that", "this", "it", "its", "all", "new", "use", "using", "should",
    "must", "can", "may", "design", "details", "plan",
    "proposal", "requirement", "requirements", "overview", "introduction",
    "notes", "section", "changes", "api", "core", "implementation",
}


def _test_tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z][a-z0-9_-]{2,}|[\u4e00-\u9fff]{2,}", text.lower())
    return {
        (word[:5] if word.isascii() and len(word) >= 5 else word)
        for word in words
        if word not in _TEST_TOKEN_STOPWORDS
    }


def _test_keyword_anchors(
    unit: WorkUnit,
    design: list[tuple[WorkUnit, Task]],
    requirements: list[tuple[WorkUnit, Task]],
    observability: list[tuple[WorkUnit, Task]],
    limit: int = 4,
) -> list[str]:
    """按测试标题/章节关键词匹配最相关的实现任务。

    不能因为测试没有覆盖矩阵就退化成“等待全部实现”；那会让一个 18 条的
    测试计划形成 43 条前置边，制造假的串行 barrier。这里只做可解释的
    关键词候选；找不到时才走小规模保守回退，并在依赖理由中标注。
    """
    tokens = _test_tokens(f"{unit.title} {unit.section_key}")
    if not tokens:
        return []
    scored: list[tuple[int, str]] = []
    for candidate, task in design + requirements + observability:
        haystack = f"{candidate.title} {candidate.description[:300]} {candidate.section_key}".lower()
        score = sum(1 for token in tokens if token in haystack)
        if score:
            scored.append((score, task.id))
    scored.sort(key=lambda item: (-item[0], _task_id_key(item[1])))
    return [task_id for _, task_id in scored[:limit]]


def _dedupe_ids(ids: list[str]) -> list[str]:
    return list(dict.fromkeys(ids))


def _prune_dependency_cycles(pairs: list[tuple[WorkUnit, Task]]) -> list[str]:
    """移除依赖环中的回边，并把移除动作写成可审计警告。

    依赖环会让关键链 DFS 直接递归溢出。计划生成器应输出可审查的部分顺序，
    而不是整个任务文档因一条错误边而丢失；被移除的边必须在计划评审中复核。
    """
    tasks = {task.id: task for _, task in pairs}
    color: dict[str, int] = {}
    warnings: list[str] = []

    def visit(task_id: str, stack: list[str]) -> None:
        color[task_id] = 1
        task = tasks[task_id]
        for dep_id in list(task.depends_on):
            if dep_id not in tasks:
                continue
            if color.get(dep_id, 0) == 1:
                task.depends_on.remove(dep_id)
                cycle = " → ".join(stack + [dep_id])
                warnings.append(
                    f"检测到任务依赖环（{cycle}），已移除 {task_id} → {dep_id} 的回边；"
                    "请复核该依赖是否应改为阶段门或人工评审。"
                )
            elif color.get(dep_id, 0) == 0:
                visit(dep_id, stack + [dep_id])
        color[task_id] = 2

    for task_id in sorted(tasks, key=_task_id_key):
        if not color.get(task_id, 0):
            visit(task_id, [task_id])
    return warnings


def _link_dependencies(pairs: list[tuple[WorkUnit, Task]]) -> list[str]:
    design = [(unit, task) for unit, task in pairs if unit.kind == "design"]
    requirements = [(unit, task) for unit, task in pairs if unit.kind == "requirement"]
    tests = [(unit, task) for unit, task in pairs if unit.kind == "test"]
    docs = [(unit, task) for unit, task in pairs if unit.kind == "docs"]
    observability = [(unit, task) for unit, task in pairs if unit.kind == "observability"]
    releases = [(unit, task) for unit, task in pairs if unit.kind == "release"]

    # 1) 章节层级：子章节设计依赖父章节设计基线，避免父/子章节同时出任务
    #    却全部零依赖、被排成同一波次的虚假并行。
    design_by_section_path: dict[str, list[Task]] = {}
    for unit, task in design:
        design_by_section_path.setdefault(unit.section_key, []).append(task)
    for unit, task in design:
        # 从需求派生的设计已经由 design-scope:overall / 设计域映射处理；
        # 再叠加章节父子边会与“域设计依赖总体设计”形成 T01 ↔ T02 环。
        if "derived-design" in unit.tags:
            continue
        parts = [part.strip() for part in unit.section_key.split(" / ") if part.strip()]
        for depth in range(1, len(parts)):
            parent_key = " / ".join(parts[:depth])
            parent_tasks = design_by_section_path.get(parent_key, [])
            for parent_task in parent_tasks:
                if parent_task.id == task.id:
                    continue
                _add_dep(
                    task,
                    parent_task.id,
                    f"父章节「{parent_task.title}」的设计基线先冻结，子章节「{task.title}」再展开。",
                )

    # 2) 同一个章节、同一个工作流的实现任务按出现顺序串行。
    previous_by_section: dict[tuple[str, str], str] = {}
    for unit, task in design:
        key = (unit.section_uid or unit.section_key, unit.workstream)
        if key in previous_by_section:
            _add_dep(task, previous_by_section[key], "同章节实现顺序：后续改动建立在已完成的设计/代码上。")
        previous_by_section[key] = task.id

    # 1b) 从 SRS 需求派生的设计任务：域设计依赖总体设计。
    design_by_scope: dict[str, str] = {}
    overall_design: list[str] = []
    for unit, task in design:
        scope = _scope_from_tags(unit)
        if scope == "overall":
            overall_design.append(task.id)
        elif scope:
            design_by_scope.setdefault(scope, task.id)
    for unit, task in design:
        if _scope_from_tags(unit) not in {"", "overall"}:
            for dep in overall_design:
                _add_dep(task, dep, "总体架构/接口基线先冻结，域设计再展开。")

    # 2) 需求条目锚定到承载它的设计域；没有设计域时退回原有工作流锚点。
    api_design = [task.id for unit, task in design if unit.workstream == "接口与契约"]
    core_design = [task.id for unit, task in design if unit.workstream == "核心实现"]
    data_design = [task.id for unit, task in design if unit.workstream == "数据与存储"]
    cli_design = [task.id for unit, task in design if unit.workstream == "CLI 与 UX"]
    security_design = [task.id for unit, task in design if unit.workstream == "安全与合规"]
    all_design = [task.id for _, task in design]
    design_by_section_uid: dict[str, list[str]] = {}
    design_by_section_key: dict[str, list[str]] = {}
    for design_unit, design_task in design:
        if design_unit.section_uid:
            design_by_section_uid.setdefault(design_unit.section_uid, []).append(design_task.id)
        if design_unit.section_key:
            design_by_section_key.setdefault(design_unit.section_key, []).append(design_task.id)

    for unit, task in requirements:
        scope = _scope_from_tags(unit)
        requirement_set = set(unit.requirement_ids)
        # 同一批实现可能覆盖多个需求，而这些需求分别由不同的设计分包承载。
        # 不能只在 scope 里取第一个设计任务，否则第二份设计契约还没冻结，
        # 实现任务就提前开工（真实项目里会造成接口/数据契约返工）。
        matching_design = [
            design_task
            for design_unit, design_task in design
            if requirement_set and set(design_unit.requirement_ids) & requirement_set
        ]
        section_design_ids = _dedupe_ids(
            design_by_section_uid.get(unit.section_uid, [])
            + design_by_section_key.get(unit.section_key, [])
        )
        scoped_design = design_by_scope.get(scope) if scope else ""
        title = unit.title.lower()
        if matching_design or section_design_ids:
            anchors = _dedupe_ids(
                [design_task.id for design_task in matching_design] + section_design_ids
            )
            if section_design_ids and not matching_design:
                reason = "该实现需求与设计任务来自同一章节，必须先冻结该章节的接口/行为/数据契约。"
            elif section_design_ids:
                reason = "该实现需求同时命中需求映射和同章节设计，相关设计契约全部冻结后才能开工。"
            else:
                reason = "该实现批次覆盖的需求分散在多个设计分包，必须等对应设计契约全部冻结。"
        elif scoped_design:
            anchors = [scoped_design]
            reason = f"该需求属于设计域 {scope}，必须先完成对应接口/状态/数据契约。"
        elif re.search(
            r"\b(storage|store|persist|persistence|database|key-value|mapping|table|ttl|expiry|expire|retention)\b"
            r"|存储|持久|数据库|过期|保留",
            unit.title + " " + unit.description,
            re.IGNORECASE,
        ) and data_design:
            anchors = data_design[:2]
            reason = "该需求落在持久化/存储层，必须先完成数据模型、TTL/过期和存储契约设计。"
        elif re.search(r"\b(cli|command|console|flag|subcommand)\b|命令行|命令", unit.title, re.IGNORECASE) and cli_design:
            anchors = cli_design[:1]
            reason = "该需求落在 CLI/UX 层，依赖其命令面与输入输出契约。"
        elif re.search(r"\b(auth|security|permission|rbac|encrypt|secret)\b|安全|权限|鉴权", unit.title, re.IGNORECASE) and security_design:
            anchors = security_design[:1]
            reason = "该需求涉及安全/权限边界，依赖安全设计先落地。"
        elif unit.workstream == "发布与交付" or any(word in title for word in ("downgrade", "upgrade", "rollback", "降级", "升级", "回滚")):
            anchors = all_design
            reason = "跨版本/发布类需求依赖全部设计与契约冻结。"
        elif unit.workstream == "接口与契约":
            title_low = unit.title.lower()
            if any(word in title_low for word in ("feature gate", "disabled", "alpha", "特性门")):
                # feature gate 横跨 API 字段与核心扩展点；按工作流锚定通用设计
                # 契约，不按某个具体项目的任务标题硬编码。
                anchors = (api_design[:1] + core_design[:2]) or api_design[:2] or all_design[:2]
                reason = "feature gate 行为横跨 API 字段与核心扩展点，依赖相应契约/设计。"
            elif any(word in title_low for word in ("validation", "state transition", "校验", "状态")):
                anchors = api_design[:1] or all_design[:1]
                reason = "该需求是 API 校验/状态约束，依赖承载字段的 API 契约任务。"
            else:
                anchors = api_design[:2] or all_design[:2]
                reason = "该需求落在 API 类型/验证层，依赖 API 契约任务。"
        elif unit.workstream == "核心实现":
            anchors = (api_design[:1] + core_design[:2]) or all_design[:3]
            reason = "该需求落在调度核心，依赖 API 契约与核心实现。"
        elif unit.workstream == "CLI 与 UX":
            anchors = api_design[:1] or all_design[:1]
            reason = "CLI/UX 需求只依赖其读取的 API 契约，不阻塞后端核心链。"
        elif unit.workstream == "文档与可观测性":
            anchors = all_design[:2]
            reason = "可观测性需求依赖相关实现先落地。"
        else:
            anchors = all_design[:2]
            reason = "需求依赖最相关的先行实现。"
        for dep in anchors:
            _add_dep(task, dep, reason)

    # 需求之间的顺序只在确有前后置语义时建立：降级/升级路径依赖 feature gate 行为。
    for unit, task in requirements:
        title = unit.title.lower()
        if any(word in title for word in ("downgrade", "upgrade", "rollback", "降级", "升级", "回滚")):
            for other_unit, other in requirements:
                if other_unit is not unit and any(word in other_unit.title.lower() for word in ("feature gate", "alpha", "disabled", "特性门")):
                    _add_dep(task, other.id, "降级/升级路径需要 feature gate 行为先定义并验证。")

    verification_req_ids = [
        task.id for unit, task in requirements
        if unit.workstream in {"接口与契约", "核心实现"} and not any(
            word in unit.title.lower() for word in ("downgrade", "upgrade", "rollback", "降级", "升级", "回滚")
        )
    ]
    impl_all_ids = [task.id for _, task in requirements]
    impl_api_ids = [
        task.id for unit, task in requirements if unit.workstream == "接口与契约"
    ]
    impl_core_ids = [
        task.id for unit, task in requirements if unit.workstream == "核心实现"
    ]
    obs_ids = [task.id for _, task in observability]
    unit_fallback = _dedupe_ids(impl_api_ids[:2] + impl_core_ids[:2] + obs_ids[:1])
    integration_fallback = _dedupe_ids(
        impl_api_ids[:2] + impl_core_ids[:3] + verification_req_ids[:3] + obs_ids[:1]
    )
    default_fallback = _dedupe_ids(
        impl_api_ids[:1] + impl_core_ids[:2] + verification_req_ids[:2] + obs_ids[:1]
    )

    # 3) 测试按测试类型锚定最小必要实现集，避免“所有实现→所有测试”的 barrier。
    verification_plan_ids = [
        task.id for unit, task in tests
        if "verification-planning" in unit.tags
    ]
    for unit, task in tests:
        title = unit.title.lower()
        matched = _test_keyword_anchors(unit, design, requirements, observability)
        matched_impl = [task_id for task_id in matched if task_id in impl_all_ids]
        if "verification-planning" in unit.tags:
            for dep in all_design:
                _add_dep(task, dep, "验证计划以完整设计/接口基线为输入；全部设计契约冻结后完成测试矩阵与证据契约。")
            continue
        if "verification" in unit.tags:
            # 需求表里的 Verification Method/Statement：直接锚定覆盖同一批需求
            # 的实现任务，而不是等待全部实现或只按标题关键词猜测试类型。
            anchors = [
                impl.id for impl_unit, impl in requirements
                if set(impl_unit.requirement_ids) & set(unit.requirement_ids)
            ]
            if not anchors:
                scope = _scope_from_tags(unit)
                anchors = [
                    impl.id for impl_unit, impl in requirements
                    if scope and _scope_from_tags(impl_unit) == scope
                ]
            if not anchors:
                anchors = matched or default_fallback
            # 验证计划是执行验证的输入；测试矩阵/证据契约未冻结前，
            # 不应把“补测”当作可执行验证。
            anchors = _dedupe_ids(anchors + verification_plan_ids)
            for dep in anchors:
                _add_dep(
                    task,
                    dep,
                    "验证任务按需求 ID/关键词锚定对应实现，并先取得验证计划与证据契约；实现完成且证据可复现后才能开始验证。",
                )
            continue
        if any(word in title for word in ("prerequisite", "前置", "test plan", "测试计划")):
            continue
        generic_test = (
            unit.title.startswith("测试：")
            and not any(
                word in title
                for word in (
                    "unit", "单元", "integration", "集成", "e2e", "端到端",
                    "performance", "性能", "benchmark", "conformance", "一致性",
                    "validation", "校验",
                )
            )
        )
        if generic_test and requirements:
            # 没有具体测试类型的章节（例如 OpenStack 的 Testing）通常是整组
            # 验收测试；应覆盖该规格中的所有实现需求，而不是只依赖前几个设计。
            for impl_unit, impl_task in requirements:
                _add_dep(
                    task,
                    impl_task.id,
                    "通用验收测试覆盖整组实现需求；实现完成且可观察后才能执行。",
                )
            continue
        if any(word in title for word in ("performance", "benchmark", "性能", "基准")):
            anchors = impl_all_ids or core_design[:3]
            reason = "性能/基准测试依赖整组实现代码与可观测性，但不等待功能测试和 e2e。"
        elif any(word in title for word in ("e2e", "端到端", "conformance", "一致性")):
            integration_ids = [
                other.id for other_unit, other in tests
                if other_unit is not unit and any(word in other_unit.title.lower() for word in ("integration", "集成"))
            ]
            anchors = integration_ids or matched_impl or default_fallback[:2]
            reason = "端到端/一致性测试依赖集成测试或关键词匹配的最小实现集。"
        elif any(word in title for word in ("unit", "单元")):
            # 单测章节通常覆盖整组实现，不能只等前几个 API/设计任务。
            if unit.requirement_ids:
                anchors = _dedupe_ids((matched_impl or unit_fallback) + obs_ids[:1])
            else:
                anchors = _dedupe_ids(
                    [impl.id for _, impl in requirements] + obs_ids
                ) or _dedupe_ids((matched_impl or unit_fallback) + obs_ids[:1])
            reason = (
                "全量单元测试覆盖整组实现任务；实现完成且代码可编译后才能执行。"
                if not unit.requirement_ids
                else "单元测试覆盖对应 API/核心代码；按测试标题关键词锚定，未匹配时使用最小实现集。"
            )
        elif any(word in title for word in ("integration", "集成")):
            # 集成测试同样必须等整组实现完成，而不是只依赖关键词命中的前几个任务。
            if unit.requirement_ids:
                anchors = matched_impl or integration_fallback
            else:
                anchors = _dedupe_ids(
                    [impl.id for _, impl in requirements] + obs_ids
                ) or matched_impl or integration_fallback
            reason = (
                "全量集成测试覆盖整组实现任务；实现及可观测性完成、接口可调用后才能执行。"
                if not unit.requirement_ids
                else "集成测试验证相关实现与需求行为；按关键词锚定，未匹配时使用最小集成集。"
            )
        else:
            anchors = matched_impl or default_fallback
            reason = "测试依赖被测实现；按标题/章节关键词锚定，未匹配时使用最小实现集。"
        for dep in anchors:
            _add_dep(task, dep, reason)
        # e2e 不依赖性能测试；性能测试也不依赖 e2e。

    # 4) 文档依赖实现与 CLI 行为冻结，不等待全部测试。
    for unit, task in observability:
        for dep in all_design[:3]:
            _add_dep(task, dep, "可观测性实现需要 API/核心行为先落地。")
    cli_req_ids = [
        task.id for unit, task in requirements + observability
        if unit.workstream in {"CLI 与 UX", "文档与可观测性"}
    ]
    for unit, task in docs:
        for dep in all_design:
            _add_dep(task, dep, "文档需要实现/接口冻结后才能准确描述行为。")
        for dep_unit, dep in requirements:
            _add_dep(task, dep.id, "文档描述的行为必须有对应实现，避免文档先于实现产生漂移。")
        for dep in cli_req_ids:
            _add_dep(task, dep, "文档需要 CLI/可观测性行为先落地。")
        if "derived-delivery" in unit.tags:
            for dep_unit, dep in requirements:
                _add_dep(task, dep.id, "交付文档需要覆盖全部需求的实现行为与限制。")

    # 5) 发布门分两类：
    #    - 默认把 Release/Rollout/Signoff 视为最终门，等待测试与文档证据；
    #    - 只有显式的毕业计划/版本偏移策略等“计划类”任务才允许提前准备。
    release_req_ids = [task.id for unit, task in requirements if unit.workstream == "发布与交付"]
    test_ids = [task.id for _, task in tests]
    doc_ids = [task.id for _, task in docs]
    release_ids = [task.id for _, task in releases]
    planning_ids = [
        task.id for unit, task in releases
        if any(
            word in unit.title.lower()
            for word in (
                "graduation plan", "graduation criteria", "version skew", "version-skew",
                "upgrade plan", "downgrade plan", "migration plan", "strategy",
                "毕业计划", "毕业标准", "版本偏移", "升级计划", "降级计划", "迁移计划", "策略",
            )
        )
    ]
    gate_ids = [task_id for task_id in release_ids if task_id not in planning_ids]
    for _, task in releases:
        role = "release:planning" if task.id in planning_ids else "release:gate"
        if role not in task.tags:
            task.tags.append(role)
    for unit, task in releases:
        title = unit.title.lower()
        is_gate = task.id in gate_ids
        if is_gate:
            is_signoff = any(word in title for word in ("signoff", "sign-off", "签核"))
            for dep in test_ids:
                _add_dep(task, dep, "发布门需要完整测试证据。")
            for dep in doc_ids:
                _add_dep(task, dep, "发布门需要交付文档与可观测性说明。")
            for dep in release_req_ids:
                _add_dep(task, dep, "发布门需要跨版本/降级路径结论。")
            if not is_signoff:
                for dep in planning_ids:
                    _add_dep(task, dep, "最终发布门需要毕业/升级/版本偏移计划已完成。")
            for other_unit, other in releases:
                if other.id != task.id and any(word in other_unit.title.lower() for word in ("signoff", "sign-off", "签核")):
                    _add_dep(task, other.id, "Rollout/发布执行必须等待签核完成。")
        else:
            for dep in all_design:
                _add_dep(task, dep, "毕业/升级/版本偏移计划依赖设计与契约冻结。")
            for dep in release_req_ids:
                _add_dep(task, dep, "发布计划依赖跨版本/降级路径结论。")
            if any(word in title for word in ("version skew", "版本偏移", "version-skew")):
                for dep in planning_ids:
                    if dep != task.id:
                        _add_dep(task, dep, "版本偏移策略依赖升级/降级与毕业计划。")

    # 去重并去掉自依赖；依赖也按自然 ID 顺序展示。
    for _, task in pairs:
        task.depends_on = sorted({dep for dep in task.depends_on if dep != task.id}, key=_task_id_key)
    return _prune_dependency_cycles(pairs)


def _ensure_requirement_units(spec: SpecAnalysis) -> list[str]:
    """保证每条已解析需求都有一个类型正确的显式任务单元。

    分析层可能因为章节类型、表格形态或过滤规则漏掉少量需求；这里按需求
    正文动作补建任务：行为需求补 implementation，测试需求补 verification，
    文档需求补 delivery，并标记 ``fallback:unrepresented-requirement``。
    这是保守兜底：不补造验收结论，只保证需求进入任务图并留下人工复核入口。
    """
    # 按任务类型分别记录覆盖：测试需求不等于实现需求，文档需求也不等于
    # 代码实现。只有实现类需求缺 requirement 单元时才补 implementation，
    # 避免把已有的测试/文档任务重复成“实现”。
    covered_by_kind: dict[str, set[str]] = {}
    for unit in spec.units:
        for req_id in unit.requirement_ids:
            if req_id:
                covered_by_kind.setdefault(unit.kind, set()).add(req_id)
    missing: list[tuple[Requirement, str, str]] = []
    for req in spec.requirements:
        if not req.id:
            continue
        text = (req.raw_text or req.text or req.id).strip()
        action_text = (req.text or req.raw_text or req.id).strip()
        kind, semantic_workstream = _semantic_requirement_kind(action_text)
        if req.id in covered_by_kind.get(kind, set()):
            continue
        missing.append((req, kind, semantic_workstream))
    added: list[str] = []
    for req, kind, semantic_workstream in missing:
        text = (req.raw_text or req.text or req.id).strip()
        description = text
        if len(description) < 24:
            description += "；需要补齐可执行行为、异常分支和边界说明。"
        workstream = semantic_workstream or req.workstream or "核心实现"
        role = role_for_workstream(workstream)
        section_path = (req.section or spec.doc_title).split(" / ")
        # 合并需求可能由多条 bullet 用“；”拼成；来源引文只能取第一条
        # 真实片段，不能把拼接后的整段当成原文。
        anchor_quote = re.split(r"[；;]", text, maxsplit=1)[0].strip() or text
        source = SourceRef(
            section=section_path[-1],
            heading_path=section_path,
            line=max(1, int(req.line or 1)),
            quote=anchor_quote[:4000],
        )
        phase = {
            "design": "design",
            "requirement": "implementation",
            "test": "verification",
            "docs": "delivery",
            "release": "delivery",
            "observability": "implementation",
        }.get(kind, "implementation")
        spec.units.append(
            WorkUnit(
                key=f"fallback:unrepresented-requirement:{req.id}",
                title=(
                    f"实现 {req.id}：{_short_title(text, 32)}"
                    if kind == "requirement"
                    else f"{req.id}：{_short_title(text, 32)}"
                ),
                description=description,
                workstream=workstream,
                role=role,
                kind=kind,
                priority="P1",
                effort=1.0,
                sources=[source],
                requirement_ids=[req.id],
                item_count=1,
                section_key=req.section or spec.doc_title,
                section_uid=req.section_uid,
                section_line=max(1, int(req.line or 1)),
                # 兜底任务同样必须带上需求已有的验收条件，不能因为分析层
                # 漏建单元就丢掉需求本身的验收；否则审计与发布门禁会把它
                # 记成“缺验收任务”，即使规格里本来已经写明验收。
                acceptance=list(getattr(req, "acceptance", None) or [])[:14],
                tags=["fallback:unrepresented-requirement", f"kind:{kind}"],
                phase=phase,
                quality_gate="实现评审通过，需求映射、异常路径和可复核证据齐全"
                if kind == "requirement"
                else "任务级质量门通过，并保留可复核证据",
                estimate_basis="分析阶段未生成实现单元，按单条需求下限估算，等待人工细化。",
                estimate_confidence="low",
                risk_note="该需求在分析阶段未生成对应任务，已补建显式任务；开工前需人工确认交付类型和验证契约。",
                verification_method=req.verification_method,
                verification_statement=req.verification_statement,
            )
        )
        added.append(req.id)
    if added:
        # 兜底任务是从需求表补出来的，原始单元序里它们在最后；按阶段重排，
        # 保证实现单元排在验证/交付之前，任务 ID 与阅读顺序一致。
        phase_rank = {"design": 0, "implementation": 1, "verification": 2, "delivery": 3}
        original_order = {id(unit): index for index, unit in enumerate(spec.units)}
        spec.units.sort(
            key=lambda unit: (
                phase_rank.get(unit.phase, 9),
                original_order[id(unit)],
            )
        )
    return added


def decompose(spec: SpecAnalysis) -> tuple[list[Task], list[str]]:
    """把规格分析结果转换成任务列表。

    返回 ``(tasks, warnings)``；warnings 包含结构问题和校验问题，调用方应
    原样写入任务分解文档，方便人工复核。
    """
    warnings = list(spec.warnings)
    if not spec.requirements:
        warnings.append(
            "输入未解析到显式需求：当前计划只覆盖设计、验证计划与交付计划，"
            "不能作为可执行交付基线；若这是设计提案，应明确标注为非执行输入。"
        )
    missing_requirement_ids = _ensure_requirement_units(spec)
    if missing_requirement_ids:
        warnings.append(
            "以下需求在分析阶段没有生成对应任务，已按需求正文动作补建显式任务，必须在开工前人工确认交付类型与验证契约："
            + "、".join(missing_requirement_ids[:12])
            + (" 等" if len(missing_requirement_ids) > 12 else "")
            + "。"
        )
    pairs = _build_tasks(spec)
    if not pairs:
        # 不能凭空制造“设计规格第 1 行”的占位出处；但空计划仍需要一个
        # 明确的人工细化占位任务，且 source_refs 保持为空，让校验显式报缺口。
        placeholder = Task(
            id="T01",
            stable_key="placeholder:no-work-unit",
            title=f"人工细化：{spec.doc_title}",
            description="规格中没有识别到可执行工作单元；请检查章节结构或补充输入契约。",
            workstream="核心实现",
            role="core-engineer",
            effort=1.0,
            priority="P1",
            acceptance=[],
            deliverable="实现与验证记录",
            source_refs=[],
            tags=["needs-review", "no-source"],
            estimate_low=0.8,
            estimate_high=1.8,
            input_contract=["输入规格未识别到可执行工作单元；不得开工，先补充章节/需求。"],
            output_contract=["交付物：实现与验证记录", "验收证据：待补充（输入未给出显式验收）"],
            planning_rationale="规格未识别到可执行工作单元，生成无来源占位任务供人工细化。",
            verification_method="",
            verification_statement="",
            verification_environment="",
            verification_commands=[],
            verification_probes=[],
            evidence_required=[],
        )
        return [placeholder], warnings + ["未识别到工作单元，已生成无来源占位任务；校验应阻断。"]

    warnings.extend(_link_dependencies(pairs))
    _fill_task_contracts(pairs)
    _uniquify_task_titles(pairs)
    _fill_task_risks(pairs)

    # 保持规格中的出现顺序；ID 在创建时已固定，便于回归对比和下游引用。
    tasks = [task for _, task in pairs]
    tasks.sort(key=lambda item: _task_id_key(item.id))
    problems = validate_tasks(tasks)
    warnings.extend(problems)
    return tasks, warnings
