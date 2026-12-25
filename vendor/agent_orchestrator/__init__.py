"""Agent 编排 + 任务分配算法模块（工业级，独立可运行 / 可嵌入）。

公共 API：

    # 领域模型与配置
    TaskSpec, AgentProfile, OrchestrationPlan, SchedulingPolicy,
    OrchestrationConfig, WeightProfile,

    # 服务门面
    OrchestrationService, OrchestrationMode,

    # 适配器（接入宿主任务分解 / Agent 目录 / LLM 客户端）
    tasks_from_decomposition, agents_from_catalog,
    LLMClientAdapter, to_legacy_orchestration,

    # 模块2（TaskPlan）上游对接：解析 / 转换 / 覆盖校验 / 端到端入口
    UpstreamConfig, TaskPlan, parse_taskplan,
    tasks_from_taskplan, agents_from_taskplan,
    OrchestrationCoverage, verify_orchestration_coverage,
    orchestrate_taskplan,

    # 异常
    OrchestratorError, ValidationError, CyclicDependencyError,
"""

from .adapters import (
    LLMClientAdapter,
    agents_from_catalog,
    tasks_from_decomposition,
    to_legacy_orchestration,
)
from .exceptions import (
    CyclicDependencyError,
    OrchestratorError,
    PlanNotFoundError,
    RepositoryError,
    ValidationError,
)
from .repository import (
    FilePlanRepository,
    InMemoryPlanRepository,
    PlanRepository,
    validate_plan_id,
)
from .server import create_server
from .models import (
    CURRENT_SCHEMA_VERSION,
    AgentProfile,
    OrchestrationPlan,
    SchedulingPolicy,
    TaskSpec,
    migrate_plan_dict,
    register_plan_migration,
)
from .execution import (
    ExecutionReport,
    RetryPolicy,
    TaskState,
    simulate_execution,
)
from .multiobjective import ObjectivePoint, explore_tradeoffs, pareto_front
from .network import NetworkModel
from .ports import OrchestrationConfig, WeightProfile
from .ranks import ActivityTime, schedule_analysis
from .service import OrchestrationMode, OrchestrationService
from .uncertainty import SimulationResult, monte_carlo, pert_estimate
from .visualization import render_plan_html, save_plan_html
from .wbs_quality import WbsQualityReport, validate_wbs
from .logconfig import JsonFormatter, configure_logging, get_logger
from .upstream import (
    OrchestrationCoverage,
    TaskPlan,
    UpstreamConfig,
    UpstreamGraph,
    UpstreamModule,
    UpstreamTask,
    UpstreamValidation,
    UpstreamWorkPackage,
    agents_from_taskplan,
    orchestrate_taskplan,
    parse_taskplan,
    tasks_from_taskplan,
    verify_orchestration_coverage,
)

__version__ = "1.2.0"

__all__ = [
    "TaskSpec",
    "AgentProfile",
    "OrchestrationPlan",
    "SchedulingPolicy",
    "CURRENT_SCHEMA_VERSION",
    "migrate_plan_dict",
    "register_plan_migration",
    "OrchestrationConfig",
    "WeightProfile",
    "OrchestrationService",
    "OrchestrationMode",
    "tasks_from_decomposition",
    "agents_from_catalog",
    "LLMClientAdapter",
    "to_legacy_orchestration",
    "render_plan_html",
    "save_plan_html",
    # 网络 / 调度分析 / 多目标 / 不确定性 / 质量 / 模拟
    "NetworkModel",
    "ActivityTime",
    "schedule_analysis",
    "ObjectivePoint",
    "pareto_front",
    "explore_tradeoffs",
    "pert_estimate",
    "monte_carlo",
    "SimulationResult",
    "validate_wbs",
    "WbsQualityReport",
    "simulate_execution",
    "RetryPolicy",
    "TaskState",
    "ExecutionReport",
    "OrchestratorError",
    "ValidationError",
    "CyclicDependencyError",
    "RepositoryError",
    "PlanNotFoundError",
    # 统一结构化日志
    "configure_logging",
    "get_logger",
    "JsonFormatter",
    # 持久化仓储与 HTTP 服务
    "PlanRepository",
    "InMemoryPlanRepository",
    "FilePlanRepository",
    "validate_plan_id",
    "create_server",
    # 模块2（TaskPlan）上游对接
    "UpstreamConfig",
    "TaskPlan",
    "UpstreamModule",
    "UpstreamWorkPackage",
    "UpstreamTask",
    "UpstreamGraph",
    "UpstreamValidation",
    "OrchestrationCoverage",
    "parse_taskplan",
    "tasks_from_taskplan",
    "agents_from_taskplan",
    "verify_orchestration_coverage",
    "orchestrate_taskplan",
    "__version__",
]
