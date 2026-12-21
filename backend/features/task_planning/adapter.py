"""模块 5（任务分解与编排）的仓库内引导层。

任务计划引擎位于本功能的 ``engine/`` 目录。这里把该目录加入
``sys.path``，再暴露稳定的导入入口。

核心库 ``spec2plan`` 随 ``engine/`` 一起分发，可独立安装、
独立测试；本文件只负责在仓库内定位它。``D:/SE/spec2plan`` 是独立
工作副本，不参与运行时导入。
"""

from __future__ import annotations

import sys
from pathlib import Path

MODULE_ROOT = Path(__file__).resolve().parent / "engine"

# 仓库内副本必须优先于 site-packages 里可能存在的旧版 spec2plan；
# 否则网页/CLI 可能悄悄用上缺少新字段的旧实现。
_resolved_root = str(MODULE_ROOT.resolve())
while _resolved_root in sys.path:
    sys.path.remove(_resolved_root)
sys.path.insert(0, _resolved_root)

for _name in [name for name in sys.modules if name == "spec2plan" or name.startswith("spec2plan.")]:
    _file = getattr(sys.modules[_name], "__file__", "") or ""
    try:
        _inside = Path(_file).resolve().is_relative_to(MODULE_ROOT.resolve())
    except (OSError, ValueError):
        _inside = False
    if not _inside:
        del sys.modules[_name]

from taskplan_service import (
    HandoffContext,
    TaskPlanBundle,
    advance_workflow,
    available,
    generate_from_handoff,
    generate_from_spec,
    start_workflow,
)
from taskplan_service import handoff as handoff_module
from taskplan_service import taskplan as taskplan_module

__all__ = [
    "HandoffContext",
    "TaskPlanBundle",
    "advance_workflow",
    "available",
    "generate_from_handoff",
    "generate_from_spec",
    "handoff_module",
    "start_workflow",
    "taskplan_module",
]
