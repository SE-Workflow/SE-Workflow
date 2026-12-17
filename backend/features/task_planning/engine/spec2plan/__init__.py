"""通用设计规格任务分解与编排模块。

输入：一份结构化的设计规格。
输出：任务分解文档与编排文档，供下游多 Agent 执行器消费。
可视化、Web 工作台、模型复核属于可选插件，不进入核心依赖。
"""

from .analysis import SpecAnalysis, analyze_spec, extract_scope_paths
from .decompose import decompose
from .governance import audit_plan, audit_spec, build_execution_waves, paths_overlap
from .models import Agent, OrchestrationPlan, Task
from .orchestrate import default_agents, orchestrate
from .pipeline import GeneratedPlan, GenerationOptions, generate_plan
from .render import build_traceability, render_outputs, write_outputs
from .spec_parser import parse_markdown
from .taxonomy import agents_for_tasks

__version__ = "0.7.0"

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
