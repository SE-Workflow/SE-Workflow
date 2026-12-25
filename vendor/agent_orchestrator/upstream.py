"""上游对接：模块2（序图 / tem）TaskPlan → 模块3 编排。

模块2 负责把模块1 的已审批需求规格分解为三级 WBS（交付模块 → 工作包 →
可执行任务），并产出依赖图、追溯矩阵与校验结果，序列化为一份 **TaskPlan**。
模块3 不直接对接模块1，也不重新建立「需求 → 任务」映射，而是在本模块把
模块2 的 TaskPlan 严谨地转换为内部领域模型，并在编排后做「编排覆盖」校验。

设计要点（对齐工业界集成实践）：
- 显式契约：用标准库 dataclass 建模模块2 的完整结构，语义对齐其 Pydantic
  契约（标识符正则、枚举、数值下界、引用完整性），零第三方依赖；
- 单位显式：模块2 的 ``estimated_effort`` 单位是 **人时**，内部统一为
  **人天**，默认按每天 8 人时换算，原始人时同时留存，可审计、可配置；
- 角色映射：模块2 的中文 ``owner_role`` 映射到与 ``skills.py`` 一致的
  角色 key（pm/backend/...），并可据此自动生成标准 Agent 画像；
- 信息无损：未显式建模的字段全部随任务留存，任何来源信息都不丢失；
- 边界清晰：需求覆盖率以模块2 的 ``validation_result`` 为准，模块3 只
  校验「每个上游任务都被分配、追溯链不断」的编排覆盖。
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field, asdict
from typing import Any

from .exceptions import ValidationError
from .models import (
    AgentProfile,
    OrchestrationPlan,
    Priority,
    SchedulingPolicy,
    TaskSpec,
)
from .ports import OrchestrationConfig
from .service import OrchestrationService
from .skills import AGENT_DEFAULT_SKILLS

LOGGER = logging.getLogger(__name__)


# ----------------------------------------------------------------------
# 常量：角色映射、枚举与单位
# ----------------------------------------------------------------------
# 模块2 中文执行角色 → 角色 key（与 skills.AGENT_DEFAULT_SKILLS 的键一致）
ROLE_TO_KEY: dict[str, str] = {
    "产品经理": "pm",
    "交互设计": "ux",
    "软件架构师": "architect",
    "后端开发": "backend",
    "前端开发": "frontend",
    "移动端开发": "mobile",
    "数据工程": "data",
    "AI 工程": "ai",
    "安全与隐私": "security",
    "质量保障": "qa",
    "发布与运维": "devops",
    "运营": "ops",
}
# M5（05taskplan_project）使用更细的业务角色名。这些是适配别名，
# 不进入公开的 12 角色契约，也不覆盖标准角色名。
ROLE_ALIASES: dict[str, str] = {
    "后端接口工程师": "backend",
    "后端核心工程师": "backend",
    "前端交互工程师": "frontend",
    "数据工程师": "data",
    "安全工程师": "security",
    "测试工程师": "qa",
    "文档工程师": "pm",
    "运维发布工程师": "devops",
    "项目负责人": "pm",
}
# 反向：角色 key → 标准中文角色名（用于自动生成 Agent 画像与展示）
KEY_TO_ROLE: dict[str, str] = {key: role for role, key in ROLE_TO_KEY.items()}


def role_key(value: str) -> str | None:
    """把标准角色名或 M5 别名归一为 Agent key。"""
    normalized = str(value or "").strip()
    return ROLE_TO_KEY.get(normalized) or ROLE_ALIASES.get(normalized)

PRIORITIES: frozenset[str] = frozenset({"P0", "P1", "P2", "P3"})
TASK_STATUSES: frozenset[str] = frozenset(
    {"todo", "in_progress", "done", "blocked"}
)
# 模块2 标识符规则：^[\w.:-]{1,100}$
_IDENTIFIER_RE = re.compile(r"^[\w.:-]{1,100}$")
# 模块2 与 README 约定：预估人天按每天 8 人时换算
DEFAULT_HOURS_PER_PERSON_DAY = 8.0


# ----------------------------------------------------------------------
# 上游对接配置
# ----------------------------------------------------------------------
@dataclass
class UpstreamConfig:
    """模块2 → 模块3 的对接配置。"""

    # 每个标准人天对应的人时数，默认 8（对齐模块2 HOURS_PER_PERSON_DAY）
    hours_per_person_day: float = DEFAULT_HOURS_PER_PERSON_DAY
    # 是否把人时换算为内部统一的人天；False 时保留原始数值并标注单位
    convert_hours_to_days: bool = True
    # 严格模式：校验发现错误时抛出 ValidationError；False 时尽力转换并在
    # TaskPlan.issues 中保留问题，便于离线/容错场景
    strict: bool = True

    def __post_init__(self) -> None:
        if self.hours_per_person_day <= 0:
            raise ValidationError(
                "hours_per_person_day 必须为正数",
                errors=[f"当前值：{self.hours_per_person_day}"],
            )


# ----------------------------------------------------------------------
# 模块2 契约模型（显式 dataclass，支持无损往返）
# ----------------------------------------------------------------------
@dataclass
class UpstreamModule:
    """交付模块（WBS 第一层）。"""

    module_id: str = ""
    title: str = ""
    objective: str = ""
    responsibilities: list[str] = field(default_factory=list)
    deliverables: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, raw: Any) -> "UpstreamModule":
        if not isinstance(raw, dict):
            return cls()
        return cls(
            module_id=str(raw.get("module_id") or ""),
            title=str(raw.get("title") or ""),
            objective=str(raw.get("objective") or ""),
            responsibilities=_as_str_list(raw.get("responsibilities")),
            deliverables=_as_str_list(raw.get("deliverables")),
        )

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class UpstreamWorkPackage:
    """工作包（WBS 第二层）。"""

    work_package_id: str = ""
    module_id: str = ""
    title: str = ""
    objective: str = ""
    scope: list[str] = field(default_factory=list)
    deliverables: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, raw: Any) -> "UpstreamWorkPackage":
        if not isinstance(raw, dict):
            return cls()
        return cls(
            work_package_id=str(raw.get("work_package_id") or ""),
            module_id=str(raw.get("module_id") or ""),
            title=str(raw.get("title") or ""),
            objective=str(raw.get("objective") or ""),
            scope=_as_str_list(raw.get("scope")),
            deliverables=_as_str_list(raw.get("deliverables")),
        )

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class UpstreamTask:
    """可执行任务（WBS 第三层），estimated_effort 单位为人时。"""

    task_id: str = ""
    module_id: str = ""
    work_package_id: str = ""
    title: str = ""
    description: str = ""
    objective: str = ""
    requirement_ids: list[str] = field(default_factory=list)
    acceptance_ids: list[str] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)
    inputs: list[str] = field(default_factory=list)
    outputs: list[str] = field(default_factory=list)
    deliverables: list[str] = field(default_factory=list)
    dependencies: list[str] = field(default_factory=list)
    owner_role: str = ""
    priority: str = "P0"
    estimated_effort: float = 0.0          # 人时
    completion_criteria: list[str] = field(default_factory=list)
    acceptance_criteria: list[str] = field(default_factory=list)
    risks: list[str] = field(default_factory=list)
    status: str = "todo"
    resources: dict[str, float] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, raw: Any) -> "UpstreamTask":
        if not isinstance(raw, dict):
            return cls()
        return cls(
            task_id=str(raw.get("task_id") or raw.get("id") or ""),
            module_id=str(raw.get("module_id") or ""),
            work_package_id=str(raw.get("work_package_id") or ""),
            title=str(raw.get("title") or raw.get("name") or ""),
            description=str(raw.get("description") or ""),
            objective=str(raw.get("objective") or ""),
            requirement_ids=_as_str_list(raw.get("requirement_ids")),
            acceptance_ids=_as_str_list(raw.get("acceptance_ids")),
            steps=_as_str_list(raw.get("steps")),
            inputs=_as_str_list(raw.get("inputs")),
            outputs=_as_str_list(raw.get("outputs")),
            deliverables=_as_str_list(raw.get("deliverables")),
            dependencies=_as_str_list(raw.get("dependencies")),
            owner_role=str(raw.get("owner_role") or ""),
            priority=str(raw.get("priority") or "P0"),
            estimated_effort=_as_float(raw.get("estimated_effort")),
            completion_criteria=_as_str_list(raw.get("completion_criteria")),
            acceptance_criteria=_as_str_list(raw.get("acceptance_criteria")),
            risks=_as_str_list(raw.get("risks")),
            status=str(raw.get("status") or "todo"),
            resources={
                str(name): _as_float(value)
                for name, value in (
                    raw.get("resources") or raw.get("resource_requirements") or {}
                ).items()
            } if isinstance(
                raw.get("resources") or raw.get("resource_requirements") or {}, dict
            ) else {},
        )

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class UpstreamGraph:
    """模块2 服务端计算的依赖图（可选，缺失时为 None 字段）。"""

    edges: list[dict] = field(default_factory=list)
    predecessors: dict[str, list[str]] = field(default_factory=dict)
    successors: dict[str, list[str]] = field(default_factory=dict)
    order: list[str] = field(default_factory=list)
    levels: dict[str, int] = field(default_factory=dict)
    critical_path: list[str] = field(default_factory=list)
    critical_hours: float = 0.0
    blocked: list[str] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, raw: Any) -> "UpstreamGraph | None":
        if not isinstance(raw, dict):
            return None
        return cls(
            edges=list(raw.get("edges") or []),
            predecessors=dict(raw.get("predecessors") or {}),
            successors=dict(raw.get("successors") or {}),
            order=_as_str_list(raw.get("order")),
            levels={
                str(k): int(v)
                for k, v in (raw.get("levels") or {}).items()
                if _is_int(v)
            },
            critical_path=_as_str_list(raw.get("critical_path")),
            critical_hours=_as_float(raw.get("critical_hours")),
            blocked=_as_str_list(raw.get("blocked")),
            issues=_as_str_list(raw.get("issues")),
        )

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class UpstreamValidation:
    """模块2 服务端校验结果（需求覆盖率归属模块2）。"""

    passed: bool = False
    issues: list[str] = field(default_factory=list)
    uncovered_requirements: list[str] = field(default_factory=list)
    uncovered_acceptance: list[str] = field(default_factory=list)
    requirement_coverage: float = 0.0
    task_completeness: float = 0.0
    # M5 执行门禁字段。legacy TaskPlan 可能没有这些字段，所以用 None
    # 区分“旧契约未提供”和“明确阻断”，避免误伤旧版最小 TaskPlan。
    execution_ready: bool | None = None
    acceptance_total: int | None = None
    acceptance_covered: int | None = None
    audit_status: str = ""
    release_status: str = ""
    readiness_status: str = ""
    approval: dict[str, Any] | None = None

    @classmethod
    def from_dict(cls, raw: Any) -> "UpstreamValidation | None":
        if not isinstance(raw, dict):
            return None
        execution_ready = raw.get("execution_ready")
        if not isinstance(execution_ready, bool):
            execution_ready = None
        return cls(
            passed=bool(raw.get("passed", False)),
            issues=_as_str_list(raw.get("issues")),
            uncovered_requirements=_as_str_list(
                raw.get("uncovered_requirements")
            ),
            uncovered_acceptance=_as_str_list(raw.get("uncovered_acceptance")),
            requirement_coverage=_as_float(raw.get("requirement_coverage")),
            task_completeness=_as_float(raw.get("task_completeness")),
            execution_ready=execution_ready,
            acceptance_total=_optional_int(raw.get("acceptance_total")),
            acceptance_covered=_optional_int(raw.get("acceptance_covered")),
            audit_status=str(raw.get("audit_status") or ""),
            release_status=str(raw.get("release_status") or ""),
            readiness_status=str(raw.get("readiness_status") or ""),
            approval=raw.get("approval") if isinstance(raw.get("approval"), dict) else None,
        )

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class TaskPlan:
    """模块2 完整 TaskPlan（content + 服务端计算字段 + 元数据）。"""

    # --- content
    summary: str = ""
    modules: list[UpstreamModule] = field(default_factory=list)
    work_packages: list[UpstreamWorkPackage] = field(default_factory=list)
    tasks: list[UpstreamTask] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    risks: list[str] = field(default_factory=list)
    # --- 服务端计算（可选）
    dependencies: UpstreamGraph | None = None
    traceability_matrix: list[dict] = field(default_factory=list)
    validation_result: UpstreamValidation | None = None
    source: dict | None = None
    # --- 元数据
    plan_id: str = ""
    project_id: str = ""
    source_project_id: str = ""
    plan_version: int | None = None
    revision: int | None = None
    status: str = ""
    source_requirement_version: str | None = None
    source_requirement_hash: str = ""
    created_at: str = ""
    updated_at: str = ""
    reason: str = ""
    # --- 解析阶段发现的问题（strict=False 时保留）
    issues: list[str] = field(default_factory=list)
    # 顶层未识别字段兜底（模块2 契约演进时保证元数据无损）
    extra: dict[str, Any] = field(default_factory=dict)

    def task_index(self) -> dict[str, UpstreamTask]:
        return {task.task_id: task for task in self.tasks}

    def to_dict(self) -> dict:
        return {
            "summary": self.summary,
            "modules": [m.to_dict() for m in self.modules],
            "work_packages": [p.to_dict() for p in self.work_packages],
            "tasks": [t.to_dict() for t in self.tasks],
            "assumptions": list(self.assumptions),
            "risks": list(self.risks),
            "dependencies": self.dependencies.to_dict()
            if self.dependencies else None,
            "traceability_matrix": list(self.traceability_matrix),
            "validation_result": self.validation_result.to_dict()
            if self.validation_result else None,
            "source": self.source,
            "plan_id": self.plan_id,
            "project_id": self.project_id,
            "source_project_id": self.source_project_id,
            "plan_version": self.plan_version,
            "revision": self.revision,
            "status": self.status,
            "source_requirement_version": self.source_requirement_version,
            "source_requirement_hash": self.source_requirement_hash,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "reason": self.reason,
            "issues": list(self.issues),
            "extra": dict(self.extra),
        }


# ----------------------------------------------------------------------
# 解析与严格校验
# ----------------------------------------------------------------------
def parse_taskplan(
    payload: Any,
    upstream_config: UpstreamConfig | None = None,
) -> TaskPlan:
    """解析模块2 TaskPlan 并做契约校验。

    接受完整 TaskPlan（扁平结构）或 ``{"content": {...}}`` 包裹形态。
    严格模式下，校验错误一次性汇总抛出，便于调用方一次性修复。
    """
    if not isinstance(payload, dict):
        raise ValidationError(
            "TaskPlan 必须是 JSON 对象",
            errors=[f"实际类型：{type(payload).__name__}"],
        )
    # 兼容 content 包裹
    raw = payload.get("content") if isinstance(payload.get("content"), dict) \
        else payload

    cfg = upstream_config or UpstreamConfig()
    errors: list[str] = []

    modules = [
        UpstreamModule.from_dict(item)
        for item in (raw.get("modules") or [])
        if isinstance(item, dict)
    ]
    packages = [
        UpstreamWorkPackage.from_dict(item)
        for item in (raw.get("work_packages") or [])
        if isinstance(item, dict)
    ]
    tasks = [
        UpstreamTask.from_dict(item)
        for item in (raw.get("tasks") or [])
        if isinstance(item, dict)
    ]

    module_ids = {m.module_id for m in modules}
    package_ids = {p.work_package_id for p in packages}
    task_ids = {t.task_id for t in tasks}

    # --- 结构非空与编号唯一性
    if not modules:
        errors.append("缺少交付模块（modules）")
    if not packages:
        errors.append("缺少工作包（work_packages）")
    if not tasks:
        errors.append("缺少可执行任务（tasks）")
    if len(module_ids) != len(modules):
        errors.append("交付模块编号存在重复")
    if len(package_ids) != len(packages):
        errors.append("工作包编号存在重复")
    if len(task_ids) != len(tasks):
        errors.append("任务编号存在重复")

    # --- 单字段校验
    for module in modules:
        if not _valid_identifier(module.module_id):
            errors.append(
                f"模块编号非法：{module.module_id!r}（需匹配 {_IDENTIFIER_RE.pattern}）"
            )
        if not module.title:
            errors.append(f"模块 {module.module_id} 缺少标题")
    for package in packages:
        if not _valid_identifier(package.work_package_id):
            errors.append(f"工作包编号非法：{package.work_package_id!r}")
        if package.module_id not in module_ids:
            errors.append(
                f"工作包 {package.work_package_id} 引用了不存在的模块 "
                f"{package.module_id}"
            )
    for task in tasks:
        prefix = f"任务 {task.task_id or '?'}"
        if not _valid_identifier(task.task_id):
            errors.append(
                f"任务编号非法：{task.task_id!r}（需匹配 {_IDENTIFIER_RE.pattern}）"
            )
        if not task.title:
            errors.append(f"{prefix} 缺少标题")
        if task.priority not in PRIORITIES:
            errors.append(f"{prefix} 优先级非法：{task.priority}")
        if task.status not in TASK_STATUSES:
            errors.append(f"{prefix} 状态非法：{task.status}")
        if task.estimated_effort <= 0:
            errors.append(f"{prefix} 人时估算不能为负且必须大于 0：{task.estimated_effort}")
        for name, value in (task.resources or {}).items():
            if value < 0:
                errors.append(f"{prefix} 资源 {name} 需求不能为负：{value}")
        if task.module_id not in module_ids:
            errors.append(f"{prefix} 引用了不存在的模块 {task.module_id}")
        if task.work_package_id not in package_ids:
            errors.append(
                f"{prefix} 引用了不存在的工作包 {task.work_package_id}"
            )
        else:
            owner = next(
                (p for p in packages if p.work_package_id == task.work_package_id),
                None,
            )
            if owner is not None and owner.module_id != task.module_id:
                errors.append(
                    f"{prefix} 的工作包 {task.work_package_id} 不属于其声明模块 "
                    f"{task.module_id}"
                )
        if role_key(task.owner_role) is None:
            errors.append(
                f"{prefix} 的执行角色无法识别：{task.owner_role!r}"
            )
        for dep in task.dependencies:
            if not _valid_identifier(dep):
                errors.append(f"{prefix} 依赖编号非法：{dep!r}")
            elif dep not in task_ids:
                errors.append(f"{prefix} 依赖了不存在的任务 {dep}")
            elif dep == task.task_id:
                errors.append(f"{prefix} 不能依赖自身")

    # --- 全局依赖图校验
    # 模块2 可以在 dependencies.edges / predecessors 中只给全局图，任务自身
    # dependencies 为空。这里必须校验全局边，否则独立版会把它们当无依赖。
    graph = UpstreamGraph.from_dict(raw.get("dependencies"))
    if graph is not None:
        seen_graph_edges: set[tuple[str, str]] = set()
        for index, edge in enumerate(graph.edges, start=1):
            if isinstance(edge, dict):
                source = str(edge.get("source") or edge.get("from") or "")
                target = str(edge.get("target") or edge.get("to") or "")
            elif isinstance(edge, (list, tuple)) and len(edge) == 2:
                source, target = str(edge[0]), str(edge[1])
            else:
                errors.append(f"全局依赖第 {index} 条格式非法")
                continue
            if source not in task_ids:
                errors.append(f"全局依赖 {source}→{target} 引用了不存在的任务 {source}")
            if target not in task_ids:
                errors.append(f"全局依赖 {source}→{target} 引用了不存在的任务 {target}")
            if source == target and source:
                errors.append(f"全局依赖 {source} 不能依赖自身")
            pair = (source, target)
            if pair in seen_graph_edges:
                errors.append(f"全局依赖 {source}→{target} 重复")
            seen_graph_edges.add(pair)
        for target, predecessors in (graph.predecessors or {}).items():
            if target not in task_ids:
                errors.append(f"全局 predecessors 引用了不存在的任务 {target}")
            for source in predecessors or []:
                if str(source) not in task_ids:
                    errors.append(
                        f"全局 predecessors 中 {target} 的前置 {source} 不存在"
                    )

    top_known = frozenset({
        "summary", "modules", "work_packages", "tasks", "assumptions", "risks",
        "dependencies", "traceability_matrix", "validation_result", "source",
        "plan_id", "project_id", "source_project_id", "plan_version", "revision",
        "status", "source_requirement_version", "source_requirement_hash",
        "created_at", "updated_at", "reason",
    })
    top_extra = {
        key: value for key, value in raw.items() if key not in top_known
    }

    plan = TaskPlan(
        summary=str(raw.get("summary") or ""),
        modules=modules,
        work_packages=packages,
        tasks=tasks,
        assumptions=_as_str_list(raw.get("assumptions")),
        risks=_as_str_list(raw.get("risks")),
        dependencies=graph,
        traceability_matrix=list(raw.get("traceability_matrix") or []),
        validation_result=UpstreamValidation.from_dict(
            raw.get("validation_result")
        ),
        source=raw.get("source") if isinstance(raw.get("source"), dict) else None,
        plan_id=str(raw.get("plan_id") or ""),
        project_id=str(raw.get("project_id") or ""),
        source_project_id=str(raw.get("source_project_id") or ""),
        plan_version=raw.get("plan_version") if _is_int(raw.get("plan_version"))
        else None,
        revision=raw.get("revision") if _is_int(raw.get("revision")) else None,
        status=str(raw.get("status") or ""),
        source_requirement_version=raw.get("source_requirement_version"),
        source_requirement_hash=str(raw.get("source_requirement_hash") or ""),
        created_at=str(raw.get("created_at") or ""),
        updated_at=str(raw.get("updated_at") or ""),
        reason=str(raw.get("reason") or ""),
        issues=errors,
        extra=top_extra,
    )

    if errors and cfg.strict:
        LOGGER.error("TaskPlan 契约校验失败，共 %d 个问题", len(errors))
        raise ValidationError(
            "TaskPlan 未通过契约校验",
            errors=errors,
        )
    LOGGER.info(
        "TaskPlan 解析完成：%d 模块 / %d 工作包 / %d 任务 / 校验问题 %d 个",
        len(plan.modules), len(plan.work_packages), len(plan.tasks), len(errors),
    )
    return plan


# ----------------------------------------------------------------------
# 转换：TaskPlan → 内部 TaskSpec / AgentProfile
# ----------------------------------------------------------------------
def _graph_predecessors(graph: UpstreamGraph | None) -> dict[str, list[str]]:
    """把全局 edges / predecessors 统一成 target → [source] 映射。"""
    result: dict[str, list[str]] = {}
    if graph is None:
        return result
    for target, predecessors in (graph.predecessors or {}).items():
        for source in predecessors or []:
            result.setdefault(str(target), []).append(str(source))
    for edge in graph.edges or []:
        if isinstance(edge, dict):
            source = str(edge.get("source") or edge.get("from") or "")
            target = str(edge.get("target") or edge.get("to") or "")
        elif isinstance(edge, (list, tuple)) and len(edge) == 2:
            source, target = str(edge[0]), str(edge[1])
        else:
            continue
        if source and target:
            result.setdefault(target, []).append(source)
    return {
        target: list(dict.fromkeys(source for source in sources if source))
        for target, sources in result.items()
    }


def tasks_from_taskplan(
    plan: TaskPlan,
    upstream_config: UpstreamConfig | None = None,
) -> list[TaskSpec]:
    """把模块2 TaskPlan 的任务转换为内部 TaskSpec（人时→人天）。"""
    cfg = upstream_config or UpstreamConfig()
    graph_predecessors = _graph_predecessors(plan.dependencies)
    specs: list[TaskSpec] = []
    for task in plan.tasks:
        effort_days = (
            task.estimated_effort / cfg.hours_per_person_day
            if cfg.convert_hours_to_days else task.estimated_effort
        )
        acceptance_text = "\n".join(
            task.acceptance_criteria or task.completion_criteria
        )
        dependencies = list(task.dependencies)
        for source in graph_predecessors.get(task.task_id, []):
            if source not in dependencies:
                dependencies.append(source)
        # 未显式建模的来源信息全部进 extra，保证无损
        extra = {
            "objective": task.objective,
            "steps": list(task.steps),
            "inputs": list(task.inputs),
            "outputs": list(task.outputs),
            "deliverables": list(task.deliverables),
            "completion_criteria": list(task.completion_criteria),
            "acceptance_criteria": list(task.acceptance_criteria),
            "owner_role": task.owner_role,
            "estimated_effort_hours": task.estimated_effort,
            "source_unit": "person-hour",
            "internal_unit": "person-day"
            if cfg.convert_hours_to_days else "person-hour",
            "hours_per_person_day": cfg.hours_per_person_day,
            "dependency_source": (
                "taskplan_global_graph"
                if task.task_id in graph_predecessors and not task.dependencies
                else "taskplan"
            ),
        }
        specs.append(
            TaskSpec(
                id=task.task_id,
                name=task.title,
                description=task.description,
                module=task.module_id,
                module_id=task.module_id,
                work_package_id=task.work_package_id,
                priority=Priority.coerce(task.priority),
                effort=effort_days,
                suggested_agent=role_key(task.owner_role) or "",
                acceptance=acceptance_text,
                depends_on=list(dict.fromkeys(dependencies)),
                requirement_ids=list(task.requirement_ids),
                acceptance_ids=list(task.acceptance_ids),
                upstream_status=task.status,
                risks="\n".join(task.risks),
                resources=dict(task.resources),
                extra=extra,
            )
        )
    return specs


def agents_from_taskplan(plan: TaskPlan) -> list[AgentProfile]:
    """根据 TaskPlan 中出现的角色自动生成标准 Agent 画像。

    技能取自 ``skills.AGENT_DEFAULT_SKILLS``，容量/效率/成本采用工业级默认值。
    调用方也可传入自己的 Agent 目录覆盖默认画像。
    """
    keys = [
        key
        for t in plan.tasks
        if (key := role_key(t.owner_role)) is not None
    ]
    # TaskPlan 只描述任务需求，没有 Agent 资源容量。若不补容量，
    # 带 resources 的任务会在 Filter/Timeline 被“未声明容量”全部挡住。
    # 以该 Agent 自己任务的最大单项需求作为容量，至少保证每项任务可排，
    # 同时让同一 Agent 的并发任务按资源峰值串行。
    resource_requirements: dict[str, dict[str, float]] = {}
    for task in plan.tasks:
        key = role_key(task.owner_role)
        if not key:
            continue
        bucket = resource_requirements.setdefault(key, {})
        for name, value in (task.resources or {}).items():
            bucket[name] = max(bucket.get(name, 0.0), float(value))

    profiles: list[AgentProfile] = []
    for key in dict.fromkeys(keys):
        profiles.append(
            AgentProfile(
                id=key,
                name=KEY_TO_ROLE.get(key, key),
                role=KEY_TO_ROLE.get(key, key),
                skills=list(AGENT_DEFAULT_SKILLS.get(key, ())),
                capacity=4,
                efficiency=1.0,
                cost_weight=1.0,
                resource_capacity=dict(resource_requirements.get(key, {})),
            )
        )
    return profiles


# ----------------------------------------------------------------------
# 编排覆盖校验（模块3 职责边界）
# ----------------------------------------------------------------------
@dataclass
class OrchestrationCoverage:
    """编排侧覆盖结果：每个上游任务都被分配、追溯链不断。"""

    upstream_task_count: int = 0
    orchestrated_task_count: int = 0
    assigned_task_count: int = 0
    missing_tasks: list[str] = field(default_factory=list)
    unassigned_tasks: list[str] = field(default_factory=list)
    extra_tasks: list[str] = field(default_factory=list)
    unresolved_roles: list[str] = field(default_factory=list)
    requirement_refs_carried: int = 0
    acceptance_refs_carried: int = 0
    missing_requirement_refs: list[str] = field(default_factory=list)
    missing_acceptance_refs: list[str] = field(default_factory=list)
    upstream_execution_ready: bool | None = None
    upstream_acceptance_total: int | None = None
    upstream_acceptance_covered: int | None = None
    gate_issues: list[str] = field(default_factory=list)
    passed: bool = False
    issues: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def verify_orchestration_coverage(
    output: OrchestrationPlan,
    plan: TaskPlan,
) -> OrchestrationCoverage:
    """核对编排输出对上游 TaskPlan 的覆盖情况。

    模块3 不计算需求覆盖率（归属模块2），只保证：
    - 每个上游任务都出现在编排结果并获得 Agent 指派；
    - 任务承接的需求/验收编号在编排侧完整保留、可回链。
    """
    upstream_ids = {t.task_id for t in plan.tasks}
    assigned_map = output.assignment_map()
    assigned_ids = set(assigned_map.keys())

    missing_tasks = sorted(upstream_ids - assigned_ids)
    extra_tasks = sorted(assigned_ids - upstream_ids)
    unassigned = sorted(upstream_ids - assigned_ids)
    unresolved_roles = sorted(
        {t.owner_role for t in plan.tasks if role_key(t.owner_role) is None}
    )

    expected_requirements: set[str] = set()
    expected_acceptance: set[str] = set()
    for task in plan.tasks:
        expected_requirements.update(task.requirement_ids)
        expected_acceptance.update(task.acceptance_ids)

    actual_requirements: set[str] = set()
    actual_acceptance: set[str] = set()
    for task_id in assigned_ids & upstream_ids:
        assignment = assigned_map[task_id]
        actual_requirements.update(assignment.requirement_ids)
        actual_acceptance.update(assignment.acceptance_ids)

    missing_requirements = sorted(expected_requirements - actual_requirements)
    missing_acceptance = sorted(expected_acceptance - actual_acceptance)

    issues: list[str] = []
    if missing_tasks:
        issues.append("以下上游任务未被编排：" + "、".join(missing_tasks))
    if extra_tasks:
        issues.append("编排出现上游不存在的任务：" + "、".join(extra_tasks))
    if unresolved_roles:
        issues.append("存在无法映射的执行角色：" + "、".join(unresolved_roles))
    if missing_requirements:
        issues.append(
            "以下需求编号未随指派保留：" + "、".join(missing_requirements)
        )
    if missing_acceptance:
        issues.append(
            "以下验收编号未随指派保留：" + "、".join(missing_acceptance)
        )

    gate_issues: list[str] = []
    validation = plan.validation_result
    if validation is not None:
        if validation.passed is not True:
            gate_issues.append("上游 TaskPlan 的结构校验 passed=false。")
        if validation.execution_ready is False:
            gate_issues.append("上游 TaskPlan 未通过执行就绪门禁（execution_ready=false）。")
        elif validation.execution_ready is True and validation.acceptance_total == 0:
            gate_issues.append("上游 TaskPlan 标记可执行，但需求级验收总数为 0。")
        if validation.acceptance_total is not None and validation.acceptance_total <= 0:
            gate_issues.append("上游 TaskPlan 没有需求级验收，不能证明任务可验收。")
        elif (
            validation.acceptance_total is not None
            and validation.acceptance_covered is not None
            and validation.acceptance_covered < validation.acceptance_total
        ):
            gate_issues.append(
                "上游 TaskPlan 验收未覆盖："
                f"{validation.acceptance_covered}/{validation.acceptance_total}。"
            )
        if (
            validation.acceptance_total is not None
            and validation.acceptance_total > 0
            and expected_acceptance
            and not actual_acceptance
        ):
            gate_issues.append("上游验收未以 acceptance_ids 绑定到任务，编排侧无验收可承接。")
        if validation.audit_status == "blocked" or validation.release_status == "blocked":
            gate_issues.append("上游审计/发布门禁 blocked。")
    if gate_issues:
        issues.extend(gate_issues)

    return OrchestrationCoverage(
        upstream_task_count=len(upstream_ids),
        # 这里是实际被编排的集合，不再无条件等于上游任务总数。
        orchestrated_task_count=len(assigned_ids & upstream_ids),
        assigned_task_count=len(assigned_ids & upstream_ids),
        missing_tasks=missing_tasks,
        unassigned_tasks=unassigned,
        extra_tasks=extra_tasks,
        unresolved_roles=unresolved_roles,
        requirement_refs_carried=len(actual_requirements & expected_requirements),
        acceptance_refs_carried=len(actual_acceptance & expected_acceptance),
        missing_requirement_refs=missing_requirements,
        missing_acceptance_refs=missing_acceptance,
        upstream_execution_ready=validation.execution_ready if validation else None,
        upstream_acceptance_total=validation.acceptance_total if validation else None,
        upstream_acceptance_covered=validation.acceptance_covered if validation else None,
        gate_issues=gate_issues,
        passed=not issues,
        issues=issues,
    )


# ----------------------------------------------------------------------
# 高层入口：一条调用完成「解析 → 转换 → 编排 → 覆盖校验」
# ----------------------------------------------------------------------
def orchestrate_taskplan(
    payload: Any,
    *,
    agents: list[AgentProfile] | None = None,
    config: OrchestrationConfig | None = None,
    upstream_config: UpstreamConfig | None = None,
    policy: SchedulingPolicy = SchedulingPolicy.HEFT,
) -> OrchestrationPlan:
    """端到端编排模块2 TaskPlan，返回可执行、可审计的 OrchestrationPlan。

    参数：
    - ``payload``：模块2 TaskPlan（dict 或已解析的 JSON 对象）；
    - ``agents``：Agent 画像；为 None 时按 TaskPlan 角色自动生成；
    - ``config``：编排配置（权重、阈值、网络等）；
    - ``upstream_config``：单位/严格模式等对接配置；
    - ``policy``：调度策略，默认 HEFT。

    覆盖校验与上游元数据写入 ``plan.meta``，不改变既有编排输出结构。
    """
    uc = upstream_config or UpstreamConfig()
    taskplan = parse_taskplan(payload, uc)
    specs = tasks_from_taskplan(taskplan, uc)
    agent_profiles = (
        agents if agents is not None else agents_from_taskplan(taskplan)
    )
    if not agent_profiles:
        LOGGER.error("无法生成 Agent 画像，TaskPlan 角色无法映射")
        raise ValidationError(
            "无法生成 Agent 画像，且调用方未提供 agents",
            errors=["请检查 TaskPlan 的 owner_role 是否可识别"],
        )

    service = OrchestrationService(config or OrchestrationConfig())
    requirement = taskplan.summary or "来自模块2 TaskPlan 的编排"
    output = service.orchestrate(
        requirement, specs, agent_profiles, policy=policy
    )

    coverage = verify_orchestration_coverage(output, taskplan)
    if coverage.passed:
        LOGGER.info("编排覆盖校验通过：%d 个上游任务全部指派", coverage.upstream_task_count)
    else:
        LOGGER.warning("编排覆盖校验未通过：%s", "；".join(coverage.issues))
    output.meta["upstream"] = {
        "plan_id": taskplan.plan_id,
        "project_id": taskplan.project_id,
        "source_project_id": taskplan.source_project_id,
        "plan_version": taskplan.plan_version,
        "revision": taskplan.revision,
        "source_requirement_version": taskplan.source_requirement_version,
        "source_requirement_hash": taskplan.source_requirement_hash,
        "status": taskplan.status,
        "hours_per_person_day": uc.hours_per_person_day,
        "internal_effort_unit": "person-day"
        if uc.convert_hours_to_days else "person-hour",
    }
    output.meta["orchestration_coverage"] = coverage.to_dict()
    return output


# ----------------------------------------------------------------------
# 内部辅助
# ----------------------------------------------------------------------
def _as_str_list(value: Any) -> list[str]:
    """把 list/tuple/set/单值统一为去重保序的字符串列表。"""
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, (list, tuple, set)):
        result: list[str] = []
        for item in value:
            text = str(item).strip()
            if text and text not in result:
                result.append(text)
        return result
    text = str(value).strip()
    return [text] if text else []


def _as_float(value: Any) -> float:
    """安全转 float；非法/None 返回 0.0。"""
    if value in (None, ""):
        return 0.0
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _optional_int(value: Any) -> int | None:
    """保留“字段不存在”与“0”的区别，用于下游不应误伤 legacy 计划。"""
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _is_int(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    if isinstance(value, str) and re.fullmatch(r"-?\d+", value.strip()):
        return True
    return False


def _valid_identifier(value: str) -> bool:
    return bool(value) and bool(_IDENTIFIER_RE.fullmatch(value))
