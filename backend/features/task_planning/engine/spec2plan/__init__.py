"""通用设计规格任务分解与编排模块。

输入：一份结构化的设计规格。
输出：任务分解文档与编排文档，供下游多 Agent 执行器消费。
可视化、Web 工作台、模型复核属于可选插件，不进入核心依赖。

包顶层导出采用按需延迟加载（PEP 562），避免 M5 V2 仅引用底层模型、
排期与日历时顺带加载全部 V1 离线规则分解模块。
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

__version__ = "0.7.0"

_EXPORTS: dict[str, tuple[str, str]] = {
    "SpecAnalysis": (".analysis", "SpecAnalysis"),
    "analyze_spec": (".analysis", "analyze_spec"),
    "extract_scope_paths": (".analysis", "extract_scope_paths"),
    "decompose": (".decompose", "decompose"),
    "audit_plan": (".governance", "audit_plan"),
    "audit_spec": (".governance", "audit_spec"),
    "build_execution_waves": (".governance", "build_execution_waves"),
    "paths_overlap": (".governance", "paths_overlap"),
    "Agent": (".models", "Agent"),
    "OrchestrationPlan": (".models", "OrchestrationPlan"),
    "Task": (".models", "Task"),
    "default_agents": (".orchestrate", "default_agents"),
    "orchestrate": (".orchestrate", "orchestrate"),
    "GeneratedPlan": (".pipeline", "GeneratedPlan"),
    "GenerationOptions": (".pipeline", "GenerationOptions"),
    "generate_plan": (".pipeline", "generate_plan"),
    "build_traceability": (".render", "build_traceability"),
    "render_outputs": (".render", "render_outputs"),
    "write_outputs": (".render", "write_outputs"),
    "parse_markdown": (".spec_parser", "parse_markdown"),
    "agents_for_tasks": (".taxonomy", "agents_for_tasks"),
}

if TYPE_CHECKING:
    from .analysis import SpecAnalysis, analyze_spec, extract_scope_paths
    from .decompose import decompose
    from .governance import audit_plan, audit_spec, build_execution_waves, paths_overlap
    from .models import Agent, OrchestrationPlan, Task
    from .orchestrate import default_agents, orchestrate
    from .pipeline import GeneratedPlan, GenerationOptions, generate_plan
    from .render import build_traceability, render_outputs, write_outputs
    from .spec_parser import parse_markdown
    from .taxonomy import agents_for_tasks

__all__ = [
    "Agent",
    "GeneratedPlan",
    "GenerationOptions",
    "OrchestrationPlan",
    "SpecAnalysis",
    "Task",
    "agents_for_tasks",
    "analyze_spec",
    "audit_plan",
    "audit_spec",
    "build_execution_waves",
    "build_traceability",
    "decompose",
    "default_agents",
    "extract_scope_paths",
    "generate_plan",
    "orchestrate",
    "parse_markdown",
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
