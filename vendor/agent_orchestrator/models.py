"""领域模型（Domain Model）。

编排模块内部所有计算都基于这些显式模型，而不是直接在松散 dict 上操作：
- 输入侧：``TaskSpec``（任务分解产物）、``AgentProfile``（Agent 能力画像）
- 输出侧：``OrchestrationPlan``（DAG 边、指派、阶段、时间线、质量指标）

模型全部使用标准库 ``dataclasses``，并提供 ``to_dict`` / ``from_dict`` 完成
与 JSON 之间的无损往返，保证模块零第三方依赖、可被任意宿主程序嵌入。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any, ClassVar, Optional


# ----------------------------------------------------------------------
# 枚举
# ----------------------------------------------------------------------
class Priority(str, Enum):
    """业务优先级，权重用于调度排序与资源争用时的取舍。"""

    P0 = "P0"
    P1 = "P1"
    P2 = "P2"

    @property
    def weight(self) -> int:
        return {"P0": 3, "P1": 2, "P2": 1}[self.value]

    @classmethod
    def coerce(cls, value: Any) -> "Priority":
        text = str(value or "").strip().upper()
        if text in ("P0", "P1", "P2"):
            return cls(text)
        # 模块2 的 P3 是“最低优先级”。内部枚举没有 P3，按 README 的
        # 兼容口径归并为 P2；不能再静默落到 P1，否则同一 TaskPlan 会
        # 在独立版和整合版得到不同的调度顺序。
        if text == "P3":
            return cls.P2
        return Priority.P1


class EdgeKind(str, Enum):
    """依赖边的语义类型，对齐工业界多 Agent handoff 约定。"""

    DEPENDENCY = "dependency"  # 交付依赖：后继必须等待前置产出
    FLOW = "flow"              # 流转 / 交接：工作物在 Agent 间移交
    REVIEW = "review"          # 评审 / 验收：质量门禁

    @classmethod
    def coerce(cls, value: Any) -> "EdgeKind":
        mapping = {
            "dependency": cls.DEPENDENCY,
            "dep": cls.DEPENDENCY,
            "依赖": cls.DEPENDENCY,
            "flow": cls.FLOW,
            "handoff": cls.FLOW,
            "流转": cls.FLOW,
            "交接": cls.FLOW,
            "review": cls.REVIEW,
            "approval": cls.REVIEW,
            "评审": cls.REVIEW,
            "验收": cls.REVIEW,
        }
        return mapping.get(str(value or "").strip().lower(), cls.DEPENDENCY)


class SchedulingPolicy(str, Enum):
    """调度策略选择。"""

    HEFT = "heft"                 # 异构最早完成时间（默认，工业界 DAG 调度基准）
    CRITICAL_PATH = "critical_path"  # 关键路径优先
    ROUND_ROBIN = "round_robin"   # 轮询（对照基线）
    LLM_AUGMENTED = "llm_augmented"  # LLM 偏好 + 确定性 HEFT


# ----------------------------------------------------------------------
# 输出 schema 版本与迁移机制
# ----------------------------------------------------------------------
# 每次 OrchestrationPlan 的 JSON 结构发生不兼容变化时递增，并注册对应迁移函数。
CURRENT_SCHEMA_VERSION: int = 1

# 迁移注册表：键为“源版本”，函数把该版本 dict 升级为下一版本。
_PLAN_MIGRATIONS: dict[int, Any] = {}


def register_plan_migration(from_version: int):
    """装饰器：注册一个把 ``from_version`` 升级到下一版本的迁移函数。"""

    def decorator(func):
        _PLAN_MIGRATIONS[from_version] = func
        return func

    return decorator


def migrate_plan_dict(raw: dict) -> dict:
    """把任意历史版本的 plan dict 逐级升级到当前版本。

    缺失 ``schema_version`` 的旧数据按版本 1 处理，保证早期产物可直接加载。
    """
    data = dict(raw)
    version = int(data.get("schema_version", 1))
    while version < CURRENT_SCHEMA_VERSION:
        migrator = _PLAN_MIGRATIONS.get(version)
        if migrator is None:
            raise ValueError(f"缺少 schema 版本 {version} 的迁移函数，无法加载旧数据")
        data = migrator(data)
        version += 1
    return data


# ----------------------------------------------------------------------
# 输入校验辅助
# ----------------------------------------------------------------------
def _positive_float(value: Any, label: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label}必须是数字") from exc
    if number <= 0 or number != number:
        raise ValueError(f"{label}必须大于 0")
    return number


def _non_negative_float(value: Any, label: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label}必须是数字") from exc
    if number < 0 or number != number:
        raise ValueError(f"{label}不能为负数")
    return number


def _positive_int(value: Any, label: str) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label}必须是整数") from exc
    if number <= 0:
        raise ValueError(f"{label}必须大于 0")
    return number


# ----------------------------------------------------------------------
# 输入模型
# ----------------------------------------------------------------------
@dataclass
class TaskSpec:
    """阶段一「任务分解」产出的单个原子任务（字段对齐 PMI WBS 字典）。

    字段按用途分三类：
    - 调度字段：``effort`` / ``priority`` / ``required_skills`` /
      ``suggested_agent`` 等，参与过滤、评分与排程；
    - 结构字段：``depends_on``，WBS 字典中的显式前置依赖，参与 DAG 构建，
      且优先级高于 LLM 建议与模块化兜底；
    - 治理字段：``wbs_code`` / ``cost`` / ``risks`` 等 WBS 字典管理信息，
      调度算法不计算，但原样留存以保证可审计、可追溯；任何未显式识别的
      字段统一收入 ``extra``，做到"信息不丢失"。
    """

    # --- 调度字段
    id: str
    name: str
    description: str = ""
    module: str = "通用"
    priority: Priority = Priority.P1
    effort: float = 2.0
    suggested_agent: str = ""      # 任务分解阶段给出的建议 Agent
    acceptance: str = ""
    required_skills: list[str] = field(default_factory=list)

    # --- 时间窗、截止期与多维资源
    release_time: float = 0.0          # 最早可开始（到达）时间
    deadline: Optional[float] = None   # 截止期（硬约束）
    resources: dict[str, float] = field(default_factory=dict)  # 多维资源需求
    # PERT 三点估算：effort 为最可能时长，另给乐观 / 悲观
    optimistic: Optional[float] = None
    pessimistic: Optional[float] = None

    # --- 结构字段：显式前置依赖
    depends_on: list[str] = field(default_factory=list)

    # --- 治理字段：WBS 字典留存（不参与调度）
    wbs_code: str = ""                  # 层级编码（code of accounts，如 1.2.3）
    exclusions: str = ""                # 明确不包含的范围
    deliverable_format: str = ""        # 交付物格式
    deliverable_recipient: str = ""     # 交付物接收人
    cost: Optional[float] = None        # 成本估算
    charge_code: str = ""               # 费用科目号
    management_owner: str = ""          # 管理责任人（区别于执行责任人）
    assumptions: str = ""               # 假设
    constraints: str = ""               # 约束
    risks: str = ""                     # 风险
    quality_requirements: str = ""      # 质量要求 / 技术参考
    revision: str = ""                  # 修订 / 版本记录

    # --- 上游 TaskPlan（模块2）追溯与归属字段
    module_id: str = ""               # 上游交付模块编号（如 M-CORE）
    work_package_id: str = ""         # 上游工作包编号（如 WP-FUNC-01）
    requirement_ids: list[str] = field(default_factory=list)  # 承接的来源需求编号
    acceptance_ids: list[str] = field(default_factory=list)   # 承接的验收用例编号
    upstream_status: str = ""         # 上游任务状态（todo/in_progress/done/blocked）
    extra: dict[str, Any] = field(default_factory=dict)  # 未识别字段兜底

    # 显式依赖字段的常见别名（含原项目/中英文 WBS 字典命名）
    _DEPENDENCY_KEYS: ClassVar[tuple[str, ...]] = (
        "depends_on", "dependencies", "prerequisites", "predecessors",
        "blocked_by", "depends", "deps", "前置", "前置依赖", "依赖",
    )
    # from_dict 中所有"已知"的 key，其余一律进 extra
    _KNOWN_KEYS: ClassVar[frozenset[str]] = frozenset({
        "id", "name", "title", "description", "desc", "module", "category",
        "priority", "effort", "agent", "suggested_agent", "acceptance",
        "required_skills", "wbs_code", "exclusions", "deliverable_format",
        "deliverable_recipient", "cost", "charge_code", "management_owner",
        "assumptions", "constraints", "risks", "quality_requirements",
        "revision", "extra",
        "module_id", "work_package_id", "requirement_ids", "acceptance_ids",
        "upstream_status",
        "release_time", "arrival_time", "release", "ready_at",
        "deadline", "due", "due_date",
        "resources", "resource_request", "resource_requirements",
        "optimistic", "opt", "best_case",
        "pessimistic", "pess", "worst_case",
        "depends_on", "dependencies", "prerequisites", "predecessors",
        "blocked_by", "depends", "deps", "前置", "前置依赖", "依赖",
    })

    @staticmethod
    def _coerce_str_list(value: Any) -> list[str]:
        """把 list / 逗号顿号分隔字符串 / 单值统一成去重后的字符串列表。"""
        if value is None:
            tokens: list[Any] = []
        elif isinstance(value, str):
            tokens = re.split(r"[,，;；、\s]+", value)
        elif isinstance(value, (list, tuple, set)):
            tokens = list(value)
        else:
            tokens = [value]
        result: list[str] = []
        for token in tokens:
            text = str(token).strip()
            if text and text not in result:
                result.append(text)
        return result

    @classmethod
    def from_dict(cls, raw: dict) -> "TaskSpec":
        def first_text(*keys: str, default: str = "") -> str:
            for key in keys:
                if raw.get(key) is not None:
                    return str(raw[key])
            return default

        dependency_value: Any = None
        for key in cls._DEPENDENCY_KEYS:
            if raw.get(key) is not None:
                dependency_value = raw[key]
                break

        def first_optional_float(*keys: str) -> Optional[float]:
            """保留兼容入口；TaskSpec.from_dict 已改为带非负校验的版本。"""
            for key in keys:
                value = raw.get(key)
                if value not in (None, ""):
                    return float(value)
            return None

        # 多维资源需求：接受 dict，键为资源名、值为需求量。
        # 负资源会让资源时间线出现“负占用”，必须在入口拒绝。
        resources_raw = raw.get("resources")
        if resources_raw is None:
            resources_raw = (
                raw.get("resource_request") or raw.get("resource_requirements")
            )
        resources = {}
        if isinstance(resources_raw, dict):
            for key, value in resources_raw.items():
                resources[str(key)] = _non_negative_float(
                    value, f"任务 {raw.get('id', '?')} 的资源 {key}"
                )

        effort_raw = raw.get("effort")
        effort = (
            2.0 if effort_raw in (None, "")
            else _positive_float(effort_raw, f"任务 {raw.get('id', '?')} 的 effort")
        )
        release_raw = (
            raw.get("release_time") if raw.get("release_time") is not None
            else raw.get("arrival_time") if raw.get("arrival_time") is not None
            else raw.get("release") if raw.get("release") is not None
            else 0.0
        )
        release_time = _non_negative_float(
            release_raw, f"任务 {raw.get('id', '?')} 的 release_time"
        )

        def optional_non_negative(*keys: str) -> Optional[float]:
            for key in keys:
                value = raw.get(key)
                if value not in (None, ""):
                    return _non_negative_float(
                        value, f"任务 {raw.get('id', '?')} 的 {key}"
                    )
            return None

        cost_raw = raw.get("cost")
        cost = (
            None if cost_raw in (None, "")
            else _non_negative_float(cost_raw, f"任务 {raw.get('id', '?')} 的 cost")
        )

        # 合并上一轮留存的 extra 与本轮未识别的顶层字段，保证往返稳定不嵌套
        nested_extra = raw.get("extra")
        nested_extra = nested_extra if isinstance(nested_extra, dict) else {}
        extra = dict(nested_extra)
        extra.update(
            {key: value for key, value in raw.items() if key not in cls._KNOWN_KEYS}
        )

        return cls(
            id=str(raw["id"]),
            name=first_text("name", "title", default=str(raw["id"])),
            description=first_text("description", "desc"),
            module=first_text("module", "category", default="通用"),
            priority=Priority.coerce(raw.get("priority")),
            effort=effort,
            suggested_agent=first_text("agent", "suggested_agent"),
            acceptance=first_text("acceptance"),
            required_skills=cls._coerce_str_list(raw.get("required_skills")),
            release_time=release_time,
            deadline=optional_non_negative("deadline", "due", "due_date"),
            resources=resources,
            optimistic=optional_non_negative("optimistic", "opt", "best_case"),
            pessimistic=optional_non_negative("pessimistic", "pess", "worst_case"),
            depends_on=cls._coerce_str_list(dependency_value),
            wbs_code=first_text("wbs_code"),
            exclusions=first_text("exclusions"),
            deliverable_format=first_text("deliverable_format"),
            deliverable_recipient=first_text("deliverable_recipient"),
            cost=cost,
            charge_code=first_text("charge_code"),
            management_owner=first_text("management_owner"),
            assumptions=first_text("assumptions"),
            constraints=first_text("constraints"),
            risks=first_text("risks"),
            quality_requirements=first_text("quality_requirements"),
            revision=first_text("revision"),
            module_id=first_text("module_id"),
            work_package_id=first_text("work_package_id"),
            requirement_ids=cls._coerce_str_list(raw.get("requirement_ids")),
            acceptance_ids=cls._coerce_str_list(raw.get("acceptance_ids")),
            upstream_status=first_text("upstream_status"),
            extra=extra,
        )

    def to_dict(self) -> dict:
        data = asdict(self)
        data["priority"] = self.priority.value
        return data


@dataclass
class AgentProfile:
    """Agent 的能力与容量画像，是 Filter / Score 阶段的决策依据。"""

    id: str
    name: str
    role: str = ""
    color: str = "#64748b"
    icon: str = "•"
    skills: list[str] = field(default_factory=list)
    skill_aliases: list[str] = field(default_factory=list)
    capacity: int = 4              # 最大并发任务槽（容量约束）
    efficiency: float = 1.0        # 执行效率系数：执行时长 = effort / efficiency
    cost_weight: float = 1.0       # 单位成本权重，异构环境成本优化用
    enabled: bool = True
    available_from: float = 0.0    # 最早可投入时间（时间窗约束）
    resource_capacity: dict[str, float] = field(default_factory=dict)  # 多维资源总量

    @classmethod
    def from_dict(cls, raw: dict) -> "AgentProfile":
        agent_id = str(raw.get("id") or "").strip()
        if not agent_id:
            raise ValueError("Agent ID 不能为空")
        capacity_value = raw.get("capacity")
        capacity = (
            4 if capacity_value in (None, "")
            else _positive_int(capacity_value, f"Agent {agent_id} 的 capacity")
        )
        efficiency_value = raw.get("efficiency")
        efficiency = (
            1.0 if efficiency_value in (None, "")
            else _positive_float(efficiency_value, f"Agent {agent_id} 的 efficiency")
        )
        cost_value = raw.get("cost_weight")
        cost_weight = (
            1.0 if cost_value in (None, "")
            else _non_negative_float(cost_value, f"Agent {agent_id} 的 cost_weight")
        )
        available_value = raw.get("available_from")
        available_from = (
            0.0 if available_value in (None, "")
            else _non_negative_float(available_value, f"Agent {agent_id} 的 available_from")
        )
        resources: dict[str, float] = {}
        raw_resources = raw.get("resource_capacity") or raw.get("resource_limits") or {}
        if isinstance(raw_resources, dict):
            for key, value in raw_resources.items():
                resources[str(key)] = _non_negative_float(
                    value, f"Agent {agent_id} 的资源 {key}"
                )
        return cls(
            id=agent_id,
            name=str(raw.get("name") or agent_id),
            role=str(raw.get("role") or ""),
            color=str(raw.get("color") or "#64748b"),
            icon=str(raw.get("icon") or "•"),
            skills=[str(s) for s in (raw.get("skills") or [])],
            skill_aliases=[str(s) for s in (raw.get("skill_aliases") or [])],
            capacity=capacity,
            efficiency=efficiency,
            cost_weight=cost_weight,
            enabled=bool(raw.get("enabled", True)),
            available_from=available_from,
            resource_capacity=resources,
        )

    def to_dict(self) -> dict:
        return asdict(self)


# ----------------------------------------------------------------------
# 过程 / 输出模型
# ----------------------------------------------------------------------
@dataclass
class ScoreBreakdown:
    """单次「任务 × Agent」候选的多维评分明细，用于决策可解释性。"""

    agent_id: str
    est: float = 0.0               # 最早开始时间
    eft: float = 0.0               # 最早完成时间
    skill_score: float = 0.0       # 技能匹配度 [0,1]
    locality_score: float = 0.0    # 数据本地性 / 交接亲和 [0,1]
    balance_score: float = 0.0     # 负载均衡 [0,1]
    cost: float = 0.0              # 执行成本（duration × 单位成本权重）
    cost_score: float = 0.0        # 成本归一化得分 [0,1]
    eft_score: float = 0.0         # EFT 归一化得分 [0,1]
    total_score: float = 0.0       # 加权总分
    reasons: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, raw: dict) -> "ScoreBreakdown":
        return cls(
            agent_id=str(raw.get("agent_id", "")),
            est=float(raw.get("est", 0.0)),
            eft=float(raw.get("eft", 0.0)),
            skill_score=float(raw.get("skill_score", 0.0)),
            locality_score=float(raw.get("locality_score", 0.0)),
            balance_score=float(raw.get("balance_score", 0.0)),
            cost=float(raw.get("cost", 0.0)),
            cost_score=float(raw.get("cost_score", 0.0)),
            eft_score=float(raw.get("eft_score", 0.0)),
            total_score=float(raw.get("total_score", 0.0)),
            reasons=[str(r) for r in raw.get("reasons", [])],
        )

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class DependencyEdge:
    """DAG 中的一条依赖边。"""

    source: str
    target: str
    kind: EdgeKind = EdgeKind.DEPENDENCY
    label: str = ""
    critical: bool = False

    @classmethod
    def from_dict(cls, raw: dict) -> "DependencyEdge":
        return cls(
            source=str(raw.get("from") or raw.get("source")),
            target=str(raw.get("to") or raw.get("target")),
            kind=EdgeKind.coerce(raw.get("kind")),
            label=str(raw.get("label") or ""),
            critical=bool(raw.get("critical", False)),
        )

    def to_dict(self) -> dict:
        return {
            "from": self.source,
            "to": self.target,
            "kind": self.kind.value,
            "label": self.label,
            "critical": self.critical,
        }


@dataclass
class TaskAssignment:
    """单个任务的最终指派结果与决策依据。"""

    task_id: str
    agent_id: str
    start: float
    finish: float
    score: ScoreBreakdown
    source: str = "heft"           # heft / critical_path / round_robin / llm / fallback
    overridden: bool = False       # 是否覆盖了任务分解的建议 Agent
    override_reason: str = ""
    # 排期审计字段：数据何时就绪、Agent 何时有空、为什么等待
    data_ready: float = 0.0        # 前置交付 + 交接完成时间（不含资源等待）
    agent_ready_at: float = 0.0    # 该 Agent 时间线上最早可用时间
    duration: float = 0.0          # 实际执行时长 = effort / efficiency
    wait_reason: str = ""
    wait_kind: str = ""            # dependency / resource / capacity / availability / release / ""
    # 上游追溯字段：从 TaskSpec 带到输出指派，供覆盖校验与宿主回链。
    owner_role: str = ""
    requirement_ids: list[str] = field(default_factory=list)
    acceptance_ids: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, raw: dict) -> "TaskAssignment":
        return cls(
            task_id=str(raw["task_id"]),
            agent_id=str(raw["agent_id"]),
            start=float(raw.get("start", 0.0)),
            finish=float(raw.get("finish", 0.0)),
            score=ScoreBreakdown.from_dict(raw.get("score") or {}),
            source=str(raw.get("source", "heft")),
            overridden=bool(raw.get("overridden", False)),
            override_reason=str(raw.get("override_reason", "")),
            data_ready=float(raw.get("data_ready", 0.0)),
            agent_ready_at=float(raw.get("agent_ready_at", 0.0)),
            duration=float(raw.get("duration", 0.0)),
            wait_reason=str(raw.get("wait_reason", "")),
            wait_kind=str(raw.get("wait_kind", "")),
            owner_role=str(raw.get("owner_role", "")),
            requirement_ids=[str(item) for item in (raw.get("requirement_ids") or [])],
            acceptance_ids=[str(item) for item in (raw.get("acceptance_ids") or [])],
        )

    def to_dict(self) -> dict:
        return {
            "task_id": self.task_id,
            "agent_id": self.agent_id,
            "start": round(self.start, 2),
            "finish": round(self.finish, 2),
            "score": self.score.to_dict(),
            "source": self.source,
            "overridden": self.overridden,
            "override_reason": self.override_reason,
            "data_ready": round(self.data_ready, 2),
            "agent_ready_at": round(self.agent_ready_at, 2),
            "duration": round(self.duration, 2),
            "wait_reason": self.wait_reason,
            "wait_kind": self.wait_kind,
            "owner_role": self.owner_role,
            "requirement_ids": list(self.requirement_ids),
            "acceptance_ids": list(self.acceptance_ids),
        }


@dataclass
class ScheduleEntry:
    """Agent 时间线上的一个占用区间。"""

    task_id: str
    start: float
    finish: float
    resources: dict[str, float] = field(default_factory=dict)
    data_ready: float = 0.0
    wait_reason: str = ""
    wait_kind: str = ""

    @classmethod
    def from_dict(cls, raw: dict) -> "ScheduleEntry":
        return cls(
            task_id=str(raw["task_id"]),
            start=float(raw.get("start", 0.0)),
            finish=float(raw.get("finish", 0.0)),
            resources={
                str(key): float(value)
                for key, value in (raw.get("resources") or {}).items()
            },
            data_ready=float(raw.get("data_ready", 0.0)),
            wait_reason=str(raw.get("wait_reason", "")),
            wait_kind=str(raw.get("wait_kind", "")),
        )

    def to_dict(self) -> dict:
        return {
            "task_id": self.task_id,
            "start": round(self.start, 2),
            "finish": round(self.finish, 2),
            "resources": {
                str(key): round(float(value), 3)
                for key, value in self.resources.items()
            },
            "data_ready": round(self.data_ready, 2),
            "wait_reason": self.wait_reason,
            "wait_kind": self.wait_kind,
        }


@dataclass
class Stage:
    """执行阶段 / 波次（wave）：同一阶段内的任务可并行推进。"""

    level: int
    name: str
    node_ids: list[str]
    parallel: bool = False
    effort: float = 0.0
    # 实际排期统计：阶段起止、阶段内峰值并发（用于区分“同层”与“真并行”）
    start: float = 0.0
    finish: float = 0.0
    peak: int = 0
    waiting: int = 0

    @classmethod
    def from_dict(cls, raw: dict) -> "Stage":
        nodes = raw.get("nodes")
        if nodes is None:
            nodes = raw.get("node_ids", [])
        return cls(
            level=int(raw.get("level", 0)),
            name=str(raw.get("name", "")),
            node_ids=[str(n) for n in nodes],
            parallel=bool(raw.get("parallel", False)),
            effort=float(raw.get("effort", 0.0)),
            start=float(raw.get("start", 0.0)),
            finish=float(raw.get("finish", 0.0)),
            peak=int(raw.get("peak", 0)),
            waiting=int(raw.get("waiting", 0)),
        )

    def to_dict(self) -> dict:
        return {
            "level": self.level,
            "name": self.name,
            "nodes": list(self.node_ids),
            "parallel": self.parallel,
            "effort": round(self.effort, 1),
            "start": round(self.start, 2),
            "finish": round(self.finish, 2),
            "peak": self.peak,
            "waiting": self.waiting,
        }


@dataclass
class ParallelGroup:
    """显式并行任务组。"""

    name: str
    node_ids: list[str]
    level: Optional[int] = None

    @classmethod
    def from_dict(cls, raw: dict) -> "ParallelGroup":
        nodes = raw.get("nodes")
        if nodes is None:
            nodes = raw.get("node_ids", [])
        return cls(
            name=str(raw.get("name", "")),
            node_ids=[str(n) for n in nodes],
            level=raw.get("level"),
        )

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "nodes": list(self.node_ids),
            "level": self.level,
        }


@dataclass
class OrchestrationPlan:
    """编排模块的完整输出，可直接 JSON 序列化并交给执行 / 可视化模块。"""

    requirement: str
    policy: SchedulingPolicy
    edges: list[DependencyEdge]
    assignments: list[TaskAssignment]
    stages: list[Stage]
    parallel_groups: list[ParallelGroup]
    timeline: dict[str, list[ScheduleEntry]]
    metrics: dict[str, Any]
    critical_path: list[str] = field(default_factory=list)
    critical_links: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    float_analysis: dict[str, Any] = field(default_factory=dict)  # CPM ES/EF/LS/LF/TF/FF
    meta: dict[str, Any] = field(default_factory=dict)

    def assignment_map(self) -> dict[str, TaskAssignment]:
        return {item.task_id: item for item in self.assignments}

    @classmethod
    def from_dict(cls, raw: dict) -> "OrchestrationPlan":
        """从 dict 重建计划，自动经过 schema 版本迁移。"""
        data = migrate_plan_dict(raw)
        try:
            policy = SchedulingPolicy(data.get("policy", "heft"))
        except ValueError:
            policy = SchedulingPolicy.HEFT
        return cls(
            requirement=str(data.get("requirement", "")),
            policy=policy,
            edges=[DependencyEdge.from_dict(edge) for edge in data.get("edges", [])],
            assignments=[
                TaskAssignment.from_dict(item)
                for item in data.get("assignments", [])
            ],
            stages=[Stage.from_dict(stage) for stage in data.get("stages", [])],
            parallel_groups=[
                ParallelGroup.from_dict(group)
                for group in data.get("parallel_groups", [])
            ],
            timeline={
                str(agent_id): [ScheduleEntry.from_dict(entry) for entry in entries]
                for agent_id, entries in (data.get("timeline") or {}).items()
            },
            metrics=data.get("metrics") or {},
            critical_path=[str(c) for c in data.get("critical_path", [])],
            critical_links=list(data.get("critical_links") or []),
            warnings=[str(w) for w in data.get("warnings", [])],
            float_analysis=data.get("float_analysis") or {},
            meta=data.get("meta") or {},
        )

    def to_dict(self) -> dict:
        return {
            "schema_version": CURRENT_SCHEMA_VERSION,
            "requirement": self.requirement,
            "policy": self.policy.value,
            "edges": [edge.to_dict() for edge in self.edges],
            "assignments": [item.to_dict() for item in self.assignments],
            "stages": [stage.to_dict() for stage in self.stages],
            "parallel_groups": [group.to_dict() for group in self.parallel_groups],
            "timeline": {
                agent_id: [entry.to_dict() for entry in entries]
                for agent_id, entries in self.timeline.items()
            },
            "metrics": self.metrics,
            "critical_path": list(self.critical_path),
            "critical_links": list(self.critical_links),
            "warnings": list(self.warnings),
            "float_analysis": self.float_analysis,
            "meta": self.meta,
        }
