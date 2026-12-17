"""通用工作流与角色分类。

模块不绑定具体产品、标准或生态：这里只定义一组可扩展的工程工作流，分类器根据
章节路径和文本关键词选择工作流，再由工作流映射到执行角色。
"""

from __future__ import annotations

import math
import re

from .models import Agent, Task

WORKSTREAM_ORDER = [
    "接口与契约",
    "核心实现",
    "数据与存储",
    "CLI 与 UX",
    "安全与合规",
    "测试与验证",
    "文档与可观测性",
    "发布与交付",
]

WORKSTREAM_COLORS = {
    "接口与契约": "#2563eb",
    "核心实现": "#7c3aed",
    "数据与存储": "#0d9488",
    "CLI 与 UX": "#0891b2",
    "安全与合规": "#be123c",
    "测试与验证": "#059669",
    "文档与可观测性": "#d97706",
    "发布与交付": "#dc2626",
}

_ROLE_BY_WORKSTREAM = {
    "接口与契约": "api-engineer",
    "核心实现": "core-engineer",
    "数据与存储": "data-engineer",
    "CLI 与 UX": "cli-engineer",
    "安全与合规": "security-engineer",
    "测试与验证": "test-engineer",
    "文档与可观测性": "docs-engineer",
    "发布与交付": "release-manager",
}

_TEST_ACTION_RE = re.compile(
    r"^\s*(add|write|update|extend|create|run|provide|validate|verify|test|cover)\s+"
    r"(?:(?:the|a|an)\s+)?"
    r"(?:(?:functional|unit|integration|e2e|end-to-end|regression|automated|conformance)\s+)?"
    r"(?:tests?|testing|cases?)\b",
    re.IGNORECASE,
)
_DOC_ACTION_RE = re.compile(
    r"^\s*(update|write|document|add|extend|create)\s+(?:the\s+|a\s+|an\s+)?(?:`)?"
    r"(?:doc|docs|documentation|readme|rst|markdown|doc/)\b",
    re.IGNORECASE,
)
_TEST_NOUN_MODAL_RE = re.compile(
    r"^\s*(?:the\s+)?(?:(?:unit|integration|e2e|end-to-end|functional|regression|"
    r"conformance|automated|acceptance)\s+)?(?:tests?|test cases?|coverage)\s+"
    r"(?:must|should|shall|needs?|are|is|will|can)\b",
    re.IGNORECASE,
)
_DOC_NOUN_MODAL_RE = re.compile(
    r"^\s*(?:the\s+)?(?:documentation|docs?|readme|guide|manual)\s+"
    r"(?:must|should|shall|needs?|is|are|will)\s+be\s+"
    r"(?:updated|written|added|provided|extended|created)\b",
    re.IGNORECASE,
)
_TEST_ACTION_CN_RE = re.compile(
    r"^\s*(?:新增|编写|补充|添加|更新|扩展|执行|运行|提供|验证|覆盖)\s*"
    r"(?:功能|单元|集成|端到端|回归|自动化)?\s*(?:测试|用例|测试用例)"
)
_DOC_ACTION_CN_RE = re.compile(
    r"^\s*(?:更新|编写|补充|完善|修改|添加|创建)\s*"
    r"(?:文档|说明|手册|接口文档|readme)"
)
_TEST_NOUN_MODAL_CN_RE = re.compile(
    r"^\s*(?:测试|测试用例|用例|覆盖率)\s*(?:必须|应当|需要|应|将)\s*"
    r"(?:覆盖|验证|通过|执行|运行|补充|新增)"
)
_DOC_NOUN_MODAL_CN_RE = re.compile(
    r"^\s*(?:文档|说明|手册|接口文档)\s*(?:必须|应当|需要|应|将)\s*"
    r"(?:更新|编写|补充|完善|修改|添加|创建)"
)

ROLE_LABELS = {
    "api-engineer": "接口工程师",
    "core-engineer": "核心实现工程师",
    "data-engineer": "数据工程师",
    "cli-engineer": "CLI 工程师",
    "security-engineer": "安全工程师",
    "test-engineer": "测试工程师",
    "docs-engineer": "文档工程师",
    "release-manager": "发布经理",
}

ROLE_SKILLS = {
    "api-engineer": ["api", "interface", "schema", "validation"],
    "core-engineer": ["implementation", "service", "algorithm", "integration"],
    "data-engineer": ["data", "storage", "migration", "schema"],
    "cli-engineer": ["cli", "ux", "command", "documentation"],
    "security-engineer": ["security", "privacy", "threat-model", "review"],
    "test-engineer": ["unit-test", "integration-test", "e2e", "performance"],
    "docs-engineer": ["docs", "observability", "runbook", "release-notes"],
    "release-manager": ["release", "rollout", "signoff", "prr"],
}

ROLE_COLORS = {
    "api-engineer": "#2563eb",
    "core-engineer": "#7c3aed",
    "data-engineer": "#0d9488",
    "cli-engineer": "#0891b2",
    "security-engineer": "#be123c",
    "test-engineer": "#059669",
    "docs-engineer": "#d97706",
    "release-manager": "#dc2626",
}

_KEYWORDS = {
    "测试与验证": (
        "test", "testing", "verification", "benchmark", "conformance",
        "测试", "验证", "验收", "基准",
    ),
    "文档与可观测性": (
        "documentation", "docs", "monitoring", "observability", "troubleshooting",
        "runbook", "metric", "metrics", "文档", "监控", "可观测", "排障", "指标",
    ),
    "发布与交付": (
        "rollout", "release", "graduation", "signoff", "prr", "production readiness",
        "rollback", "upgrade", "deprecation", "发布", "上线", "毕业", "回滚", "升级",
    ),
    "CLI 与 UX": (
        "cli", "shell", "terminal", "command", "console", "ui", "ux", "user-facing",
        "命令", "终端", "界面", "交互", "用户体验",
    ),
    "安全与合规": (
        "security", "privacy", "permission", "auth", "threat", "合规", "安全", "权限",
    ),
    "数据与存储": (
        "data", "storage", "database", "schema migration", "data migration",
        "database migration", "storage migration", "persistence",
        "数据", "存储", "数据库", "数据迁移", "持久化",
    ),
    "接口与契约": (
        "api", "interface", "contract", "schema", "proto", "type", "field",
        "validation", "接口", "契约", "字段", "类型", "校验",
    ),
    "核心实现": (
        "implementation", "scheduler", "controller", "queue", "plugin", "engine",
        "service", "algorithm", "workflow", "backend", "实现", "调度", "队列",
        "插件", "引擎", "服务", "算法", "流程",
    ),
}


def role_for_workstream(workstream: str) -> str:
    return _ROLE_BY_WORKSTREAM.get(workstream, "core-engineer")


def _keyword_hit(haystack: str, keyword: str) -> bool:
    """英文关键词按词边界匹配，避免 requirements 命中 ui 之类的误判。"""
    if keyword.isascii() and re.fullmatch(r"[a-z0-9 ]+", keyword):
        return re.search(rf"(?<![a-z0-9]){re.escape(keyword)}(?![a-z0-9])", haystack) is not None
    return keyword in haystack


_DESIGN_CONTEXT_MARKERS = (
    "design details", "high-level design", "detailed design", "technical design",
    "system design", "proposed change", "proposed changes", "design 文档",
)


def is_design_context(section_path: list[str], title: str = "") -> bool:
    haystack = " / ".join(section_path + [title]).lower()
    return any(marker in haystack for marker in _DESIGN_CONTEXT_MARKERS)


def classify_design_workstream(section_path: list[str], title: str) -> str:
    """设计章节的工作流分类。

    设计提案里的 “Supporting Online Consumer Group Upgrade” 是在设计升级
    机制，不代表它是发布签核任务。设计上下文内的 release 词先降为核心实现，
    只有显式 Release/Rollout/Graduation 标题才保留发布工作流。

    与需求分类一致，文档标题（路径第一段）不参与分类；否则项目名里的
    ``Service``、``Data Platform`` 会把全部设计任务吸到核心实现或数据工程。
    """
    effective_path = section_path[1:] if len(section_path) > 1 else section_path
    workstream = classify_workstream(effective_path, title, include_text=False)
    if workstream == "发布与交付" and is_design_context(effective_path, title):
        title_lower = title.lower()
        if not any(word in title_lower for word in ("release", "rollout", "signoff", "graduation", "prr", "发布", "上线", "毕业")):
            return "核心实现"
    return workstream


def classify_workstream(
    section_path: list[str],
    title: str,
    text: str = "",
    *,
    include_text: bool = True,
) -> str:
    """按章节路径、标题和正文关键词做可解释的规则分类。

    章节标题/路径的权重高于正文：正文经常顺带提到 data、test 等词，
    不能因此把 “REST API impact” 判成数据任务。``include_text=False``
    用于设计任务，只按章节语义定角色；需求任务可以调用
    ``classify_requirement_workstream`` 在章节为泛化标题时再用正文补证。
    """
    section_haystack = " / ".join(section_path + [title]).lower()
    text_haystack = text[:800].lower() if include_text else ""
    priority = (
        "测试与验证", "文档与可观测性", "发布与交付", "CLI 与 UX",
        "安全与合规", "数据与存储", "接口与契约", "核心实现",
    )
    scores: dict[str, int] = {}
    for workstream in priority:
        section_score = sum(
            3 for keyword in _KEYWORDS[workstream]
            if _keyword_hit(section_haystack, keyword)
        )
        text_score = sum(
            1 for keyword in _KEYWORDS[workstream]
            if _keyword_hit(text_haystack, keyword)
        )
        scores[workstream] = section_score + text_score
    best = max(scores.values())
    if best == 0:
        return "核心实现"
    for workstream in priority:
        if scores[workstream] == best:
            return workstream
    return "核心实现"


def classify_requirement_action(text: str) -> str:
    """按需求正文的句首动作判断交付类型。

    章节名只说明需求被记录在哪里，不决定交付物。SRS 常见写法是
    ``行为需求 + Test 验证说明``，如果按全文关键词分类，行为需求会被
    错判成测试任务；因此这里只认句首的明确动作。
    """
    head = (text or "").strip()[:200]
    if (
        _TEST_ACTION_RE.match(head)
        or _TEST_NOUN_MODAL_RE.match(head)
        or _TEST_ACTION_CN_RE.match(head)
        or _TEST_NOUN_MODAL_CN_RE.match(head)
    ):
        return "测试与验证"
    if (
        _DOC_ACTION_RE.match(head)
        or _DOC_NOUN_MODAL_RE.match(head)
        or _DOC_ACTION_CN_RE.match(head)
        or _DOC_NOUN_MODAL_CN_RE.match(head)
    ):
        return "文档与可观测性"
    return "核心实现"


def classify_requirement_workstream(section_path: list[str], title: str, text: str) -> str:
    """需求条目的角色归属：设计/接口章节优先，泛化章节再看正文。

    文档标题通常包含项目名（例如 ``URL Shortener Service``），它不是工作流
    信号；分类时排除路径第一段，避免项目名里的 service/storage 把需求
    全部吸到核心实现或数据工程。
    """
    text_head = text[:160].lower()
    if re.match(
        r"^\s*(add|write|update|extend|create|run|provide|validate|verify|test|cover)\s+"
        r"(?:(?:functional|unit|integration|e2e|end-to-end|regression|automated|conformance)\s+)?"
        r"(?:tests?|testing)\b",
        text_head,
    ):
        return "测试与验证"
    if re.match(
        r"^\s*(update|write|document|add|extend)\s+(?:the\s+|a\s+|an\s+)?(?:`)?"
        r"(?:doc|docs|documentation|readme|rst|markdown)\b",
        text_head,
    ):
        return "文档与可观测性"
    # “emit/expose/record ... metric/event/counter”是运行行为，不是文档动作。
    # 只把明确的实现动词认作可观测性实现，避免把 “document the metric”
    # 误判成“实现指标”而制造重复任务。
    if re.search(
        r"\b(emit|expose|instrument|record|increment|track|publish|report|generate|implement)\b"
        r"[^.;]{0,100}\b(metric|counter|event|condition|trace|span)\b",
        text_head,
    ):
        return "核心实现"
    # 校验/拒绝非法 URL、协议或请求体是 API 契约行为，不能被正文里的
    # `data:` 字样吸到数据工程。
    if re.search(
        r"\b(reject|validate|validation|invalid|malformed|unsupported scheme|bad request|400)\b",
        text_head,
    ):
        return "接口与契约"
    effective_path = section_path[1:] if len(section_path) > 1 else section_path
    section_stream = classify_workstream(effective_path, title, include_text=False)
    if section_stream == "发布与交付" and is_design_context(effective_path, title):
        return "核心实现"
    # 泛化章节里的 downgrade/upgrade/rollback 技术条款是调度器行为，
    # 不是发布经理的 rollout/签核工作；只有真正的发布章节才保留发布工作流。
    if section_stream == "发布与交付" and not re.search(
        r"release|rollout|graduation|signoff|prr|production readiness|"
        r"发布|上线|毕业|回滚|版本偏移",
        " / ".join(effective_path + [title]),
        re.IGNORECASE,
    ):
        return "核心实现"
    if section_stream != "核心实现":
        return section_stream
    text_stream = classify_workstream(effective_path, title, text)
    if text_stream == "发布与交付" and not re.search(
        r"release|rollout|graduation|signoff|prr|production readiness|"
        r"发布|上线|毕业|回滚|版本偏移",
        " / ".join(effective_path + [title]),
        re.IGNORECASE,
    ):
        return "核心实现"
    return text_stream


def workstream_color(name: str) -> str:
    if name in WORKSTREAM_COLORS:
        return WORKSTREAM_COLORS[name]
    palette = ["#475569", "#0f766e", "#9333ea", "#b45309", "#1d4ed8", "#a21caf"]
    return palette[sum(ord(char) for char in name) % len(palette)]


def ordered_workstreams(tasks: list[Task]) -> list[str]:
    present = {task.workstream for task in tasks}
    known = [name for name in WORKSTREAM_ORDER if name in present]
    extra = sorted(present - set(known))
    return known + extra


def default_agents() -> list[Agent]:
    """返回完整角色集；CLI 未配置 agents 时会按任务实际角色裁剪。"""
    return [
        Agent(
            id=role,
            name=ROLE_LABELS.get(role, role),
            role=role,
            skills=list(ROLE_SKILLS.get(role, [])),
            efficiency=1.0,
            color=ROLE_COLORS.get(role, "#64748b"),
        )
        for role in (
            "api-engineer", "core-engineer", "data-engineer", "cli-engineer",
            "security-engineer", "test-engineer", "docs-engineer", "release-manager",
        )
    ]


def agents_for_tasks(tasks: list[Task]) -> list[Agent]:
    roles = sorted({task.role for task in tasks})
    by_role = {agent.role: agent for agent in default_agents()}
    total_effort = sum(task.effort for task in tasks)
    # 小项目保持一名角色一人；中大项目按 24 人日/人做容量估算，
    # 避免把 80+ 人日的验证工作压给一个 test-engineer，导致排期失真。
    scale = total_effort >= 80 or len(tasks) >= 40
    result: list[Agent] = []
    for role in roles:
        base = by_role.get(role, Agent(role, role, role))
        workload = sum(task.effort for task in tasks if task.role == role)
        copies = min(4, max(1, math.ceil(workload / 24.0))) if scale else 1
        for index in range(copies):
            if index == 0:
                result.append(base)
            else:
                result.append(
                    Agent(
                        id=f"{role}-{index + 1}",
                        name=f"{base.name} {index + 1}",
                        role=role,
                        skills=list(base.skills),
                        efficiency=base.efficiency,
                        capacity=base.capacity,
                        color=base.color,
                    )
                )
    return result or default_agents()
