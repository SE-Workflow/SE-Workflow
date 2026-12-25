"""计划治理层：规格就绪检查、计划审计与执行波次。

这一层借鉴的是“先检查再放行”的工业实践，而不是给任务生成器再加一套
不可解释的启发式：

- Spec Kit / BMAD 的 clarify + readiness gate：规格不完整时先把缺口显式化；
- 规格基线指纹：每次输出都绑定输入指纹，便于后续对比；
- Agent Orchestrator 的执行波次：把依赖图转成可并行派发的批次；
- SHADOW / CPM 的调度自检：对排期结果做一致性审计，而不是只相信渲染表。

治理层只增加可复核的检查结果，不改变任务分解的数量、工期和排期算法。
"""

from __future__ import annotations

import re
from collections import Counter
from fnmatch import fnmatchcase
from itertools import combinations

from .models import Task, topological_order


_STATUS_LABELS = {
    "pass": "通过",
    "warn": "需关注",
    "fail": "阻塞",
    "ready": "就绪",
    "conditional": "有条件就绪",
    "blocked": "未就绪",
}


def _check(
    check_id: str,
    category: str,
    status: str,
    detail: str,
    action: str = "",
    weight: float = 1.0,
) -> dict:
    return {
        "id": check_id,
        "category": category,
        "status": status,
        "label": _STATUS_LABELS.get(status, status),
        "detail": detail,
        "action": action if status != "pass" else "",
        "weight": weight,
    }


def _score(checks: list[dict]) -> float:
    total = sum(float(item.get("weight", 1.0)) for item in checks)
    earned = 0.0
    for item in checks:
        status = item.get("status")
        if status == "pass":
            earned += float(item.get("weight", 1.0))
        elif status == "warn":
            earned += float(item.get("weight", 1.0)) * 0.5
    return round(earned / total * 100, 1) if total else 0.0


def _status_from_checks(checks: list[dict], score: float) -> str:
    if any(item.get("status") == "fail" for item in checks) or score < 60:
        return "blocked"
    if any(item.get("status") == "warn" for item in checks) or score < 90:
        return "conditional"
    return "ready"


def _ambiguity_lines(raw: str) -> list[dict]:
    findings: list[dict] = []
    pattern = re.compile(r"\b(TBD|TBR|TODO)\b|待定|待补|待确认", re.IGNORECASE)
    assignment_placeholder = re.compile(
        r'^\s*["\']?[A-Za-z_][\w.-]*["\']?\s*[:=]\s*["\']?(?:TBD|TBR|TODO)["\']?\s*[,;]?\s*$',
        re.IGNORECASE,
    )
    in_fence = False
    for line_no, line in enumerate(raw.splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if not pattern.search(line):
            continue
        # 示例 payload 里的 "apiKey": TBD 是示例值，不是规格未决项；
        # 只忽略纯赋值占位，不忽略 "The API key is TBD." 这类正文。
        if assignment_placeholder.match(line):
            continue
        text = re.sub(r"\s+", " ", line).strip()
        findings.append({"line": line_no, "text": text[:220]})
    return findings


def audit_spec(doc, analysis) -> dict:
    """检查输入规格是否具备“可被确定性分解”的最低条件。

    返回结构化结果，供 ``tasks.md`` 的就绪门和 CLI 提示使用。它不会拒绝
    生成计划：有缺口时仍生成任务，但把缺口标成阻塞/需关注，交给评审关闭。
    """
    requirements = list(getattr(analysis, "requirements", []) or [])
    units = list(getattr(analysis, "units", []) or [])
    warnings = list(getattr(analysis, "warnings", []) or [])
    goals = list(getattr(analysis, "goals", []) or [])
    non_goals = list(getattr(analysis, "non_goals", []) or [])

    sections = list(getattr(doc, "sections", []) or [])
    has_design = any(getattr(unit, "kind", "") == "design" for unit in units)
    has_tests = any(getattr(unit, "kind", "") == "test" for unit in units)
    has_verification = any("verification" in getattr(unit, "tags", []) for unit in units)
    has_docs = any(getattr(unit, "kind", "") == "docs" for unit in units)
    has_release = any(getattr(unit, "kind", "") == "release" for unit in units)
    explicit = sum(1 for req in requirements if getattr(req, "explicit", False))
    verification_methods = sum(
        1 for req in requirements
        if getattr(req, "verification_method", "") or getattr(req, "verification_statement", "")
    )
    missing_sources = [
        getattr(unit, "title", getattr(unit, "key", "未命名工作单元"))
        for unit in units
        if not getattr(unit, "sources", []) or not any(
            getattr(source, "quote", "").strip() for source in getattr(unit, "sources", [])
        )
    ]
    missing_acceptance = [
        getattr(unit, "title", getattr(unit, "key", "未命名工作单元"))
        for unit in units
        if (
            getattr(unit, "kind", "") not in {"design", "docs", "release"}
            and getattr(unit, "requirement_ids", None)
            and "verification-gap" not in (getattr(unit, "tags", None) or [])
            and not getattr(unit, "acceptance", [])
        )
    ]
    ambiguities = _ambiguity_lines(getattr(doc, "raw", "") or "")
    id_gap_warnings = [item for item in warnings if "缺号" in item or "不连续" in item]
    metadata = dict(getattr(doc, "metadata", {}) or {})
    spec_version = str(
        metadata.get("version")
        or metadata.get("spec_version")
        or metadata.get("revision")
        or ""
    ).strip()
    verification_units = [
        unit for unit in units if getattr(unit, "kind", "") == "test"
    ]
    verification_with_evidence = [
        unit for unit in verification_units
        if getattr(unit, "verification_commands", [])
        or getattr(unit, "verification_probes", [])
    ]

    checks: list[dict] = [
        _check(
            "SPEC-01", "文档结构",
            "pass" if sections else "fail",
            f"识别到 {len(sections)} 个章节。" if sections else "没有识别到 Markdown 章节。",
            "按输入契约补充 # 标题与 ##/### 分节。" if not sections else "",
            weight=2.0,
        ),
        _check(
            "SPEC-02", "目标",
            "pass" if goals else "warn",
            f"识别到 {len(goals)} 条目标。" if goals else "未识别到 Goals/目标章节。",
            "补充 Goals/目标，说明本规格要解决的问题。" if not goals else "",
        ),
        _check(
            "SPEC-03", "边界",
            "pass" if non_goals else "warn",
            f"识别到 {len(non_goals)} 条非目标。" if non_goals else "未识别到 Non-Goals/非目标章节。",
            "补充 Non-Goals/非目标，防止范围蔓延。" if not non_goals else "",
        ),
        _check(
            "SPEC-04", "设计",
            "pass" if has_design else "warn",
            "识别到设计/实现工作单元。" if has_design else "未识别到设计/实现章节。",
            "补充 Design/Architecture/API 章节，或确认纯 SRS 派生设计可接受。"
            if not has_design else "",
            weight=2.0,
        ),
        _check(
            "SPEC-05", "需求",
            "pass" if requirements else "warn",
            f"识别到 {len(requirements)} 条需求。" if requirements else "未识别到需求条目。",
            "补充 Requirements/需求章节，或确认设计叙述中的约束已足够。" if not requirements else "",
            weight=2.0,
        ),
        _check(
            "SPEC-06", "需求 ID",
            "warn" if not requirements else "pass" if explicit == len(requirements) else "warn",
            (
                f"{explicit}/{len(requirements)} 条需求有显式 ID。"
                if requirements else "没有需求，无法建立 ID 级追溯；不能判定需求 ID 通过。"
            ),
            "为每条需求补稳定 ID（如 REQ-001、SRS-001），不要依赖自动编号。"
            if requirements and explicit < len(requirements)
            else "补充可追踪的 Requirements/需求条目；若输入确实没有需求，应在评审中明确接受无 ID 追溯的风险。"
            if not requirements else "",
            weight=1.5,
        ),
        _check(
            "SPEC-07", "验证契约",
            "pass" if requirements and verification_methods == len(requirements) else "warn",
            (
                f"{verification_methods}/{len(requirements)} 条需求带 Verification Method/Statement。"
                if requirements else "没有需求验证契约可供抽取。"
            ),
            "为每条需求补 Test/Demonstration/Inspection/Analysis 验证语句；"
            "没有验证语句的需求会在覆盖矩阵标为待补验证。"
            if not requirements or verification_methods < len(requirements) else "",
            weight=2.0,
        ),
        _check(
            "SPEC-08", "测试计划",
            "pass" if has_tests or has_verification else "warn",
            "识别到测试/验证章节或需求验证任务。" if has_tests or has_verification
            else "未识别到 Test Plan/Verification 章节。",
            "补充 Test Plan，至少覆盖 Unit/Integration/e2e 或对应的验证方法。"
            if not (has_tests or has_verification) else "",
            weight=1.5,
        ),
        _check(
            "SPEC-09", "交付文档",
            "pass" if has_docs else "warn",
            "识别到文档/监控/可观测性章节。" if has_docs else "未识别到 Documentation/Monitoring 章节。",
            "补充 Documentation/Monitoring/可观测性章节，或确认文档任务由发布流程承担。"
            if not has_docs else "",
        ),
        _check(
            "SPEC-10", "发布",
            "pass" if has_release else "warn",
            "识别到发布/毕业/回滚章节。" if has_release else "未识别到 Release/Rollout/Graduation 章节。",
            "补充 Release/Rollout/Graduation/回滚章节，或确认发布门由组织流程承担。"
            if not has_release else "",
        ),
        _check(
            "SPEC-11", "可追溯性",
            "pass" if units and not missing_sources else "fail",
            (
                f"{len(units)} 个工作单元都有章节/行号/原文摘录。"
                if units and not missing_sources else
                "以下工作单元缺少来源摘录：" + "、".join(missing_sources[:6])
            ),
            "为每个任务补源章节、行号和原文摘录，禁止无出处任务。" if missing_sources else "",
            weight=2.0,
        ),
        _check(
            "SPEC-12", "验收条件",
            "pass" if units and not missing_acceptance else "fail",
            (
                f"{len(units)} 个工作中，需求绑定单元均有验收条件。"
                if units and not missing_acceptance else
                "以下需求绑定工作单元缺少验收条件：" + "、".join(missing_acceptance[:6])
            ),
            "为每个需求绑定工作单元补可观察、可测试或可评审的验收条件。" if missing_acceptance else "",
            weight=1.5,
        ),
        _check(
            "SPEC-13", "歧义",
            "pass" if not ambiguities else "fail" if len(ambiguities) > 20 else "warn",
            (
                "未发现 TBD/TBR/TODO/待定/待补标记。"
                if not ambiguities else
                f"发现 {len(ambiguities)} 处待定/待补标记，首处位于第 {ambiguities[0]['line']} 行。"
            ),
            "把 TBD/TBR 转为带责任人和关闭条件的待办，不要把未决项直接变成实现任务。"
            if ambiguities else "",
        ),
        _check(
            "SPEC-14", "需求 ID 完整性",
            "pass" if not id_gap_warnings else "warn",
            "未发现需求 ID 缺号警告。" if not id_gap_warnings else id_gap_warnings[0],
            "对缺号做人工审计；若来自 PDF 转换，保留缺号，不要自动补号。" if id_gap_warnings else "",
        ),
        _check(
            "SPEC-15", "可分解性",
            "pass" if units else "fail",
            f"识别到 {len(units)} 个可分解工作单元。" if units else "没有识别到可分解工作单元。",
            "补充设计/需求/测试/发布内容，或检查章节标题是否符合输入契约。" if not units else "",
            weight=2.0,
        ),
        _check(
            "SPEC-16", "验证证据",
            "pass" if verification_units and len(verification_with_evidence) == len(verification_units)
            else "warn",
            (
                f"{len(verification_with_evidence)}/{len(verification_units)} 个测试/验证单元有可执行命令或具体探针。"
                if verification_units else
                "未识别到独立的测试/验证单元，无法确认真实探针。"
            ),
            "为验证任务补可执行命令、测试文件或基准探针；只有环境描述或验证语句时不得声称可执行。"
            if not verification_units or len(verification_with_evidence) < len(verification_units) else "",
            weight=1.0,
        ),
        _check(
            "SPEC-17", "版本谱系",
            "pass" if spec_version else "warn",
            f"输入版本：{spec_version}。" if spec_version
            else "输入规格未提供 version/spec_version/revision；将用 input_digest 作为变更基线。",
            "在规格 frontmatter 或元数据表补稳定版本号；没有版本时用内容指纹追踪变更。"
            if not spec_version else "",
            weight=0.75,
        ),
    ]

    score = _score(checks)
    status = _status_from_checks(checks, score)
    failed = [item for item in checks if item["status"] == "fail"]
    warnings_list = [item for item in checks if item["status"] == "warn"]
    summary = (
        f"{len(checks)} 项检查：{len(checks) - len(failed) - len(warnings_list)} 通过 / "
        f"{len(warnings_list)} 需关注 / {len(failed)} 阻塞；就绪分 {score:.1f}/100"
    )
    gate = {
        "id": "RG-1",
        "name": "规格就绪门（Ready Gate）",
        "status": status,
        "label": _STATUS_LABELS.get(status, status),
        "score": score,
        "summary": summary,
        "criteria": [
            "每个工作单元有来源、行号、原文摘录和可验证验收条件。",
            "需求有稳定 ID；需求表中的 Verification Method/Statement 可被抽取。",
            "TBD/TBR 有责任人、关闭条件和影响范围。",
            "设计、测试、文档、发布缺口在开工前有明确承担方式。",
        ],
        "note": "本门不阻止生成计划；阻塞项必须在设计评审/计划评审中关闭后才能进入实现阶段。",
    }
    return {
        "gate": gate,
        "status": status,
        "label": _STATUS_LABELS.get(status, status),
        "score": score,
        "summary": summary,
        "checks": checks,
        "blockers": [item["detail"] for item in failed],
        "actions": [item["action"] for item in failed + warnings_list if item.get("action")],
        "counts": {
            "pass": len(checks) - len(failed) - len(warnings_list),
            "warn": len(warnings_list),
            "fail": len(failed),
        },
        "ambiguities": ambiguities[:20],
        "requirement_counts": {
            "total": len(requirements),
            "explicit": explicit,
            "verification_contracts": verification_methods,
        },
    }


def _natural_task_key(value: str) -> tuple[str, int]:
    match = re.fullmatch(r"([A-Za-z]+)(\d+)", value)
    if match:
        return match.group(1), int(match.group(2))
    return value, 10**9


def _normalize_scope(path: str) -> str:
    path = str(path or "").strip().replace("\\", "/").rstrip("/")
    if path.startswith("./"):
        path = path[2:]
    return path


def paths_overlap(left: str, right: str) -> bool:
    """判断两个规格写域是否可能命中同一文件。

    支持精确路径、目录包含和末尾 ``*`` / ``**`` 通配。比较只在双方都
    有显式写域时进行；空写域不参与，避免把“未提供路径”误报成冲突。
    """
    a = _normalize_scope(left)
    b = _normalize_scope(right)
    if not a or not b:
        return False
    if a == b:
        return True
    for pattern, candidate in ((a, b), (b, a)):
        if pattern.endswith("/**"):
            prefix = pattern[:-3].rstrip("/")
            if candidate == prefix or candidate.startswith(prefix + "/"):
                return True
        if pattern.endswith("/*"):
            prefix = pattern[:-2].rstrip("/")
            if candidate == prefix or candidate.startswith(prefix + "/"):
                return True
    if fnmatchcase(a, b) or fnmatchcase(b, a):
        return True
    return b.startswith(a + "/") or a.startswith(b + "/")


def _scope_conflicts(items: list[Task]) -> list[dict]:
    conflicts: list[dict] = []
    for left, right in combinations(items, 2):
        if not (left.scope_known and right.scope_known):
            continue
        overlaps = sorted({
            f"{a} ↔ {b}"
            for a in left.scope_paths
            for b in right.scope_paths
            if paths_overlap(a, b)
        })
        if not overlaps:
            continue
        conflicts.append(
            {
                "tasks": [left.id, right.id],
                "paths": overlaps[:4],
                "recommendation": "serialize",
                "message": (
                    f"{left.id} 与 {right.id} 在同一波次且写域重叠；"
                    "本波次已标记为不可全并行，建议串行执行或缩窄写域。"
                ),
            }
        )
    return conflicts


def build_execution_waves(tasks: list[Task]) -> list[dict]:
    """把依赖图压成执行波次（wave）。

    同一波次的任务之间没有直接/间接依赖，可以在资源允许时并行派发。
    这不是把 Agent 容量当成无限：真正的开始时间仍由 ``orchestrate`` 的
    资源受限列表调度决定。波次用于执行交接、批量启动和并行评审。
    """
    if not tasks:
        return []
    topological_order(tasks)
    by_id = {task.id: task for task in tasks}
    wave_by_id: dict[str, int] = {}

    def wave_of(task_id: str) -> int:
        if task_id in wave_by_id:
            return wave_by_id[task_id]
        task = by_id[task_id]
        value = 0 if not task.depends_on else 1 + max(wave_of(dep) for dep in task.depends_on)
        wave_by_id[task_id] = value
        return value

    for task in tasks:
        wave_of(task.id)

    groups: dict[int, list[Task]] = {}
    for task in tasks:
        groups.setdefault(wave_by_id[task.id], []).append(task)

    waves: list[dict] = []
    for index, wave_no in enumerate(sorted(groups), start=1):
        items = sorted(groups[wave_no], key=lambda task: _natural_task_key(task.id))
        conflicts = _scope_conflicts(items)
        scope_known_tasks = [task.id for task in items if task.scope_known]
        scope_unknown_tasks = [task.id for task in items if not task.scope_known]
        # 写域未知不能按“低置信”放行并行：下游 Agent 可能修改同一路径而
        # 编排层无法检测。含未知写域的波次整体按串行波次执行；只有全部任务
        # 都有显式写域且无重叠时，才允许并行派发。
        parallelizable = len(items) > 1 and not conflicts and not scope_unknown_tasks
        serial_reason = ""
        if len(items) > 1 and conflicts:
            serial_reason = "检测到同波写域重叠，按串行执行。"
        elif len(items) > 1 and scope_unknown_tasks:
            serial_reason = (
                "存在未声明写域的任务，禁止与任何任务并行；按串行执行，"
                "开工前补齐 scope_paths 后才可重新评估并行。"
            )
        entry = (
            "规格就绪门 RG-1 通过；无前置依赖。"
            if index == 1 else
            "前一执行波次的任务完成，且相关任务级质量门通过。"
        )
        if serial_reason:
            entry += " " + serial_reason
        waves.append(
            {
                "id": f"W{index}",
                "wave": index,
                "tasks": [task.id for task in items],
                "task_count": len(items),
                "roles": sorted({task.role for task in items}),
                "effort": round(sum(task.effort for task in items), 2),
                "max_task_effort": round(max(task.effort for task in items), 2),
                "parallelizable": parallelizable,
                "scope_policy": "strict",
                "scope_known_tasks": scope_known_tasks,
                "scope_unknown_tasks": scope_unknown_tasks,
                "scope_conflicts": conflicts,
                "serial_reason": serial_reason,
                "entry_criteria": entry,
                "exit_criteria": "本波任务全部完成，交付物可被下一波次消费，任务级质量门留下证据。",
            }
        )
    return waves


def audit_plan(plan) -> dict:
    """对排期结果做工业级一致性审计。

    检查对象是“计划是否自洽”，不是“计划是否最优”。这样可以把
    资源受限列表调度/CPM 的假设、质量门覆盖、需求追溯和估算数学都变成可复核项。
    """
    tasks = list(getattr(plan, "tasks", []) or [])
    agents = list(getattr(plan, "agents", []) or [])
    assignments = list(getattr(plan, "assignments", []) or [])
    edges = list(getattr(plan, "edges", []) or [])
    gates = list(getattr(plan, "quality_gates", []) or [])
    critical_path = list(getattr(plan, "critical_path", []) or [])
    metrics = dict(getattr(plan, "metrics", {}) or {})
    context = dict(getattr(plan, "context", {}) or {})
    warnings = list(getattr(plan, "warnings", []) or [])
    task_ids = {task.id for task in tasks}
    assignment_map = {item.task_id: item for item in assignments}
    edge_set = {(edge.source, edge.target) for edge in edges}

    duplicate_assignments = [
        task_id for task_id, count in Counter(item.task_id for item in assignments).items()
        if count > 1
    ]
    missing_assignments = sorted(task_ids - set(assignment_map))
    unexpected_assignments = sorted(set(assignment_map) - task_ids)

    dependency_errors: list[str] = []
    for task in tasks:
        for dep in task.depends_on:
            if dep not in assignment_map or task.id not in assignment_map:
                dependency_errors.append(f"{task.id} 缺少依赖 {dep} 的排期")
            elif assignment_map[task.id].start + 1e-6 < assignment_map[dep].finish:
                dependency_errors.append(
                    f"{task.id} 开始于 {assignment_map[task.id].start:.2f}，"
                    f"早于 {dep} 完成 {assignment_map[dep].finish:.2f}"
                )

    overlap_errors: list[str] = []
    for agent in agents:
        items = sorted(
            (item for item in assignments if item.agent_id == agent.id),
            key=lambda item: (item.start, item.task_id),
        )
        for previous, current in zip(items, items[1:]):
            if current.start + 1e-6 < previous.finish:
                overlap_errors.append(
                    f"{agent.id}: {previous.task_id} 与 {current.task_id} 时间重叠"
                )

    critical_errors: list[str] = []
    if len(critical_path) > 1:
        for source, target in zip(critical_path, critical_path[1:]):
            if (source, target) not in edge_set:
                critical_errors.append(f"关键链边 {source}->{target} 不在依赖图中")
    if critical_path:
        expected = sum(
            assignment_map[task_id].duration
            for task_id in critical_path
            if task_id in assignment_map
        )
        if abs(expected - float(getattr(plan, "critical_length", 0.0))) > 1e-3:
            critical_errors.append(
                f"关键链长度 {expected:.2f} 与记录值 {getattr(plan, 'critical_length', 0.0):.2f} 不一致"
            )
    else:
        critical_errors.append("关键链为空")

    gate_covered = {task_id for gate in gates for task_id in gate.get("tasks", [])}
    gate_missing = sorted(task_ids - gate_covered)
    gate_criteria_missing = [
        str(gate.get("id", "未命名门")) for gate in gates if not gate.get("criteria")
    ]

    source_errors = [
        task.id for task in tasks
        if not task.source_refs or not any(ref.quote.strip() for ref in task.source_refs)
    ]
    acceptance_errors = [
        task.id
        for task in tasks
        if getattr(task, "phase", "") not in {"design", "delivery"}
        and getattr(task, "requirement_ids", None)
        and "verification-gap" not in (getattr(task, "tags", None) or [])
        and not task.acceptance
    ]

    estimate_errors: list[str] = []
    for task in tasks:
        low = task.estimate_low or task.effort
        high = task.estimate_high or task.effort
        if not (low <= task.effort <= high):
            estimate_errors.append(f"{task.id}: {low} <= {task.effort} <= {high} 不成立")
    total_effort = float(metrics.get("total_effort", sum(task.effort for task in tasks)))
    contingency = float(metrics.get("contingency_days", 0.0))
    if abs(contingency - round(total_effort * 0.15, 1)) > 1e-6:
        estimate_errors.append(
            f"管理储备 {contingency} 与总工作量 15% 不一致"
        )

    utilization = metrics.get("agent_utilization", {}) or {}
    utilization_errors = [
        f"{agent_id}={value}" for agent_id, value in utilization.items()
        if float(value) < -1e-9 or float(value) > 1.0 + 1e-9
    ]

    requirements = list(context.get("requirements", []) or [])
    impl_missing: list[str] = []
    verification_missing: list[str] = []
    if requirements:
        for req in requirements:
            req_id = str(req.get("id", ""))
            impl = [
                task for task in tasks
                if req_id in task.requirement_ids and (
                    "kind:requirement" in task.tags
                    or "req-derived:test" in task.tags
                    or "req-derived:docs" in task.tags
                )
            ]
            verification = [
                task for task in tasks
                if req_id in task.requirement_ids
                and (
                    ("kind:test" in task.tags and "verification" in task.tags)
                    or "req-derived:test" in task.tags
                )
                and "verification-gap" not in task.tags
            ]
            if not impl:
                impl_missing.append(req_id)
            if not verification:
                verification_missing.append(req_id)

    waves = build_execution_waves(tasks)
    wave_coverage = {task_id for wave in waves for task_id in wave.get("tasks", [])}
    wave_errors = sorted(task_ids - wave_coverage)
    wave_order_errors: list[str] = []
    wave_index = {task_id: wave["wave"] for wave in waves for task_id in wave.get("tasks", [])}
    for task in tasks:
        for dep in task.depends_on:
            if wave_index.get(dep, 0) >= wave_index.get(task.id, 0):
                wave_order_errors.append(f"{dep} 必须在 {task.id} 之前的波次")

    scope_conflicts = [
        conflict
        for wave in waves
        for conflict in wave.get("scope_conflicts", [])
    ]
    scope_known_tasks = [task.id for task in tasks if task.scope_known]
    scope_unknown_tasks = [task.id for task in tasks if not task.scope_known]
    scope_parallel_violations = [
        str(wave.get("id") or "?")
        for wave in waves
        if wave.get("parallelizable") and wave.get("scope_unknown_tasks")
    ]
    contract_missing = [
        task.id for task in tasks
        if not task.input_contract or not task.output_contract
    ]
    verification_all = [
        task for task in tasks
        if "kind:test" in task.tags
    ]
    verification_gap_tasks = [
        task for task in verification_all if "verification-gap" in task.tags
    ]
    verification_tasks = [
        task for task in verification_all if "verification-gap" not in task.tags
    ]
    verification_contract_missing = [
        task.id for task in verification_tasks
        if not task.verification_method or not task.verification_statement
    ]
    verification_command_missing = [
        task.id for task in verification_tasks
        if not task.verification_commands and not task.verification_probes
    ]
    verification_environment_missing = [
        task.id for task in verification_tasks
        if not task.verification_environment
    ]
    verification_problem_parts: list[str] = []
    if verification_contract_missing:
        verification_problem_parts.append(
            "缺方法/语句：" + "、".join(verification_contract_missing[:6])
        )
    if verification_command_missing:
        verification_problem_parts.append(
            "缺可执行命令/探针：" + "、".join(verification_command_missing[:6])
        )
    if verification_environment_missing:
        verification_problem_parts.append(
            "缺环境：" + "、".join(verification_environment_missing[:6])
        )
    verification_problem_detail = "；".join(verification_problem_parts)
    verification_with_evidence = [
        task for task in verification_tasks
        if task.verification_commands or task.verification_probes
    ]
    verification_without_evidence = [
        task for task in verification_tasks
        if not task.verification_commands and not task.verification_probes
    ]
    # 发布门禁不能只看“有没有验证任务”，还必须先有需求级验收契约。
    # 否则人工塞入一个 pytest 任务就会把 0 验收计划标成 ready。
    def _requirement_acceptance_texts(req: dict) -> list[str]:
        values = req.get("acceptance") or []
        if not isinstance(values, list):
            return []
        result: list[str] = []
        for item in values:
            text = (
                str(item.get("text") or "").strip()
                if isinstance(item, dict)
                else str(item or "").strip()
            )
            if text:
                result.append(text)
        return result

    acceptance_entries = [
        (str(req.get("id") or ""), text)
        for req in requirements
        for text in _requirement_acceptance_texts(req)
    ]
    acceptance_total = len(acceptance_entries)
    requirements_without_acceptance = [
        str(req.get("id") or "")
        for req in requirements
        if not _requirement_acceptance_texts(req)
    ]
    acceptance_tasks_missing: list[str] = []
    for req in requirements:
        req_id = str(req.get("id") or "")
        if not req_id or not _requirement_acceptance_texts(req):
            continue
        direct_verifiers = [
            task for task in verification_tasks
            if req_id in (task.requirement_ids or [])
        ]
        if not direct_verifiers or not any(
            task.acceptance for task in direct_verifiers
        ):
            acceptance_tasks_missing.append(req_id)
    if not requirements:
        release_status = "undetermined"
        release_label = "不可判定：输入没有显式需求"
        release_blockers = ["无需求，无法判定发布基线；不得据此宣称可发布。"]
    elif acceptance_total == 0:
        release_status = "blocked"
        release_label = "不可作为发布基线：没有需求级验收"
        release_blockers = [
            "输入没有需求级验收（Acceptance/验收条件）；验证任务不能代替验收契约。"
        ]
    elif requirements_without_acceptance:
        release_status = "blocked"
        release_label = "不可作为发布基线：需求验收不完整"
        release_blockers = [
            "缺验收的需求：" + "、".join(requirements_without_acceptance[:8])
        ]
    elif acceptance_tasks_missing:
        release_status = "blocked"
        release_label = "不可作为发布基线：验收未绑定验证任务"
        release_blockers = [
            "以下需求的验收没有落到直接验证任务："
            + "、".join(acceptance_tasks_missing[:8])
        ]
    elif impl_missing or verification_missing:
        release_status = "blocked"
        release_label = "不可作为发布基线：存在需求覆盖缺口"
        release_blockers = [
            "缺实现任务的需求：" + "、".join(impl_missing[:8]) if impl_missing else "",
            "缺直接验证任务的需求：" + "、".join(verification_missing[:8]) if verification_missing else "",
        ]
        release_blockers = [item for item in release_blockers if item]
    elif verification_tasks and not verification_with_evidence:
        release_status = "blocked"
        release_label = "不可作为发布基线：没有可执行验证证据"
        release_blockers = ["全部验证任务都缺可执行命令/探针，不能把验证计划当作验证证据。"]
    elif verification_without_evidence:
        release_status = "conditional"
        release_label = "有条件：部分验证任务缺可执行命令/探针"
        release_blockers = [
            "缺可执行命令/探针的验证任务：" + "、".join(task.id for task in verification_without_evidence[:8])
        ]
    else:
        release_status = "ready"
        release_label = "可作为发布基线的验证计划"
        release_blockers = []
    release_baseline = {
        "status": release_status,
        "label": release_label,
        "blockers": release_blockers,
        "requirements_total": len(requirements),
        "acceptance_total": acceptance_total,
        "requirements_without_acceptance": requirements_without_acceptance,
        "acceptance_tasks_missing": acceptance_tasks_missing,
        "verification_tasks": len(verification_tasks),
        "verification_tasks_with_evidence": len(verification_with_evidence),
    }

    checks = [
        _check(
            "PLAN-01", "任务分配",
            "pass" if assignments and not missing_assignments and not unexpected_assignments and not duplicate_assignments
            else "fail",
            (
                f"{len(tasks)} 个任务各分配一次。" if assignments and not missing_assignments
                and not unexpected_assignments and not duplicate_assignments else
                f"缺失 {len(missing_assignments)} 个、重复 {len(duplicate_assignments)} 个、多余 {len(unexpected_assignments)} 个任务分配。"
            ),
            "修复 Agent 分配覆盖，不能有未排期任务。" if missing_assignments or duplicate_assignments or unexpected_assignments else "",
            weight=2.0,
        ),
        _check(
            "PLAN-02", "依赖满足",
            "pass" if not dependency_errors else "fail",
            "所有后继任务都在前置任务完成后开始。" if not dependency_errors else "；".join(dependency_errors[:3]),
            "修正排期起点或依赖边；不得用提前开工掩盖依赖。" if dependency_errors else "",
            weight=2.0,
        ),
        _check(
            "PLAN-03", "资源互斥",
            "pass" if not overlap_errors else "fail",
            "同一 Agent 的任务时间不重叠。" if not overlap_errors else "；".join(overlap_errors[:3]),
            "增加同角色容量或调整任务顺序。" if overlap_errors else "",
            weight=2.0,
        ),
        _check(
            "PLAN-04", "完工时间",
            "pass" if assignments and abs(float(getattr(plan, "makespan", 0.0)) - max(item.finish for item in assignments)) < 1e-3
            else "fail",
            f"makespan={getattr(plan, 'makespan', 0.0):.2f} 与最晚任务完成时间一致。"
            if assignments else "没有排期结果。",
            "重新计算 makespan，不能用估算总工作量替代。" if not assignments else "",
            weight=1.5,
        ),
        _check(
            "PLAN-05", "关键链",
            "pass" if not critical_errors else "fail",
            "关键链是真实依赖边，长度与任务工期一致。" if not critical_errors else "；".join(critical_errors[:3]),
            "修复关键链计算或依赖图。" if critical_errors else "",
            weight=2.0,
        ),
        _check(
            "PLAN-06", "质量门覆盖",
            "pass" if gates and not gate_missing and not gate_criteria_missing else "fail",
            "所有任务都被阶段门覆盖，且每道门有通过标准。" if gates and not gate_missing and not gate_criteria_missing
            else f"未覆盖任务：{'、'.join(gate_missing) or '无'}；缺标准门：{'、'.join(gate_criteria_missing) or '无'}。",
            "补齐阶段门覆盖与通过标准。" if gate_missing or gate_criteria_missing or not gates else "",
            weight=1.5,
        ),
        _check(
            "PLAN-07", "任务追溯",
            "pass" if tasks and not source_errors else "fail",
            "每个任务都有规格出处与原文摘录。" if tasks and not source_errors else "缺来源任务：" + "、".join(source_errors[:6]),
            "补齐来源摘录，禁止手工创建无出处任务。" if source_errors else "",
            weight=2.0,
        ),
        _check(
            "PLAN-08", "任务验收",
            "pass" if tasks and not acceptance_errors else "fail",
            "每个需求绑定任务都有可复核的验收条件。" if tasks and not acceptance_errors else "缺验收任务：" + "、".join(acceptance_errors[:6]),
            "补齐验收条件或评审证据。" if acceptance_errors else "",
            weight=1.5,
        ),
        _check(
            "PLAN-09", "需求实现覆盖",
            "warn" if not requirements else "pass" if not impl_missing else "fail",
            "所有显式需求都有实现任务。" if requirements and not impl_missing
            else "没有需求，无法判定实现覆盖；不得把无需求计划当作已覆盖。"
            if not requirements
            else "缺实现任务的需求：" + "、".join(impl_missing[:8]),
            "为未覆盖需求补实现任务，或明确将其标为非目标；无需求输入应在评审中登记风险。"
            if not requirements or impl_missing else "",
            weight=2.0,
        ),
        _check(
            "PLAN-10", "需求验证覆盖",
            "warn" if not requirements else "pass" if not verification_missing else "warn",
            "所有显式需求都有直接验证任务。" if requirements and not verification_missing
            else "没有需求，无法判定验证覆盖；不得把无需求计划当作已验证。"
            if not requirements
            else "缺直接验证任务的需求：" + "、".join(verification_missing[:8]),
            "在测试计划评审中把候选测试绑定到需求 ID；不要用候选关系替代正式验证证据。"
            if requirements and verification_missing
            else "补充需求与验证契约；若输入确实没有需求，应在评审中明确接受验证不可判定的风险。"
            if not requirements else "",
            weight=2.0,
        ),
        _check(
            "PLAN-11", "估算数学",
            "pass" if not estimate_errors else "fail",
            "区间包含点估算，管理储备等于总工作量 15%。" if not estimate_errors else "；".join(estimate_errors[:3]),
            "修正估算区间或管理储备。" if estimate_errors else "",
            weight=1.5,
        ),
        _check(
            "PLAN-12", "资源利用率",
            "pass" if not utilization_errors else "fail",
            "Agent 利用率均在 0–100% 范围内。" if not utilization_errors else "；".join(utilization_errors[:3]),
            "检查 Agent 容量与任务工期。" if utilization_errors else "",
        ),
        _check(
            "PLAN-13", "执行波次",
            "pass" if not wave_errors and not wave_order_errors else "fail",
            f"生成 {len(waves)} 个执行波次，覆盖全部任务且满足依赖顺序。" if not wave_errors and not wave_order_errors
            else f"波次缺任务：{'、'.join(wave_errors) or '无'}；顺序错误：{'、'.join(wave_order_errors[:3]) or '无'}。",
            "修复依赖图或波次计算。" if wave_errors or wave_order_errors else "",
            weight=1.5,
        ),
        _check(
            "PLAN-14", "警告治理",
            "pass" if not warnings else "warn",
            "没有未处理的结构/排期警告。" if not warnings else f"仍有 {len(warnings)} 条结构/排期警告待评审。",
            "逐条确认警告是否接受、修订规格或调整计划。" if warnings else "",
        ),
        _check(
            "PLAN-15", "写域互斥",
            "pass" if scope_known_tasks and not scope_conflicts else "warn",
            (
                f"{len(scope_known_tasks)}/{len(tasks)} 个任务有显式写域；"
                f"检测到 {len(scope_conflicts)} 处同波写域重叠，相关波次已标记为不可全并行。"
                + (
                    " 首处：" + scope_conflicts[0]["message"]
                    if scope_conflicts else ""
                )
                if scope_known_tasks else
                "规格没有提供可识别的文件/目录路径，写域互斥无法验证。"
            ),
            (
                "检查 scope_conflicts；按推荐串行执行，或在规格中缩窄写域。"
                if scope_conflicts else
                "若项目有代码仓库，补充任务级允许修改路径；否则在计划评审中人工确认写域。"
            )
            if scope_known_tasks or tasks else "",
            weight=1.5,
        ),
        _check(
            "PLAN-15A", "写域安全并行",
            "pass" if not scope_parallel_violations else "fail",
            (
                "没有“写域未确认却允许并行”的波次。"
                if not scope_parallel_violations else
                "以下波次无显式写域却标记为可并行："
                + "、".join(scope_parallel_violations)
            ),
            "写域未确认的任务必须串行，或先补齐 scope_paths。"
            if scope_parallel_violations else "",
            weight=1.5,
        ),
        _check(
            "PLAN-16", "任务契约",
            "pass" if tasks and not contract_missing else "fail",
            "每个任务都有输入契约和输出契约。" if tasks and not contract_missing
            else "缺输入/输出契约的任务：" + "、".join(contract_missing[:8]),
            "补齐任务级输入、输出和验收证据；不得只写标题就让执行者猜边界。"
            if contract_missing else "",
            weight=1.25,
        ),
        _check(
            "PLAN-17", "验证证据",
            "pass" if verification_tasks and not verification_contract_missing
            and not verification_command_missing and not verification_environment_missing
            else "warn" if not verification_contract_missing else "fail",
            (
                f"{len(verification_tasks)} 个验证任务有方法、语句、环境/命令和证据要求。"
                if verification_tasks and not verification_contract_missing
                and not verification_command_missing and not verification_environment_missing else
                f"只有 {len(verification_gap_tasks)} 个验证缺口任务，没有可执行验证任务；"
                "补齐验证契约前不能把缺口任务当作验证证据。"
                if not verification_tasks and verification_gap_tasks else
                "没有独立的验证任务；不能把实现完成当作验证证据。"
                if not verification_all else
                "验证契约不完整：" + verification_problem_detail
            ),
            (
                "补齐验证方法、语句、环境和可执行命令；没有真实探针时标记为阻塞，禁止用代码审阅代替验证。"
                if verification_all else
                "为需求补验证任务和可执行证据。"
            ),
            weight=1.5,
        ),
    ]

    score = _score(checks)
    status = _status_from_checks(checks, score)
    failed = [item for item in checks if item["status"] == "fail"]
    warned = [item for item in checks if item["status"] == "warn"]
    summary = (
        f"{len(checks)} 项审计：{len(checks) - len(failed) - len(warned)} 通过 / "
        f"{len(warned)} 需关注 / {len(failed)} 阻塞；审计分 {score:.1f}/100"
    )
    gate = {
        "id": "QG-A",
        "name": "计划一致性审计门（Plan Audit Gate）",
        "status": status,
        "label": _STATUS_LABELS.get(status, status),
        "score": score,
        "summary": summary,
        "criteria": [
            "全部任务有且仅有一次 Agent 分配，且依赖、资源互斥和 makespan 自洽。",
            "关键链由真实依赖边组成，长度与任务工期一致。",
            "质量门覆盖全部任务；每个任务有来源、验收和质量门。",
            "需求实现/验证覆盖缺口和结构警告均已显式登记。",
            "发布基线只在需求有实现/验证映射且验证任务带可执行证据时成立。",
        ],
        "note": "阻塞项存在时不得把排期作为承诺基线；需关注项必须在计划评审中处理。",
        "release_baseline": release_baseline,
    }
    return {
        "gate": gate,
        "status": status,
        "label": _STATUS_LABELS.get(status, status),
        "score": score,
        "summary": summary,
        "checks": checks,
        "blockers": [item["detail"] for item in failed],
        "actions": [item["action"] for item in failed + warned if item.get("action")],
        "release_baseline": release_baseline,
        "counts": {
            "pass": len(checks) - len(failed) - len(warned),
            "warn": len(warned),
            "fail": len(failed),
        },
        "waves": waves,
        "coverage": {
            "requirements_total": len(requirements),
            "implementation_missing": impl_missing,
            "verification_missing": verification_missing,
            "tasks_without_source": source_errors,
            "tasks_without_acceptance": acceptance_errors,
            "tasks_without_contract": contract_missing,
            "scope_known_tasks": scope_known_tasks,
            "scope_unknown_tasks": scope_unknown_tasks,
            "scope_parallel_violations": scope_parallel_violations,
            "scope_conflicts": scope_conflicts,
            "verification_contract_missing": verification_contract_missing,
            "verification_command_missing": verification_command_missing,
            "verification_environment_missing": verification_environment_missing,
        },
    }
