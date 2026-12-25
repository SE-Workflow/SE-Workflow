"""领域模型：设计规格 → 任务分解 → 编排计划。

本模块刻意保持零第三方依赖，所有对象都能 ``to_dict`` / ``from_dict`` 往返，
方便被 CLI、测试或其它宿主程序复用。
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any


# ----------------------------------------------------------------------
# 输入侧
# ----------------------------------------------------------------------
@dataclass
class SourceRef:
    """任务在设计规格中的出处，保证每条任务都可追溯。"""

    section: str                 # 章节标题，如 "Design Details / API"
    heading_path: list[str] = field(default_factory=list)
    line: int = 0
    quote: str = ""              # 规格原文摘录（用于人工核对）
    derived: bool = False        # 派生任务说明，不是规格原文摘录

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Task:
    """任务分解产出的原子任务。

    effort 统一用「人日」；role 是执行角色，不是具体人名。

    ``stable_key`` 是从规格章节/需求派生出的稳定语义键，显示 ID（T01）在
    章节增删时会漂移，但 stable_key 可用于跨版本对比和外部系统映射。
    """

    id: str
    title: str
    description: str
    workstream: str
    role: str
    effort: float
    priority: str = "P1"                 # P0/P1/P2
    stable_key: str = ""
    depends_on: list[str] = field(default_factory=list)
    acceptance: list[str] = field(default_factory=list)
    deliverable: str = ""
    source_refs: list[SourceRef] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    risk: str = ""
    requirement_ids: list[str] = field(default_factory=list)
    # 支撑需求与验证缺口必须和“直接实现/验证”分开保存；否则编辑重排后
    # 支撑任务会被重新归类成 implements，凭空抬高需求覆盖率。
    support_requirement_ids: list[str] = field(default_factory=list)
    verification_gap_requirement_ids: list[str] = field(default_factory=list)
    verification_gap: bool = False
    phase: str = "implementation"        # design / implementation / verification / delivery
    milestone: str = ""
    quality_gate: str = ""
    estimate_basis: str = ""
    estimate_confidence: str = "medium"  # high / medium / low
    estimate_low: float = 0.0           # 乐观工作量，启发式区间下界
    estimate_high: float = 0.0          # 悲观工作量，启发式区间上界
    dependency_rationale: dict[str, str] = field(default_factory=dict)

    # 写作用域：只记录规格中明确出现的文件/目录路径，避免凭空猜测。
    # scope_known=False 时不得参与同波次写域冲突判定。
    scope_paths: list[str] = field(default_factory=list)
    scope_known: bool = False

    # 任务级输入/输出契约：让下游执行者不必再从标题猜交付边界。
    input_contract: list[str] = field(default_factory=list)
    output_contract: list[str] = field(default_factory=list)
    planning_rationale: str = ""

    # 验证证据契约：仅对验证/测试任务填充，不伪造可执行命令。
    verification_method: str = ""
    verification_statement: str = ""
    verification_environment: str = ""
    verification_commands: list[str] = field(default_factory=list)
    verification_probes: list[str] = field(default_factory=list)
    evidence_required: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["source_refs"] = [ref.to_dict() for ref in self.source_refs]
        return data


@dataclass
class Agent:
    """执行 Agent 的能力画像。capacity 是并发槽位数，默认 1。"""

    id: str
    name: str
    role: str
    skills: list[str] = field(default_factory=list)
    efficiency: float = 1.0             # >0，越大越快
    capacity: int = 1
    color: str = "#64748b"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ----------------------------------------------------------------------
# 输出侧
# ----------------------------------------------------------------------
@dataclass
class Assignment:
    task_id: str
    agent_id: str
    start: float
    finish: float
    duration: float
    data_ready: float = 0.0
    wait_kind: str = ""
    wait_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Edge:
    source: str
    target: str
    kind: str = "dependency"            # dependency / review

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class OrchestrationPlan:
    project: str
    spec_title: str
    generated_at: str
    tasks: list[Task]
    agents: list[Agent]
    assignments: list[Assignment]
    edges: list[Edge]
    makespan: float
    critical_path: list[str]
    critical_length: float
    metrics: dict[str, Any] = field(default_factory=dict)
    assumptions: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    context: dict[str, Any] = field(default_factory=dict)
    risks: list[dict[str, Any]] = field(default_factory=list)
    quality_gates: list[dict[str, Any]] = field(default_factory=list)
    readiness: dict[str, Any] = field(default_factory=dict)
    audit: dict[str, Any] = field(default_factory=dict)
    execution_waves: list[dict[str, Any]] = field(default_factory=list)
    topology: dict[str, Any] = field(default_factory=dict)
    schema_version: str = "1.4"
    input_digest: str = ""

    def task_by_id(self, task_id: str) -> Task:
        for task in self.tasks:
            if task.id == task_id:
                return task
        raise KeyError(task_id)

    def assignment_by_task(self, task_id: str) -> Assignment:
        for item in self.assignments:
            if item.task_id == task_id:
                return item
        raise KeyError(task_id)

    def to_dict(self) -> dict[str, Any]:
        return {
            "project": self.project,
            "spec_title": self.spec_title,
            "generated_at": self.generated_at,
            "tasks": [task.to_dict() for task in self.tasks],
            "agents": [agent.to_dict() for agent in self.agents],
            "assignments": [item.to_dict() for item in self.assignments],
            "edges": [edge.to_dict() for edge in self.edges],
            "makespan": round(self.makespan, 3),
            "critical_path": list(self.critical_path),
            "critical_length": round(self.critical_length, 3),
            "metrics": self.metrics,
            "assumptions": list(self.assumptions),
            "warnings": list(self.warnings),
            "context": self.context,
            "risks": self.risks,
            "quality_gates": self.quality_gates,
            "readiness": self.readiness,
            "audit": self.audit,
            "execution_waves": self.execution_waves,
            "topology": self.topology,
            "schema_version": self.schema_version,
            "input_digest": self.input_digest,
        }


# ----------------------------------------------------------------------
# 校验
# ----------------------------------------------------------------------
def validate_tasks(tasks: list[Task]) -> list[str]:
    """返回问题列表；空列表表示通过。"""
    problems: list[str] = []
    ids = [task.id for task in tasks]
    if len(ids) != len(set(ids)):
        problems.append("任务 ID 重复")
    stable_keys = [task.stable_key for task in tasks if task.stable_key]
    if len(stable_keys) != len(set(stable_keys)):
        problems.append("任务 stable_key 重复")
    known = set(ids)
    for task in tasks:
        if task.effort <= 0:
            problems.append(f"{task.id}: effort 必须大于 0")
        if task.role == "":
            problems.append(f"{task.id}: role 不能为空")
        if not task.source_refs:
            # 空规格的占位任务可以没有来源，但必须显式带 no-source 标记，
            # 由下游校验阻断；不能伪造“设计规格第 1 行”的来源。
            if "no-source" not in (task.tags or []):
                problems.append(f"{task.id}: 缺少规格出处（source_refs）")
        elif not any(ref.quote.strip() for ref in task.source_refs):
            problems.append(f"{task.id}: 规格出处缺少原文摘录")
        # 需求没有显式验收是“验收缺口”，由 validation_result 统一标记，
        # 不在结构校验里用通用验收话术补造任务的验收条件。
        if len(task.description.strip()) < 20:
            problems.append(f"{task.id}: 任务描述过短，无法执行")
        if task.phase not in {"design", "implementation", "verification", "delivery"}:
            problems.append(f"{task.id}: 未知阶段 {task.phase}")
        if task.scope_known and not task.scope_paths:
            problems.append(f"{task.id}: scope_known=true 但缺少 scope_paths")
        if task.scope_paths and not task.scope_known:
            problems.append(f"{task.id}: 有 scope_paths 但未标记 scope_known")
        for ref in task.source_refs:
            if ref.line <= 0:
                problems.append(f"{task.id}: 规格出处缺少有效行号")
        for dep in task.depends_on:
            if dep not in known:
                problems.append(f"{task.id}: 依赖 {dep} 不存在")
            if dep == task.id:
                problems.append(f"{task.id}: 不能依赖自身")
    return problems


def topological_order(tasks: list[Task]) -> list[str]:
    """Kahn 拓扑排序；有环时抛出 ValueError。"""
    indegree = {task.id: 0 for task in tasks}
    successors: dict[str, list[str]] = {task.id: [] for task in tasks}
    for task in tasks:
        for dep in task.depends_on:
            indegree[task.id] += 1
            successors[dep].append(task.id)

    queue = sorted([task_id for task_id, value in indegree.items() if value == 0])
    order: list[str] = []
    while queue:
        current = queue.pop(0)
        order.append(current)
        for nxt in sorted(successors[current]):
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                queue.append(nxt)
                queue.sort()
    if len(order) != len(tasks):
        raise ValueError("任务依赖图存在环，无法编排")
    return order
