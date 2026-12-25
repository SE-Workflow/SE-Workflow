"""设计规格分析：把章节结构变成可分解的工作单元。

这里不做“读懂任意自然语言”的承诺。它识别设计规格中常见的结构信号：
- 目标/非目标章节；
- 设计、实现、API 等章节及其代码块/条目；
- 带 RFC2119 或动作词的需求条目；
- 测试、文档、发布章节。

分析结果只描述“规格里有什么”，任务命名、依赖和工期由 ``decompose.py`` 完成。
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass, field

from .governance import audit_spec
from .models import SourceRef
from .spec_parser import (
    Bullet,
    CodeBlock,
    Section,
    SpecDocument,
    extract_requirement_id,
    iter_symbols,
    normalize_requirement_id,
    normalize_whitespace,
    split_paragraphs,
)
from .taxonomy import (
    classify_design_workstream,
    classify_requirement_action,
    classify_requirement_workstream,
    role_for_workstream,
)

_MODAL = re.compile(
    r"\b(shall|must|should|may\s+not|required|not\s+allowed|must\s+not|cannot|can't)\b|应当|必须|不得|需要|要求",
    re.IGNORECASE,
)
_ACTION = re.compile(
    r"\b(implement|design|define|add|support|ensure|provide|allow|prevent|validate|"
    r"reject|return|test|update|document|remove|migrate|expose|register|enable|disable)\b|"
    r"实现|设计|定义|新增|支持|保证|提供|允许|禁止|校验|拒绝|返回|测试|更新|文档|移除|迁移|暴露|注册|启用|关闭",
    re.IGNORECASE,
)
_IGNORED_BULLET = re.compile(
    r"^(none\.?|n/?a\.?|no\.?|todo|tbd|i/we understand|\[x\]|\[ \]|see |refer to |https?://)",
    re.IGNORECASE,
)
_META_CLAUSE = re.compile(
    r"^(the pseudo-code|pseudo-code|please check|for more details|see |refer to |below is|the following|was |is |how |what )",
    re.IGNORECASE,
)
_META_REQUIREMENT = re.compile(
    r"^(the key words?|this document uses|in this document, the|the terms?|"
    r"created by|last updated|current state|discussion thread|jira:|getting issue details|"
    r"please keep the discussion|attachments|page history|view source|export to pdf)\b",
    re.IGNORECASE,
)
_VERIFICATION_RE = re.compile(
    r"(?P<method>Test|Demonstration|Inspection|Analysis)\s+"
    r"(?P<statement>(?:This|The)\s+requirement\s+"
    r"(?:is|was|shall\s+be|must\s+be)?\s*"
    r"(?:considered\s+)?(?:verified|validated)[^\n]*)",
    re.IGNORECASE,
)
# 中文规格常用“验收：/验收标准：/验收条件：”，英文规格常用
# “Acceptance: / Acceptance criteria:”。它们是显式验收契约，不能被
# 当成普通正文丢掉，否则 acceptance_total 会假阴性为 0。
_ACCEPTANCE_RE = re.compile(
    r"(?im)(?:^|[；;。.])\s*(?:[-*+]\s*)?(?:验收(?:标准|条件)?|acceptance(?:\s+criteria)?)"
    r"\s*[:：]\s*(?P<statement>.+?)"
    r"(?=(?:[；;。.]\s*(?:[-*+]\s*)?(?:验收(?:标准|条件)?|acceptance(?:\s+criteria)?)\s*[:：])|$)"
)

_GOAL_TITLES = ("goal", "objective", "目标")
_NON_GOAL_TITLES = ("non-goal", "non goal", "非目标")
_TEST_TITLES = ("test", "testing", "测试", "验证")
_VALIDATION_TITLES = ("validation", "verification")
_DOC_TITLES = ("documentation", "docs", "monitoring", "observability", "troubleshooting", "文档", "监控", "可观测", "排障")
_RELEASE_TITLES = ("rollout", "release", "graduation", "signoff", "prr", "production readiness", "发布", "上线", "毕业", "回滚")
_RISK_TITLES = ("risk", "caveat", "风险")
_REQUIREMENT_TITLES = ("requirement", "specification", "functional", "non-functional", "需求", "规格")
_NON_NORMATIVE_SECTION_TITLES = (
    "alternatives",
    "drawbacks",
    "future use",
    "future work",
    "future enhancement",
    "development plan",
    "milestones",
    "timeline",
    "schedule",
    "case study",
    "case studies",
    "walkthrough",
    "open areas of research",
    "open questions",
    "questions",
    "decisions",
    "decision log",
    "todos",
    "faq",
    "frequently asked",
    "credits",
    "prior art",
    "changes since",
    "rejected ideas",
    "rationale and alternatives",
)
_RATIONALE_BULLET = re.compile(
    r"^(?:pros?|cons?|advantages?|disadvantages?|benefits?|trade-?offs?|"
    r"why\b|rationale\b|background\b|for example\b|example\b|note\b)\s*[:：-]",
    re.IGNORECASE,
)
_DECISION_BULLET = re.compile(
    r"^(?:option|pros?|cons?|alternative|approach|decide|consider|tbd|tbr|open question)\b",
    re.IGNORECASE,
)
_REFERENCE_BULLET = re.compile(
    r"^(?:OAuth|RFC|W3C|ISO|IEEE|IETF|OpenAPI|JSON\s+Schema|Protocol\s+Buffers)\b",
    re.IGNORECASE,
)
_CATEGORY_BULLET = re.compile(
    r"^[A-Z][^.!?]{2,48}\.\s+(?:These|This|It|An example|For example|We)\b"
)
_STRONG_MODAL = re.compile(
    r"\b(must|shall|should|required|not\s+allowed|must\s+not|should\s+not)\b|"
    r"必须|不得|应当",
    re.IGNORECASE,
)
_TEST_STEP_START = re.compile(
    r"^(?:verify|test|tests|run|execute|place|create|delete|check|ensure|"
    r"confirm|assert|expect|setup|set\s+up|configure|deploy|install|start|stop|"
    r"call|send|receive|validate)\b",
    re.IGNORECASE,
)
_EXAMPLE_OUTPUT = re.compile(
    r"(?im)^\s*(?:NAME\s+READY\s+STATUS|init(?:\s*:\s*\d+/\d+)?\b|"
    r"running\b|completed\b|terminated\b|restarts?\b)"
)
_ILLUSTRATIVE_LANGS = {"mermaid", "console", "shell", "bash", "sh", "powershell", "text"}
_CONTEXT_TITLES = (
    "summary", "motivation", "future work", "user stories", "overview", "proposal",
    "introduction", "abstract", "status of this memo", "copyright notice",
    "table of contents", "toc", "references", "acknowledgements", "authors' addresses",
    "背景", "动机", "概述", "提案", "目录",
)
_DESIGN_TITLES = (
    "design", "implementation", "architecture", "api", "interface",
    "field", "schema", "record", "设计", "实现", "架构", "方案", "接口", "字段",
)
_METADATA_SECTION_TITLES = {
    "assignee", "assignees", "assignee(s)",
    "feature liaison", "feature liaisons",
    "author", "authors", "author(s)",
    "reviewer", "reviewers", "approver", "approvers",
    "contact", "contacts", "champion", "champions",
    "revision history", "change log", "changelog",
}
_GENERIC_DESIGN_TITLES = {
    "proposed change": "设计变更边界与落地方案（Proposed change）",
    "proposed changes": "设计变更边界与落地方案（Proposed changes）",
    "design details": "设计总体方案与关键技术路径（Design Details）",
    "high-level design": "设计总体方案与关键技术路径（High-Level Design）",
    "detailed design": "设计详细方案与关键技术路径（Detailed Design）",
    "technical design": "设计技术方案与落地路径（Technical Design）",
}


@dataclass
class Requirement:
    id: str
    text: str
    section: str
    line: int
    workstream: str
    section_uid: str = ""
    explicit: bool = False
    raw_text: str = ""
    verification_method: str = ""
    verification_statement: str = ""
    verification_environment: str = ""
    verification_commands: list[str] = field(default_factory=list)
    verification_probes: list[str] = field(default_factory=list)
    # 只承载规格显式写出的验收语句（“验收：/Acceptance:”），不是任务级
    # 生成的验收提示，也不把 Verification Method 的语句混进来。
    acceptance: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "text": self.text,
            "section": self.section,
            "section_uid": self.section_uid,
            "line": self.line,
            "workstream": self.workstream,
            "explicit": self.explicit,
            "raw_text": self.raw_text or self.text,
            "verification_method": self.verification_method,
            "verification_statement": self.verification_statement,
            "verification_environment": self.verification_environment,
            "verification_commands": self.verification_commands,
            "verification_probes": self.verification_probes,
            "acceptance": self.acceptance,
        }


@dataclass
class WorkUnit:
    key: str
    title: str
    description: str
    workstream: str
    role: str
    kind: str
    priority: str
    effort: float
    sources: list[SourceRef]
    requirement_ids: list[str] = field(default_factory=list)
    symbols: list[str] = field(default_factory=list)
    item_count: int = 0
    section_key: str = ""
    section_uid: str = ""
    section_line: int = 0
    sequence_group: str = ""
    tags: list[str] = field(default_factory=list)
    acceptance: list[str] = field(default_factory=list)
    phase: str = "implementation"
    milestone: str = ""
    quality_gate: str = ""
    estimate_basis: str = ""
    estimate_confidence: str = "medium"
    risk_note: str = ""
    scope_paths: list[str] = field(default_factory=list)
    verification_method: str = ""
    verification_statement: str = ""
    verification_environment: str = ""
    verification_commands: list[str] = field(default_factory=list)
    verification_probes: list[str] = field(default_factory=list)
    evidence_required: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "key": self.key,
            "title": self.title,
            "description": self.description,
            "workstream": self.workstream,
            "role": self.role,
            "kind": self.kind,
            "priority": self.priority,
            "effort": self.effort,
            "sources": [source.to_dict() for source in self.sources],
            "requirement_ids": self.requirement_ids,
            "symbols": self.symbols,
            "section_key": self.section_key,
            "section_uid": self.section_uid,
            "section_line": self.section_line,
            "tags": self.tags,
            "acceptance": self.acceptance,
            "phase": self.phase,
            "milestone": self.milestone,
            "quality_gate": self.quality_gate,
            "estimate_basis": self.estimate_basis,
            "estimate_confidence": self.estimate_confidence,
            "risk_note": self.risk_note,
            "scope_paths": self.scope_paths,
            "verification_method": self.verification_method,
            "verification_statement": self.verification_statement,
            "verification_environment": self.verification_environment,
            "verification_commands": self.verification_commands,
            "verification_probes": self.verification_probes,
            "evidence_required": self.evidence_required,
        }


@dataclass
class SpecAnalysis:
    doc_title: str
    spec_type: str
    granularity: str
    goals: list[str] = field(default_factory=list)
    non_goals: list[str] = field(default_factory=list)
    requirements: list[Requirement] = field(default_factory=list)
    units: list[WorkUnit] = field(default_factory=list)
    section_kinds: dict[str, str] = field(default_factory=dict)
    section_summary: list[dict] = field(default_factory=list)
    readiness: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    verification_plan_stats: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "doc_title": self.doc_title,
            "spec_type": self.spec_type,
            "granularity": self.granularity,
            "goals": self.goals,
            "non_goals": self.non_goals,
            "requirements": [item.to_dict() for item in self.requirements],
            "units": [unit.to_dict() for unit in self.units],
            "section_kinds": self.section_kinds,
            "section_summary": self.section_summary,
            "readiness": self.readiness,
            "warnings": self.warnings,
            "verification_plan": self.verification_plan_stats,
        }


def _clean(text: str) -> str:
    text = re.sub(r"\*\*|__", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    text = re.sub(r"^\[[ xX]\]\s*", "", text)
    # 表格里的空锚点只是文档内跳转标记，不是规格内容；截断到锚点中间
    # 时也要去掉不完整的标签，避免来源摘录永远无法定位。
    text = re.sub(r"<a\s+[^>]*>\s*</a>", "", text, flags=re.IGNORECASE)
    text = re.sub(r"<a\s+[^>]*$", "", text, flags=re.IGNORECASE)
    return normalize_whitespace(text)


_PATH_BACKTICK = re.compile(r"`([^`\n]{2,240})`")
_PATH_BARE = re.compile(
    r"(?<![\w/.-])((?:[A-Za-z0-9_.-]+/)+[A-Za-z0-9_.*-]+)"
)
_COMMAND = re.compile(
    r"(?im)(?:^|[\s(`$>])("
    r"go\s+(?:test|build|vet)"
    r"|pytest"
    r"|python\s+-m\s+pytest"
    r"|python\s+-m\s+unittest"
    r"|npm\s+(?:test|run\s+[\w:-]+)"
    r"|pnpm\s+(?:test|run\s+[\w:-]+)"
    r"|yarn\s+(?:test|run\s+[\w:-]+)"
    r"|make(?:\s+[\w:-]+)?"
    r"|ctest"
    r"|tox"
    r"|nox"
    r"|poetry\s+run\s+(?:pytest|tox|nox|python\s+-m\s+pytest)"
    r"|\.?[/\\]?gradlew\s+(?:test|check)"
    r"|gradle\s+test"
    r"|mvnw?\s+(?:test|verify)"
    r"|bazel\s+test"
    r"|cargo\s+test"
    r"|dotnet\s+test"
    r"|swift\s+test"
    r"|mix\s+test"
    r"|rspec"
    r"|rake\s+test"
    r"|curl\s+\S+"
    r"|docker\s+run\s+\S+"
    r"|Benchmark\w+"
    r")\b[^\n`;]*"
)
_DOMAIN_SUFFIXES = {
    "com", "org", "net", "io", "dev", "google", "gov", "edu", "co", "cn", "ai",
}
_KNOWN_SCOPE_ROOTS = {
    "src", "pkg", "cmd", "test", "tests", "internal", "app", "apps", "lib",
    "docs", "staging", "vendor", "api", "config", "configs", "scripts", "tools",
    "hack", "cluster", "contrib", "examples", "benchmark", "benchmarks", "web",
    "frontend", "backend", "server", "client", "mobile", "deploy", "ops", "infra",
    "charts", "components", "modules", "services", "packages", "crates", "build",
    "third_party", "specs", "e2e", "integration", "unit", "fixtures",
}
_CODE_EXTENSIONS = (
    ".go", ".py", ".ts", ".tsx", ".js", ".jsx", ".java", ".kt", ".c", ".h",
    ".cpp", ".hpp", ".rs", ".rb", ".php", ".cs", ".swift", ".scala", ".proto",
    ".md", ".yaml", ".yml", ".json", ".toml", ".xml", ".sh", ".ps1", ".sql",
    ".css", ".scss", ".html", ".vue", ".svelte", ".lock",
)


def _looks_like_scope_path(parts: list[str], candidate: str) -> bool:
    """用仓库根目录/扩展名/通配符做保守过滤，避免把自然语言斜杠短语当路径。"""
    first = parts[0].lower()
    if first.isdigit():
        return False
    if first in _KNOWN_SCOPE_ROOTS:
        return True
    if any("*" in part or "?" in part for part in parts):
        return True
    if any(part.lower().endswith(_CODE_EXTENSIONS) for part in parts):
        return True
    return False


def _normalize_scope_path(value: str) -> str:
    """把一个候选字符串规范成相对/绝对路径；不像路径时返回空串。

    只接受至少包含一个 ``/`` 的路径。URL、日期、纯数字版本号、域名链接
    一律拒绝，避免把规格里的网址误当成代码写域。
    """
    candidate = value.strip().strip("`'\"()[]{}<>,;:，。；")
    if not candidate:
        return ""
    for separator in ("#", "?", " "):
        if separator in candidate:
            candidate = candidate.split(separator, 1)[0]
    candidate = candidate.rstrip(".,;:，。；")
    if candidate.startswith("./"):
        candidate = candidate[2:]
    if "://" in candidate or candidate.lower().startswith(("http:", "https:", "www.")):
        return ""
    if "/" not in candidate or candidate.startswith("/"):
        return ""
    parts = [part for part in candidate.split("/") if part]
    if len(parts) < 2:
        # 允许 ``hack/``、``tests/`` 这类显式仓库目录，但不允许单文件裸名。
        if candidate.endswith("/") and parts and parts[0].lower() in _KNOWN_SCOPE_ROOTS:
            return candidate
        return ""
    if all(part.isdigit() for part in parts):
        return ""
    first = parts[0].lower()
    if "." in first and first.rsplit(".", 1)[-1] in _DOMAIN_SUFFIXES:
        return ""
    if not re.fullmatch(r"[A-Za-z0-9_./*?{}\[\]()=+-]+", candidate):
        return ""
    if not _looks_like_scope_path(parts, candidate):
        return ""
    return candidate


_SCOPE_CUE = re.compile(
    r"(file\s*scope|write\s*scope|allowed\s*path|allowedPaths|"
    r"files?\s*to\s*(?:modify|change|touch)|modify(?:ing)?\s+files?|"
    r"touch\s+files?|修改文件|写作用域|写域|文件范围|目录范围|"
    r"[\[(]?\bfile\s*[:=][\])]?)",
    re.IGNORECASE,
)
_SCOPE_CHANGE_CUE = re.compile(
    r"\b(?:add|change|delete|deprecate|drop|extend|implement|introduce|migrate|"
    r"modify|move|refactor|remove|rename|replace|rewrite|update)\b|"
    r"(?:新增|修改|删除|替换|移除|移动|重命名|重构|实现|引入|迁移|扩展|废弃)",
    re.IGNORECASE,
)


def extract_scope_paths(text: str) -> list[str]:
    """只从明确的写域提示或“修改某路径”的动作句中提取路径。

    规格里提到某个路径，不等于允许修改该路径。这里分两类信号：
    - 同一行出现 ``File Scope``、``Allowed paths``、``[file: ...]`` 等显式提示；
    - 动作句（remove/replace/update/...）与反引号路径同句出现。
    仅提到、引用、测试目标或自然语言斜杠短语不会被当成写域。
    """
    lines = (text or "").splitlines() or [text or ""]
    scope_chunks: list[str] = []
    change_chunks: list[str] = []
    for index, line in enumerate(lines):
        target = scope_chunks if _SCOPE_CUE.search(line) else (
            change_chunks if _SCOPE_CHANGE_CUE.search(line) else None
        )
        if target is None:
            continue
        target.append(line)
        if index + 1 < len(lines):
            target.append(lines[index + 1])
    if not scope_chunks and not change_chunks:
        return []
    candidates: list[str] = []
    for chunk in scope_chunks + change_chunks:
        for match in _PATH_BACKTICK.finditer(chunk):
            candidates.append(match.group(1))
    # 裸路径只在显式 File Scope/Allowed paths 行里接受；动作句里的裸路径
    # 也允许，但必须通过根目录/扩展名过滤，避免把自然语言斜杠短语当成写域。
    for match in _PATH_BARE.finditer("\n".join(scope_chunks)):
        candidates.append(match.group(1))
    for match in _PATH_BARE.finditer("\n".join(change_chunks)):
        raw = match.group(1)
        if _normalize_scope_path(raw):
            candidates.append(raw)
    paths: list[str] = []
    for candidate in candidates:
        path = _normalize_scope_path(candidate)
        if path and path not in paths:
            paths.append(path)
    return paths[:16]


def extract_verification_commands(text: str) -> list[str]:
    """从规格文本中提取可执行命令/基准名；没有就返回空列表。"""
    commands: list[str] = []
    for match in _COMMAND.finditer(text or ""):
        value = normalize_whitespace(match.group(1)).strip("`;；")
        if not _is_plausible_command(value):
            continue
        if value and value not in commands:
            commands.append(value[:180])
    return commands[:6]


_MAKE_TARGETS = {
    "all", "build", "check", "clean", "e2e", "fmt", "format", "integration",
    "lint", "test", "tests", "unit", "verify",
}


def _is_plausible_command(value: str) -> bool:
    """拒绝把 “make room / make it / make a” 这类自然语言误判为命令。"""
    tokens = value.split()
    if not tokens:
        return False
    if tokens[0].lower() != "make":
        return True
    if len(tokens) == 1:
        return True
    target = tokens[1].lower()
    if target.startswith(("-", "--")):
        return True
    return target in _MAKE_TARGETS or target.startswith(
        ("test", "check", "build", "verify", "lint", "fmt", "unit", "integration", "e2e")
    )


_TEST_PROBE = re.compile(
    r"((?:test|tests|e2e|integration|unit|spec|specs|__tests__)"
    r"/[^\s;；,，。)）]+)"
)
_PROBE_NAME = re.compile(r"\b(?:Test|Benchmark)(?:[A-Z0-9][A-Za-z0-9_]{2,})\b")


def _concrete_test_path(path: str) -> bool:
    """测试探针必须是具体文件，不能把 “unit/integration/system” 当路径。"""
    last = path.rsplit("/", 1)[-1].lower()
    return any(last.endswith(extension) for extension in _CODE_EXTENSIONS)


def _clean_probe_case(case: str) -> str:
    case = re.split(r"[。；，,;]", case, 1)[0].strip("`'\"()[]{}<>")
    if re.fullmatch(r"L\d+(?:-L?\d+)?", case):
        return case
    return case if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.:-]{2,}", case) else ""


def extract_verification_probes(text: str) -> list[str]:
    """提取测试文件/用例/基准名，作为真实探针线索。

    与 shell 命令分开记录：``queue_test.go#TestSchedulingGates`` 是测试探针，
    不是可直接执行的命令。没有探针时返回空列表，由审计显式提示。
    """
    probes: list[str] = []
    for match in _TEST_PROBE.finditer(text or ""):
        raw = match.group(1).strip().strip("`'\"()[]{}<>,;:，。；")
        if "#" in raw:
            path_part, case = raw.split("#", 1)
            path = _normalize_scope_path(path_part)
            case = _clean_probe_case(case)
            if path and _concrete_test_path(path) and case:
                raw = f"{path}#{case}"
            else:
                raw = ""
        else:
            path = _normalize_scope_path(raw)
            if not path or not _concrete_test_path(path):
                raw = ""
            else:
                raw = path
        if raw and raw not in probes:
            probes.append(raw[:220])
    for match in _PROBE_NAME.finditer(text or ""):
        value = match.group(0)
        if value in probes or any(value in probe for probe in probes):
            continue
        probes.append(value)
    return probes[:8]


def infer_verification_environment(text: str) -> str:
    """从测试描述中推断环境标签；无法判断时返回空串，不编造环境。"""
    lowered = (text or "").lower()
    labels: list[str] = []
    for terms, label in (
        (("e2e", "end-to-end", "端到端", "conformance", "一致性"), "端到端/一致性环境"),
        (("integration", "集成"), "集成环境"),
        (("unit", "单元"), "单元测试环境"),
        (("cluster", "集群", "benchmark", "performance", "性能"), "集群/基准环境"),
        (("ci ", "ci/cd", "pipeline", "流水线"), "CI 流水线"),
    ):
        if any(term in lowered for term in terms):
            labels.append(label)
    return "、".join(labels)


def _tidy_text(text: str) -> str:
    """压缩章节拼接产生的空条目和重复分隔符，保留正文语义。"""
    text = normalize_whitespace(text)
    text = re.sub(r"(?:；\s*){2,}", "；", text)
    text = re.sub(r"\s+；", "；", text)
    text = re.sub(r"[:：]\s*。", "。", text)
    text = re.sub(r"。{2,}", "。", text)
    text = re.sub(r"\.。|。\.", "。", text)
    text = re.sub(r"。；", "。", text)
    text = re.sub(r"；\s*。", "。", text)
    return text.strip("； ;")


def _clean_list_text(text: str) -> str:
    text = text.replace("\r\n", "\n")
    # 先保护段落边界，避免 normalize_whitespace 把“上一段/下一段”粘成一句话。
    text = re.sub(r"\n\s*\n+", "\uE001", text)
    text = _clean(text)
    text = text.replace("\uE001", "。")
    text = re.sub(r"\[[ xX]\]\s*", "", text)
    text = re.sub(r"(^|[\s。])[-*+]\s+", lambda match: match.group(1) + "；", text)
    text = re.sub(r"[；;]\s*[-*+]\s*", "；", text)
    text = re.sub(r"[；;]+", "；", text)
    return text.strip(" -;；")


def _first_sentence(text: str, limit: int = 160) -> str:
    text = _clean(text)
    if not text:
        return ""
    parts = re.split(r"(?<=[.!?。！？])\s+", text)
    result = parts[0] if parts else text
    return result[:limit].rstrip(" .,;，。；")


def _short_title(text: str, limit: int = 64) -> str:
    text = _clean(text)
    text = re.sub(r"^(?:[-*+]\s*|\[[ xX]\]\s*)", "", text)
    text = re.sub(r"^[A-Z]{2,}[A-Z0-9-]*\d+\s*[:.)-]?\s*", "", text)
    if not text:
        return "未命名工作项"
    # 只按句子边界分句，不按冒号切分：`javascript:` / `data:` 这类
    # URI scheme 里的冒号如果被当作标题分隔符，会把需求截成 “reject javascript”。
    clause = re.split(r"[。.!?；;]\s*", text, maxsplit=1)[0]
    clause = clause.strip()
    if len(clause) < 8 and len(text) > len(clause):
        clause = text
    if limit > 0 and len(clause) > limit:
        cut = clause[: limit - 1]
        # 英文标题在词边界截断，避免生成 “(c…” 这类半词标题。
        if " " in cut:
            boundary = cut.rfind(" ")
            if boundary >= limit // 2:
                cut = cut[:boundary]
        return cut.rstrip(" .,;，。；") + "…"
    return clause.rstrip(" .,;，。；") or text


def _first_paragraph(section: Section) -> str:
    paragraphs = split_paragraphs(section.text)
    for paragraph in paragraphs:
        cleaned = _clean(paragraph)
        if cleaned.startswith("#"):
            continue
        if cleaned and not _IGNORED_BULLET.match(cleaned):
            return cleaned
    return ""


def _first_bullet(section: Section) -> tuple[str, int]:
    for item in section.bullet_items:
        if item.text and not _IGNORED_BULLET.match(item.text):
            return _clean(item.text), item.line
    return "", section.line


def _contains_text(haystack: str, needle: str) -> bool:
    """按空白归一化判断摘录是否真的出现在章节正文中。"""
    left = " ".join(_clean(haystack).split())
    right = " ".join(_clean(needle).split())
    return bool(right) and right in left


def _source(section: Section, line: int = 0, quote: str = "") -> SourceRef:
    quote = _clean(quote) if quote else ""
    # 调用方可能传入“需求正文 + 推导出的验收”这种派生文本；它未必
    # 逐字存在于章节中。来源摘录必须可定位，否则回退到章节原文。
    if quote and not _contains_text(section.text, quote):
        quote = ""
    if not quote:
        quote = _first_paragraph(section)
    if not quote:
        quote, bullet_line = _first_bullet(section)
        line = line or bullet_line
    if not quote:
        quote = section.title
    if line <= 0:
        line = section.line
    quote = _clean(quote[:220]).strip(" -;；,，")
    return SourceRef(
        section=section.title,
        heading_path=list(section.path),
        line=line,
        quote=quote,
    )


def _is_non_normative_section(section: Section) -> bool:
    """识别历史、备选方案、未来工作和问答章节。

    这些章节是设计背景或否决方案，不是当前交付范围。把它们当需求会把
    "为什么不用方案 B" 变成 "实现方案 B"，是设计规格分解里最危险的假阳性。
    """
    title = section.title.strip().lower()
    path = " / ".join(section.path).lower()
    if title.startswith(("why ", "what if ", "should we ")):
        return True
    return any(marker in path for marker in _NON_NORMATIVE_SECTION_TITLES)


def _classify_section(section: Section) -> str:
    title = section.title.lower()
    path = " / ".join(section.path).lower()
    if section.level == 1:
        return "context"
    if section.title.strip().lower() in _METADATA_SECTION_TITLES:
        return "context"
    if "implementation history" in path:
        return "context"
    if _is_non_normative_section(section):
        return "context"
    if re.search(r"\bimpact$", title.strip()):
        if "documentation" in title:
            return "docs"
        return "design"
    if any(word in title for word in _NON_GOAL_TITLES):
        return "non_goal"
    if any(word in title for word in _GOAL_TITLES):
        return "goal"
    if "notes" in title or "constraint" in title or "caveat" in title:
        return "constraints"
    if any(word in title for word in _RISK_TITLES):
        return "risk"
    if any(word in title for word in _DOC_TITLES) or "monitoring requirements" in path:
        return "docs"
    if (
        any(word in title for word in _RELEASE_TITLES)
        or "production readiness review" in path
        or "graduation criteria" in path
        or "release signoff" in path
        or "rollout" in path
        or "upgrade / downgrade" in path
        or "version skew strategy" in path
        or "upgrade / downgrade strategy" in path
    ):
        return "release"
    if any(word in title for word in _TEST_TITLES) or "test plan" in path:
        return "test"
    if any(word in title for word in _VALIDATION_TITLES):
        return "validation"
    if any(word in title for word in _REQUIREMENT_TITLES):
        return "requirements"
    if any(phrase in title for phrase in ("work item", "action item", "implementation step")):
        return "requirements"
    if any(word in title for word in _CONTEXT_TITLES):
        return "context"
    design_path_markers = (
        "design details",
        "high-level design",
        "detailed design",
        "technical design",
        "system design",
        "proposed change",
        "proposed changes",
        "api changes",
        "interface changes",
        "data model",
        "record definition",
        "architecture",
        "implementation",
        "work items",
        "设计",
        "实现",
    )
    if any(word in title for word in _DESIGN_TITLES) or any(
        phrase in path for phrase in design_path_markers
    ):
        return "design"
    return "other"


def _items_for(section: Section) -> list[str]:
    items = [item.text for item in section.bullet_items if item.text]
    if not items:
        items = split_paragraphs(section.text)
    return [_clean(item) for item in items if _clean(item)]


def _substantive(text: str, bullets: list[str]) -> bool:
    """判断章节是否真的有可执行内容，而不是 None/N/A/TBD 占位符。"""
    candidates = [_clean(text or "")] + [_clean(item) for item in bullets]
    meaningful = [
        item for item in candidates
        if item and not _IGNORED_BULLET.match(item) and len(item.strip(" .;；,，")) >= 12
    ]
    return bool(meaningful)


def _clauses(text: str, limit: int = 6) -> list[str]:
    """从规格文本抽取可用于验收的完整句子，避开 Markdown 表格与代码残片。"""
    cleaned = _clean(text)
    # 保护 a. / e.g. / i.e. 等列表或缩写中的句点，避免被句子切分器误判。
    cleaned = re.sub(r"\b([a-zA-Z])\.(?=\s)", lambda match: match.group(1) + "\uE000", cleaned)
    cleaned = re.sub(
        r"\b(e\.g|i\.e|etc|vs)\.(?=\s)",
        lambda match: match.group(1) + "\uE000",
        cleaned,
        flags=re.IGNORECASE,
    )
    candidates: list[str] = []
    for raw_line in cleaned.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        for sentence in re.split(r"(?<=[.!?。！？])\s+|；\s*", line):
            sentence = sentence.replace("\uE000", ".").strip(" -;；")
            sentence = re.sub(r"^([a-zA-Z])\.\s+", "", sentence)
            if len(sentence) < 12 or _IGNORED_BULLET.match(sentence):
                continue
            if sentence.rstrip().endswith(("?", "？")):
                continue
            # Markdown 表格行不是可执行验收语义，跳过；但不能因此丢掉整段文本。
            if "|" in sentence:
                continue
            if sentence not in candidates:
                candidates.append(sentence)
            if len(candidates) >= limit:
                return candidates
    return candidates


def _acceptance(kind: str, text: str, bullets: list[str], symbols: list[str], title: str) -> list[str]:
    """只提取规格文本中真实出现的可核对片段，不生成通用质量门话术。

    任务完成定义（设计评审、测试报告、发布签核等）由 ``quality_gate``
    承载；``acceptance`` 只允许来自规格原文。没有可核对片段就保持空，
    由校验显式标缺口，不能用模板句伪装成验收。
    """
    result: list[str] = []
    clauses = _clauses(text, limit=16 if kind == "release" else 6)
    usable_clauses = [clause for clause in clauses if not _META_CLAUSE.match(clause)]
    bullet_parts: list[str] = []
    for bullet in bullets:
        for part in re.split(r"[；;]\s*|\s{2,}-\s+", _clean(bullet)):
            part = part.strip(" -;；")
            if part and len(part) >= 16:
                bullet_parts.append(part)

    if kind == "design":
        if symbols:
            shown = "、".join(f"`{symbol}`" for symbol in symbols[:5])
            result.append(f"设计文档明确 {shown} 的字段、签名、默认值与边界，并与规格定义一致。")
        for clause in usable_clauses[:3]:
            result.append(f"设计文档覆盖：{clause}")
    elif kind == "requirement":
        for clause in usable_clauses[:5]:
            result.append(f"规格要求：{clause}")
    elif kind == "test":
        for part in bullet_parts[:8]:
            result.append(f"覆盖：{part}")
        if not result:
            result.extend(f"验证：{clause}" for clause in usable_clauses[:4])
    elif kind == "docs":
        for part in bullet_parts[:8]:
            result.append(f"文档化并核对：{part}")
        if not result:
            result.extend(f"文档化：{clause}" for clause in usable_clauses[:3])
    elif kind == "release":
        for clause in usable_clauses[:15]:
            result.append(f"核对发布/回滚项：{clause}")
    return result[:18] if kind == "release" else result[:14]


def _estimate_basis(kind: str, text: str, item_count: int, code_blocks: int, effort: float) -> str:
    if kind == "design":
        return f"设计启发式：1.0 + min(2.0, 文本/900 + 代码块×0.35 + 条目×0.15)，取 0.5 粒度 → {effort}。"
    if kind == "requirement":
        return f"需求启发式：max(1.0, 0.5 + min(1.5, 文本/500))，取 0.5 粒度 → {effort}；需用历史数据校准。"
    if kind == "test":
        return f"测试启发式：1.0 + min(2.0, 文本/600 + 测试场景×0.2) → {effort}；未含缺陷修复返工。"
    if kind == "docs":
        return f"文档启发式：1.0 + min(1.5, 文本/800 + 文档/指标项×0.15) → {effort}。"
    if kind == "release":
        return f"发布启发式：1.0 + min(1.5, 文本/1200 + 发布/毕业项×0.05) → {effort}。"
    return f"启发式估算 → {effort}。"


def _phase_for(kind: str) -> str:
    return {
        "design": "design",
        "requirement": "implementation",
        "test": "verification",
        "docs": "delivery",
        "release": "delivery",
        "observability": "implementation",
    }.get(kind, "implementation")


def _requirement_kind(workstream: str) -> str:
    """把需求本身的工作流映射成正确的任务类型，避免测试/文档需求被算作实现。

    发布/兼容性需求仍保留为实现需求：例如 “Downgrade->Upgrade path” 需要
    代码分支和回归测试，不能只靠一张发布检查表交付。
    """
    if workstream == "测试与验证":
        return "test"
    if workstream == "文档与可观测性":
        return "docs"
    return "requirement"


def _risk_for(kind: str, text: str, title: str) -> str:
    low = f"{text} {title}".lower()
    if re.search(r"\btbd\b|\btodo\b|待补充|待定|placeholder", low):
        return "规格中存在 TBD/TODO 或占位内容，执行前必须澄清，否则不应进入开发。"
    if kind == "test" and len(text) < 40:
        return "测试章节内容较少，测试覆盖可能需要补充测试设计或领域专家评审。"
    if kind == "release":
        return "发布/回滚依赖跨版本环境与人工签核，需在发布窗口前完成演练。"
    if kind == "design" and len(text) < 60:
        return "设计上下文较短，接口边界可能需要架构评审确认。"
    return ""



def _split_requirement_verification(text: str) -> tuple[str, str, str]:
    """拆出需求正文与验证方法/语句。

    真实 SRS 的表格通常把 Verification Method 和 Verification Statement
    放在同一行的后半段，例如 ``Test This requirement is verified when ...``。
    验证语句不能参与工作流分类，也不应该被丢掉；这里单独保留。
    """
    match = _VERIFICATION_RE.search(text)
    if not match:
        acceptance = _ACCEPTANCE_RE.search(text)
        if not acceptance:
            return text.strip(), "", ""
        requirement_text = text[: acceptance.start()].rstrip(" ;；,，\n")
        statement = normalize_whitespace(acceptance.group("statement")).strip()
        return requirement_text, "验收", statement
    requirement_text = text[: match.start()].rstrip(" ;；,，")
    method = match.group("method").strip().title()
    statement = normalize_whitespace(match.group("statement")).strip()
    return requirement_text, method, statement


def _acceptance_from_statement(method: str, statement: str) -> list[str]:
    """把显式“验收：”语句拆成需求级验收条目；其他验证方法不进入验收。"""
    if method.strip().lower() not in {"验收", "acceptance"}:
        return []
    return [
        part.strip(" ；;")
        for part in re.split(r"[；;]", statement or "")
        if len(part.strip(" ；;")) >= 4
    ]


def _bullet_requirements(
    section: Section,
    kind: str,
    normative_only: bool = False,
) -> list[Requirement]:
    result: list[Requirement] = []
    allow_design = kind == "design"
    entries: list[tuple[Bullet, str]] = []
    for item in section.bullet_items:
        text = _clean(item.text)
        if not text:
            continue
        if normative_only and not _STRONG_MODAL.search(text):
            continue
        if item.indent > 0 and entries:
            parent, parent_text = entries[-1]
            entries[-1] = (parent, normalize_whitespace(f"{parent_text} {text}"))
            continue
        entries.append((item, text))

    for item, text in entries:
        if len(text) < 12 or _IGNORED_BULLET.match(text):
            continue
        if _META_REQUIREMENT.match(text):
            continue
        if re.match(r"^\[[^\]]+\]\(#", item.text):
            continue
        if text.lower() in {"none", "none.", "n/a"}:
            continue
        explicit_id, body = extract_requirement_id(text)
        raw_text = body if explicit_id else text
        # JIRA/Confluence 的 ticket 引用和页面导航不是需求 ID。
        if explicit_id and (
            len(explicit_id) > 32
            or _META_REQUIREMENT.match(body)
            or re.match(r"^getting issue details\b", body, re.IGNORECASE)
        ):
            explicit_id, body, raw_text = "", text, text
        if not explicit_id and _RATIONALE_BULLET.match(text):
            continue
        if not explicit_id and _DECISION_BULLET.match(text):
            continue
        if not explicit_id and text.rstrip().endswith(("?", "？")):
            continue
        if not explicit_id and _REFERENCE_BULLET.match(text) and not _STRONG_MODAL.search(text):
            continue
        if not explicit_id and _CATEGORY_BULLET.match(text):
            continue
        # 非需求章节里的项目符号通常是在解释设计、权衡或备选方案。
        # 只有出现 MUST/SHALL/SHOULD/required 这类强规范词时，才允许升格为需求；
        # 否则 "Manual registration would create friction" 会被误当成交付要求。
        if not explicit_id and kind not in {"requirements", "constraints"} and not _STRONG_MODAL.search(text):
            continue
        requirement_text, verification_method, verification_statement = _split_requirement_verification(raw_text)
        score = 0
        if explicit_id:
            score += 2
        if _MODAL.search(text):
            score += 1
        if _ACTION.search(text):
            score += 1
        if len(text) >= 40:
            score += 1
        if kind == "requirements":
            needed = 1 if any(
                phrase in section.title.lower()
                for phrase in ("work item", "action item", "implementation step")
            ) else 2
        elif kind == "constraints":
            needed = 1
        elif kind == "design":
            needed = 2
        else:
            needed = 2 if explicit_id else 2
        if allow_design and not explicit_id and not _STRONG_MODAL.search(text):
            continue
        if score < needed:
            continue
        workstream = classify_requirement_workstream(
            section.path, section.title, requirement_text[:200]
        )
        result.append(
            Requirement(
                id=explicit_id,
                text=requirement_text,
                section=section.key,
                section_uid=section.uid,
                line=item.line,
                workstream=workstream,
                explicit=bool(explicit_id),
                raw_text=raw_text,
                verification_method=verification_method,
                verification_statement=verification_statement,
                acceptance=_acceptance_from_statement(
                    verification_method, verification_statement
                ),
            )
        )
    return result


def _heading_requirements(section: Section) -> list[Requirement]:
    """识别“### 课程表 · FR-001 录入…”这类标题级需求。

    中文 SRS 常把需求 ID 放在小节标题中间，正文用条目描述前置条件/流程，
    而不是像 RFC 那样把 MUST 写进句子。只认标题里的显式 ID，不做自由猜测。
    """
    match = re.search(r"(?<![A-Za-z0-9])(?P<id>[A-Za-z][A-Za-z0-9]*[-_]\s*\d+)", section.title)
    if not match:
        return []
    requirement_id = normalize_requirement_id(match.group("id"))
    if any(item.text.strip().upper().startswith(requirement_id) for item in section.bullet_items):
        return []
    title_body = section.title[match.end():].strip(" ·:：-—")
    core_parts = []
    if title_body:
        core_parts.append(title_body)
    paragraph = _first_paragraph(section).strip()
    if paragraph and paragraph != section.title:
        core_parts.append(paragraph)
    text = normalize_whitespace("；".join(core_parts)).strip("； ")
    if not text or len(text) < 8:
        return []
    raw_parts = list(core_parts)
    raw_parts.extend(
        item.text.strip()
        for item in section.bullet_items[:8]
        if item.text.strip() and not _IGNORED_BULLET.match(item.text.strip())
    )
    raw_text = normalize_whitespace("；".join(raw_parts)).strip("； ")
    workstream = classify_requirement_workstream(
        section.path, section.title, text[:200]
    )
    return [
        Requirement(
            id=requirement_id,
            text=text,
            section=section.key,
            section_uid=section.uid,
            line=section.line,
            workstream=workstream,
            explicit=True,
            raw_text=f"{requirement_id} {raw_text}",
        )
    ]


def _paragraph_requirements(section: Section) -> list[Requirement]:
    result: list[Requirement] = []
    for paragraph in split_paragraphs(section.text):
        cleaned = _clean(paragraph)
        if len(cleaned) < 20 or _IGNORED_BULLET.match(cleaned):
            continue
        if re.match(r"^(?:[-*+]|\[[ xX]\])\s+", cleaned):
            continue
        for sentence in re.split(r"(?<=[.!?。！？])\s+", cleaned):
            if _META_REQUIREMENT.match(sentence):
                continue
            if _MODAL.search(sentence) and _ACTION.search(sentence):
                raw_text = sentence.strip()
                requirement_text, verification_method, verification_statement = (
                    _split_requirement_verification(raw_text)
                )
                result.append(
                    Requirement(
                        id="",
                        text=requirement_text,
                        section=section.key,
                        section_uid=section.uid,
                        line=section.line,
                        workstream=classify_requirement_workstream(
                            section.path, section.title, requirement_text[:200]
                        ),
                        explicit=False,
                        raw_text=raw_text,
                        verification_method=verification_method,
                        verification_statement=verification_statement,
                        acceptance=_acceptance_from_statement(
                            verification_method, verification_statement
                        ),
                    )
                )
    return result


def _short_normative_requirements(section: Section) -> list[Requirement]:
    """纯文本/单章节 SRS：从短规范句提取需求，保留原句作为来源。

    只用于“整份文档只有一个顶层章节”的轻量输入；多章节设计文档仍走
    既有章节分类，避免把概述里的短句扩散成需求。
    """
    result: list[Requirement] = []
    paragraphs = split_paragraphs(section.text) or [section.text]
    for paragraph in paragraphs:
        cleaned = _clean(paragraph)
        if len(cleaned) < 8 or _IGNORED_BULLET.match(cleaned):
            continue
        if _ACCEPTANCE_RE.search(cleaned):
            # 验收语句可能接在同一段的句号后面；先按整段切分，不能先按
            # 句号拆句，否则“验收：”会被当普通句子丢掉。
            candidate = cleaned
        else:
            candidate = re.split(r"(?<=[。！？.!?])\s*", cleaned, maxsplit=1)[0].strip()
        if not _STRONG_MODAL.search(candidate) or not _ACTION.search(candidate):
            continue
        requirement_text, method, statement = _split_requirement_verification(candidate)
        if len(requirement_text) < 6:
            continue
        # 一段里可能有多个“验收：”，必须全部保留，不能只取第一个匹配。
        acceptances = [
            part
            for match in _ACCEPTANCE_RE.finditer(candidate)
            for part in _acceptance_from_statement("验收", match.group("statement"))
        ]
        result.append(
            Requirement(
                id="",
                text=requirement_text,
                section=section.key,
                section_uid=section.uid,
                line=section.line,
                workstream=classify_requirement_workstream(
                    section.path, section.title, requirement_text[:200]
                ),
                explicit=False,
                raw_text=candidate,
                verification_method=method,
                verification_statement=statement,
                acceptance=acceptances,
            )
        )
    return result


def _narrative_topic(text: str) -> str:
    """从设计叙述段提取一个短主题，避免把整句话截断成任务标题。"""
    cleaned = _clean(text)
    actions = {
        "introduce": "引入",
        "add": "新增",
        "implement": "实现",
        "define": "定义",
        "support": "支持",
        "allow": "允许",
        "prevent": "防止",
        "validate": "校验",
        "expose": "暴露",
        "register": "注册",
        "enable": "启用",
        "disable": "关闭",
        "migrate": "迁移",
        "replace": "替换",
        "remove": "移除",
        "execute": "执行",
        "integrate": "集成",
    }
    match = re.search(
        r"\b(" + "|".join(actions) + r")\b\s+(.+)",
        cleaned,
        re.IGNORECASE,
    )
    if match:
        verb = match.group(1).lower()
        obj = re.split(
            r"(?:\.|;|,|\bwhich\b|\bthat\b|\bto avoid\b|\bper\b|\bso that\b|\bin order to\b)",
            match.group(2),
            maxsplit=1,
            flags=re.IGNORECASE,
        )[0]
        obj = re.sub(r"^(?:a|an|the)\s+", "", obj.strip(), flags=re.IGNORECASE)
        obj = _short_title(obj, 42)
        if obj:
            return f"{actions[verb]} {obj}"
    codes = re.findall(r"`([^`\n]{2,40})`", cleaned)
    if codes:
        code = codes[0].split()[0]
        if len(code) <= 28:
            return f"{code} 集成"
    return ""


def _design_section_title(section: Section, limit: int = 48) -> str:
    """为结构化规格的字段/记录章节生成可执行标题，避免“实现 Field: X 设计”。"""
    title = _short_title(section.title, limit)
    lower = title.strip().lower()
    if lower in _GENERIC_DESIGN_TITLES:
        return _GENERIC_DESIGN_TITLES[lower]
    impact = re.match(r"^(.*?)\s+impact$", lower)
    if impact:
        subject = impact.group(1).strip()
        labels = {
            "security": "安全",
            "performance": "性能",
            "upgrade": "升级",
            "developer": "开发者接口",
            "scalability": "可伸缩性",
            "documentation": "文档",
            "rest api": "REST API",
            "rpc api": "RPC API",
            "driver api": "Driver API",
        }
        return f"分析{labels.get(subject, subject)}影响并落实设计变更"
    match = re.match(r"^(?:field|字段)\s*:\s*(.+)$", title, re.IGNORECASE)
    if match:
        name = match.group(1).strip(" `")
        return f"定义 {name} 字段"
    parent = section.path[-2] if len(section.path) >= 2 else ""
    parent_title = _short_title(parent, 36) if parent else ""
    if lower in {
        "other", "general", "misc", "miscellaneous", "details",
        "additional notes", "其他", "补充说明",
    }:
        if parent_title:
            return f"补充 {parent_title}：边界与例外"
    if lower in {
        "fixed fields", "patterned fields", "fields", "properties",
        "headers", "parameters", "examples", "schema",
    }:
        if parent_title:
            return f"设计 {parent_title} / {title}：接口与约束"
    if "state" in parent_title.lower() or "状态" in parent_title:
        if re.fullmatch(r"[A-Z][A-Z0-9_]{1,24}", title.strip()):
            return f"定义 {title} 状态与迁移"
    if not title.startswith(("实现", "设计", "定义", "补齐", "补充")):
        return f"设计 {title}"
    return title


def _requirement_task_title(req_id: str, kind: str, text: str) -> str:
    """把需求句子转成动作导向的任务标题，避免 “REQ-001 must …” 式截断句。

    优先取强规范词之后的主句作为动作短语；条件从句（If/When）留在
    description 中，不再把整段条件塞进标题。否定型需求保留完整句子，
    避免把 “must not modify” 简写成含义相反的“修改”。
    """
    summary = normalize_whitespace(text)
    summary = re.sub(r"[*_`]", "", summary)
    summary = re.sub(r"^[^\w\u4e00-\u9fff]+", "", summary)
    modal = re.search(
        r"\b(must\s+not|should\s+not|cannot|must|shall|should|may)\b\s+(.+)",
        summary,
        flags=re.IGNORECASE,
    )
    if modal and "not" not in modal.group(1).lower() and modal.group(1).lower() != "cannot":
        clause = modal.group(2).strip()
        clause = re.sub(
            r"^(?:be\s+able\s+to|be|have\s+to|ensure\s+that)\s+",
            "",
            clause,
            flags=re.IGNORECASE,
        )
        clause = re.sub(r"^[^\w\u4e00-\u9fff]+", "", clause)
        candidate = _short_title(clause, 32)
        words = re.findall(r"[A-Za-z0-9]+", candidate)
        if len(candidate) >= 12 and (len(words) >= 2 or not words):
            summary = candidate
    summary = _short_title(summary, 32)
    prefixes = {
        "test": "验证",
        "docs": "文档更新",
        "release": "落实发布项",
        "design": "设计",
    }
    prefix = prefixes.get(kind, "实现")
    return f"{prefix} {req_id}：{summary}" if req_id else f"{prefix}：{summary}"


def _is_illustrative_code_block(block: CodeBlock, section: Section) -> bool:
    """判断代码块是不是示例/输出，而不是要实现的设计片段。

    真实规格里大量代码块是命令行输出、YAML/JSON 示例、Mermaid 时序图。
    把它们逐块变成实现任务会制造 "For the Resource" 这类不可执行任务。
    """
    lang = (block.lang or "").strip().lower()
    content = (block.content or "").strip()
    context = _clean(block.context or "")
    title = section.title.lower()
    if not content:
        return True
    if lang == "mermaid":
        return True
    if lang in _ILLUSTRATIVE_LANGS:
        return True
    if any(marker in title for marker in (
        "example", "sample", "demo", "quick start", "usage", "示例",
        "convention", "guideline", "best practice", "walkthrough", "pattern",
    )):
        return True
    # 无符号的短上下文代码块基本是标签 + 示例输出，不是可执行契约。
    if not iter_symbols([block]) and len(context) < 25:
        return True
    if _EXAMPLE_OUTPUT.search(content):
        return True
    # “For the Resource:” 这类标签即使上下文超过 25 字符，也仍是示例说明。
    context_label = context.lower().rstrip(":：")
    if (
        context_label in {"initialization (waiting)", "running", "what we have today"}
        or re.fullmatch(r"for (the|a|an) [a-z0-9 ._/-]{1,40}", context_label)
        or context_label.startswith("what will be returned as part of")
    ):
        return True
    return False


def _symbol_title(block: CodeBlock, section: Section, symbols: list[str]) -> str:
    if not symbols:
        return _design_section_title(section)
    context = (block.context or "").lower()
    primary = symbols[0]
    secondary = symbols[1] if len(symbols) > 1 else ""
    if primary:
        is_func = "func " in block.content.lower() or "function " in block.content.lower()
        if is_func:
            if primary.endswith("Plugin") or primary.startswith("Default"):
                return f"设计 {primary} 插件"
            return f"设计 {primary} 逻辑"
        if "interface" in block.content.lower() or primary.endswith("Plugin"):
            return f"定义 {primary} 接口"
        if "message " in block.content.lower() or "service " in block.content.lower():
            extra = f" 与 {secondary}" if secondary else ""
            return f"定义 {primary}{extra} 类型"
        if "extension" in context or "扩展点" in context:
            extra = f" 的 {secondary} 配置" if secondary else ""
            return f"扩展 {primary}{extra}"
        if "struct" in block.content.lower() or "type " in block.content.lower():
            extra = f" 与 {secondary}" if secondary and secondary not in {"Name", "Plugin"} else ""
            return f"定义 {primary}{extra} 类型"
        return f"设计 {primary} 相关逻辑"
    return _design_section_title(section)


def _estimate(kind: str, text: str, item_count: int, code_blocks: int) -> float:
    length = len(text)
    if kind == "requirement":
        # 再小的需求也要有澄清、实现、测试与评审的最小闭环。
        raw = max(1.0, 0.5 + min(1.5, length / 500))
    elif kind == "design":
        raw = 1.0 + min(2.0, length / 900 + code_blocks * 0.35 + item_count * 0.15)
    elif kind == "test":
        raw = 1.0 + min(2.0, length / 600 + item_count * 0.2)
    elif kind == "docs":
        raw = 1.0 + min(1.5, length / 800 + item_count * 0.15)
    elif kind == "release":
        raw = 1.0 + min(1.5, length / 1200 + item_count * 0.05)
    else:
        raw = 1.0
    return max(0.5, min(4.0, round(raw * 2) / 2))


def _priority(kind: str, workstream: str) -> str:
    if workstream in {"接口与契约", "核心实现"} or kind == "test":
        return "P0"
    if workstream == "发布与交付":
        return "P1"
    return "P1" if kind in {"design", "requirement"} else "P2"


def _merge_coarse_design_units(units: list[WorkUnit]) -> list[WorkUnit]:
    """把同一父章节下的叶子设计单元合并为工作包（仅 coarse 粒度）。

    细粒度任务保留每个子章节，利于追溯；coarse 面向管理评审，需要更少的
    WBS 工作包。这里把“父章节自身的概要设计”与“其下叶子子项”合并为一个
    工作包，父章节不再单独保留，避免同一个设计域出现两条重复任务。
    """
    if not units:
        return units
    keys = {unit.section_key for unit in units}
    leaf = [
        unit
        for unit in units
        if not any(
            other != unit.section_key and other.startswith(unit.section_key + " / ")
            for other in keys
        )
    ]
    groups: dict[tuple[str, str], list[WorkUnit]] = {}
    for unit in leaf:
        parts = [part.strip() for part in unit.section_key.split(" / ") if part.strip()]
        parent = " / ".join(parts[:-1]) if len(parts) > 1 else unit.section_key
        groups.setdefault((parent, unit.workstream), []).append(unit)

    merged_by_key: dict[str, WorkUnit] = {}
    consumed_parent_keys: set[str] = set()
    for (parent, workstream), group in groups.items():
        if len(group) < 2:
            continue
        parent_units = [
            unit
            for unit in units
            if unit.section_key == parent and unit.workstream == workstream
        ]
        if len(group) + len(parent_units) < 2:
            continue
        parent_title = parent.split(" / ")[-1].strip() or parent
        sources = []
        for unit in parent_units + group:
            for source in unit.sources:
                if source not in sources:
                    sources.append(source)
        acceptance: list[str] = []
        for unit in parent_units:
            acceptance.extend(unit.acceptance[:3])
        for unit in group:
            acceptance.extend(unit.acceptance[:2])
        description = "合并设计子项：" + "；".join(unit.title for unit in group)
        if parent_units:
            parent_context = "；".join(
                unit.description.strip() for unit in parent_units if unit.description.strip()
            )
            if parent_context:
                description = f"父章节设计：{parent_context}；{description}"
        effort = round(sum(unit.effort for unit in parent_units + group), 3)
        merged = WorkUnit(
            key=f"coarse:{parent}:{workstream}",
            title=f"设计工作包：{parent_title}（{len(group)} 个子项）",
            description=description[:2000],
            workstream=workstream,
            role=group[0].role,
            kind="design",
            priority=group[0].priority,
            effort=max(effort, 0.5),
            sources=sources,
            requirement_ids=sorted(
                {req for unit in parent_units + group for req in unit.requirement_ids}
            ),
            symbols=sorted({symbol for unit in parent_units + group for symbol in unit.symbols}),
            item_count=sum(max(1, unit.item_count) for unit in parent_units + group),
            section_key=parent,
            section_uid=(parent_units[0] if parent_units else group[0]).section_uid,
            section_line=min(unit.section_line for unit in parent_units + group),
            sequence_group=f"section:{parent}",
            tags=sorted(
                {tag for unit in parent_units + group for tag in unit.tags}
                | {"coarse-work-package"}
            ),
            acceptance=acceptance[:8],
            phase="design",
            milestone=(parent_units[0] if parent_units else group[0]).milestone,
            quality_gate=(parent_units[0] if parent_units else group[0]).quality_gate,
            estimate_basis=(
                f"粒度=coarse；父章节 {len(parent_units)} 个设计单元 + {len(group)} 个叶子子项，工作量求和"
            ),
            estimate_confidence="medium",
            risk_note=(parent_units[0] if parent_units else group[0]).risk_note,
            scope_paths=sorted(
                {path for unit in parent_units + group for path in unit.scope_paths}
            ),
        )
        merged_by_key[merged.key] = merged
        consumed_parent_keys.update(unit.key for unit in parent_units)

    result: list[WorkUnit] = []
    for unit in units:
        if unit.key in consumed_parent_keys:
            continue
        if unit not in leaf:
            result.append(unit)
            continue
        parent = unit.section_key
        parts = [part.strip() for part in unit.section_key.split(" / ") if part.strip()]
        if len(parts) > 1:
            parent = " / ".join(parts[:-1])
        merged = merged_by_key.get(f"coarse:{parent}:{unit.workstream}")
        if merged is None:
            result.append(unit)
        elif merged not in result:
            result.append(merged)
    return result


def _design_units(doc: SpecDocument, granularity: str) -> list[WorkUnit]:
    units: list[WorkUnit] = []
    seen_keys: set[str] = set()
    for section in doc.sections:
        if _classify_section(section) != "design":
            continue
        code_blocks = [
            block for block in section.code_blocks
            if block.content.strip() and not _is_illustrative_code_block(block, section)
        ]
        if code_blocks:
            for block in code_blocks:
                symbols = iter_symbols([block])
                title = _symbol_title(block, section, symbols)
                key = f"code:{section.key}:{block.line}:{title}"
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                description = (block.context or _first_paragraph(section) or section.title).strip()
                description = re.sub(
                    r"^(Specifically|In particular|More specifically|That is)[,:]\s*",
                    "",
                    description,
                    flags=re.IGNORECASE,
                ).rstrip(":：;；，,")
                if len(description) < 20:
                    description = (
                        f"{section.title}：{description or '实现该代码块定义的接口、状态或行为'}"
                    )
                workstream = classify_design_workstream(section.path, section.title)
                effort = _estimate("design", description + block.content, 1, 1)
                units.append(
                    WorkUnit(
                        key=key,
                        title=title,
                        description=description[:2000],
                        workstream=workstream,
                        role=role_for_workstream(workstream),
                        kind="design",
                        priority=_priority("design", workstream),
                        effort=effort,
                        sources=[_source(section, block.context_line or block.line, block.context)],
                        symbols=symbols,
                        item_count=1,
                        section_key=section.key,
                        section_uid=section.uid,
                        section_line=section.line,
                        sequence_group=f"section:{section.line}",
                        acceptance=_acceptance("design", description, [], symbols, title),
                        phase=_phase_for("design"),
                        quality_gate=_quality_gate_for("design"),
                        estimate_basis=_estimate_basis("design", description + block.content, 1, 1, effort),
                        estimate_confidence="medium",
                        risk_note=_risk_for("design", description, title),
                    )
                )
            continue

        bullets = [item for item in section.bullet_items if item.text and not _IGNORED_BULLET.match(item.text)]
        if granularity == "fine" and bullets:
            for item in bullets:
                text = _clean(item.text).rstrip(":：;；，,")
                if len(text) < 12 or not _ACTION.search(text):
                    continue
                title = _short_title(text)
                workstream = classify_design_workstream(section.path, section.title)
                units.append(
                    WorkUnit(
                        key=f"bullet:{section.key}:{item.line}",
                        title=title,
                        description=text[:2000],
                        workstream=workstream,
                        role=role_for_workstream(workstream),
                        kind="design",
                        priority=_priority("design", workstream),
                        effort=_estimate("requirement", text, 1, 0),
                        sources=[_source(section, item.line, text)],
                        item_count=1,
                        section_key=section.key,
                        section_uid=section.uid,
                        section_line=section.line,
                        acceptance=_acceptance("design", text, [], [], title),
                        phase=_phase_for("design"),
                        quality_gate=_quality_gate_for("design"),
                        estimate_basis=_estimate_basis("requirement", text, 1, 0, _estimate("requirement", text, 1, 0)),
                        estimate_confidence="medium",
                        risk_note=_risk_for("design", text, title),
                    )
                )
            continue

        paragraph = _first_paragraph(section)
        if len(paragraph) < 20 and not code_blocks:
            continue
        # 只有“设计叙述”型章节（Design Details/High-Level Design）才按自然段
        # 拆分子任务；如果已有子设计章节，父章节保留为基线，避免与子章节重复。
        design_paragraphs = [
            _clean(item) for item in split_paragraphs(section.text)
            if len(_clean(item)) >= 60
        ]
        has_design_child = any(
            child is not section
            and child.path[: len(section.path)] == section.path
            and _classify_section(child) == "design"
            for child in doc.sections
        )
        narrative_section = section.title.strip().lower() in {
            "design details", "high-level design", "detailed design", "technical design",
            "system design", "设计细节", "详细设计",
        }
        if (
            granularity != "fine"
            and not bullets
            and not has_design_child
            and narrative_section
            and len(design_paragraphs) >= 3
        ):
            for index, item in enumerate(design_paragraphs, start=1):
                offset = section.text.find(item)
                source_line = section.line + section.text[:offset].count("\n") if offset >= 0 else section.line
                aspect = _short_title(item, 48)
                topic = _narrative_topic(item)
                prefix = _design_section_title(section, 40)
                if topic:
                    title = f"{prefix}：{topic}"
                else:
                    title = f"{prefix}（第 {index} 部分）"
                units.append(
                    WorkUnit(
                        key=f"section-part:{section.key}:{index}",
                        title=title,
                        description=item[:2000],
                        workstream=classify_design_workstream(section.path, section.title),
                        role=role_for_workstream(classify_design_workstream(section.path, section.title)),
                        kind="design",
                        priority=_priority("design", classify_design_workstream(section.path, section.title)),
                        effort=_estimate("design", item, 1, 0),
                        sources=[_source(section, source_line, item)],
                        item_count=1,
                        section_key=section.key,
                        section_uid=section.uid,
                        section_line=section.line,
                        sequence_group=f"section:{section.line}",
                        acceptance=_acceptance("design", item, [], [], aspect),
                        phase=_phase_for("design"),
                        quality_gate=_quality_gate_for("design"),
                        estimate_basis=_estimate_basis("design", item, 1, 0, _estimate("design", item, 1, 0)),
                        estimate_confidence="medium",
                        risk_note=_risk_for("design", item, aspect),
                    )
                )
            continue
        title = _design_section_title(section, 48)
        workstream = classify_design_workstream(section.path, section.title)
        units.append(
            WorkUnit(
                key=f"section:{section.key}",
                title=title,
                description=(paragraph or section.title)[:2000],
                workstream=workstream,
                role=role_for_workstream(workstream),
                kind="design",
                priority=_priority("design", workstream),
                effort=_estimate("design", paragraph, len(bullets), len(section.code_blocks)),
                sources=[_source(section, section.line, paragraph)],
                item_count=max(1, len(bullets)),
                section_key=section.key,
                section_uid=section.uid,
                section_line=section.line,
                acceptance=_acceptance("design", paragraph, [], [], title),
                phase=_phase_for("design"),
                quality_gate=_quality_gate_for("design"),
                estimate_basis=_estimate_basis("design", paragraph, len(bullets), len(section.code_blocks), _estimate("design", paragraph, len(bullets), len(section.code_blocks))),
                estimate_confidence="low" if len(paragraph) < 80 else "medium",
                risk_note=_risk_for("design", paragraph, title),
            )
        )
    return units


def _scope_for_section(section: Section) -> str:
    """返回需求章节所属的设计范围（如 3.2），用于把实现任务锚定到设计任务。"""
    numbers: list[str] = []
    for part in section.path:
        match = re.match(r"^\d+(?:\.\d+)*", part.strip())
        if match:
            numbers.append(match.group(0))
    depth_two = [number for number in numbers if number.count(".") == 1]
    if depth_two:
        return depth_two[-1]
    if numbers:
        return numbers[-1]
    return section.key.split(" / ")[0]


def _derived_design_units(doc: SpecDocument, requirements: list[Requirement]) -> list[WorkUnit]:
    """当输入是纯 SRS、没有设计章节时，从需求分组派生必要的设计基线。

    这不是把需求改写成设计，而是为后续实现建立最小可执行的设计锚点：
    总体架构、组件边界和每个需求域的接口/状态/数据契约。
    """
    if not requirements:
        return []
    section_by_uid = {section.uid: section for section in doc.sections}
    groups: dict[str, list[Requirement]] = {}
    section_for_scope: dict[str, Section] = {}
    for req in requirements:
        section = section_by_uid.get(req.section_uid)
        if section is None:
            continue
        scope = _scope_for_section(section)
        groups.setdefault(scope, []).append(req)
        section_for_scope.setdefault(scope, section)
    if not groups:
        return []
    first_section = section_for_scope[sorted(groups)[0]]
    overall = WorkUnit(
        key="design:overall",
        title="总体设计：架构基线、组件边界与需求映射",
        description=(
            f"为 {len(requirements)} 条需求建立总体设计基线：组件边界、外部接口、"
            "数据与状态模型、失败路径、安全边界和需求到组件的映射；不改变需求语义。"
        ),
        workstream="接口与契约",
        role="api-engineer",
        kind="design",
        priority="P0",
        effort=min(12.0, max(3.0, 3.0 + len(requirements) * 0.012)),
        sources=[_source(first_section, first_section.line, first_section.title)],
        item_count=len(requirements),
        section_key=first_section.key,
        section_uid=first_section.uid,
        section_line=first_section.line,
        phase="design",
        milestone="M1 设计/契约冻结",
        quality_gate=_quality_gate_for("design", doc.title),
        estimate_basis=(
            "按需求规模估算总体设计：3.0 人日起 + 每条需求 0.012，上限 12.0；"
            f"本任务 {len(requirements)} 条需求。"
        ),
        estimate_confidence="medium",
        risk_note="这是从需求派生的最小设计基线；若输入没有设计章节，需在评审中确认组件边界和接口所有权。",
        tags=["design-scope:overall", "derived-design"],
    )
    units = [overall]
    for scope in sorted(groups):
        reqs = groups[scope]
        section = section_for_scope[scope]
        # 用设计域的父章节标题（如“3.2 HDTN Bundle Requirements”），
        # 而不是该域下第一个子章节标题，否则设计任务会只描述 BPv6 却覆盖整个 3.2 域。
        top_section = next(
            (
                candidate for candidate in doc.sections
                if candidate.path
                and candidate.path[-1].strip().startswith(scope + " ")
            ),
            section,
        )
        section = top_section
        text = section.title + " " + " ".join(req.text[:120] for req in reqs[:6])
        security = any(
            term in text.lower()
            for term in ("security", "安全", "bsp", "bib", "bcb", "crypto", "key")
        )
        workstream = "安全与合规" if security else "接口与契约"
        title = f"设计 {section.title}：接口、状态与数据契约"
        units.append(
            WorkUnit(
                key=f"design-scope:{scope}",
                title=title,
                description=(
                    f"针对 {scope} 的 {len(reqs)} 条需求定义组件内部边界、接口、"
                    "状态转换、数据契约、错误码和可测试性约束，并建立需求到设计的映射。"
                ),
                workstream=workstream,
                role=role_for_workstream(workstream),
                kind="design",
                priority="P0" if security else "P1",
                effort=min(12.0, max(2.0, 2.0 + len(reqs) * 0.08)),
                sources=[_source(section, section.line, section.title)],
                requirement_ids=[req.id for req in reqs if req.id],
                item_count=len(reqs),
                section_key=section.key,
                section_uid=section.uid,
                section_line=section.line,
                phase="design",
                milestone="M1 设计/契约冻结",
                quality_gate=_quality_gate_for("design", text),
                estimate_basis=(
                    f"按 {len(reqs)} 条需求所属设计域的接口/状态复杂度估算："
                    "2.0 人日起 + 每条需求 0.08，上限 12.0。"
                ),
                estimate_confidence="medium",
                risk_note="设计域由需求章节自动推导；若章节边界与组件边界不一致，应在设计评审中调整。",
                tags=[f"design-scope:{scope}", "derived-design"],
            )
        )
    return units


def _quality_gate_for(kind: str, text: str = "") -> str:
    lowered = text.lower()
    if kind == "design":
        gate = "设计评审通过：边界、接口、状态机、失败路径和需求映射均经评审"
    elif kind == "test":
        gate = "验证评审通过：方法、环境、数据、预期结果和证据归档明确"
    elif kind == "docs":
        gate = "文档评审通过：命令、配置、限制和升级/回滚步骤可复现"
    elif kind == "release":
        gate = "发布评审通过：版本、兼容性、回滚和放量/回退条件明确"
    else:
        gate = "代码评审通过，需求映射、异常路径和可观测性均有证据"
    if any(term in lowered for term in ("security", "加密", "密钥", "安全", "bsp", "bib", "bcb")):
        gate += "；安全评审覆盖密钥生命周期、威胁与滥用场景"
    if any(term in lowered for term in ("protocol", "bundle protocol", "convergence", "接口", "api", "schema", "状态机")):
        gate += "；接口/协议一致性测试通过"
    if any(term in lowered for term in ("performance", "latency", "throughput", "性能", "时延", "吞吐")):
        gate += "；性能基线达到规格阈值并留存压测报告"
    return gate


_VERIFICATION_BATCH_SIZE = 8


def _verification_effort(req: Requirement) -> float:
    """按验证方法估算单条需求的验证工作量。

    这里不使用实现测试的通用启发式：Inspection/Analysis 与 Test 的成本差异很大。
    基线是显式的工程假设，必须由历史数据校准；输出中仍标记为未校准。
    """
    method = (req.verification_method or "Test").strip().lower()
    base = {
        "inspection": 0.25,
        "analysis": 0.5,
        "demonstration": 0.5,
        "test": 0.75,
    }.get(method, 0.5)
    statement = req.verification_statement or req.text
    bonus = min(0.5, len(statement) / 1200 * 0.5)
    return max(0.25, round((base + bonus) * 4) / 4)


_ID_SERIES_RE = re.compile(r"([A-Za-z][A-Za-z0-9]*)-(\d+)")


def _audit_requirement_ids(requirements: list[Requirement]) -> list[str]:
    """审计显式需求 ID 的连续性。

    PDF/表格转换最常见的损坏不是“少一条”，而是跨页时整行被合并或吞掉；
    此时需求总数看起来正常，但 ID 序列会出现缺号。把缺号显式暴露给评审，
    比在模块里擅自补 ID 更安全。
    """
    series: dict[str, list[int]] = {}
    for req in requirements:
        if not req.explicit or not req.id:
            continue
        match = _ID_SERIES_RE.fullmatch(req.id)
        if not match:
            continue
        series.setdefault(match.group(1).upper(), []).append(int(match.group(2)))
    messages: list[str] = []
    for prefix, numbers in sorted(series.items()):
        if len(numbers) < 2:
            continue
        ordered = sorted(set(numbers))
        missing = sorted(set(range(ordered[0], ordered[-1] + 1)) - set(ordered))
        if not missing:
            continue
        runs: list[str] = []
        start = previous = missing[0]
        for number in missing[1:]:
            if number == previous + 1:
                previous = number
                continue
            runs.append(f"{start:03d}" if start == previous else f"{start:03d}–{previous:03d}")
            start = previous = number
        runs.append(f"{start:03d}" if start == previous else f"{start:03d}–{previous:03d}")
        detail = "、".join(runs[:6])
        if len(runs) > 6:
            detail += "…"
        messages.append(
            f"需求 ID 连续性审计：{prefix} 缺号 {detail}（{len(missing)} 个）；"
            "常见于 PDF/表格跨页丢行，请在源规格核对，禁止自动补号。"
        )
    return messages


def _verification_units(doc: SpecDocument, requirements: list[Requirement]) -> list[WorkUnit]:
    """从需求表的 Verification Method/Statement 生成验证任务。

    验证任务按“需求章节 + 验证方法 + 最多 8 条需求”分批。不能把整个协议章节
    压成一个覆盖几十条需求的验证任务，否则执行人无法在单次任务内完成环境准备、
    逐条取证和失败处理，覆盖矩阵也会退化为形式追溯。
    """
    by_section_method: dict[tuple[str, str], list[Requirement]] = {}
    for req in requirements:
        if req.verification_method and req.verification_statement:
            method = req.verification_method.strip()
            by_section_method.setdefault((req.section_uid, method), []).append(req)
    section_by_uid = {section.uid: section for section in doc.sections}
    result: list[WorkUnit] = []
    for (section_uid, method_label), reqs in by_section_method.items():
        section = section_by_uid.get(section_uid)
        if section is None:
            continue
        total = (len(reqs) + _VERIFICATION_BATCH_SIZE - 1) // _VERIFICATION_BATCH_SIZE
        for index in range(total):
            batch = reqs[index * _VERIFICATION_BATCH_SIZE : (index + 1) * _VERIFICATION_BATCH_SIZE]
            if len(batch) == 0:
                continue
            title = f"验证 {section.title}：{method_label}"
            if total > 1:
                title += f"（第 {index + 1}/{total} 批，{len(batch)} 条需求）"
            else:
                title += f"（{len(batch)} 条需求）"
            description_parts = [
                f"{req.id}：{req.verification_method}。{req.verification_statement}"
                for req in batch
            ]
            description = (
                f"按 {method_label} 方法验证 {section.title} 的 {len(batch)} 条需求；"
                "逐条记录输入、预期/实际结果和证据链接："
                + "；".join(description_parts)
            )[:12000]
            acceptance = [
                f"{req.id}：{text}"
                for req in batch
                for text in req.acceptance
                if str(text).strip()
            ]
            effort = sum(_verification_effort(req) for req in batch)
            source_refs = [
                _source(section, req.line, req.raw_text or req.text)
                for req in batch
            ]
            verification_text = " ".join(
                [section.title, description, section.text[:3000]]
                + [req.verification_statement for req in batch]
                + [req.text for req in batch]
                + [block.content[:1200] for block in section.code_blocks[:3]]
            )
            verification_statement = "；".join(
                f"{req.id}：{req.verification_statement or req.text[:220]}"
                for req in batch
            )[:1600]
            environment = infer_verification_environment(verification_text)
            commands = extract_verification_commands(verification_text)
            probes = extract_verification_probes(verification_text)
            for req in batch:
                for command in req.verification_commands:
                    if command not in commands:
                        commands.append(command)
                for probe in req.verification_probes:
                    if probe not in probes:
                        probes.append(probe)
            explicit_environments = [
                req.verification_environment.strip()
                for req in batch
                if req.verification_environment.strip()
            ]
            if explicit_environments:
                environment = "；".join(dict.fromkeys(explicit_environments))[:300]
            commands = commands[:6]
            probes = probes[:8]
            evidence = [
                f"{req.id}：记录验证方法、输入、预期/实际结果、环境与版本、证据链接。"
                for req in batch
            ]
            evidence.append(
                "验证记录可由未参与实现的评审人按同一环境复现；失败项必须有偏差单和关闭证据。"
            )
            priority = "P0" if any(
                term in (section.title + " " + req.text).lower()
                for req in batch
                for term in ("security", "安全", "bsp", "bib", "bcb")
            ) else "P1"
            result.append(
                WorkUnit(
                    key=f"verification::{section_uid}::{method_label.lower()}::{index + 1}",
                    title=title,
                    description=description,
                    workstream="测试与验证",
                    role="test-engineer",
                    kind="test",
                    priority=priority,
                    effort=effort,
                    sources=source_refs,
                    requirement_ids=[req.id for req in batch if req.id],
                    item_count=len(batch),
                    section_key=section.key,
                    section_uid=section_uid,
                    section_line=section.line,
                    acceptance=acceptance,
                    phase="verification",
                    milestone="验证基线",
                    quality_gate=_quality_gate_for("test", section.title + " " + description),
                    estimate_basis=(
                        f"{method_label} 方法基线："
                        + {
                            "inspection": "0.25",
                            "analysis": "0.5",
                            "demonstration": "0.5",
                            "test": "0.75",
                        }.get(method_label.lower(), "0.5")
                        + " 人日/条，含语句复杂度加 0–0.5；批次合计，未含返工。"
                    ),
                    estimate_confidence="medium" if len(batch) <= 8 else "low",
                    risk_note=(
                        f"验证方法来自需求表（{method_label}）；方法或环境未就绪时，"
                        "该任务应标记为阻塞而不是以单元测试替代系统级验证。"
                    ),
                    tags=[
                        "verification",
                        f"verification-method:{method_label.lower()}",
                        f"design-scope:{_scope_for_section(section)}",
                    ],
                    verification_method=method_label,
                    verification_statement=verification_statement,
                    verification_environment=environment,
                    verification_commands=commands,
                    verification_probes=probes,
                    evidence_required=evidence[:14],
                )
            )
    return result


def _verification_gap_units(
    doc: SpecDocument,
    requirements: list[Requirement],
    *,
    skip_requirement_ids: set[str] | None = None,
) -> list[WorkUnit]:
    """为没有 Verification Method/Statement 的显式需求生成验证缺口任务。

    这不是伪造验证结果，而是把“缺少验证契约”本身变成受控工作项，
    让发布门不能静默跨过未验证需求。
    """
    by_section: dict[str, list[Requirement]] = {}
    for req in requirements:
        if (
            req.id
            and req.id not in (skip_requirement_ids or set())
            and not (req.verification_method or req.verification_statement)
            # 测试需求本身就是验证交付，文档需求由文档评审交付；不要把它们
            # 再包一层“验证缺口补齐”，否则同一需求会出现两个验证任务。
            and classify_requirement_action(req.text or req.raw_text or "") == "核心实现"
        ):
            by_section.setdefault(req.section_uid, []).append(req)
    section_by_uid = {section.uid: section for section in doc.sections}
    result: list[WorkUnit] = []
    for section_uid, reqs in by_section.items():
        section = section_by_uid.get(section_uid)
        if section is None:
            continue
        result.append(
            WorkUnit(
                key=f"verification-gap::{section_uid}",
                title=f"验证缺口补齐：{section.title}（{len(reqs)} 条需求）",
                description=(
                    "以下需求在输入规格中没有可执行的 Verification Method/Statement，"
                    "需由需求所有者与验证负责人补齐方法、环境、测试数据、预期结果和证据归档要求："
                    + "；".join(req.id for req in reqs)
                )[:12000],
                workstream="测试与验证",
                role="test-engineer",
                kind="test",
                priority="P0",
                effort=min(3.0, max(0.5, len(reqs) * 0.5)),
                sources=[
                    _source(section, req.line, req.raw_text or req.text)
                    for req in reqs
                ],
                requirement_ids=[req.id for req in reqs],
                item_count=len(reqs),
                section_key=section.key,
                section_uid=section_uid,
                section_line=section.line,
                phase="verification",
                milestone="验证基线",
                quality_gate="验证契约评审通过：方法、环境、输入、预期结果和证据归档明确",
                estimate_basis=f"按 {len(reqs)} 条缺失验证语句的需求估算补齐工作量。",
                estimate_confidence="low",
                risk_note="输入规格缺少验证契约；不得用实现完成或单元测试替代系统级验证。",
                tags=["verification", "verification-gap", f"design-scope:{_scope_for_section(section)}"],
                verification_method="待明确",
                verification_statement="输入规格未给出可执行验证语句；本任务负责补齐验证契约。",
                verification_environment="",
                verification_commands=[],
                verification_probes=[],
                evidence_required=[
                    f"{req.id}：补齐验证方法、环境、输入、预期结果和证据归档要求。"
                    for req in reqs[:12]
                ],
            )
        )
    return result


def _verification_planning_units(
    doc: SpecDocument, design: list[WorkUnit]
) -> list[WorkUnit]:
    """设计大纲/RFC 没有测试章节时，补一个“验证方案”任务。

    这不是伪造测试结果，而是把“规格只有设计、没有验收方案”变成显式工作项，
    防止发布任务在没有验证的情况下被判为就绪。
    """
    if not design:
        return []
    source_refs: list[SourceRef] = []
    for unit in design[:6]:
        source_refs.extend(unit.sources[:1])
    if not source_refs:
        return []
    key = "verification-planning:derived"
    return [
        WorkUnit(
            key=key,
            title=f"制定验证方案：设计约束与端到端验收（{len(design)} 个工作包）",
            description=(
                "输入规格只给出设计/行为描述，没有独立测试计划或可执行验证语句。"
                "本任务负责把设计约束、接口契约和失败路径转成验证矩阵：明确测试层级、"
                "环境、测试数据、预期结果、负向用例和证据归档方式；不得用实现完成代替验证。"
            ),
            workstream="测试与验证",
            role="test-engineer",
            kind="test",
            priority="P0",
            effort=round(2.0 + min(5.0, len(design) * 0.35), 1),
            sources=source_refs[:6],
            requirement_ids=[],
            item_count=len(design),
            section_key=design[0].section_key,
            section_uid=design[0].section_uid,
            section_line=design[0].section_line,
            phase="verification",
            milestone="验证基线",
            quality_gate="验证方案评审通过：测试层级、环境、输入、预期结果与证据归档明确",
            estimate_basis=(
                f"按 {len(design)} 个设计工作包的验证规划估算：2.0 人日起 + 0.35 人日/包，"
                "上限 7.0；未含测试执行与缺陷修复。"
            ),
            estimate_confidence="low",
            risk_note="输入规格没有测试计划；本任务只负责补齐验证契约，不代表测试已执行。",
            tags=["verification", "verification-planning"],
            verification_method="待明确",
            verification_statement="输入规格只有设计描述，没有可执行验证语句；本任务负责建立验证矩阵。",
            verification_environment="",
            verification_commands=[],
            verification_probes=[],
            evidence_required=[
                "验证矩阵：设计工作包 → 验证层级 → 输入/预期结果 → 证据位置。",
                "验证方案评审记录与发布门阻塞状态。",
            ],
        )
    ]


def _test_units(doc: SpecDocument) -> list[WorkUnit]:
    units: list[WorkUnit] = []
    perf_re = re.compile(
        r"benchmark|performance|性能|基准|latency|延迟|p99|throughput|吞吐|degradation|退化",
        re.IGNORECASE,
    )
    test_sections = [section for section in doc.sections if _classify_section(section) == "test"]
    for section in test_sections:
        children = [
            child for child in test_sections
            if child is not section and section.path == child.path[: len(section.path)]
        ]
        if children:
            continue
        text = _first_paragraph(section)
        section_text = _clean_list_text(section.text)
        bullet_items = [item for item in section.bullet_items if item.text.strip()]
        bullets = [item.text for item in bullet_items]
        if not _substantive(text, bullets):
            continue

        title = _short_title(section.title, 48)
        title_lower = section.title.lower()
        is_planning = any(
            marker in title_lower
            for marker in ("test plan", "testing strategy", "test strategy", "测试计划", "验证计划")
        )
        display_title = f"验证计划：{title}" if is_planning else f"测试：{title}"
        normal_bullets = [item for item in bullet_items if not perf_re.search(item.text)]
        perf_bullets = [item for item in bullet_items if perf_re.search(item.text)]
        normal_text = section_text or text
        if normal_bullets and perf_bullets:
            # 集成测试里常夹一句“无性能退化”。把它拆成独立性能任务，
            # 避免整段集成场景被错误复制成性能验收。
            normal_text = section_text
            for item in perf_bullets:
                normal_text = normal_text.replace(_clean_list_text(item.text), " ")
            normal_text = _clean_list_text(normal_text)

        if normal_bullets or not perf_bullets:
            effort = _estimate("test", normal_text + " ".join(item.text for item in normal_bullets), len(normal_bullets), 0)
            source_line = normal_bullets[0].line if normal_bullets else section.line
            source_quote = normal_bullets[0].text if normal_bullets else normal_text
            units.append(
                WorkUnit(
                    key=f"test:{section.key}",
                    title=display_title,
                    description=_tidy_text(normal_text or "；".join(item.text for item in normal_bullets) or section.title)[:2000],
                    workstream="测试与验证",
                    role=role_for_workstream("测试与验证"),
                    kind="test",
                    priority="P0",
                    effort=effort,
                    sources=[_source(section, source_line, source_quote)],
                    item_count=max(1, len(normal_bullets)),
                    section_key=section.key,
                    section_uid=section.uid,
                    section_line=section.line,
                    acceptance=_acceptance("test", normal_text, [item.text for item in normal_bullets], [], title),
                    phase="design" if is_planning else _phase_for("test"),
                    quality_gate=_quality_gate_for("test"),
                    estimate_basis=_estimate_basis("test", normal_text, len(normal_bullets), 0, effort),
                    estimate_confidence="medium",
                    risk_note=_risk_for("test", normal_text, title),
                    tags=["verification-planning"] if is_planning else [],
                )
            )

        if perf_bullets:
            perf_item = perf_bullets[0]
            perf_text = "；".join(
                item.text for item in perf_bullets
                if "test/integration" not in item.text
            )
            # 把同章节里真正的 benchmark/性能基线引用补进性能任务，
            # 防止只拿到一句“无显著性能退化”而没有可执行基准。
            benchmark_lines: list[str] = []
            seen_benchmark_text = {re.sub(r"[`\s]+", " ", perf_text).strip().lower()}
            for raw_line in section.text.splitlines():
                if re.search(r"benchmark|performance|性能基线|perf", raw_line, re.IGNORECASE):
                    cleaned_line = normalize_whitespace(_clean(raw_line))
                    key = re.sub(r"[`\s]+", " ", cleaned_line).strip().lower()
                    if cleaned_line and key not in seen_benchmark_text:
                        benchmark_lines.append(cleaned_line)
                        seen_benchmark_text.add(key)
            benchmark_text = "；".join(benchmark_lines[:3])
            if benchmark_text and re.sub(r"[`\s]+", " ", benchmark_text).strip().lower() in re.sub(
                r"[`\s]+", " ", perf_text
            ).strip().lower():
                benchmark_text = ""
            description = _tidy_text(f"{perf_text} {benchmark_text}".strip())
            sources = [_source(section, perf_item.line, perf_item.text)]
            effort = 1.0 if len(description) < 120 else 1.5
            benchmark_name = ""
            match = re.search(r"\b(?:Benchmark|Test)[A-Za-z0-9_]+\b", description)
            if match:
                benchmark_name = match.group(0)
            perf_acceptance = _acceptance(
                "test", description, [item.text for item in perf_bullets], [], "性能与可扩展性验证"
            )
            if benchmark_name:
                perf_acceptance.append(f"运行 {benchmark_name} 基线并与历史结果对比，记录 p50/p99 或规格声明的阈值。")
            perf_acceptance.append("记录 benchmark 基线、阈值与回归对比，未达到阈值时阻塞发布。")
            units.append(
                WorkUnit(
                    key=f"test-perf:{section.key}",
                    title="测试：性能与可扩展性验证",
                    description=(_tidy_text(description) or perf_text or section.title)[:2000],
                    workstream="测试与验证",
                    role="test-engineer",
                    kind="test",
                    priority="P1",
                    effort=effort,
                    sources=sources,
                    item_count=max(1, len(perf_bullets)),
                    section_key=section.key,
                    section_uid=section.uid,
                    section_line=perf_item.line,
                    acceptance=perf_acceptance,
                    phase=_phase_for("test"),
                    quality_gate=_quality_gate_for("test"),
                    estimate_basis=_estimate_basis("test", description, len(perf_bullets), 0, effort),
                    estimate_confidence="low" if not benchmark_text else "medium",
                    risk_note="性能基线需要真实集群/基准环境；规格未给出阈值时需要先做基线测量。" if not benchmark_text else _risk_for("test", description, "性能"),
                )
            )
    return units


def _docs_units(doc: SpecDocument) -> list[WorkUnit]:
    units: list[WorkUnit] = []
    docs_sections = [section for section in doc.sections if _classify_section(section) == "docs"]
    for section in docs_sections:
        # 只从最上层的文档/可观测性章节生成任务，子问题作为同一交付物的一部分。
        has_docs_parent = any(
            other is not section and other.path == section.path[: len(other.path)]
            for other in docs_sections
        )
        if has_docs_parent:
            continue
        descendants = [
            other for other in docs_sections
            if other is not section
            and section.path == other.path[: len(section.path)]
            and not other.title.strip().endswith(("?", "？"))
        ]
        parts: list[str] = []
        bullets: list[str] = []
        for item_section in [section] + descendants:
            if item_section is section:
                text = _clean_list_text(item_section.text)
            else:
                text = _first_paragraph(item_section)
            if text:
                parts.append(text)
            bullets.extend(_clean_list_text(item.text) for item in item_section.bullet_items if item.text)
        if not parts and not bullets:
            continue
        if not _substantive("；".join(parts), bullets):
            continue
        title = _short_title(section.title, 48)
        text_all = "；".join(parts)
        # 指标、事件、condition 属于可观测性实现，不应只落在文档任务里。
        # 但“Document the metric”只是文档动作，不能仅因出现 metric 就生成
        # 一个“可观测性实现”任务；必须有明确的实现动词。
        obs_impl_signal = re.search(
            r"\b(emit|expose|instrument|record|increment|track|publish|report|generate|implement)\b"
            r"[^.;]{0,100}\b(metric|counter|event|condition|dashboard|alert|trace|span|log)\b",
            text_all,
            re.IGNORECASE,
        ) or re.search(
            r"\bnew\b[\s\S]{0,160}\b(metric|counter|event|condition)\b"
            r"|\b(metric|counter|event|condition)\b[\s\S]{0,80}\b(added|introduced|exposed|emitted|registered)\b"
            r"|\b(introduce|add|expose|emit|register)\b[\s\S]{0,80}\b(metric|counter|event|condition)\b",
            text_all,
            re.IGNORECASE,
        )
        if obs_impl_signal:
            obs_acceptance = _acceptance("requirement", text_all, bullets, [], f"可观测性实现：{title}")
            obs_acceptance.insert(
                0,
                "实现并验证指标、事件或 condition 的名称、触发条件与查询方式，测试环境可实际观测。",
            )
            obs_effort = _estimate("requirement", text_all, len(bullets), 0)
            units.append(
                WorkUnit(
                    key=f"observability:{section.uid}",
                    title=f"可观测性实现：{title}",
                    description=_tidy_text(text_all)[:2000],
                    workstream="文档与可观测性",
                    role="core-engineer",
                    kind="observability",
                    priority="P0",
                    effort=obs_effort,
                    sources=[_source(section, section.line, parts[0] if parts else (bullets[0] if bullets else ""))],
                    item_count=max(1, len(bullets)),
                    section_key=section.key,
                    section_uid=section.uid,
                    section_line=section.line,
                    acceptance=obs_acceptance[:14],
                    phase=_phase_for("observability"),
                    quality_gate=_quality_gate_for("observability"),
                    estimate_basis=_estimate_basis("requirement", text_all, len(bullets), 0, obs_effort),
                    estimate_confidence="medium",
                    risk_note=_risk_for("requirement", text_all, title),
                )
            )
        effort = _estimate("docs", text_all, len(bullets), 0)
        units.append(
            WorkUnit(
                key=f"docs:{section.uid}",
                title=f"文档与可观测性：{title}",
                description=_tidy_text("；".join(part.rstrip(":：") for part in parts) or "；".join(bullets[:3]))[:2000],
                workstream="文档与可观测性",
                role="docs-engineer",
                kind="docs",
                priority="P1",
                effort=effort,
                sources=[_source(section, section.line, parts[0] if parts else (bullets[0] if bullets else ""))],
                item_count=max(1, len(bullets)),
                section_key=section.key,
                section_uid=section.uid,
                section_line=section.line,
                acceptance=_acceptance("docs", "；".join(parts), bullets, [], title),
                phase=_phase_for("docs"),
                quality_gate=_quality_gate_for("docs"),
                estimate_basis=_estimate_basis("docs", text_all, len(bullets), 0, effort),
                estimate_confidence="medium",
                risk_note=_risk_for("docs", text_all, title),
            )
        )
    return units


def _release_units(doc: SpecDocument) -> list[WorkUnit]:
    units: list[WorkUnit] = []
    sections = [section for section in doc.sections if _classify_section(section) == "release"]
    # 只保留真正的交付/毕业/发布/版本兼容章节，避免把 PRR 的每个问答都变成任务。
    sections = [
        section for section in sections
        if re.search(
            r"graduation|signoff|release|rollout|version skew|version-skew|upgrade|downgrade|"
            r"毕业|发布|上线|回滚|版本偏移|升级|降级",
            section.title,
            re.IGNORECASE,
        )
    ]
    selected_ids = {section.uid for section in sections}
    for section in sections:
        # 父章节已经覆盖子章节时，不再为每个 PRR 问答单独建任务。
        has_release_parent = any(
            other.uid in selected_ids
            and other is not section
            and section.path[: len(other.path)] == other.path
            for other in sections
        )
        if has_release_parent:
            continue
        descendants = [
            child for child in doc.sections
            if child is not section and section.path == child.path[: len(section.path)]
        ]
        texts: list[str] = []
        bullets: list[str] = []
        source_section = section
        for item_section in [section] + descendants:
            item_text = _clean_list_text(item_section.text)
            if (
                item_section is not section
                and item_text
                and not item_section.title.strip().endswith(("?", "？"))
                and len(item_section.title) <= 40
            ):
                parts = [part.strip() for part in item_text.split("；") if part.strip()]
                item_text = "；".join(f"{item_section.title}：{part}" for part in parts)
            if item_text and not any(item_text in existing or existing in item_text for existing in texts):
                texts.append(item_text)
                if source_section is section and item_section is not section:
                    source_section = item_section
            bullets.extend(
                (f"{item_section.title}: " if item_section is not section else "") + _clean_list_text(item.text)
                for item in item_section.bullet_items
                if item.text
            )
        text = "；".join(texts)
        if not _substantive(text, bullets):
            continue
        title = _short_title(section.title, 52)
        text_all = " ".join([text, *bullets])
        effort = _estimate("release", text_all, len(bullets), 0)
        units.append(
            WorkUnit(
                key=f"release:{section.uid}",
                title=f"发布与交付：{title}",
                description=_tidy_text(text)[:2000] or section.title,
                workstream="发布与交付",
                role="release-manager",
                kind="release",
                priority="P1",
                effort=effort,
                sources=[_source(source_section, source_section.line, text or (bullets[0] if bullets else section.title))],
                item_count=max(1, len(bullets)),
                section_key=section.key,
                section_uid=section.uid,
                section_line=section.line,
                acceptance=_acceptance("release", text, bullets, [], title),
                phase=_phase_for("release"),
                quality_gate=_quality_gate_for("release"),
                estimate_basis=_estimate_basis("release", text_all, len(bullets), 0, effort),
                estimate_confidence="low" if len(text_all) < 120 else "medium",
                risk_note=_risk_for("release", text_all, title),
            )
        )
    return units


def _merge_requirement_batch(batch: list[WorkUnit], batch_no: int, batch_total: int) -> WorkUnit:
    """把一个章节的需求合并成 3–8 条的批次；不做 5 人日封顶。"""
    if len(batch) == 1:
        return batch[0]
    section_title = batch[0].section_key.split(" / ")[-1].strip()
    title = f"实现 {section_title}（第 {batch_no}/{batch_total} 批，{len(batch)} 条需求）"
    description = "；".join(unit.description for unit in batch)[:12000]
    acceptance: list[str] = []
    for unit in batch:
        req_id = unit.requirement_ids[0] if unit.requirement_ids else unit.title
        # 只汇总各需求已经显式带有的验收；没有就保持空，不补模板句。
        for text in unit.acceptance:
            acceptance.append(f"{req_id}：{text[:220]}")
    workstream = Counter(unit.workstream for unit in batch).most_common(1)[0][0]
    role = role_for_workstream(workstream)
    return WorkUnit(
        key=(
            f"req-batch:{batch[0].section_uid or batch[0].section_key}:"
            f"{batch[0].workstream}:{batch_no}"
        ),
        title=title,
        description=description,
        workstream=workstream,
        role=role,
        kind="requirement",
        priority="P1",
        effort=sum(unit.effort for unit in batch),
        sources=[source for unit in batch for source in unit.sources],
        requirement_ids=[req_id for unit in batch for req_id in unit.requirement_ids],
        item_count=len(batch),
        section_key=batch[0].section_key,
        section_uid=batch[0].section_uid,
        section_line=min(unit.section_line for unit in batch),
        acceptance=acceptance[:14],
        phase=_phase_for("requirement"),
        quality_gate=_quality_gate_for("requirement", description),
        estimate_basis=f"按批次内 {len(batch)} 条需求逐条估算，工期为各条之和，不设 5 人日封顶。",
        estimate_confidence="low" if len(batch) >= 5 else "medium",
        risk_note=(
            f"本批次含 {len(batch)} 条需求，不能作为一个不可分割的交付物；"
            "实现和验证必须能逐条回填覆盖矩阵。"
            + (
                "批次跨多个工作流，需指定一名主责并明确协作角色。"
                if len({unit.workstream for unit in batch}) > 1
                else ""
            )
        ),
        tags=list(dict.fromkeys(tag for unit in batch for tag in unit.tags)),
    )


def _merge_verification_pair(left: WorkUnit, right: WorkUnit) -> WorkUnit:
    """合并两个相邻验证单元，保留需求 ID 和可复核的验证记录要求。"""
    requirement_ids = left.requirement_ids + right.requirement_ids
    description = (left.description + "；" + right.description)[:12000]
    acceptance = list(left.acceptance[:6]) + list(right.acceptance[:6])
    return WorkUnit(
        key=f"verification-merged:{left.key}+{right.key}",
        title=f"验证合并批次（{len(requirement_ids)} 条需求）",
        description=description,
        workstream="测试与验证",
        role="test-engineer",
        kind="test",
        priority="P0" if "P0" in (left.priority, right.priority) else "P1",
        effort=left.effort + right.effort,
        sources=left.sources + right.sources,
        requirement_ids=requirement_ids,
        item_count=left.item_count + right.item_count,
        section_key=left.section_key,
        section_uid=left.section_uid,
        section_line=left.section_line,
        acceptance=acceptance[:14],
        phase="verification",
        milestone="验证基线",
        quality_gate=_quality_gate_for("test", left.title + " " + right.title),
        estimate_basis="合并相邻验证章节，工期为各验证活动之和。",
        estimate_confidence="low",
        risk_note="合并仅用于控制任务数量；每条需求仍按原验证方法独立执行。",
        tags=list(dict.fromkeys(left.tags + right.tags + ["verification"])),
        verification_method=(
            left.verification_method
            if left.verification_method == right.verification_method
            else "、".join(sorted({left.verification_method, right.verification_method} - {""}))
        ),
        verification_statement=(left.verification_statement + "；" + right.verification_statement)[:1600],
        verification_environment="、".join(
            sorted({left.verification_environment, right.verification_environment} - {""})
        ),
        verification_commands=list(dict.fromkeys(left.verification_commands + right.verification_commands))[:6],
        verification_probes=list(dict.fromkeys(left.verification_probes + right.verification_probes))[:8],
        evidence_required=list(dict.fromkeys(left.evidence_required + right.evidence_required))[:14],
    )


def _merge_verification_units(units: list[WorkUnit], target_count: int) -> list[WorkUnit]:
    """把相邻验证单元合并到预算内，优先合并最小的相邻单元。

    合并只用于显式的小任务预算，默认不启用。即使启用，也不允许把两个批次
    合并成超过 12 条需求的“超级验证任务”：验证必须能在一个迭代内完成并
    逐条取证。若预算低于可合并的下限，宁可保留更多任务并给出警告，也不
    牺牲可执行性。

    验证缺口任务不参与合并：一旦和正常验证任务合并，覆盖矩阵会把正常需求
    误判为“无验证契约”。
    """
    gaps = [unit for unit in units if "verification-gap" in unit.tags]
    normal = [unit for unit in units if "verification-gap" not in unit.tags]
    target_count = max(1, target_count - len(gaps))
    merged = list(normal)
    max_items = 12
    while len(merged) > target_count and len(merged) > 1:
        candidates = [
            index
            for index in range(len(merged) - 1)
            if merged[index].item_count + merged[index + 1].item_count <= max_items
        ]
        if not candidates:
            break
        best_index = min(
            candidates,
            key=lambda index: merged[index].item_count + merged[index + 1].item_count,
        )
        left = merged[best_index]
        right = merged[best_index + 1]
        merged[best_index : best_index + 2] = [_merge_verification_pair(left, right)]
    return merged + gaps


def _derived_delivery_units(
    doc: SpecDocument, requirements: list[Requirement], design_count: int = 0
) -> tuple[list[WorkUnit], list[WorkUnit]]:
    """纯 SRS/设计大纲没有文档或发布章节时，补最小但可验收的交付任务。

    设计型 RFC 可能没有显式需求 ID，但仍有接口、行为和发布边界；
    不能因为没有需求条目就完全不生成文档/发布任务。
    """
    if not requirements and not design_count:
        return [], []
    section_by_uid = {section.uid: section for section in doc.sections}
    first_req = requirements[0] if requirements else None
    first_section = (
        section_by_uid.get(first_req.section_uid) if first_req is not None else None
    )
    if first_section is None:
        candidates = [
            section
            for section in doc.sections
            if section.level > 1 and _substantive(section.text, [i.text for i in section.bullet_items])
        ]
        first_section = candidates[0] if candidates else (doc.sections[0] if doc.sections else None)
    if first_section is None:
        return [], []
    delivery_scale = max(len(requirements), design_count, 1)
    derived_source = SourceRef(
        section=first_section.title,
        heading_path=list(first_section.path or [first_section.title]),
        line=first_section.line,
        # 派生任务也要能回到真实规格行；quote 用章节标题原文，
        # “派生说明”写在 derived 标记和任务描述里，不能把说明伪装成原文。
        quote=first_section.title,
        derived=True,
    )
    docs = [
        WorkUnit(
            key="docs:derived",
            title="交付文档：安装、配置、接口与需求追溯说明",
            description=(
                f"为 {doc.title} 编写可执行交付文档：安装/构建、配置项、外部接口、"
                "运行限制、错误处理、需求追溯索引和验证入口；文档必须能由未参与开发的人复现。"
            ),
            workstream="文档与可观测性",
            role="docs-engineer",
            kind="docs",
            priority="P1",
            effort=round(2.0 + min(8.0, delivery_scale * 0.015 + len(doc.sections) * 0.02), 1),
            sources=[derived_source],
            item_count=1,
            section_key=first_section.key,
            section_uid=first_section.uid,
            section_line=first_section.line,
            acceptance=[
                "交付文档已写入工作区，包含安装/构建、配置项、外部接口、运行限制、错误处理和验证入口。",
                "需求追溯索引与验证入口可用于复核；未参与开发的人可按文档在当前环境复现。",
            ],
            phase="delivery",
            milestone="M4 发布就绪",
            quality_gate=_quality_gate_for("docs", doc.title),
            estimate_basis=(
                f"按交付文档规模估算：2.0 人日起 + 需求数×0.015 + 章节数×0.02，"
                f"上限 10.0；本任务 {delivery_scale} 个工作单元、{len(doc.sections)} 个章节。"
            ),
            estimate_confidence="medium",
            risk_note="文档任务由纯 SRS 派生；若输入存在专门文档章节，应以其为准。",
            tags=["derived-delivery"],
        )
    ]
    release = [
        WorkUnit(
            key="release:derived",
            title="发布准备与验收基线",
            description=(
                "完成集成验证、需求覆盖核对、发布检查清单、版本与兼容性说明、"
                "回滚/回退条件和验收签字；发布前必须确认没有未关闭的 P0 需求或验证缺口。"
            ),
            workstream="发布与交付",
            role="release-manager",
            kind="release",
            priority="P0",
            effort=round(2.0 + min(6.0, delivery_scale * 0.01), 1),
            sources=[derived_source],
            item_count=1,
            section_key=first_section.key,
            section_uid=first_section.uid,
            section_line=first_section.line,
            acceptance=[
                "集成验证与需求覆盖核对已完成，发布检查清单、版本与兼容性说明、回滚条件已写入工作区。",
                "发布前没有未关闭的 P0 需求或验证缺口，并保留了可复核的验收记录。",
            ],
            phase="delivery",
            milestone="M4 发布就绪",
            quality_gate=_quality_gate_for("release", doc.title),
            estimate_basis=(
                f"按发布验收规模估算：2.0 人日起 + 需求数×0.01，上限 8.0；"
                f"本任务 {delivery_scale} 个工作单元。"
            ),
            estimate_confidence="medium",
            risk_note="发布任务由纯 SRS 派生；需在发布评审中确认环境与责任边界。",
            tags=["derived-delivery"],
        )
    ]
    return docs, release


def _merge_work_units(left: WorkUnit, right: WorkUnit) -> WorkUnit:
    """预算兜底合并两个工作单元，保留需求、验收和来源，不截断追溯。"""
    tags = list(dict.fromkeys(list(left.tags) + list(right.tags) + ["budget-merged"]))
    return WorkUnit(
        key=f"budget:{left.key}+{right.key}",
        title=_short_title(f"{left.title}；{right.title}", 52),
        description=(left.description.rstrip() + "\n" + right.description.rstrip()).strip(),
        workstream=left.workstream,
        role=left.role,
        kind=left.kind,
        priority=left.priority if left.priority == "P0" or right.priority != "P0" else right.priority,
        effort=round(min(10.0, float(left.effort) + float(right.effort)), 1),
        sources=list(
            {
                (source.section, tuple(source.heading_path), source.line, source.quote, source.derived): source
                for source in (list(left.sources) + list(right.sources))
            }.values()
        ),
        requirement_ids=list(
            dict.fromkeys(list(left.requirement_ids) + list(right.requirement_ids))
        ),
        symbols=list(dict.fromkeys(list(left.symbols) + list(right.symbols))),
        item_count=int(left.item_count or 0) + int(right.item_count or 0),
        section_key=left.section_key or right.section_key,
        section_uid=left.section_uid or right.section_uid,
        section_line=min(
            [line for line in (left.section_line, right.section_line) if line > 0],
            default=0,
        ),
        sequence_group=left.sequence_group or right.sequence_group,
        tags=tags,
        acceptance=list(dict.fromkeys(list(left.acceptance) + list(right.acceptance))),
        phase=left.phase,
        milestone=left.milestone or right.milestone,
        quality_gate=left.quality_gate or right.quality_gate,
        estimate_basis=(
            f"预算合并：{left.key} + {right.key}；保留需求、验收和来源。"
        ),
        estimate_confidence="low",
        risk_note=(left.risk_note or right.risk_note),
        scope_paths=list(dict.fromkeys(list(left.scope_paths) + list(right.scope_paths))),
        verification_method=left.verification_method or right.verification_method,
        verification_statement=left.verification_statement or right.verification_statement,
        verification_environment=(
            left.verification_environment or right.verification_environment
        ),
        verification_commands=list(
            dict.fromkeys(list(left.verification_commands) + list(right.verification_commands))
        ),
        verification_probes=list(
            dict.fromkeys(list(left.verification_probes) + list(right.verification_probes))
        ),
        evidence_required=list(
            dict.fromkeys(list(left.evidence_required) + list(right.evidence_required))
        ),
    )


def _enforce_hard_budget(units: list[WorkUnit], max_tasks: int) -> tuple[list[WorkUnit], list[str]]:
    """按最大任务数硬性合并工作单元；返回不超过预算的列表与合并警告。

    合并优先级：同需求集合 > 同工作流同阶段 > 同类同阶段 > 同类 > 同阶段。
    需求 ID、验收、来源全部并集，绝不为了预算丢需求；跨需求合并会被计数
    并显式警告（budget-merged 标签），评审时需逐需求核对验收责任。
    """
    merged = list(units)
    cross_requirement_merges = 0
    while max_tasks > 0 and len(merged) > max_tasks:
        best: tuple[int, int, int] | None = None
        for index in range(len(merged) - 1):
            left, right = merged[index], merged[index + 1]
            left_reqs = set(left.requirement_ids)
            right_reqs = set(right.requirement_ids)
            same_reqs = bool(left_reqs) and left_reqs == right_reqs
            same_stream = (
                left.workstream == right.workstream and left.phase == right.phase
            )
            same_kind = left.kind == right.kind
            same_phase = left.phase == right.phase
            affinity = (
                0 if same_reqs else
                1 if same_stream else
                2 if same_kind and same_phase else
                3 if same_kind else
                4 if same_phase else
                5
            )
            candidate = (affinity, left.item_count + right.item_count, index)
            if best is None or candidate < best:
                best = candidate
        if best is None:
            break
        index = best[2]
        left, right = merged[index], merged[index + 1]
        if (left.requirement_ids or right.requirement_ids) and set(
            left.requirement_ids
        ) != set(right.requirement_ids):
            cross_requirement_merges += 1
        merged[index : index + 2] = [_merge_work_units(left, right)]
    warnings: list[str] = []
    if cross_requirement_merges:
        warnings.append(
            f"硬预算合并中有 {cross_requirement_merges} 次跨需求合并（budget-merged 标签）；"
            "这些任务的验收责任覆盖多个需求，评审时需逐需求核对。"
        )
    return merged, warnings


def _coalesce(units: list[WorkUnit], max_tasks: int) -> tuple[list[WorkUnit], list[str]]:
    warnings: list[str] = []
    requirement_units = [unit for unit in units if unit.kind == "requirement"]
    verification_units = [
        unit for unit in units if unit.kind != "requirement" and "verification" in unit.tags
    ]
    non_verification_units = [
        unit for unit in units if unit.kind != "requirement" and "verification" not in unit.tags
    ]
    # 按“章节 + 工作流”分组：同一章节内跨 CLI、数据、安全等角色的需求不能
    # 被合成一个由单一角色执行的大批次，否则会丢失专业分工和验收责任。
    ordered_keys: list[tuple[str, str]] = []
    grouped: dict[tuple[str, str], list[WorkUnit]] = {}
    for unit in requirement_units:
        key = (unit.section_uid or unit.section_key, unit.workstream)
        if key not in grouped:
            ordered_keys.append(key)
            grouped[key] = []
        grouped[key].append(unit)

    def build_groups(chunk_size: int) -> list[WorkUnit]:
        result: list[WorkUnit] = []
        for key in ordered_keys:
            group = grouped[key]
            total = (len(group) + chunk_size - 1) // chunk_size
            for index in range(total):
                batch = group[index * chunk_size : (index + 1) * chunk_size]
                result.append(_merge_requirement_batch(batch, index + 1, total))
        return result

    chunk_size = 8
    if len(requirement_units) <= 16:
        # 小体量/中等体量规格先保持“一条需求一个实现任务”，这样
        # 任务可以独立指派、独立验收，不会出现一个批次里 7 条需求
        # 却由同一个 Agent 串行吞下的上下文爆炸。只有需求数量超过
        # 16 条时才进入 3–8 条批次，控制任务总量。
        requirement_groups = list(requirement_units)
    else:
        requirement_groups = build_groups(chunk_size)
    merged_units = non_verification_units + requirement_groups + verification_units
    if max_tasks <= 0:
        return merged_units, warnings
    if len(merged_units) <= max_tasks:
        return merged_units, warnings
    if len(merged_units) > max_tasks:
        # 需求批次仍超预算时，先合并验证章节；验证任务本来就是按章节聚合的。
        verification = list(verification_units)
        non_verification = list(non_verification_units)
        verification_budget = max(
            1, max_tasks - len(non_verification) - len(requirement_groups)
        )
        verification = _merge_verification_units(verification, verification_budget)
        merged_units = non_verification + requirement_groups + verification
    if len(merged_units) > max_tasks:
        # 最后才放宽需求批次大小；这是预算兜底，不改变“需求必须可追溯”的约束。
        merged_verification = [u for u in merged_units if "verification" in u.tags]
        budget = max(
            1,
            max_tasks
            - len(non_verification_units)
            - len(merged_verification),
        )
        chunk_size = max(chunk_size, (len(requirement_units) + budget - 1) // budget)
        requirement_groups = build_groups(chunk_size)
        merged_units = (
            non_verification_units + requirement_groups + merged_verification
        )
    if len(merged_units) > max_tasks:
        # 任务预算不能以丢弃需求或验证为代价。先对相邻工作单元做硬预算
        # 合并（保留全部 requirement_ids / acceptance / sources），仍超限时
        # 才提示提高预算，而不是静默截断追溯链。
        before_budget = len(merged_units)
        merged_units, budget_warnings = _enforce_hard_budget(merged_units, max_tasks)
        warnings.extend(budget_warnings)
        if len(merged_units) < before_budget:
            warnings.append(
                f"工作单元 {len(units)} 个，超过 max_tasks={max_tasks}；"
                f"已按硬预算合并到 {len(merged_units)} 个，需求、验收和来源保持并集。"
            )
    if len(merged_units) > max_tasks:
        warnings.append(
            f"工作单元 {len(units)} 个，按章节/验证方法合并后仍为 {len(merged_units)} 个，"
            f"超过上限 {max_tasks}；为保证追溯完整未截断任务，请提高 --max-tasks 或人工评审。"
        )
    else:
        warnings.append(
            f"工作单元 {len(units)} 个，已按章节和 3–8 条需求形成实现批次，"
            "验证按方法和每批不超过 8 条需求分批。"
        )
    return merged_units, warnings


def _apply_verification_plan(
    requirements: list[Requirement],
    plan: dict | None,
) -> dict:
    """把人工验证计划写入需求；必须在 ``_verification_units`` 之前调用。

    通用规格可能还没有识别出需求 ID，此时把计划项保留为
    ``pending_requirement_ids``，由服务层的 ``REQ-###`` 兜底路径再次应用；
    只有已经存在需求、却引用未知 ID 时才报错。
    """
    if not plan:
        return {"enabled": False, "entries": 0, "requirements": []}
    rows = plan.get("requirements", plan) if isinstance(plan, dict) else plan
    if not isinstance(rows, dict):
        raise ValueError("验证计划必须是需求对象。")
    digest = hashlib.sha256(
        json.dumps(rows, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    ).hexdigest()
    req_by_id = {req.id: req for req in requirements}
    applied: list[str] = []
    unresolved: list[str] = []
    for req_id, row in rows.items():
        if req_id not in req_by_id:
            if not requirements:
                # 通用规格可能还没有解析出需求（随后由服务层兜底生成
                # REQ-###）；不要把计划当作错误丢掉，保留给兜底路径再应用。
                unresolved.append(req_id)
                continue
            raise ValueError(f"验证计划引用未知需求 ID：{req_id}")
        if not isinstance(row, dict):
            raise ValueError(f"{req_id} 的验证计划必须是对象。")
        unknown = set(row) - {"method", "statement", "environment", "commands", "probes"}
        if unknown:
            raise ValueError(f"{req_id} 包含不支持的验证计划字段：{sorted(unknown)}。")
        method = str(row.get("method") or "").strip()
        statement = str(row.get("statement") or "").strip()
        if not method or not statement:
            raise ValueError(f"{req_id} 必须同时提供 method 和 statement。")
        if len(method) > 80 or len(statement) > 2000:
            raise ValueError(f"{req_id} 的 method/statement 超过长度上限（80/2000 字符）。")
        for field_name in ("commands", "probes"):
            values = row.get(field_name, [])
            if not isinstance(values, list) or any(
                not isinstance(item, str) or not item.strip() for item in values
            ):
                raise ValueError(f"{req_id} 的 {field_name} 必须是非空字符串数组。")
        if not isinstance(row.get("environment", ""), str):
            raise ValueError(f"{req_id} 的 environment 必须是字符串。")
        requirement = req_by_id[req_id]
        requirement.verification_method = method
        requirement.verification_statement = statement
        requirement.verification_environment = str(row.get("environment") or "").strip()
        requirement.verification_commands = list(
            dict.fromkeys(str(item).strip() for item in row.get("commands") or [])
        )[:6]
        requirement.verification_probes = list(
            dict.fromkeys(str(item).strip() for item in row.get("probes") or [])
        )[:8]
        applied.append(req_id)
    return {
        "enabled": bool(applied or unresolved),
        "entries": len(applied),
        "requirements": sorted(applied),
        "pending_requirement_ids": sorted(unresolved),
        "source": str(plan.get("source") or "") if isinstance(plan, dict) else "",
        "digest": digest,
    }


def analyze_spec(
    doc: SpecDocument,
    granularity: str = "medium",
    max_tasks: int = 0,
    *,
    skip_gap_requirement_ids: set[str] | None = None,
    verification_plan: dict | None = None,
) -> SpecAnalysis:
    section_kinds = {section.uid: _classify_section(section) for section in doc.sections}
    # 只有在整份文档没有设计章节时，才把无法分类的技术章节整体回退为需求；
    # 设计提案里的 Problem/Background/Status 不能被误当成需求清单。
    has_design = any(kind == "design" for kind in section_kinds.values())
    if not has_design and doc.source_format in {"rfc-text", "rst"}:
        for section in doc.sections:
            if section_kinds.get(section.uid) == "other" and _substantive(
                _first_paragraph(section), [item.text for item in section.bullet_items]
            ):
                section_kinds[section.uid] = "requirements"
    elif not has_design and doc.source_format == "html":
        for section in doc.sections:
            if section_kinds.get(section.uid) == "other" and _substantive(
                _first_paragraph(section), [item.text for item in section.bullet_items]
            ):
                section_kinds[section.uid] = "design"
    goals: list[str] = []
    non_goals: list[str] = []
    requirements: list[Requirement] = []

    for section in doc.sections:
        kind = section_kinds.get(section.uid, "other")
        if kind == "goal":
            goals.extend(
                item for item in _items_for(section)[:8]
                if not _IGNORED_BULLET.match(item) and len(item.strip(" .;；")) >= 12
            )
            continue
        if kind == "non_goal":
            non_goals.extend(
                item for item in _items_for(section)[:8]
                if not _IGNORED_BULLET.match(item) and len(item.strip(" .;；")) >= 12
            )
            continue
        if kind in {"test", "docs", "release", "goal", "non_goal", "risk"}:
            continue
        if kind == "validation":
            # Validation/Verification 章节只有在出现强规范词时才升格为需求；
            # 测试步骤（Verify/Place/Run 开头）仍视为测试证据，不制造产品需求。
            requirements.extend(
                req
                for req in _bullet_requirements(section, "constraints", normative_only=True)
                if not _TEST_STEP_START.match(req.text)
            )
            continue
        if kind == "context":
            # Overview 等背景章节里也可能直接写 MUST/SHOULD 规范句；只接收
            # 强规范 bullet，并排除 Alternatives/Future Work/Motivation 等
            # 非交付章节——Motivation 解释问题现状，不是产品条款。
            title_lower = section.title.lower()
            if not _is_non_normative_section(section) and not any(
                marker in title_lower for marker in ("motivation", "背景", "动机")
            ):
                requirements.extend(_bullet_requirements(section, "constraints", normative_only=True))
            # 单章节轻量 SRS 常把规范句直接写在标题段落里，没有 bullet 或
            # 子标题；只在整份文档只有这一个章节时启用，避免背景章节扩散。
            if len(doc.sections) == 1 and section.level == 1:
                requirements.extend(_short_normative_requirements(section))
            continue
        requirements.extend(_heading_requirements(section))
        requirements.extend(_bullet_requirements(section, kind))
        if kind in {"requirements", "constraints"} or (
            kind == "design" and doc.source_format in {"html", "rfc-text", "rst"}
        ):
            requirements.extend(_paragraph_requirements(section))

    # 同一句需求在摘要、设计叙述和里程碑里重复出现时只保留一次；
    # 显式 ID 仍按原 ID 保留，避免把复制粘贴的段落生成多个实现任务。
    deduped: list[Requirement] = []
    seen_requirement_text: set[str] = set()
    for item in requirements:
        text_key = normalize_whitespace(item.text).lower()
        text_key = re.sub(r"^\d+\.\s*", "", text_key)
        if text_key in seen_requirement_text:
            continue
        duplicate_prefix = False
        for previous in seen_requirement_text:
            if len(previous) < 40 or len(text_key) < 40:
                continue
            # 同一句需求常同时出现在章节导语、编号列表和设计叙述中，
            # 一侧是另一侧的前缀时按“信息更完整的版本”去重，避免 REQ-004/REQ-006
            # 这类同义需求各生成一条实现任务。
            if text_key.startswith(previous) or previous.startswith(text_key):
                overlap = min(len(text_key), len(previous)) / max(len(text_key), len(previous))
                if overlap >= 0.45:
                    duplicate_prefix = True
                    break
        if duplicate_prefix:
            continue
        seen_requirement_text.add(text_key)
        deduped.append(item)
    requirements = deduped

    # 需求 ID 去重并补齐稳定 ID；显式 ID 优先保留。
    seen: set[str] = set()
    counter = 1
    for item in requirements:
        if not item.id:
            item.id = f"REQ-{counter:03d}"
            while item.id in seen:
                counter += 1
                item.id = f"REQ-{counter:03d}"
        if item.id in seen:
            item.id = f"REQ-{counter:03d}"
        seen.add(item.id)
        counter += 1

    verification_plan_stats = _apply_verification_plan(requirements, verification_plan)
    design = _design_units(doc, granularity)
    if not design:
        design = _derived_design_units(doc, requirements)
    if granularity == "coarse":
        design = _merge_coarse_design_units(design)
    tests = _test_units(doc)
    verification = _verification_units(doc, requirements)
    # 只要存在显式需求、却没有可执行验证契约，就把“验证缺口”显式任务化。
    # 即使输入已有测试章节，测试任务也未必能自动绑定到需求 ID；此时不能
    # 让缺失验证契约静默消失，否则覆盖矩阵会长期停在“待补验证”。
    if requirements:
        verification += _verification_gap_units(
            doc, requirements, skip_requirement_ids=skip_gap_requirement_ids
        )
    elif not tests and design:
        verification += _verification_planning_units(doc, design)
    docs = _docs_units(doc)
    release = _release_units(doc)
    if (requirements or design) and (not docs or not release):
        derived_docs, derived_release = _derived_delivery_units(doc, requirements, len(design))
        docs = docs or derived_docs
        release = release or derived_release

    requirement_units: list[WorkUnit] = []
    for req in requirements:
        # 同一章节已经被代码块/设计单元覆盖的条目不再重复建任务；
        # 但 “Restricted state transition” 这类约束/校验条目应保留。
        covering_design = next(
            (
                unit for unit in design
                if unit.section_uid == req.section_uid
                and unit.kind == "design"
                and normalize_whitespace(req.text)[:40].lower() in normalize_whitespace(unit.description).lower()
            ),
            None,
        )
        if covering_design is not None:
            # 需求由设计章节承载时，把需求 ID 回填到设计任务；但设计任务不是
            # 代码实现，仍要生成实现批次/验证任务，避免“只有设计没有落地”。
            if req.id and req.id not in covering_design.requirement_ids:
                covering_design.requirement_ids.append(req.id)
        title = _short_title(req.text, 88)
        source_section = next((section for section in doc.sections if section.uid == req.section_uid), None)
        if source_section is None:
            continue
        req_kind = _requirement_kind(req.workstream)
        task_title = _requirement_task_title(req.id, req_kind, req.text)
        # 需求没有显式验收时保持空，由校验显式标缺口；不生成通用验收话术。
        acceptance = list(req.acceptance)
        requirement_text = _tidy_text(req.text)
        # 任务描述只保留需求摘要和真实出处提示，完整原文在 source_refs /
        # 需求表里；避免把整段规格塞进每个任务的 steps，造成上下文爆炸。
        implementation_description = (
            f"实现需求 {req.id}：{requirement_text[:320]}"
            f"{'…' if len(requirement_text) > 320 else ''}。"
            "验收与完整原文见规格出处，不能以任务描述代替验收。"
        )
        requirement_units.append(
            WorkUnit(
                key=f"req:{req.id}",
                title=task_title,
                description=implementation_description[:2000],
                workstream=req.workstream,
                role=role_for_workstream(req.workstream),
                kind=req_kind,
                priority=_priority(req_kind, req.workstream),
                effort=_estimate(req_kind, req.text, 1, 0),
                sources=[_source(source_section, req.line, req.raw_text or req.text)],
                requirement_ids=[req.id],
                item_count=1,
                section_key=req.section,
                section_uid=req.section_uid,
                section_line=req.line,
                acceptance=acceptance[:14],
                phase=_phase_for(req_kind),
                quality_gate=_quality_gate_for(req_kind, req.text),
                estimate_basis=_estimate_basis(req_kind, req.text, 1, 0, _estimate(req_kind, req.text, 1, 0)),
                estimate_confidence="medium",
                risk_note=_risk_for(req_kind, req.text, title),
                tags=[f"design-scope:{_scope_for_section(source_section)}", f"req-derived:{req_kind}"],
            )
        )

    units = design + requirement_units + tests + verification + docs + release
    units, unit_warnings = _coalesce(units, max_tasks)
    for unit in units:
        text_for_scope = " ".join(
            [unit.description, unit.title] + [source.quote for source in unit.sources]
        )
        unit.scope_paths = extract_scope_paths(text_for_scope)
        if unit.kind == "test":
            unit.verification_method = unit.verification_method or "Test"
            unit.verification_statement = unit.verification_statement or (
                "；".join(unit.acceptance) or f"按测试计划执行并记录：{unit.title}"
            )[:1600]
            unit.verification_environment = unit.verification_environment or infer_verification_environment(
                text_for_scope
            )
            if not any(
                tag in unit.tags for tag in ("verification-gap", "verification-planning")
            ):
                # 缺口/规划任务只负责补齐验证契约；参数里出现的命令或测试名
                # 不能反过来把“待补验证”包装成已有可执行证据。
                unit.verification_commands = unit.verification_commands or extract_verification_commands(
                    text_for_scope
                )
                unit.verification_probes = unit.verification_probes or extract_verification_probes(
                    text_for_scope
                )
            if not unit.evidence_required:
                unit.evidence_required = [
                    "记录测试环境、版本、输入数据、预期/实际结果和证据链接。",
                    "失败用例有重跑记录、偏差单和关闭证据。",
                ]
    # 任务编号按交付顺序稳定：设计 → 实现 → 验证 → 交付。
    phase_order = {"design": 0, "implementation": 1, "verification": 2, "delivery": 3}
    units.sort(key=lambda unit: phase_order.get(unit.phase, 1))
    warnings = list(unit_warnings)
    warnings.extend(_audit_requirement_ids(requirements))
    empty_test_sections = [
        section for section in doc.sections
        if section_kinds.get(section.uid) == "test"
        and not _substantive(_first_paragraph(section), [item.text for item in section.bullet_items])
        and not any(
            other is not section
            and section_kinds.get(other.uid) == "test"
            and section.path == other.path[: len(section.path)]
            for other in doc.sections
        )
    ]
    if empty_test_sections:
        warnings.append(
            "已跳过内容为 None/N/A/TBD 的测试章节，避免生成空任务："
            + "、".join(f"{section.title}（第 {section.line} 行）" for section in empty_test_sections[:5])
        )
    if not design:
        warnings.append("未识别到设计/实现章节；任务可能只来自需求条目或测试计划。")
    if not tests and not verification:
        warnings.append(
            "未识别到测试/验证章节或需求验证语句；建议补充 Test Plan/Verification Method，否则验证任务会缺失。"
        )
    if not docs:
        warnings.append("未识别到文档/监控章节；交付文档可能需要人工补充。")
    if not release:
        warnings.append("未识别到发布/毕业章节；发布任务未生成。")
    if not requirements and not design:
        warnings.append("未识别到需求条目或设计章节；请检查文档结构或补充输入契约。")

    explicit_count = sum(1 for req in requirements if req.explicit)
    if len(requirements) >= 5 and explicit_count >= max(3, len(requirements) // 2):
        spec_type = "requirement-list"
    elif design and tests:
        spec_type = "design-narrative"
    elif design:
        spec_type = "design-outline"
    else:
        spec_type = "generic"

    summary = [
        {
            "number": section.number,
            "title": section.title,
            "path": section.path,
            "line": section.line,
            "kind": section_kinds.get(section.uid, "other"),
            "bullets": len(section.bullet_items),
            "code_blocks": len(section.code_blocks),
        }
        for section in doc.sections
    ]

    result = SpecAnalysis(
        doc_title=doc.title,
        spec_type=spec_type,
        granularity=granularity,
        goals=goals[:8],
        non_goals=non_goals[:8],
        requirements=requirements,
        units=units,
        section_kinds=section_kinds,
        section_summary=summary,
        warnings=warnings,
        verification_plan_stats=verification_plan_stats,
    )
    result.readiness = audit_spec(doc, result)
    return result
