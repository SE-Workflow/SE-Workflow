"""M5 任务分解与编排服务。

该包是 SE Workflow 对 ``spec2plan`` 核心库的应用层封装：

- ``handoff``  : 模块 1 设计交接 → 设计规格文档（M5 的唯一输入形态）
- ``taskplan`` : ``OrchestrationPlan`` → 任务分解 / 任务编排文档与 TaskPlan
- ``studio``   : TaskPlan → Studio 工作流程图（节点、依赖、排期）

核心算法全部在 ``spec2plan`` 中，本包不复制解析、分解和调度逻辑。
"""

from .contracts import HandoffContext, TaskPlanBundle
from .service import available, generate_from_handoff, generate_from_spec
from .taskplan import (
    approve_taskplan,
    refresh_delivery_manifest,
    verify_delivery_manifest,
)

__all__ = [
    "HandoffContext",
    "TaskPlanBundle",
    "approve_taskplan",
    "available",
    "generate_from_handoff",
    "generate_from_spec",
    "refresh_delivery_manifest",
    "verify_delivery_manifest",
]
