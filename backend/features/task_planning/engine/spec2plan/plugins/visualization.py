"""单文件 HTML 可视化可选插件；只有显式请求时才加载。"""

from __future__ import annotations

from ..models import OrchestrationPlan
from ..render import render_html


def render_plan_html(plan: OrchestrationPlan) -> str:
    """渲染评审用的 plan.html；不进入默认四件套。"""
    return render_html(plan)
