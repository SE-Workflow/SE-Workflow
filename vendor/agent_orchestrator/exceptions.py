"""领域异常层级。

所有异常都携带可直接展示给调用方的中文信息，编排模块内部不抛出裸
``Exception``，便于上层（Web / API / 执行引擎）做精确的错误分支处理。
"""

from __future__ import annotations

from typing import Iterable


class OrchestratorError(RuntimeError):
    """编排模块所有异常的基类。"""

    def __init__(self, message: str, *, details: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.details = details

    def as_dict(self) -> dict:
        return {"error": self.message, "details": self.details}


class ValidationError(OrchestratorError):
    """输入数据不满足编排契约（缺字段、ID 非法、引用悬空等）。"""

    def __init__(self, message: str, *, errors: Iterable[str] | None = None) -> None:
        super().__init__(message)
        self.errors = list(errors or [])

    def as_dict(self) -> dict:
        return {"error": self.message, "errors": self.errors}


class CyclicDependencyError(ValidationError):
    """依赖图中检测到环，无法构成 DAG。"""

    def __init__(self, cycle: Iterable[str]) -> None:
        self.cycle = list(cycle)
        super().__init__(
            "任务依赖中存在环，无法编排",
            errors=[" → ".join(self.cycle) if self.cycle else "检测到未知环"],
        )

    def as_dict(self) -> dict:
        payload = super().as_dict()
        payload["cycle"] = self.cycle
        return payload


class NoFeasibleAgentError(OrchestratorError):
    """Filter 阶段没有任何 Agent 能承接任务（通常触发兜底策略而非直接抛出）。"""

    def __init__(self, task_id: str, reasons: Iterable[str]) -> None:
        self.task_id = task_id
        self.reasons = list(reasons)
        super().__init__(
            f"任务 {task_id} 没有可承接的 Agent",
            details="；".join(self.reasons),
        )

    def as_dict(self) -> dict:
        payload = super().as_dict()
        payload["task_id"] = self.task_id
        payload["reasons"] = self.reasons
        return payload


class LLMPortError(OrchestratorError):
    """LLM 端口调用失败；混合编排时会自动回退纯算法模式。"""

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


class LLMOutputError(OrchestratorError):
    """LLM 输出经过多轮纠错仍无法解析或校验。"""

    def __init__(self, message: str, *, raw_preview: str = "") -> None:
        super().__init__(message, details=raw_preview[:800])
        self.raw_preview = raw_preview[:800]


class RepositoryError(OrchestratorError):
    """持久化仓储层错误（写入失败、标识符非法等）。"""


class PlanNotFoundError(RepositoryError):
    """指定的计划在仓储中不存在。"""

    def __init__(self, plan_id: str) -> None:
        self.plan_id = plan_id
        super().__init__(f"计划 {plan_id} 不存在")
