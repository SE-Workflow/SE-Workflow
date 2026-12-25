"""V2 wire contracts and independent gates. No task, dependency or estimate synthesis."""

from __future__ import annotations

import re
from graphlib import CycleError, TopologicalSorter
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .design_input import require, validate_team
from .graph_diagnostics import GraphIndex
from .stage_flow import CLOSING, map_task_stages

Text = Annotated[str, Field(min_length=1, max_length=5000, pattern=r"\S")]
Key = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")]
Texts = Annotated[list[Text], Field(min_length=1)]
Days = Annotated[float, Field(gt=0, le=365)]
Offset = Annotated[float, Field(ge=0)]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Ref(Contract):
    source_file: Text
    section: Text
    heading_path: Texts
    line: int
    quote: Annotated[str, Field(min_length=4, max_length=2000, pattern=r"\S")]
    source_type: Literal["design", "handoff", "acceptance"]
    start: int | None = None
    end: int | None = None


Refs = Annotated[list[Ref], Field(min_length=1)]


class EdgeRefPatch(Contract):
    edge_index: Annotated[int, Field(ge=0)]
    source_task_id: Key
    target_task_id: Key
    source_refs: Refs


class EdgeRefRepairBatch(Contract):
    edges: Annotated[list[EdgeRefPatch], Field(min_length=1, max_length=100)]


class Module(Contract):
    module_id: Key
    name: Text


class Package(Contract):
    module_id: Key
    work_package_id: Key
    name: Text


class Task(Contract):
    task_id: Key
    task_name: Text
    task_description: Text
    module_id: Key
    work_package_id: Key
    parent_task_id: Key | None
    task_type: Text
    task_phase: Text
    priority: Literal["P0", "P1", "P2", "P3"]
    task_inputs: Texts
    task_outputs: Texts
    deliverables: Texts
    acceptance_criteria: Texts
    verification_method: Text
    risks: list[Text]
    assumptions: list[Text]
    estimated_effort_person_days: Days
    optimistic_effort: Days
    most_likely_effort: Days
    pessimistic_effort: Days
    estimate_confidence: Annotated[float, Field(ge=0, le=1)]
    estimate_basis: Text
    owner_role: Key
    required_skills: Texts
    mandatory_skills: list[Text] = Field(default_factory=list)
    preferred_skills: list[Text] = Field(default_factory=list)
    suggested_agent: Key
    eligible_agents: list[Key] = Field(default_factory=list)
    resource_requirements: Texts
    role_assignment_reason: Text
    requirement_ids: Texts
    design_ids: Texts
    acceptance_ids: Texts
    source_refs: Refs


class Edge(Contract):
    """输入与交付物不同且未命中前置 task_outputs 时，用 handoff_mapping 说明聚合、转换、提取或子产物关系。"""

    source_task_id: Key
    target_task_id: Key
    dependency_type: Literal["FS", "finish_to_start"]
    dependency_reason: Text
    predecessor_deliverable: Text
    successor_input: Text
    handoff_mapping: Text | None = None
    source_refs: Refs


class Graph(Contract):
    modules: Annotated[list[Module], Field(min_length=1)]
    work_packages: Annotated[list[Package], Field(min_length=1)]
    tasks: Annotated[list[Task], Field(min_length=1, max_length=500)]
    dependencies: Annotated[list[Edge], Field(max_length=5000)]


class Decision(Contract):
    actor: Text
    at: Text
    reason: Text
    revision: int


ReviewCategory = Literal[
    "cycle",
    "missing_dependency",
    "logic_gap",
    "responsibility_overlap",
    "redundancy",
    "optimization",
]


class ReviewItem(Contract):
    item_id: Key
    type: ReviewCategory
    severity: Literal["blocker", "warning"]
    nodes: list[Key] = Field(default_factory=list)
    message: Text
    fix_suggestion: Text | None = None
    verification_status: Literal["unverified", "confirmed", "dismissed", "downgraded", "waived"] = (
        "unverified"
    )
    verification_reason: Text | None = None


class ReviewDecisionItem(Contract):
    item_id: Text
    disposition: Literal["downgrade_to_warning", "dismiss", "accept_risk"]
    rationale: Text


class ReviewAdjudication(Decision):
    decisions: Annotated[list[ReviewDecisionItem], Field(min_length=1)]


class Review(Contract):
    passed: bool
    summary: Text
    blockers: list[Text]
    warnings: list[Text]
    items: list[ReviewItem] = Field(default_factory=list)
    filtered_items: list[ReviewItem] = Field(default_factory=list)
    review_mode: Literal["full", "incremental"] = "full"
    adjudication: ReviewAdjudication | None = None


class Call(Contract):
    request_id: Text
    purpose: Text
    provider: str
    model: str
    started_at: Text
    latency_ms: Offset
    revision: int
    status: Text
    provider_request_id: str
    error: str


class Meta(Contract):
    plan_id: Key
    plan_version: int
    source_version: Text
    source_hash: Text
    generator_version: Text
    generated_at: Text
    origin: Literal["provider", "test"]
    calls: list[Call]
    graph_hash: Text


class Requirement(Contract):
    name: Text
    file: Text
    statement: Text
    acceptance: dict[str, Text]


class Source(Contract):
    project_id: Text
    project_name: Text
    source_version: Text
    sha256: Text
    files: dict[str, str]
    metadata: dict
    requirements: dict[str, Requirement]
    design_links: dict[str, list[str]]
    designs: Texts
    options: dict
    goal: Text
    scope: Text


class Binding(Contract):
    task_id: Key
    requirement_ids: Texts
    design_ids: Texts
    acceptance_ids: Texts


class Slot(Contract):
    task_id: Key
    agent_id: Key
    owner_role: Key | None = None
    delegated: bool = False
    slot: int
    start: Offset
    finish: Offset
    start_date: Text
    finish_date: Text
    wait: Offset
    wait_for: list[str]


class Schedule(Contract):
    order: Texts
    parallel: list[list[str]]
    phases: dict[str, Texts]
    assignments: list[Slot]
    makespan: Offset
    total_person_days: Annotated[float, Field(gt=0)]
    critical_length: Offset
    completion_date: Text
    calendar_days: int
    calendar: dict
    scheduler_strategy: Literal["bottom_level", "earliest_first", "slack_first"] | None = None


class BottleneckSimulation(Contract):
    agent_id: Key
    current_capacity: Annotated[int, Field(ge=1)]
    simulated_capacity: Annotated[int, Field(ge=2)]
    current_makespan: Offset
    simulated_makespan: Offset
    saved_workdays: Annotated[float, Field(gt=1e-6)]
    assumption: Text


class CapacityAdjustment(Contract):
    agent_id: Key
    current_capacity: Annotated[int, Field(ge=1)]
    simulated_capacity: Annotated[int, Field(ge=2)]


class CombinedBottleneckSimulation(Contract):
    adjustments: Annotated[list[CapacityAdjustment], Field(min_length=2, max_length=2)]
    current_makespan: Offset
    simulated_makespan: Offset
    saved_workdays: Annotated[float, Field(gt=1e-6)]
    extra_saved_vs_best_single: Annotated[float, Field(gt=1e-6)]
    assumption: Text


class Resources(Contract):
    agents: dict
    excluded_agent_roles: dict[Key, Key] = Field(default_factory=dict)
    utilization: dict[str, float]
    conflicts: list[str]
    bottlenecks: list[str]
    bottleneck_simulations: list[BottleneckSimulation] = Field(default_factory=list, max_length=2)
    combined_bottleneck_simulations: list[CombinedBottleneckSimulation] = Field(
        default_factory=list, max_length=2
    )


class Documents(Contract):
    tasks_md: Annotated[str, Field(min_length=1)]
    orchestration_md: Annotated[str, Field(min_length=1)]
    hashes: dict[str, str]


class Confirmation(Decision):
    oversized_confirmed: bool = False
    waived_tasks: list[Key] = Field(default_factory=list)
    waiver_reason: Text | None = None


class Lifecycle(Contract):
    state: Literal["awaiting_approval", "published", "test_approved"]
    frozen: bool
    history: list[dict]


class Validation(Contract):
    passed: bool
    checks: list[str]
    warnings: list[str]


StageStatus = Literal["covered", "template_only"]
Count = Annotated[int, Field(ge=0)]


class StageNode(Contract):
    id: Annotated[str, Field(pattern=r"^STAGE:[a-z_]+$")]
    node_type: Literal["stage"]
    stage_key: Key
    label: Text
    order: int
    status: StageStatus
    task_count: Count
    effort_person_days: Offset


class BusinessNode(Contract):
    id: Annotated[str, Field(pattern=r"^TASK:[A-Za-z][A-Za-z0-9_-]{0,63}$")]
    node_type: Literal["task"]
    task_id: Key
    stage_key: Key
    label: Text
    priority: Literal["P0", "P1", "P2", "P3"]
    owner_role: Key
    suggested_agent: Key
    effort_person_days: Days
    mapping_reason: Text


class StageSummary(Contract):
    stage_key: Key
    label: Text
    order: int
    kind: Key
    summary: Text
    depends_on: list[Key]
    status: StageStatus
    task_ids: list[Key]
    task_count: Count
    total_effort_person_days: Offset
    is_critical: bool
    summary_note: Text


class StageEdge(Contract):
    source: Text
    target: Text
    edge_type: Literal["stage_template", "stage_contains"]


class Transfer(Contract):
    source: Text
    target: Text
    dependency_indices: Annotated[list[Count], Field(min_length=1)]
    reason: str
    deliverable: str


class BusinessEdge(Transfer):
    edge_type: Literal["business_internal", "business_cross_stage"]


class BackEdge(Transfer):
    edge_type: Literal["business_back_edge"]


class StageCoverage(Contract):
    total_stages: Literal[15]
    covered_stages: Count
    template_only_stages: Count
    mapped_tasks: Count
    total_effort_person_days: Offset


class StageFlow(Contract):
    schema_version: Literal["1.0.0"]
    stages: Annotated[list[StageSummary], Field(min_length=15, max_length=15)]
    nodes: list[StageNode | BusinessNode]
    edges: list[StageEdge | BusinessEdge]
    cross_stage_back_edges: list[BackEdge]
    warnings: list[Text]
    topological_order: Texts
    coverage_summary: StageCoverage


class LegacyStageNode(Contract):
    node_id: Text
    stage_key: Key
    label: Text
    order: int
    kind: Literal["stage", "gate"]
    predecessors: list[Key]
    summary_only: bool


class LegacyTaskNode(Contract):
    node_id: Key
    stage_key: Key
    kind: Literal["task"]


class LegacyStageEdge(Contract):
    source: Text
    target: Text
    kind: Literal["template", "contains", "dependency"]
    dependency_indices: list[Count]


class LegacyStageFlow(Contract):
    version: Literal[1]
    nodes: list[LegacyStageNode | LegacyTaskNode]
    edges: list[LegacyStageEdge]


class DiagnosticItem(Contract):
    code: Text
    type: Literal[
        "cycle",
        "reference",
        "handoff",
        "lifecycle_order",
        "granularity",
        "redundancy",
        "qa_coverage",
        "fan_in",
    ]
    severity: Literal["blocker", "warning"]
    nodes: list[Key]
    evidence: Text
    fingerprint: Text


Ratio = Annotated[float, Field(ge=0, le=1)]


class DiagnosticMetrics(Contract):
    task_count: Count
    edge_count: Count
    handoff_direct_count: Count = 0
    handoff_output_match_count: Count = 0
    handoff_mapped_count: Count = 0
    handoff_unexplained_count: Count = 0
    micro_task_count: Count
    micro_task_ratio: Ratio
    micro_task_chain_count: Count
    redundant_transitive_edge_count: Count
    qa_effort_person_days: Offset
    qa_effort_ratio: Ratio
    independent_qa_effort_person_days: Offset | None = None
    independent_qa_effort_ratio: Ratio | None = None
    dev_tasks_with_test_deliverable_ratio: Ratio | None = None
    acceptance_scenario_coverage: Ratio | None = None
    has_integration_testing: bool | None = None
    has_regression_testing: bool | None = None
    high_fan_in_count: Count


class HandoffRecord(Contract):
    source_task_id: Key
    target_task_id: Key
    predecessor_deliverable: Text
    successor_input: Text
    handoff_mapping: Text | None = None


class HandoffAudit(Contract):
    output_match: list[HandoffRecord] = Field(description="核实命中的前置输出是否属于其真实职责。")
    explicit_mapping: list[HandoffRecord] = Field(description="逐条核实已声明的映射依据。")
    unexplained: list[HandoffRecord] = Field(
        description="逐条核实交接，确认错误时以 logic_gap 阻塞。"
    )


class GraphDiagnostics(Contract):
    schema_version: Literal["1.0.0"] = "1.0.0"
    passed: bool
    blockers: list[DiagnosticItem]
    warnings: list[DiagnosticItem]
    metrics: DiagnosticMetrics
    handoff_audit: HandoffAudit | None = None


class TaskPlan(Graph):
    diagnostics: GraphDiagnostics | None = None
    stage_flow: StageFlow | LegacyStageFlow | None = None
    schema_version: Literal["2.0.0"]
    metadata: Meta
    source: Source
    traceability_matrix: list[Binding]
    resource_plan: Resources
    schedule: Schedule
    critical_path: Texts
    validation_result: Validation
    review_result: Review
    confirmation: Confirmation
    approval: Decision | None
    documents: Documents
    lifecycle: Lifecycle


def schema(cls=TaskPlan):
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", **cls.model_json_schema()}


def _legacy_taskplan(data):
    """兼容读取历史快照：忽略旧目录树、变更号和需求操作类型字段。"""
    if not isinstance(data, dict):
        return data
    result = dict(data)
    source = result.get("source")
    if isinstance(source, dict):
        cleaned_source = dict(source)
        cleaned_source.pop("tree", None)
        cleaned_source.pop("change_id", None)
        requirements = cleaned_source.get("requirements")
        if isinstance(requirements, dict):
            cleaned_source["requirements"] = {
                rid: (
                    {k: v for k, v in row.items() if k != "operation"}
                    if isinstance(row, dict)
                    else row
                )
                for rid, row in requirements.items()
            }
        result["source"] = cleaned_source
    return result


def parse(cls, data):
    try:
        candidate = _legacy_taskplan(data) if cls is TaskPlan else data
        return cls.model_validate(candidate).model_dump(exclude_none=False)
    except ValidationError as exc:
        raise ValueError(
            "\n".join(
                ".".join(map(str, e["loc"])) + " " + e["msg"]
                for e in exc.errors(include_input=False)[:15]
            )
        ) from exc


def _unique(rows, key):
    result = {}
    for row in rows:
        value = row[key]
        require(value not in result, f"重复 {key} {value}")
        result[value] = row
    return result


def _order(pred):
    try:
        return list(TopologicalSorter(pred).static_order())
    except CycleError as exc:
        raise ValueError("依赖环 " + " → ".join(exc.args[1])) from exc


def structure(raw):
    graph = parse(Graph, raw)
    # Keep optional defaults out of historical graph fingerprints.
    for task in graph["tasks"]:
        for key in ("eligible_agents", "mandatory_skills", "preferred_skills"):
            if not task[key]:
                del task[key]
    for edge in graph["dependencies"]:
        if edge["handoff_mapping"] is None:
            del edge["handoff_mapping"]
    modules = _unique(graph["modules"], "module_id")
    packages = _unique(graph["work_packages"], "work_package_id")
    tasks = _unique(graph["tasks"], "task_id")
    require(
        modules.keys() == {t["module_id"] for t in tasks.values()}, "存在空模块或未知 module_id"
    )
    used = {t["work_package_id"] for t in tasks.values()}
    empty = sorted(packages.keys() - used)
    problems = []
    if empty:
        problems.append(f"空工作包 {', '.join(empty)}，请分配同模块任务或移除多余的工作包定义")
    if used - packages.keys():
        unknown = [
            f"{tid} → {t['work_package_id']}"
            for tid, t in tasks.items()
            if t["work_package_id"] not in packages
        ]
        problems.append(f"未知 work_package_id {', '.join(unknown)}，请更正引用或补齐工作包定义")
    if problems:
        raise ValueError("。".join(problems))
    names = {}
    parents = {}
    for tid, task in tasks.items():
        require(
            packages[task["work_package_id"]]["module_id"] == task["module_id"],
            f"{tid} 工作包与模块不一致",
        )
        parent = task["parent_task_id"]
        require(parent is None or parent in tasks, f"{tid} 未知父任务 {parent}")
        parents[tid] = [parent] if parent else []
        key = re.sub(r"\s+", "", task["task_name"]).casefold()
        require(key not in names, f"重复任务 {tid} 和 {names.get(key)}")
        names[key] = tid
        for field in ("requirement_ids", "design_ids", "acceptance_ids"):
            require(len(set(task[field])) == len(task[field]), f"{tid} 重复绑定 {field}")
    _order(parents)
    return graph


def dag(graph):
    return GraphIndex(graph).validate()


_HEADING = re.compile(r"^(#{1,6})[ \t]+(.+)$", re.M)


def _update_path(path, heading):
    level = len(heading[1])
    return {**{n: v for n, v in path.items() if n < level}, level: heading[2].strip()}


def _positions(raw, quote):
    """Include overlapping occurrences so repeated text on one line stays ambiguous."""
    pos = raw.find(quote)
    while pos >= 0:
        yield pos
        pos = raw.find(quote, pos + 1)


def _locations(raw, quote):
    headings = iter(_HEADING.finditer(raw))
    heading = next(headings, None)
    path = {}
    previous, number = 0, 1
    for pos in _positions(raw, quote):
        number += raw.count("\n", previous, pos)
        previous = pos
        end = raw.find("\n", pos)
        while heading and (end < 0 or heading.start() < end):
            path = _update_path(path, heading)
            heading = next(headings, None)
        yield number, list(path.values()), pos


_PUNCT_EQUIV = {
    ",": "[,，]",
    "，": "[,，]",
    ":": "[:：]",
    "：": "[:：]",
    ";": "[;；]",
    "；": "[;；]",
    "(": "[(（]",
    "（": "[(（]",
    ")": "[)）]",
    "）": "[)）]",
    "!": "[!！]",
    "！": "[!！]",
    "?": "[?？]",
    "？": "[?？]",
    '"': '["“”]',
    "“": '["“”]',
    "”": '["“”]',
    "'": "['‘’]",
    "‘": "['‘’]",
    "’": "['‘’]",
    "-": "[-—–]",
    "—": "[-—–]",
    "–": "[-—–]",
}


def _find_normalized_unique_quote(raw: str, quote: str) -> tuple[int, str] | None:
    """Match minor whitespace/punctuation drift only when uniquely grounded in raw."""
    stripped = quote.strip()
    if len(stripped) < 4 or len(stripped) > 2000:
        return None
    parts: list[str] = []
    pending_space = False
    after_punct = False
    for ch in stripped:
        if ch.isspace():
            pending_space = True
            continue
        if ch in _PUNCT_EQUIV:
            if parts and not after_punct:
                parts.append(r"\s*")
            parts.append(_PUNCT_EQUIV[ch])
            pending_space = False
            after_punct = True
            continue
        if after_punct:
            parts.append(r"\s*")
        elif pending_space and parts:
            parts.append(r"\s+")
        parts.append(re.escape(ch))
        pending_space = False
        after_punct = False
    pattern = re.compile("".join(parts))
    matches: list[re.Match[str]] = []
    for match in pattern.finditer(raw):
        matches.append(match)
        if len(matches) > 1:
            return None
    if len(matches) != 1:
        return None
    matched_text = raw[matches[0].start() : matches[0].end()]
    if len(matched_text.strip()) < 4:
        return None
    return matches[0].start(), matched_text


def repair_reference_line_detail(ref, source):
    raw = source["files"].get(ref["source_file"], "")
    quote = ref["quote"]
    if len(quote.strip()) < 4:
        return None, None
    pos = raw.find(quote)
    if pos < 0:
        normalized = _find_normalized_unique_quote(raw, quote)
        if normalized is None:
            return None, None
        norm_pos, exact_quote = normalized
        line = raw.count("\n", 0, norm_pos) + 1
        ref["quote"] = exact_quote
        ref["line"] = line
        return line, "L1_normalized_quote"
    if raw.find(quote, pos + 1) < 0:
        line = raw.count("\n", 0, pos) + 1
        if line == ref["line"]:
            return None, None
        ref["line"] = line
        return line, "L1_unique_quote"

    hp, section = ref["heading_path"], ref["section"]
    placeholders = {
        "",
        "untrusted",
        "unknown",
        "n/a",
        "无标题",
        "未知",
        ref["source_file"].casefold(),
        ref["source_file"].split("/")[-1].casefold(),
    }
    usable = section.strip().casefold() not in placeholders
    # Count occurrences, not distinct lines. Never use the bounded model excerpts here.
    full, partial, scoped = [], [], []
    if "\n" in quote:
        return None, None
    current = 0
    for number, headings, _ in _locations(raw, quote):
        if number > ref["line"] and current == 1:
            return None, None
        current += number == ref["line"]
        if len(full) < 2 and headings == hp:
            full.append(number)
        remaining = iter(headings)
        if len(partial) < 2 and hp and all(part in remaining for part in hp):
            partial.append(number)
        if len(scoped) < 2 and usable and section in headings:
            scoped.append(number)
    if current == 1:
        return None, None
    for hits, method in (
        (full, "L1_full_heading_path"),
        (partial, "L2_heading_prefix"),
        (scoped, "L2_section_unique"),
    ):
        if len(hits) == 1:
            (ref["line"],) = hits
            return ref["line"], method
    return None, None


def repair_reference_line(ref, source):
    return repair_reference_line_detail(ref, source)[0]


def _candidates(ref, source):
    name, quote = ref["source_file"], ref["quote"]
    raw = source["files"].get(name, "")
    lines = raw.split("\n")
    result = []
    for number, headings, pos in _locations(raw, quote):
        if len(result) == 20:
            break
        i = number - 1
        before = [line[-120:] for line in lines[max(0, i - 2) : i]]
        after = [line[:120] for line in lines[i + 1 : i + 3]]
        # Keep the full source line: repaired quotes often need longer surrounding
        # text to become unique, and may extend beyond a fixed character window.
        focus = lines[i]
        path = headings or [name]
        result.append(
            dict(
                line=number,
                heading_path=path,
                section=path[-1],
                excerpt="\n".join([*before, focus, *after]),
            )
        )
    return result


def collect_reference_errors(graph, source):
    """Scan a structured graph without normalizing or mutating the caller's refs."""
    errors = {"tasks": [], "edges": []}
    for group in errors:
        for index, row in enumerate(graph["tasks" if group == "tasks" else "dependencies"]):
            if group == "tasks":
                owner = row["task_id"]
                info = dict(owner_type="task", task_id=owner)
            else:
                a, b = row["source_task_id"], row["target_task_id"]
                owner = f"{a} → {b}"
                info = dict(owner_type="edge", edge_index=index, source_task_id=a, target_task_id=b)
            for i, ref in enumerate(row["source_refs"]):
                try:
                    reference_position(ref, source, owner)
                except ValueError as exc:
                    errors[group].append(
                        dict(
                            **info, ref_index=i, error=str(exc), candidates=_candidates(ref, source)
                        )
                    )
    return errors


def reference_position(ref, source, owner, *, legacy=False):
    """Validate without writing offsets. Legacy snapshots counted non-overlapping matches."""
    name, quote = ref["source_file"], ref["quote"]
    raw = source["files"].get(name, "")
    pos = raw.find(quote)
    require(pos >= 0 and len(quote.strip()) >= 4, f"{owner} 无效逐字引用 {name}「{quote[:100]}」")
    if raw.find(quote, pos + 1) >= 0:
        locations = (
            (m.start() for m in re.finditer(re.escape(quote), raw))
            if legacy
            else _positions(raw, quote)
        )
        lines = raw.splitlines(keepends=True)
        require(0 < ref["line"] <= len(lines), f"{owner} 引文在 {name} 多次出现，请给出准确行号")
        begin = sum(map(len, lines[: ref["line"] - 1]))
        valid = [v for v in locations if begin <= v < begin + len(lines[ref["line"] - 1])]
        require(len(valid) == 1, f"{owner} 引文在 {name} 无法唯一定位")
        (pos,) = valid
    return pos


def _ground(ref, source, owner, *, legacy=False):
    name, quote = ref["source_file"], ref["quote"]
    raw = source["files"].get(name, "")
    pos = reference_position(ref, source, owner, legacy=legacy)
    path = {}
    end = raw.find("\n", pos)
    for heading in _HEADING.finditer(raw, 0, len(raw) if end < 0 else end):
        path = _update_path(path, heading)
    headings = list(path.values()) or [name]
    kind = (
        "acceptance"
        if name == "acceptance-contract.json"
        else "handoff"
        if name.endswith(".json")
        else "design"
    )
    ref.update(
        start=pos,
        end=pos + len(quote),
        line=raw.count("\n", 0, pos) + 1,
        heading_path=headings,
        section=headings[-1],
        source_type=kind,
    )


def allowed_designs(source, requirement_ids):
    """A design in the project index may belong only to other requirements."""
    links = source["design_links"]
    if not links:
        return set(source["designs"])
    return {d for rid in requirement_ids for d in links.get(rid, ())}


def trace(graph, source, *, legacy=False):
    reqs = source["requirements"]
    links = source["design_links"]
    covered = set()
    matrix = []
    for task in graph["tasks"]:
        tid = task["task_id"]
        bound = set(task["requirement_ids"])
        designs = set(task["design_ids"])
        cases = set(task["acceptance_ids"])
        require(bound <= reqs.keys(), f"{tid} 未知需求 {sorted(bound - reqs.keys())}")
        require(
            designs <= set(source["designs"]),
            f"{tid} 未知设计 {sorted(designs - set(source['designs']))}",
        )
        valid = {aid for rid in bound for aid in reqs[rid]["acceptance"]}
        require(cases <= valid, f"{tid} 验收编号与需求不匹配 {sorted(cases - valid)}")
        if links:
            unrelated = designs - allowed_designs(source, bound)
            require(
                not unrelated, f"{tid} 关联无关设计 {sorted(unrelated)}，请按 design_links 核对"
            )
        for rid in bound:
            require(cases.intersection(reqs[rid]["acceptance"]), f"{tid} 缺少 {rid} 对应的验收")
            require(
                not links or designs.intersection(links[rid]), f"{tid} 无法追溯至 {rid} 对应设计"
            )
        for ref in task["source_refs"]:
            _ground(ref, source, tid, legacy=legacy)
        covered.update(cases)
        matrix.append({key: task[key] for key in Binding.model_fields})
    for edge in graph["dependencies"]:
        for ref in edge["source_refs"]:
            _ground(
                ref, source, f"{edge['source_task_id']} → {edge['target_task_id']}", legacy=legacy
            )
    missing = [
        f"{rid}/{aid}" for rid, q in reqs.items() for aid in q["acceptance"] if aid not in covered
    ]
    require(not missing, f"需求或验收覆盖不足 {missing}")
    return matrix


_INDEPENDENT = {
    "test-engineer": "qa",
    "qa": "qa",
    "security-engineer": "security",
    "security": "security",
    "release-manager": "release",
    "devops": "release",
}
_NON_DEVELOPERS = set(_INDEPENDENT) | {"pm", "ux", "architect", "ops", "docs-engineer"}
_DEVELOPMENT = {"feature_development", "defect_fixing"}
_PROTECTED = CLOSING | {"deployment_release"}


GENERIC_SKILLS = {
    "implementation",
    "development",
    "coding",
    "programming",
    "engineering",
    "software-engineering",
    "software engineering",
    "general",
    "debugging",
    "review",
    "documentation",
    "communication",
    "testing",
    "开发",
    "实现",
    "编码",
    "通用",
    "调试",
    "代码实现",
    "工程实现",
    "通用开发",
    "测试",
    "沟通",
    "文档",
    "评审",
    "编程",
    "软件工程",
}

# A secondary skill (e.g. storage on a UI task) cannot substitute for domain knowledge.
_DOMAINS = {
    "frontend": (
        r"前端|界面|页面|表单|组件|交互|草稿|视图|frontend|front-end|\b(ui|web|react|vue|javascript|typescript)\b",
        {
            "frontend",
            "front-end",
            "web",
            "ui",
            "javascript",
            "typescript",
            "react",
            "vue",
            "前端",
            "组件开发",
        },
    ),
    "mobile": (
        r"移动端|移动应用|手机|小程序|安卓|mobile|ios|android",
        {"mobile", "ios", "android", "移动端", "安卓", "小程序", "swift", "kotlin"},
    ),
    "data-engineer": (
        r"数据库|事务|数据建模|存储|迁移|索引|indexeddb|storage|schema|sql|migration|\bdata\b",
        {
            "data",
            "storage",
            "schema",
            "sql",
            "migration",
            "数据建模",
            "数据库",
            "存储",
            "indexeddb",
        },
    ),
    "ai": (
        r"模型|推理|训练|向量|检索增强|\b(ai|llm|rag|embedding)\b",
        {"ai", "llm", "rag", "embedding", "模型接入", "模型", "机器学习", "推理"},
    ),
}


def team_options(source):
    metadata = source.get("metadata", {})
    return dict(
        project_agents=source.get("options", {}).get("project_agents"),
        resource_settings=metadata.get("resources"),
        existing_team=metadata.get("project_agents"),
    )


def resolve_project_agents(
    graph, catalog, *, configured_team=None, resource_settings=None, existing_team=None
) -> set[str]:
    owners = {t["suggested_agent"] for t in graph["tasks"]}
    if configured_team is not None:
        team = validate_team(configured_team, catalog)
        require(owners <= team, f"suggested_agent 不在 project_agents 中 {sorted(owners - team)}")
        return team
    previous = (
        existing_team
        if existing_team is not None
        else graph.get("metadata", {}).get("project_agents")
    )
    for listing in (
        previous,
        list(resource_settings) if isinstance(resource_settings, dict) else None,
    ):
        if (
            isinstance(listing, list)
            and all(isinstance(k, str) for k in listing)
            and len(set(listing)) == len(listing)
            and owners <= set(listing) <= catalog.keys()
        ):
            return set(listing)
    return owners


def _skills(values):
    return {v.strip().casefold() for v in values} - GENERIC_SKILLS


def _qualified(task, candidates, agents):
    mandatory = task.get("mandatory_skills")
    specialized = _skills(task["required_skills"])
    core = _skills(mandatory) if mandatory else specialized
    if not core:
        return []
    preferred = _skills(task.get("preferred_skills", []))
    domain = _DOMAINS.get(task["owner_role"])
    guard = set()
    if domain and not mandatory:
        text = " ".join([task["task_name"], task["task_description"], *specialized])
        if specialized & domain[1] or re.search(domain[0], text, re.I):
            guard = domain[1]
    ranks = []
    for key in candidates:
        skills = _skills(agents[key].get("skills", []))
        if core <= skills and (not guard or guard & skills):
            ranks.append((-len(preferred & skills), -len(specialized & skills), key))
    return [key for _, _, key in sorted(ranks)]


def eligible_assignments(
    graph,
    agents,
    *,
    enable_skill_sharing=False,
    topology=None,
    project_agents=None,
    resource_settings=None,
    existing_team=None,
    legacy=False,
):
    """Validate all declarations, then limit executable pools to qualified teammates."""
    require(isinstance(enable_skill_sharing, bool), "enable_skill_sharing 必须为布尔值")
    tasks = {t["task_id"]: t for t in graph["tasks"]}
    for tid, t in tasks.items():
        a = agents.get(t["suggested_agent"])
        require(
            a and a["role"] == t["owner_role"],
            f"{tid} 角色待确认，目录中 {t['suggested_agent']} 不匹配 {t['owner_role']}",
        )
    team = (
        set(agents)
        if legacy
        else resolve_project_agents(
            graph,
            agents,
            configured_team=project_agents,
            resource_settings=resource_settings,
            existing_team=existing_team,
        )
    )
    if not enable_skill_sharing and not any(t.get("eligible_agents") for t in tasks.values()):
        return {}

    order, pred = topology or dag(graph)
    pairs = [(a, b) for b, deps in pred.items() for a in deps]
    stages = map_task_stages(tasks, pairs, order)
    # Custom gate owners may have a nonstandard role name. Keep them out of development pools.
    reserved = {
        tasks[k]["suggested_agent"] for k, (stage, _) in stages.items() if stage in _PROTECTED
    }
    pools, implementers = {}, {}
    for tid in order:
        t = tasks[tid]
        preferred = t["suggested_agent"]
        declared = t.get("eligible_agents", [])
        stage = stages[tid][0]
        role = t["owner_role"]
        duty = _INDEPENDENT.get(role)
        # Account for indirect dependencies, including peers named on upstream development tasks.
        upstream = set().union(*(implementers[parent] for parent in pred[tid]))
        implementers[tid] = upstream
        if declared:
            require(len(set(declared)) == len(declared), f"{tid} eligible_agents 重复")
            require(preferred in declared, f"{tid} eligible_agents 必须包含 suggested_agent")
            for key in declared:
                require(key in agents, f"{tid} eligible_agents 未知 Agent {key}")
                if key == preferred:
                    continue
                other = _INDEPENDENT.get(agents[key]["role"])
                if duty or stage in _PROTECTED:
                    allowed = (
                        other is not None and (not duty or duty == other) and key not in upstream
                    )
                else:
                    allowed = other is None and key not in reserved
                require(allowed, f"{tid} eligible_agents 中 {key} 违反职责隔离")
        automatic = enable_skill_sharing and stage in _DEVELOPMENT and role not in _NON_DEVELOPERS
        if declared or automatic:
            candidates = (
                team.intersection(declared)
                if declared
                else {
                    key
                    for key in team
                    if key not in reserved and agents[key]["role"] not in _NON_DEVELOPERS
                }
            ) - {preferred}
            if legacy:
                # 2.4 snapshots used any matching tag and trusted explicit declarations.
                skills = {s.strip().casefold() for s in t["required_skills"]}
                matches = sorted(
                    key
                    for key in candidates
                    if declared
                    or any(s.strip().casefold() in skills for s in agents[key].get("skills", []))
                )
            else:
                if stage in _DEVELOPMENT:
                    candidates = {
                        key for key in candidates if agents[key]["role"] not in _NON_DEVELOPERS
                    }
                matches = _qualified(t, candidates, agents)
            if declared or matches:
                pools[tid] = [preferred, *matches]
        if stage in _DEVELOPMENT:
            implementers[tid].update(pools.get(tid, [preferred]))
    return pools


def estimates(graph, agents, *, source=None, legacy=False):
    eligible_assignments(graph, agents, legacy=legacy, **team_options(source or {}))
    warnings = []
    for t in graph["tasks"]:
        tid = t["task_id"]
        lo, hi = t["optimistic_effort"], t["pessimistic_effort"]
        require(
            lo <= t["most_likely_effort"] <= hi and lo <= t["estimated_effort_person_days"] <= hi,
            f"{tid} 人日不在乐观、最可能、悲观估计区间",
        )
        require(
            len(t["estimate_basis"].strip()) >= 5 and len(t["role_assignment_reason"].strip()) >= 5,
            f"{tid} 工期或角色依据不足",
        )
        if t["estimate_confidence"] < 0.5 or hi > 3 * lo:
            warnings.append(f"{tid} 估算不确定性高，请人工核查")
    return warnings
