"""任务计划与编排核心模型、排期及文档渲染模块。

保留 M5 V2 工作流和平台共享引擎所需的能力；旧离线规格解析、任务分解
和完整生成流水线已移除。可视化、Web 工作台、模型复核属于可选插件，
不进入核心依赖。包顶层导出采用按需延迟加载（PEP 562）。
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

__version__ = "0.7.0"

_EXPORTS: dict[str, tuple[str, str]] = {
    "audit_plan": (".governance", "audit_plan"),
    "audit_spec": (".governance", "audit_spec"),
    "build_execution_waves": (".governance", "build_execution_waves"),
    "paths_overlap": (".governance", "paths_overlap"),
    "Agent": (".models", "Agent"),
    "OrchestrationPlan": (".models", "OrchestrationPlan"),
    "Task": (".models", "Task"),
    "default_agents": (".orchestrate", "default_agents"),
    "orchestrate": (".orchestrate", "orchestrate"),
    "build_traceability": (".render", "build_traceability"),
    "render_outputs": (".render", "render_outputs"),
    "write_outputs": (".render", "write_outputs"),
    "agents_for_tasks": (".taxonomy", "agents_for_tasks"),
}

if TYPE_CHECKING:
    from .governance import audit_plan, audit_spec, build_execution_waves, paths_overlap
    from .models import Agent, OrchestrationPlan, Task
    from .orchestrate import default_agents, orchestrate
    from .render import build_traceability, render_outputs, write_outputs
    from .taxonomy import agents_for_tasks

__all__ = [
    "Agent",
    "OrchestrationPlan",
    "Task",
    "agents_for_tasks",
    "audit_plan",
    "audit_spec",
    "build_execution_waves",
    "build_traceability",
    "default_agents",
    "orchestrate",
    "paths_overlap",
    "render_outputs",
    "write_outputs",
]


def __getattr__(name: str) -> Any:
    target = _EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr = target
    module = importlib.import_module(module_name, __name__)
    value = getattr(module, attr)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
