"""M5 服务入口：设计规格 → 任务分解文档 + 任务编排文档。"""

from __future__ import annotations

import hashlib
import logging
import re
import time
from dataclasses import replace
from typing import Any, cast
from uuid import uuid4

from .contracts import HandoffContext, RequirementFact, TaskPlanBundle
from .handoff import build_context, compose_spec
from .taskplan import apply_context_scopes, build_task_plan

LOGGER = logging.getLogger("se_workflow.m5")

try:  # 核心库缺失时给出可诊断的错误，而不是导入期崩溃
    from spec2plan.analysis import (
        extract_verification_commands,
        extract_verification_probes,
    )
    from spec2plan.pipeline import (
        GenerationOptions,
        generate_plan,
        validate_verification_plan,
    )
    from spec2plan.render import render_outputs
except ImportError as exc:  # pragma: no cover - 安装损坏时的兜底
    _IMPORT_ERROR: Exception | None = exc
    GenerationOptions = None  # type: ignore[assignment]
    generate_plan = None  # type: ignore[assignment]
    validate_verification_plan = None  # type: ignore[assignment]
    render_outputs = None  # type: ignore[assignment]
    extract_verification_commands = None  # type: ignore[assignment]
    extract_verification_probes = None  # type: ignore[assignment]
else:
    _IMPORT_ERROR = None

GenerationOptions: Any = cast(Any, GenerationOptions)
generate_plan: Any = cast(Any, generate_plan)
validate_verification_plan: Any = cast(Any, validate_verification_plan)
render_outputs: Any = cast(Any, render_outputs)
extract_verification_commands: Any = cast(Any, extract_verification_commands)
extract_verification_probes: Any = cast(Any, extract_verification_probes)


def available() -> bool:
    return _IMPORT_ERROR is None


def _prepare_options(options: Any, *, project_name: str = "") -> Any:
    """校验人工契约，并在没有验证计划时由验收契约派生验证任务。

    验收契约和验证计划是同一份人工输入的两个投影：验收契约定义“完成
    标准”，验证计划定义“怎么执行”。如果用户只给了验收契约，仍然要生成
    真实验证任务（含命令/探针），否则验收无法绑定到直接验证任务。
    """
    from .acceptance_contract import (
        to_verification_plan,
        validate_acceptance_contract,
    )

    options = options or GenerationOptions(project=project_name)
    if not isinstance(options, GenerationOptions):
        raise TypeError("options 必须是 GenerationOptions")
    contract = getattr(options, "acceptance_contract", None)
    if contract:
        try:
            normalized = validate_acceptance_contract(contract)
        except ValueError as exc:
            raise ValueError(f"验收契约无效：{exc}") from exc
        updates: dict[str, Any] = {"acceptance_contract": normalized}
        derived_plan = to_verification_plan(normalized)
        existing_plan = getattr(options, "verification_plan", None)
        if isinstance(existing_plan, dict) and existing_plan:
            rows = existing_plan.get("requirements", existing_plan)
            if isinstance(rows, dict):
                merged_rows = dict(rows)
                for req_id, row in derived_plan["requirements"].items():
                    merged_rows.setdefault(req_id, row)
                updates["verification_plan"] = {
                    "source": existing_plan.get("source") or derived_plan["source"],
                    "requirements": merged_rows,
                }
            else:
                updates["verification_plan"] = existing_plan
        else:
            updates["verification_plan"] = derived_plan
        if not getattr(options, "verification_plan_label", ""):
            updates["verification_plan_label"] = (
                getattr(options, "acceptance_contract_label", "")
                or "人工验收契约"
            )
        options = replace(options, **updates)
    if getattr(options, "verification_plan", None):
        try:
            options = replace(
                options,
                verification_plan=validate_verification_plan(
                    options.verification_plan
                ),
            )
        except ValueError as exc:
            raise ValueError(f"验证计划无效：{exc}") from exc
    return options


def _require() -> None:
    if _IMPORT_ERROR is not None:
        raise RuntimeError(
            "Spec2Plan 核心库不可用（缺少 beautifulsoup4 或包未随仓库分发）："
            f"{_IMPORT_ERROR}"
        )


def _verification_map(generated: Any, context: HandoffContext) -> dict[str, Any]:
    """把模块 1 的验收用例绑定到 M5 生成的验证任务。

    只绑定已经存在的验证任务；没有验证任务的需求保持缺口状态，绝不新建
    一个“看起来已验证”的任务。验收用例里显式给出的命令/探针原样保留；
    没有显式命令时只生成人工取证要求，不把验收文本伪造成可执行命令。
    """
    acceptance = context.acceptance_index()
    candidates: dict[str, list[str]] = {}
    for task in generated.plan.tasks:
        if task.phase != "verification" or "verification-gap" in (task.tags or []):
            continue
        for requirement_id in task.requirement_ids:
            candidates.setdefault(requirement_id, []).append(task.id)
    rows: dict[str, dict[str, Any]] = {}
    for requirement in context.requirements:
        requirement_id = requirement.requirement_id
        task_ids = candidates.get(requirement_id) or []
        items = acceptance.get(requirement_id) or []
        if not task_ids or not items:
            continue
        primary = _primary_verification_task(
            [task for task in generated.plan.tasks if task.id in set(task_ids)],
            requirement,
        )
        commands: list[str] = []
        probes: list[str] = []
        methods: list[str] = []
        environments: list[str] = []
        evidence: list[str] = []
        statement_parts: list[str] = []
        for item in items:
            text = str(item.get("text") or "").strip()
            acceptance_id = str(item.get("id") or "").strip() or "AC"
            if text:
                statement_parts.append(text)
            for command in item.get("commands") or []:
                value = str(command).strip()
                if value and value not in commands:
                    commands.append(value)
            for probe in item.get("probes") or []:
                value = str(probe).strip()
                if value and value not in probes:
                    probes.append(value)
            # 兼容模块 1 把命令/探针写在验收文本里的情况；只接受真正的
            # 命令或具体测试文件/用例，普通自然语言不会变成验证证据。
            if extract_verification_commands is not None:
                for command in extract_verification_commands(text):
                    if command not in commands:
                        commands.append(command)
            if extract_verification_probes is not None:
                for probe in extract_verification_probes(text):
                    if probe not in probes:
                        probes.append(probe)
            method = str(item.get("method") or "").strip()
            if method:
                methods.append(method)
            environment = str(item.get("environment") or "").strip()
            if environment:
                environments.append(environment)
            evidence.append(
                f"{acceptance_id}：按验收语句执行并记录环境/版本、输入、"
                "预期/实际结果与证据链接。"
            )
        if commands or probes:
            evidence.append(
                "执行命令/探针并把原始输出归档；只登记命令而未执行不算通过。"
            )
        else:
            evidence.append(
                "没有显式命令/探针：由未参与实现的评审人按同一环境手工复验，"
                "记录可复核步骤与证据。"
            )
        rows[requirement_id] = {
            "task_ids": [primary],
            "method": methods[0] if methods else "Test",
            "statement": "；".join(statement_parts),
            "environment": (
                environments[0]
                if environments
                else "按验收语句在目标环境执行，并记录输入、实际结果与证据位置。"
            ),
            "commands": commands,
            "probes": probes,
            "evidence": evidence,
        }
    return {"requirements": rows} if rows else {}


def _scope_map(context: HandoffContext) -> dict[str, list[str]]:
    """需求 → 设计模块声明的写作用域；只使用结构化字段，不猜路径。"""
    modules = {module.design_id: module for module in context.design_modules}
    result: dict[str, list[str]] = {}
    for requirement in context.requirements:
        paths = [
            str(path).strip()
            for path in requirement.scope_paths or []
            if str(path).strip()
        ]
        for design_id in context.traceability.get(requirement.requirement_id, []):
            module = modules.get(str(design_id))
            if module is None:
                continue
            for path in module.scope_paths or []:
                value = str(path).strip()
                if value and value not in paths:
                    paths.append(value)
        if paths:
            result[requirement.requirement_id] = list(dict.fromkeys(paths))[:32]
    return result


def _primary_verification_task(tasks: list[Any], requirement: Any) -> str:
    """从同一需求的验证任务中选一个主任务，优先文本可对应的任务。"""
    text = " ".join(
        [
            str(getattr(requirement, "name", "") or ""),
            str(getattr(requirement, "description", "") or ""),
            str(getattr(requirement, "acceptance_text", lambda: "")() or ""),
        ]
    ).lower()
    best: tuple[int, str] | None = None
    for task in tasks:
        haystack = " ".join(
            [
                str(getattr(task, "title", "") or ""),
                str(getattr(task, "description", "") or ""),
                str(getattr(task, "verification_statement", "") or ""),
                " ".join(str(value) for value in getattr(task, "acceptance", []) or []),
            ]
        ).lower()
        score = 1 if text and text in haystack else sum(
            1 for token in text.split() if len(token) >= 2 and token in haystack
        )
        candidate = (score, str(getattr(task, "id", "")))
        if best is None or candidate[0] > best[0] or (
            candidate[0] == best[0] and candidate[1] < best[1]
        ):
            best = candidate
    return best[1] if best else str(getattr(tasks[0], "id", ""))


def _plan_id(value: str | None) -> str:
    text = str(value or "").strip()
    return text if len(text) == 32 and all(ch in "0123456789abcdef" for ch in text) else uuid4().hex


def generate_from_handoff(
    *,
    handoff: dict[str, Any] | None,
    spec: dict[str, Any] | None,
    project_name: str = "",
    run_id: str = "",
    plan_id: str | None = None,
    options: Any = None,
) -> TaskPlanBundle:
    """模块 1 设计交接 → TaskPlan（含两份 Markdown 文档）。"""
    _require()
    options = _prepare_options(options, project_name=project_name)
    context = build_context(
        handoff=handoff, spec=spec, project_name=project_name, run_id=run_id
    )
    document = compose_spec(context)
    return _generate(
        document,
        context=context,
        source_name=context.source_file or f"SDD-{max(1, context.design_version):03d}.md",
        plan_id=plan_id,
        options=options,
        use_acceptance_map=True,
    )


def generate_from_spec(
    spec_text: str,
    *,
    project_name: str = "",
    source_name: str = "spec.md",
    plan_id: str | None = None,
    options: Any = None,
) -> TaskPlanBundle:
    """任意设计规格 / 需求规格正文 → TaskPlan。

    需求从解析结果反推（没有模块 1 的结构化输入时），验收只使用规格里
    明确写出的验证语句，不补造。

    现实中的设计规格经常没有 ``FR-001`` 这类编号，或者验收句很短，直接
    交给解析器会退化成一条“人工细化”占位任务。此时改用 M5 自己的规格
    编排器：把带规范词的条目提升为 ``REQ-###``，再走与模块 1 相同的
    生成管线，保证“随便给一份规格”也能得到可追溯的任务分解。
    """
    _require()
    text = str(spec_text or "")
    if not text.strip():
        raise ValueError("设计规格正文为空。")
    options = _prepare_options(options, project_name=project_name)
    from .sdd_input import parse_module1_sdd

    module1 = parse_module1_sdd(
        text, project_name=project_name, source_name=source_name
    )
    if module1 is not None:
        # 模块 1 的 SDD 只给了需求 ID 和模块级验收；还原成结构化交接再生成，
        # 避免把 DES-### 或“关联需求”当成需求条目、把验收丢掉。
        bundle = generate_from_handoff(
            handoff=module1.handoff,
            spec=module1.spec,
            project_name=project_name or module1.project_name,
            plan_id=plan_id,
            options=options,
        )
        bundle.warnings = list(bundle.warnings) + module1.warnings
        return bundle
    try:
        generated = generate_plan(text, source_name=source_name, options=options)
    except ValueError as exc:
        if "任务描述过短" not in str(exc):
            raise
        return _fallback_from_text(
            text,
            project_name=project_name,
            source_name=source_name,
            plan_id=plan_id,
            options=options,
            reason=str(exc),
        )
    if _degenerate(generated) or not list(generated.analysis.requirements):
        return _fallback_from_text(
            text,
            project_name=project_name,
            source_name=source_name,
            plan_id=plan_id,
            options=options,
            reason="规格没有可识别的需求条目",
        )
    context = _context_from_analysis(
        generated,
        project_name=project_name or generated.plan.project,
        spec_text=text,
    )
    # 这条主路径此前漏了来源重锚定：解析器内部会把章节标题/表格写成来源，
    # 但 TaskPlan 必须回到用户输入的原始正文；否则审计会把“自证”当原文。
    _replace_task_sources_from_original(generated.plan, text)
    _apply_acceptance_contract(
        generated, context, getattr(options, "acceptance_contract", None)
    )
    has_explicit_acceptance = bool(
        _acceptance_texts(_strip_html_comments(text))
        or _acceptance_section_entries(_strip_html_comments(text))
    )
    if has_explicit_acceptance and not any(
        item.acceptance for item in context.requirements
    ):
        # 不能因为“显式验收暂时无法归属”就整体 fallback 重解析：
        # 那会丢掉需求 ID、来源和任务标题，甚至把验收全部清零。
        # 保留已解析计划，把验收归属缺口显式报告给调用方。
        bundle = _finish(generated, context, plan_id=plan_id)
        bundle.warnings.append(
            "输入含显式验收，但无法安全归属到具体需求；已保留原需求与任务，"
            "请在输入中为验收小节增加需求 ID/标题，或使用逐需求验收契约。"
        )
        return bundle
    return _finish(generated, context, plan_id=plan_id)


def _degenerate(generated: Any) -> bool:
    tasks = list(generated.plan.tasks)
    return len(tasks) <= 1 and all("人工细化" in task.title for task in tasks)


_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_BULLET = re.compile(r"^\s*[-*+]\s+(.+?)\s*$")
_NORMATIVE = re.compile(
    r"必须|不得|禁止|应当|应能|需要|要求|支持|保证|must|shall|should|required",
    re.IGNORECASE,
)
# 这些章节是发布/评审模板或背景材料，不是当前交付需求。兜底解析没有
# 章节分类器可用，必须用通用标题语义排除，避免把“发布签核清单”
# 或“毕业标准模板”变成 REQ-001。
_NON_REQUIREMENT_SECTION_MARKERS = (
    "release signoff",
    "release checklist",
    "graduation criteria",
    "implementation history",
    "production readiness review",
    "test plan",
    "testing strategy",
    "alternatives",
    "drawbacks",
    "future work",
    "motivation",
    "summary",
    "basic example",
    "detailed design",
    "adoption strategy",
    "how we teach this",
    "unresolved questions",
    "open questions",
    "questions",
    "decisions",
    "decision log",
    "todos",
    "todo",
    "prior art",
    "rationale",
    "non-goals",
    "risks and mitigations",
    "升级 / 降级",
    "版本偏差",
    "背景",
    "动机",
    "概要",
    "未解决问题",
    "备选方案",
)
_ACCEPTANCE_LINE = re.compile(
    r"(?im)(?:^|[；;。.])\s*(?:[-*+]\s*)?"
    r"(?:验收(?:标准|条件|要求)?|acceptance(?:\s+(?:criteria|requirements))?)\s*[:：]\s*"
    r"(?P<text>.+?)"
    r"(?=(?:[；;。.]\s*(?:[-*+]\s*)?"
    r"(?:验收(?:标准|条件|要求)?|acceptance(?:\s+(?:criteria|requirements))?)\s*[:：])|$)"
)


def _acceptance_texts(text: str) -> list[str]:
    """提取规格里显式写出的验收条目，保持行序并去重。"""
    result: list[str] = []
    for match in _ACCEPTANCE_LINE.finditer(str(text or "")):
        value = match.group("text").strip().strip("-*+ ")
        if value and value not in result:
            result.append(value)
    return result


def _acceptance_key_matches(key: str, requirement_id: str, name: str) -> bool:
    """判断验收子标题/条目是否明确指向某个需求。"""
    text = " ".join(str(key or "").split())
    if not text:
        return False
    clean_name = " ".join(str(name or "").split())
    clean_id = str(requirement_id or "").strip()
    token = re.split(r"[\s:：|·,，、-]+", text, maxsplit=1)[0].strip()
    return bool(
        (clean_id and token == clean_id)
        or (clean_id and clean_id in text)
        or (clean_name and (clean_name in text or text in clean_name))
    )


def _requirement_matches_key(key: str, requirement: RequirementFact) -> bool:
    return _acceptance_key_matches(key, requirement.requirement_id, requirement.name)


def _acceptance_section_entries(text: str) -> list[tuple[str, str]]:
    """提取独立验收小节的 (子标题, 条目) 对。

    没有子标题时键为空，表示“章节级验收”；调用方只能在唯一需求时
    将其绑定到该需求，不能把同一段验收复制给同一章节下的所有需求。
    """
    result: list[tuple[str, str]] = []
    in_section = False
    section_level = 0
    subgroup = ""
    for raw in str(text or "").splitlines():
        heading = _HEADING.match(raw)
        if heading:
            level = len(heading.group(1))
            title = heading.group(2).strip()
            is_section = bool(
                re.match(
                    r"^(?:验收(?:标准|条件|要求)?|acceptance(?:\s+(?:criteria|requirements))?)\s*$",
                    title,
                    re.IGNORECASE,
                )
            )
            if is_section:
                in_section = True
                section_level = level
                subgroup = ""
            elif in_section:
                # 更深的三级/四级标题是验收小节内的需求/模块归属；
                # 同级或更高级标题表示验收小节结束，不能继续吞正文。
                if level > section_level:
                    subgroup = title
                else:
                    in_section = False
                    subgroup = ""
            continue
        if not in_section:
            continue
        bullet = _BULLET.match(raw)
        value = (bullet.group(1) if bullet else raw).strip()
        if not value or value.startswith("|") or _HEADING.match(value):
            continue
        result.append((subgroup, value))
    return result


def _acceptance_section_texts(text: str) -> list[str]:
    """兼容旧调用：返回验收小节的文本列表（不含子标题归属）。"""
    return list(dict.fromkeys(value for _, value in _acceptance_section_entries(text)))


_ACCEPTANCE_SECTION_TITLE = re.compile(
    r"^(?:验收(?:标准|条件|要求)?|acceptance(?:\s+(?:criteria|requirements))?)\s*$",
    re.IGNORECASE,
)


def _inline_acceptance_bindings(
    analysis_requirements: list[Any], text: str
) -> dict[int, list[str]]:
    """把需求后紧跟的“验收：/Acceptance:”行绑定到具体需求。

    通用规格最常见的写法是：

        - 系统必须支持登录。
        验收：正确密码可以登录。

    归属规则：
    - 单需求章节：验收只可能属于该需求，直接绑定；
    - 多需求章节且验收条数与需求数相等：按出现顺序一一绑定；
    - 其余情况无法安全判断归属就留缺口，绝不复制给所有需求；
    - 显式 ``## 验收`` 小节由 ``_acceptance_section_entries`` 负责，这里跳过。
    """
    lines = str(text or "").splitlines()
    section_path = ""
    heading_stack: list[tuple[int, str]] = []
    active_acceptance_level = 0
    section_values: dict[str, list[str]] = {}

    for raw in lines:
        heading = _HEADING.match(raw)
        if heading:
            level = len(heading.group(1))
            title = heading.group(2).strip()
            while heading_stack and heading_stack[-1][0] >= level:
                heading_stack.pop()
            heading_stack.append((level, title))
            section_path = " / ".join(item[1] for item in heading_stack)
            if _ACCEPTANCE_SECTION_TITLE.match(title):
                active_acceptance_level = level
            elif active_acceptance_level and level <= active_acceptance_level:
                active_acceptance_level = 0
            continue
        if active_acceptance_level:
            continue
        values = _acceptance_texts(raw)
        if not values:
            continue
        section_values.setdefault(section_path, []).extend(values)

    result: dict[int, list[str]] = {}
    for path, values in section_values.items():
        candidates = [
            (index, requirement)
            for index, requirement in enumerate(analysis_requirements)
            if str(getattr(requirement, "section", "") or "") == path
        ]
        if not candidates:
            continue
        unique_values = list(dict.fromkeys(values))
        if len(candidates) == 1:
            result[candidates[0][0]] = unique_values
            continue
        if len(unique_values) != len(candidates):
            continue
        # 解析器已经把验收并进需求原文时，不能重复按顺序绑定。
        if any(getattr(item, "acceptance", None) for _, item in candidates):
            continue
        result.update(
            {
                index: [value]
                for (index, _), value in zip(candidates, unique_values)
            }
        )
    return result


def _is_non_requirement_heading(title: str) -> bool:
    normalized = " ".join(str(title or "").lower().split())
    return any(marker in normalized for marker in _NON_REQUIREMENT_SECTION_MARKERS)


_QUESTION_START = re.compile(
    r"^(?:should|is|are|do|does|can|could|would|will|why|how|what|when|where|who|"
    r"whether|decide|consider|open question|tbd|tbr|option|pros|cons|alternative|"
    r"approach|example|note)\b",
    re.IGNORECASE,
)


def _is_question_or_decision(statement: str) -> bool:
    """开放问题/待定决策不是可验收需求；保留正文，但不升格为 REQ。"""
    text = " ".join(str(statement or "").strip().split())
    if not text:
        return False
    if text.endswith(("?", "？")):
        return True
    return bool(_QUESTION_START.match(text))


def _logical_lines(text: str) -> list[str]:
    """把硬换行的正文重新拼成逻辑行，避免一条需求被拆成半句。

    工业规格常按 80 列硬换行：``are required to remain unchanged`` 单独
    成行时，逐行解析会生成“从句子中间开始”的伪需求。标题、列表、表格和
    代码块保持原样；只有普通段落和列表续行做软拼接。
    """
    result: list[str] = []
    buffer = ""
    in_fence = False

    def flush() -> None:
        nonlocal buffer
        if buffer:
            result.append(buffer)
            buffer = ""

    for raw in str(text or "").splitlines():
        stripped = raw.strip()
        if stripped.startswith("```"):
            flush()
            result.append(raw)
            in_fence = not in_fence
            continue
        if in_fence:
            result.append(raw)
            continue
        if not stripped:
            flush()
            result.append("")
            continue
        if _HEADING.match(raw):
            flush()
            result.append(raw)
            continue
        is_list_item = bool(re.match(r"^[ \t]*(?:[-*+]|\d+[.)])\s+", raw))
        if stripped.startswith("|") or is_list_item:
            flush()
            result.append(raw)
            continue
        # 列表项的缩进续行：Markdown 允许续行不写项目符号；接到上一条，
        # 不把半句升级成独立需求。
        if (
            raw[:1].isspace()
            and result
            and re.match(r"^[ \t]*(?:[-*+]|\d+[.)])\s+", result[-1])
        ):
            result[-1] = result[-1].rstrip() + " " + stripped
            continue
        buffer = f"{buffer} {stripped}".strip() if buffer else stripped
    flush()
    return result


def _fallback_from_text(
    text: str,
    *,
    project_name: str,
    source_name: str,
    plan_id: str | None,
    options: Any,
    reason: str,
) -> TaskPlanBundle:
    """没有需求编号时的通用兜底：规范条目 → REQ 条目 → 规格编排。"""
    section = ""
    acceptance_section = False
    acceptance_section_level = 0
    skip_section_level = 0
    section_level = 0
    requirements: list[RequirementFact] = []
    current_requirement: RequirementFact | None = None
    seen: set[str] = set()
    pending_acceptance: dict[str, list[str]] = {}
    parse_text = _strip_html_comments(text)
    for raw in _logical_lines(parse_text):
        heading = _HEADING.match(raw)
        if heading:
            section = heading.group(2).strip()
            section_level = len(heading.group(1))
            if skip_section_level and section_level <= skip_section_level:
                skip_section_level = 0
            if not skip_section_level and _is_non_requirement_heading(section):
                skip_section_level = section_level
            is_acceptance = bool(
                re.match(
                    r"^(?:验收(?:标准|条件|要求)?|acceptance(?:\s+(?:criteria|requirements))?)\s*$",
                    section,
                    re.IGNORECASE,
                )
            )
            if is_acceptance:
                acceptance_section = True
                acceptance_section_level = section_level
            elif acceptance_section and section_level > acceptance_section_level:
                # 验收小节内部的三级标题只是归属子标题，不能结束验收小节。
                pass
            else:
                acceptance_section = False
            current_requirement = None
            continue
        if skip_section_level or acceptance_section:
            continue

        acceptance_texts = _acceptance_texts(raw)
        # 先从行内移除验收片段，避免“验收：必须……”被误当成新需求。
        requirement_line = _ACCEPTANCE_LINE.sub("", raw).strip()
        bullet = _BULLET.match(requirement_line)
        statement = bullet.group(1).strip() if bullet else ""
        if (
            not statement
            and requirement_line
            and not requirement_line.startswith(("#", "|", "```"))
            and _NORMATIVE.search(requirement_line)
            and len(requirement_line) >= 6
        ):
            # 没有项目符号的规范句也是需求；不能因为规格写成普通段落
            # 就退化成“没有可识别需求”。
            statement = requirement_line
        created: RequirementFact | None = None
        if (
            statement
            and _NORMATIVE.search(statement)
            and len(statement) >= 6
            and not _is_question_or_decision(statement)
        ):
            if statement not in seen:
                seen.add(statement)
                requirement_id = f"REQ-{len(requirements) + 1:03d}"
                first_sentence = re.split(r"(?<=[.!?。！？])\s*", statement, maxsplit=1)[0]
                created = RequirementFact(
                    requirement_id=requirement_id,
                    name=_requirement_label(first_sentence.strip() or statement),
                    description=statement,
                    module=section or "",
                    priority="P1",
                    acceptance=[],
                )
                requirements.append(created)
                current_requirement = created

        target = created or current_requirement
        if acceptance_texts and target is not None:
            for value in acceptance_texts:
                target.acceptance.append(
                    {
                        "id": f"AC-{target.requirement_id}-{len(target.acceptance) + 1:02d}",
                        "text": value,
                    }
                )
        elif acceptance_texts:
            pending_acceptance.setdefault(section or "正文", []).extend(acceptance_texts)

    if pending_acceptance:
        # 验收写在需求后面的独立小节时，只绑定到同章节中唯一缺少验收的需求；
        # 同章节多个需求时无法判断归属，显式留缺口而不是复制给所有需求。
        for section_name, values in pending_acceptance.items():
            targets = [
                requirement
                for requirement in requirements
                if not requirement.acceptance
                and (requirement.module or "正文") == section_name
            ]
            if len(targets) != 1:
                continue
            target = targets[0]
            for value in values:
                target.acceptance.append(
                    {
                        "id": f"AC-{target.requirement_id}-{len(target.acceptance) + 1:02d}",
                        "text": value,
                    }
                )
    section_entries = _acceptance_section_entries(parse_text)
    if section_entries:
        # 章节级验收只有在唯一需求时才能安全绑定；有多个需求时必须由
        # 子标题或条目中的需求 ID/名称明确归属，不能把同一段话复制给所有需求。
        unique = [requirement for requirement in requirements if not requirement.acceptance]
        if len(requirements) == 1 and not any(key for key, _ in section_entries):
            target = unique[0] if unique else requirements[0]
            for _, value in section_entries:
                target.acceptance.append(
                    {
                        "id": f"AC-{target.requirement_id}-{len(target.acceptance) + 1:02d}",
                        "text": value,
                    }
                )
        else:
            for key, value in section_entries:
                if not key:
                    continue
                targets = [
                    requirement
                    for requirement in unique
                    if _requirement_matches_key(key, requirement)
                ]
                for target in targets:
                    target.acceptance.append(
                        {
                            "id": f"AC-{target.requirement_id}-{len(target.acceptance) + 1:02d}",
                            "text": value,
                        }
                    )
    if not requirements:
        # 连规范词都没有时，只能从“标题像需求、正文本身是规范句”的章节
        # 兜底；Summary/Motivation/Detailed design/Alternatives 等模板
        # 或背景标题不是需求，不能把标题直接变成 REQ。
        for name, body in _sections(text).items():
            if len(body) < 12 or _is_non_requirement_heading(name):
                continue
            if not _NORMATIVE.search(body):
                continue
            requirements.append(
                RequirementFact(
                    requirement_id=f"REQ-{len(requirements) + 1:03d}",
                    name=_requirement_label(name),
                    description=f"{name}：{body}",
                    module=name,
                    priority="P1",
                    acceptance=[
                        {
                            "id": f"AC-REQ-{len(requirements) + 1:03d}-{index + 1:02d}",
                            "text": value,
                        }
                        for index, value in enumerate(_acceptance_texts(body))
                    ],
                )
            )
    if not requirements:
        # 不要为了“看起来有需求”而把 Summary/Motivation 等标题补成 REQ。
        # 空需求输入仍返回显式不可执行计划，由校验和发布门禁阻断。
        context = HandoffContext(
            project_name=project_name or source_name,
            design_version=1,
            requirement_version=1,
            requirements=[],
            design_sections={},
            design_content=text,
            design_derived=True,
            source_status="unknown",
            source_file=source_name,
            source_encoding="utf-8",
            source_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
        )
        empty_document = f"# {context.project_name} 设计规格\n\n输入未包含可识别的规范需求。\n"
        bundle = _generate(
            empty_document,
            context=context,
            source_name=f"REQ-{source_name}",
            plan_id=plan_id,
            options=options or GenerationOptions(project=context.project_name),
            use_acceptance_map=True,
        )
        bundle.warnings.append(
            "输入没有可识别的规范需求；已保留空需求计划并显式阻断，不能作为交付基线。"
        )
        return bundle
    context = HandoffContext(
        project_name=project_name or source_name,
        design_version=1,
        requirement_version=1,
        requirements=requirements,
        design_sections={},
        design_content=text,
        design_derived=True,
        source_status="unknown",
        source_file=source_name,
        source_encoding="utf-8",
        source_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
    )
    document = compose_spec(context)
    project_options = options or GenerationOptions(project=context.project_name)
    if not getattr(project_options, "project", ""):
        try:
            from dataclasses import replace

            project_options = replace(project_options, project=context.project_name)
        except (TypeError, ValueError):
            project_options = GenerationOptions(project=context.project_name)
    bundle = _generate(
        document,
        context=context,
        source_name=f"REQ-{source_name}",
        plan_id=plan_id,
        options=project_options,
        use_acceptance_map=True,
    )
    bundle.warnings.append(f"输入规格缺少标准需求编号，已按规范条目重建需求（{reason}）。")
    return bundle


def _requirement_label(text: str) -> str:
    """需求标题是给人看的标签，不是原文摘录。

    原文从句子中间开始（硬换行、代码片段、技术标识符）时，直接当标题会
    让需求看起来像半句话。加“需求：”前缀既保留原文，又明确这是标签。
    """
    value = " ".join(str(text or "").strip().split())
    if not value:
        return ""
    first = re.split(r"(?<=[.!?。！？])\s*", value, maxsplit=1)[0].strip() or value
    if first[:1].islower():
        return f"需求：{first}"
    return first


def _strip_html_comments(text: str) -> str:
    """移除模板说明注释；注释里的 must/should 不是规格需求。"""
    return re.sub(r"<!--.*?-->", "", str(text or ""), flags=re.DOTALL)


def _sections(text: str) -> dict[str, str]:
    text = _strip_html_comments(text)
    sections: dict[str, list[str]] = {}
    current = ""
    for raw in text.splitlines():
        heading = _HEADING.match(raw)
        if heading:
            current = heading.group(2).strip()
            sections.setdefault(current, [])
            continue
        if current and raw.strip() and not raw.strip().startswith("|"):
            sections[current].append(raw.strip())
    return {name: " ".join(body).strip() for name, body in sections.items()}


def _context_from_analysis(
    generated: Any, *, project_name: str, spec_text: str = ""
) -> HandoffContext:
    section_entries = _acceptance_section_entries(_strip_html_comments(spec_text))
    analysis_requirements = list(generated.analysis.requirements)
    inline_acceptance = _inline_acceptance_bindings(analysis_requirements, spec_text)
    requirements: list[RequirementFact] = []
    for index, requirement in enumerate(analysis_requirements, start=1):
        requirement_id = str(requirement.id or f"REQ-{index:03d}")
        text = str(requirement.text or "").strip()
        name = _requirement_label(text.split("：", 1)[0].split("。", 1)[0].strip())
        acceptance = []
        acceptance_texts = list(
            dict.fromkeys(
                list(inline_acceptance.get(index - 1, []))
                + list(getattr(requirement, "acceptance", None) or [])
            )
        )
        if not acceptance_texts:
            acceptance_texts = _acceptance_texts(
                str(getattr(requirement, "raw_text", "") or text)
            )
        for text_item in acceptance_texts:
            acceptance.append(
                {
                    "id": f"AC-{requirement_id}-{len(acceptance) + 1:02d}",
                    "text": text_item,
                }
            )
        if not acceptance and section_entries:
            # 只有唯一需求且小节没有子标题时，才按章节级验收绑定；
            # 多需求时必须由子标题或条目中的需求 ID/名称明确归属。
            keyed = any(key for key, _ in section_entries)
            if len(analysis_requirements) == 1 and not keyed:
                values = [value for _, value in section_entries]
            else:
                values = [
                    value
                    for key, value in section_entries
                    if key
                    and _acceptance_key_matches(key, requirement_id, name)
                ]
            acceptance.extend(
                {
                    "id": f"AC-{requirement_id}-{offset + 1:02d}",
                    "text": text_item,
                }
                for offset, text_item in enumerate(dict.fromkeys(values))
            )
        verification_statement = str(
            getattr(requirement, "verification_statement", "") or ""
        ).strip()
        verification_method = str(
            getattr(requirement, "verification_method", "") or ""
        ).strip()
        # 只有“验收/Acceptance”才是需求验收；Test/Inspection 等验证语句
        # 是验证契约，不能拿来冒充验收条件，否则 acceptance_total 会被虚增。
        if (
            verification_statement
            and verification_method.lower() in {"验收", "acceptance"}
            and not acceptance
        ):
            target = next(
                (
                    item
                    for item in acceptance
                    if str(item.get("text") or "").strip() == verification_statement
                ),
                None,
            )
            if target is None:
                target = {
                    "id": f"AC-{requirement_id}-{len(acceptance) + 1:02d}",
                    "text": verification_statement,
                }
                acceptance.append(target)
            target.setdefault("method", verification_method)
            for field_name, attribute in (
                ("environment", "verification_environment"),
                ("commands", "verification_commands"),
                ("probes", "verification_probes"),
            ):
                value = getattr(requirement, attribute, None)
                if value and not target.get(field_name):
                    target[field_name] = value
        requirements.append(
            RequirementFact(
                requirement_id=requirement_id,
                name=name or requirement_id,
                description=text,
                module="",
                priority="P1",
                acceptance=acceptance,
            )
        )
    # 同名需求在 TaskPlan 里无法区分，不能靠“ID 不同”掩盖；给重复标题
    # 加需求 ID 后缀，保持可读且可核对。
    seen_names: dict[str, str] = {}
    for item in requirements:
        name = str(item.name or "").strip()
        if not name:
            item.name = item.requirement_id
            continue
        if name in seen_names:
            item.name = f"{name}（{item.requirement_id}）"
        else:
            seen_names[name] = item.requirement_id
    return HandoffContext(
        project_name=project_name,
        design_version=1,
        requirement_version=1,
        requirements=requirements,
        design_sections={},
        design_content=spec_text,
        design_derived=True,
        source_status="unknown",
        source_file=str(getattr(generated, "source_name", "") or ""),
        source_encoding=str(getattr(generated, "source_encoding", "") or "utf-8"),
        source_sha256=str(getattr(generated, "source_sha256", "") or ""),
    )


def _heading_fallback_source(
    task: Any,
    heading_at: list[tuple[int, str, list[str]]],
) -> tuple[int, str, list[str]] | None:
    """为无法逐字重锚定的任务寻找真实章节标题来源。

    ``heading_at`` 只包含原始设计规格中真实存在的 Markdown 标题；返回的
    quote 一定是原文标题，不把模块 compose 出来的设计表当原文。调用方会
    把该引用标记为 derived，审计可识别为“章节级派生来源”。
    """
    if not heading_at:
        return None
    refs = list(getattr(task, "source_refs", []) or [])
    for ref in refs:
        section = re.sub(r"\s+", " ", str(getattr(ref, "section", "") or "")).strip()
        path = [
            re.sub(r"\s+", " ", str(item or "")).strip()
            for item in (getattr(ref, "heading_path", []) or [])
        ]
        if not section and not path:
            continue
        for heading_line, heading_title, heading_path in heading_at:
            if section == heading_title or section in heading_path:
                return heading_line, heading_title, heading_path
            if path and heading_title in path:
                return heading_line, heading_title, heading_path
    # 有些输入（尤其模块 1 handoff）的 ref.line 仍来自原始正文；用最近
    # 的上文标题做保守重锚，超过 120 行则不猜。
    for ref in refs:
        try:
            line = int(getattr(ref, "line", 0) or 0)
        except (TypeError, ValueError):
            line = 0
        if line <= 0:
            continue
        nearest = None
        for heading_line, heading_title, heading_path in heading_at:
            if heading_line <= line:
                nearest = (heading_line, heading_title, heading_path)
            else:
                break
        if nearest and line - nearest[0] <= 120:
            return nearest
    phrases = []
    for value in (
        getattr(task, "title", ""),
        getattr(task, "description", ""),
        " ".join(getattr(task, "requirement_ids", []) or []),
    ):
        for part in re.split(r"[：:|｜\n。；;—\-]", str(value or "")):
            token = part.strip()
            if len(token) >= 4 and not token.startswith(("设计规格第", "派生交付")):
                phrases.append(token)
    original_norm_headings = [(h[0], h[1], h[2], re.sub(r"\s+", " ", h[1])) for h in heading_at]
    for phrase in sorted(set(phrases), key=len, reverse=True):
        phrase_norm = re.sub(r"\s+", " ", phrase)
        for heading_line, heading_title, heading_path, title_norm in original_norm_headings:
            if phrase_norm in title_norm or title_norm in phrase_norm:
                return heading_line, heading_title, heading_path
    return None


def _replace_task_sources_from_original(plan: Any, original: str) -> None:
    """把模块 1 的合成表格来源改回原始设计规格的真实行。

    模块 1 交接会重新 compose 出设计表/需求表；若直接把这些表当“规格原文”，
    校验只能自证，审计会出现虚假追溯。这里用原始 ``design_content`` 的真实
    行重新锚定来源，找不到时保留空/派生来源，让校验显式报缺口。
    """
    if not original.strip():
        return
    raw_lines = original.splitlines()
    heading_at: list[tuple[int, str, list[str]]] = []
    path: list[str] = []
    for index, raw in enumerate(raw_lines, start=1):
        heading = re.match(r"^(#{1,6})\s+(.+?)\s*$", raw)
        if heading:
            level = len(heading.group(1))
            title = heading.group(2).strip()
            path = path[: level - 1]
            while len(path) < level - 1:
                path.append("")
            path.append(title)
            heading_at.append((index, title, list(path)))
            continue
        # reStructuredText / Python PEP 的章节标题：标题行 + 下一行等长
        # 的 === / --- / ~~~ 装饰线。设计规格不只有 Markdown。
        if index < len(raw_lines) and raw.strip():
            underline = raw_lines[index].strip()
            if (
                re.fullmatch(r"[=\-~^`:#*+]{3,}", underline)
                and len(underline) >= len(raw.strip())
            ):
                heading_at.append((index, raw.strip(), [raw.strip()]))
    for task in getattr(plan, "tasks", []) or []:
        refs = list(getattr(task, "source_refs", []) or [])
        if refs and all(getattr(ref, "derived", False) for ref in refs):
            # 派生任务的 ref 也必须落到原始规格的真实标题/首行；否则
            # “派生说明”会被当成原文，审计仍会出现虚假出处。
            original_norm = re.sub(r"\s+", " ", original).strip()
            first_real: tuple[int, str, list[str]] | None = None
            if heading_at:
                first_real = heading_at[0]
            else:
                for index, raw in enumerate(raw_lines, start=1):
                    if raw.strip():
                        title = raw.strip()
                        first_real = (index, title, [title])
                        break
            if first_real:
                heading_line, heading_title, heading_path = first_real
                # 极少数纯文本 RFC 没有 Markdown 标题；不能把文档名
                # 伪装成第 1 行原文，必要时退到真实首行。
                if heading_title.strip() and heading_title.strip() not in original_norm:
                    first_real = None
                    for index, raw in enumerate(raw_lines, start=1):
                        if raw.strip():
                            title = raw.strip()
                            first_real = (index, title, [title])
                            break
            if first_real:
                heading_line, heading_title, heading_path = first_real
                try:
                    from spec2plan.models import SourceRef

                    task.source_refs = [
                        SourceRef(
                            section=heading_title,
                            heading_path=list(heading_path),
                            line=heading_line,
                            quote=heading_title,
                            derived=True,
                        )
                    ]
                except Exception:
                    task.source_refs = []
            else:
                task.source_refs = []
            continue
        phrases: list[str] = []
        for value in (
            getattr(task, "title", ""),
            getattr(task, "description", ""),
            " ".join(getattr(task, "requirement_ids", []) or []),
        ):
            for part in re.split(r"[：:|｜\n。；;—\-]", str(value or "")):
                token = part.strip()
                if len(token) >= 4 and not token.startswith(("设计规格第", "派生交付")):
                    phrases.append(token)
        replacement = None
        # 需求 ID 优先，避免被“设计概要/模块划分”等通用标题吸走。
        requirement_ids = list(getattr(task, "requirement_ids", []) or [])
        for req_id in requirement_ids:
            for index, raw in enumerate(raw_lines, start=1):
                if req_id in raw and raw.strip():
                    replacement = (index, raw.strip())
                    break
            if replacement:
                break
        if replacement is None:
            for phrase in sorted(set(phrases), key=len, reverse=True):
                for index, raw in enumerate(raw_lines, start=1):
                    if phrase in raw and raw.strip():
                        replacement = (index, raw.strip())
                        break
                if replacement:
                    break
        if not replacement:
            heading = _heading_fallback_source(task, heading_at)
            if heading:
                heading_line, heading_title, heading_path = heading
                try:
                    from spec2plan.models import SourceRef

                    task.source_refs = [
                        SourceRef(
                            section=heading_title,
                            heading_path=list(heading_path),
                            line=heading_line,
                            quote=heading_title,
                            derived=True,
                        )
                    ]
                    tags = list(getattr(task, "tags", []) or [])
                    if "source-heading-fallback" not in tags:
                        tags.append("source-heading-fallback")
                    task.tags = tags
                    continue
                except Exception:
                    pass
            # 原始正文里找不到对应行时，不能把模块自己 compose 出来的
            # 设计表/需求表继续当成“规格原文”。清空来源并显式标记缺口，
            # 让校验和审计报告阻断，而不是制造虚假追溯。
            original_norm = re.sub(r"\s+", " ", original).strip()
            bad_refs = []
            for ref in refs:
                if getattr(ref, "derived", False):
                    continue
                quote = re.sub(r"\s+", " ", str(getattr(ref, "quote", "") or "")).strip()
                section = re.sub(r"\s+", " ", str(getattr(ref, "section", "") or "")).strip()
                if quote and quote in original_norm:
                    continue
                bad_refs.append(ref)
            if bad_refs:
                task.source_refs = [
                    ref for ref in refs if getattr(ref, "derived", False)
                ]
                tags = list(getattr(task, "tags", []) or [])
                for tag in ("needs-review", "no-source"):
                    if tag not in tags:
                        tags.append(tag)
                task.tags = tags
            continue
        index, quote = replacement
        if quote.lstrip().startswith("#"):
            quote = quote.lstrip().lstrip("#").strip()
        section, section_path = "", []
        for heading_line, heading_title, heading_path in heading_at:
            if heading_line <= index:
                section, section_path = heading_title, heading_path
            else:
                break
        try:
            from spec2plan.models import SourceRef

            task.source_refs = [
                SourceRef(
                    section=section or "原始设计规格",
                    heading_path=section_path or [section or "原始设计规格"],
                    line=index,
                    quote=quote,
                )
            ]
        except Exception:
            # 来源重锚定是增强步骤；失败时不要伪造，保留原 refs 让校验报错。
            continue


def _apply_acceptance_contract(
    generated: Any, context: HandoffContext, contract: Any
) -> dict[str, Any] | None:
    """把人工验收契约写入需求并补到已生成任务的验收/验证字段。

    只在调用方显式提供契约时执行；没有契约就保持原有的“显式验收或空”
    语义。未知需求 ID 由 ``merge_into_requirements`` 直接报错，不能静默
    丢掉用户写的验收。
    """
    from .acceptance_contract import merge_into_requirements, validate_acceptance_contract

    if not contract:
        return None
    normalized = validate_acceptance_contract(contract)
    stats = merge_into_requirements(context.requirements, normalized)
    metadata = dict(context.source_metadata or {})
    metadata["acceptance_contract"] = {
        "source": stats["source"],
        "version": stats["version"],
        "digest": stats["digest"],
        "entries": stats["entries"],
        "requirements": list(stats["requirements"]),
    }
    context.source_metadata = metadata

    entries_by_req = normalized["requirements"]
    texts_by_req = {
        req_id: [
            str(entry.get("text") or "").strip()
            for entry in entries
            if str(entry.get("text") or "").strip()
        ]
        for req_id, entries in entries_by_req.items()
    }
    tasks = list(getattr(generated.plan, "tasks", []) or [])
    for task in tasks:
        requirement_ids = [
            str(item).strip()
            for item in (getattr(task, "requirement_ids", []) or [])
            if str(item).strip()
        ]
        if not requirement_ids:
            continue
        # 设计/交付任务不承接需求级验收；验收只绑到实现和验证单元，
        # 避免把需求验收复制到支持性任务上虚增覆盖。
        if str(getattr(task, "phase", "")) not in {"implementation", "verification"}:
            continue
        texts: list[str] = []
        commands: list[str] = []
        probes: list[str] = []
        statements: list[str] = []
        for req_id in requirement_ids:
            for entry in entries_by_req.get(req_id, []):
                text = str(entry.get("text") or "").strip()
                if text and text not in texts:
                    texts.append(text)
                statements.append(text)
                for command in entry.get("commands") or []:
                    if command not in commands:
                        commands.append(command)
                for probe in entry.get("probes") or []:
                    if probe not in probes:
                        probes.append(probe)
        if not texts:
            continue
        if not getattr(task, "verification_gap", False) and "verification-gap" not in (
            getattr(task, "tags", []) or []
        ):
            current = list(getattr(task, "acceptance", []) or [])
            for text in texts:
                if text not in current:
                    current.append(text)
            task.acceptance = current
        if str(getattr(task, "phase", "")) == "verification":
            if not getattr(task, "verification_statement", ""):
                task.verification_statement = "；".join(statements)
            if not getattr(task, "verification_commands", None) and commands:
                task.verification_commands = commands[:6]
            if not getattr(task, "verification_probes", None) and probes:
                task.verification_probes = probes[:8]

    # 审计和就绪度在 generate_plan 内已经按“没有契约”算过一次；这里把
    # 人工契约同步到分析工作单元、计划上下文并重算。否则会出现
    # validation_result 显示 1/1 验收，而 release_baseline 仍写着 0 的
    # 自相矛盾读数。
    analysis = getattr(generated, "analysis", None)
    plan = generated.plan
    plan_context = dict(getattr(plan, "context", {}) or {})
    context_requirements = list(plan_context.get("requirements", []) or [])
    for row in context_requirements:
        if not isinstance(row, dict):
            continue
        req_id = str(row.get("id") or "").strip()
        texts = texts_by_req.get(req_id) or []
        if not texts:
            continue
        existing = list(row.get("acceptance") or [])
        for text in texts:
            if not any(
                (str(item.get("text") or "").strip() if isinstance(item, dict) else str(item or "").strip())
                == text
                for item in existing
            ):
                existing.append(text)
        row["acceptance"] = existing
    plan_context["requirements"] = context_requirements
    plan_context["source_metadata"] = metadata
    plan.context = plan_context

    if analysis is not None:
        for requirement in list(getattr(analysis, "requirements", []) or []):
            req_id = str(getattr(requirement, "id", "") or "").strip()
            texts = texts_by_req.get(req_id) or []
            if not texts:
                continue
            existing = list(getattr(requirement, "acceptance", []) or [])
            for text in texts:
                if text not in existing:
                    existing.append(text)
            requirement.acceptance = existing
        for unit in list(getattr(analysis, "units", []) or []):
            unit_req_ids = {
                str(item).strip()
                for item in (getattr(unit, "requirement_ids", []) or [])
                if str(item).strip()
            }
            texts = [
                text
                for req_id in unit_req_ids
                for text in texts_by_req.get(req_id, [])
            ]
            if not texts:
                continue
            existing = list(getattr(unit, "acceptance", []) or [])
            for text in texts:
                if text not in existing:
                    existing.append(text)
            unit.acceptance = existing

        from types import SimpleNamespace

        from spec2plan.governance import audit_plan, audit_spec

        doc_stub = SimpleNamespace(
            sections=list(getattr(analysis, "section_summary", []) or []),
            raw=str(getattr(context, "design_content", "") or ""),
            metadata={},
        )
        analysis.readiness = audit_spec(doc_stub, analysis)
        plan.readiness = dict(analysis.readiness or {})
        plan.context["readiness"] = plan.readiness
        plan.metrics["readiness_status"] = plan.readiness.get("status", "")
        plan.metrics["readiness_score"] = plan.readiness.get("score", 0)
        plan.audit = audit_plan(plan)
        plan.metrics["audit_status"] = plan.audit.get("status", "")
        plan.metrics["audit_score"] = plan.audit.get("score", 0)
    return stats


def _generate(
    document: str,
    *,
    context: HandoffContext,
    source_name: str,
    plan_id: str | None,
    options: Any,
    use_acceptance_map: bool,
) -> TaskPlanBundle:
    options = _prepare_options(options, project_name=context.project_name)
    if not isinstance(options, GenerationOptions):
        raise TypeError("options 必须是 GenerationOptions")
    scope_map = _scope_map(context)
    if scope_map:
        # 设计交接里声明的模块写域必须进入排期，否则任务会被当成写域未知
        # 而全局串行，且执行者拿不到真实文件边界。
        options = replace(options, scope_map=scope_map)
    started = time.monotonic()
    LOGGER.info(
        "m5.generate.start project=%s source=%s bytes=%d",
        context.project_name or "-",
        source_name,
        len(document.encode("utf-8")),
    )
    first = generate_plan(document, source_name=source_name, options=options)
    if use_acceptance_map:
        mapping = _verification_map(first, context)
        if mapping:
            mapped_options = options
            mapped_options = GenerationOptions(
                project=options.project,
                owner=options.owner,
                approver=options.approver,
                granularity=options.granularity,
                max_tasks=options.max_tasks,
                agents=options.agents,
                baseline_keys=options.baseline_keys,
                baseline_label=options.baseline_label,
                actuals=options.actuals,
                approvals=options.approvals,
                calendar=options.calendar,
                verification_map=mapping,
                verification_map_label=(
                    "模块 1 已审批验收用例"
                    if str(getattr(context, "source_status", "")).strip().lower()
                    == "approved"
                    else "设计规格显式验收用例（来源未标注已审批）"
                ),
                verification_plan=options.verification_plan,
                verification_plan_label=options.verification_plan_label,
                scope_map=options.scope_map,
                source_encoding=options.source_encoding,
            )
            first = generate_plan(document, source_name=source_name, options=mapped_options)
    _replace_task_sources_from_original(
        first.plan, str(getattr(context, "design_content", "") or "")
    )
    _apply_acceptance_contract(
        first, context, getattr(options, "acceptance_contract", None)
    )
    bundle = _finish(first, context, plan_id=plan_id)
    validation = bundle.task_plan.get("validation_result") or {}
    LOGGER.info(
        "m5.generate.finish project=%s tasks=%d acceptance=%s/%s "
        "audit=%s release=%s execution_ready=%s elapsed_ms=%.1f",
        context.project_name or "-",
        len(bundle.task_plan.get("tasks") or []),
        validation.get("acceptance_covered", 0),
        validation.get("acceptance_total", 0),
        validation.get("audit_status") or "-",
        validation.get("release_status") or "-",
        bool(validation.get("execution_ready")),
        (time.monotonic() - started) * 1000,
    )
    return bundle


def _finish(generated: Any, context: HandoffContext, *, plan_id: str | None) -> TaskPlanBundle:
    # 渲染早于 TaskPlan 校验；把需求级验收基数显式带入计划，避免编排文档
    # 用“任务级生成验收”冒充规格验收基线。
    generated.plan.metrics["source_acceptance_total"] = sum(
        len(getattr(requirement, "acceptance", None) or [])
        for requirement in (context.requirements or [])
    )
    generated.plan.metrics["source_requirement_total"] = len(
        context.requirements or []
    )
    apply_context_scopes(generated.plan, context)
    documents = render_outputs(generated.plan)
    task_plan = build_task_plan(
        generated.plan,
        context,
        plan_id=_plan_id(plan_id),
        documents=documents,
    )
    warnings = list(generated.plan.warnings or [])
    validation = task_plan.get("validation_result") or {}
    if generated.plan.audit.get("status") == "blocked":
        warnings.append("M5 计划审计为 blocked：先关闭审计项再进入执行。")
    elif not validation.get("execution_ready"):
        warnings.append(
            "M5 结构校验已完成，但审计/发布门禁或验证证据未达到执行基线；"
            "不得据此宣称计划可直接进入执行。"
        )
    return TaskPlanBundle(task_plan=task_plan, documents=documents, warnings=warnings)
