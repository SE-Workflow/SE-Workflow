"""可视化输出适配器：把编排方案渲染成自包含的静态 HTML 报告。

工业界调度器除了返回结构化数据，通常还会产出可直接查看的可视化工件
（调度报告 / DAG 看板）。本模块把 :class:`OrchestrationPlan` 渲染成一个
**单文件、零外部依赖、完全离线**的 HTML：

- 编排流程图：按阶段分层的 SVG DAG，节点按 Agent 着色，边区分
  依赖 / 交接 / 评审，实际关键链可一键高亮；
- 执行甘特图：每个 Agent 的真实 HEFT 时间线，含并发子车道、资源等待、
  截止期与逾期标记；
- 阶段波次：按实际排期重叠关系展示同层并发与串行波次；
- 质量指标：HEFT/CPM 双工期、容量利用、负载均衡、并行度、健康度明细。

渲染只依赖 Python 标准库；前端使用原生 SVG / HTML / CSS / JS，不引用
任何 CDN，拷贝到任意机器双击即可打开，符合模块"可移植、拼积木"的定位。
"""

from __future__ import annotations

import json
from typing import Optional

from .models import AgentProfile, OrchestrationPlan, TaskSpec


# ----------------------------------------------------------------------
# 数据视图（精简成前端需要的字段，避免暴露内部细节）
# ----------------------------------------------------------------------
def _task_view(tasks: list[TaskSpec]) -> dict:
    view: dict[str, dict] = {}
    for task in tasks:
        view[task.id] = {
            "id": task.id,
            "name": task.name,
            "description": task.description,
            "module": task.module,
            "priority": task.priority.value,
            "effort": task.effort,
            "acceptance": task.acceptance,
            "suggested_agent": task.suggested_agent,
            "required_skills": list(task.required_skills),
            "resources": dict(task.resources),
            "release_time": task.release_time,
            "deadline": task.deadline,
            "optimistic": task.optimistic,
            "pessimistic": task.pessimistic,
            "cost": task.cost,
            "wbs_code": task.wbs_code,
        }
    return view


def _agent_view(agents: list[AgentProfile]) -> dict:
    view: dict[str, dict] = {}
    for agent in agents:
        view[agent.id] = {
            "id": agent.id,
            "name": agent.name,
            "role": agent.role,
            "color": agent.color,
            "icon": agent.icon,
            "capacity": agent.capacity,
            "efficiency": agent.efficiency,
            "enabled": agent.enabled,
            "resource_capacity": dict(agent.resource_capacity),
            "cost_weight": agent.cost_weight,
            "available_from": agent.available_from,
        }
    return view


def _annotate_essential_edges(plan_dict: dict) -> None:
    """给报告边写统一的 ``essential`` 标记，和结果页消费同一份事实。"""
    edges = plan_dict.get("edges") or []
    assignments = {
        str(item.get("task_id")): item
        for item in (plan_dict.get("assignments") or [])
        if isinstance(item, dict)
    }
    incoming: dict[str, list[dict]] = {}
    for edge in edges:
        edge["essential"] = bool(edge.get("critical"))
        incoming.setdefault(str(edge.get("to")), []).append(edge)

    def finish_of(edge: dict) -> float:
        assignment = assignments.get(str(edge.get("from"))) or {}
        try:
            return float(assignment.get("finish"))
        except (TypeError, ValueError):
            return 0.0

    for group in incoming.values():
        primary = sorted(
            group,
            key=lambda item: (finish_of(item), 1 if item.get("critical") else 0),
            reverse=True,
        )[0]
        primary["essential"] = True


def render_plan_html(
    plan: OrchestrationPlan,
    tasks: Optional[list[TaskSpec]] = None,
    agents: Optional[list[AgentProfile]] = None,
    *,
    quality_report=None,
    risk_simulation=None,
    execution_report=None,
    tradeoffs: Optional[list] = None,
) -> str:
    """把编排方案渲染成完整的 HTML 字符串。

    可选的增强分析（均接受带 ``to_dict`` 的报告对象）：
    ``quality_report``（WBS 质量）、``risk_simulation``（蒙特卡洛）、
    ``execution_report``（离散事件模拟）、``tradeoffs``（多目标点列表）。
    """
    plan_payload = plan.to_dict()
    _annotate_essential_edges(plan_payload)
    payload = {
        "plan": plan_payload,
        "tasks": _task_view(tasks) if tasks else {},
        "agents": _agent_view(agents) if agents else {},
        "extras": {
            "quality": quality_report.to_dict() if quality_report else None,
            "risk": risk_simulation.to_dict() if risk_simulation else None,
            "execution": execution_report.to_dict() if execution_report else None,
            "tradeoffs": (
                [point.to_dict() for point in tradeoffs]
                if tradeoffs else None
            ),
        },
    }
    # 转义 '<' 防止数据中的 </script> 破坏页面
    data_json = json.dumps(payload, ensure_ascii=False).replace("<", "\\u003c")
    return _HTML_TEMPLATE.replace("/*__DATA__*/", data_json)


def save_plan_html(
    plan: OrchestrationPlan,
    path: str,
    tasks: Optional[list[TaskSpec]] = None,
    agents: Optional[list[AgentProfile]] = None,
    *,
    quality_report=None,
    risk_simulation=None,
    execution_report=None,
    tradeoffs: Optional[list] = None,
) -> str:
    """渲染并把 HTML 写入 ``path``，返回该路径。"""
    html = render_plan_html(
        plan, tasks, agents,
        quality_report=quality_report,
        risk_simulation=risk_simulation,
        execution_report=execution_report,
        tradeoffs=tradeoffs,
    )
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(html)
    return path


# ----------------------------------------------------------------------
# HTML 模板（内联 CSS / JS，零外部依赖）
# ----------------------------------------------------------------------
_HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Agent 编排可视化报告</title>
<style>
  :root {
    --bg: #f1f5f9;
    --card: #ffffff;
    --ink: #0f172a;
    --muted: #64748b;
    --line: #e2e8f0;
    --brand: #6366f1;
    --brand-soft: #eef2ff;
    --critical: #f59e0b;
    --danger: #ef4444;
    --shadow: 0 1px 3px rgba(15, 23, 42, .08), 0 8px 24px rgba(15, 23, 42, .06);
    --radius: 14px;
  }
  * { box-sizing: border-box; }
  html, body { margin: 0; padding: 0; }
  body {
    background: var(--bg);
    color: var(--ink);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC",
      "Microsoft YaHei", "Helvetica Neue", Arial, sans-serif;
    font-size: 14px;
    line-height: 1.55;
  }
  .wrap { max-width: 1280px; margin: 0 auto; padding: 28px 24px 60px; }

  /* Header */
  header.top { margin-bottom: 22px; }
  header.top h1 { font-size: 24px; margin: 0 0 8px; letter-spacing: .5px; }
  header.top .req { color: var(--muted); max-width: 900px; margin: 0 0 14px; }
  .badges { display: flex; gap: 8px; flex-wrap: wrap; }
  .badge {
    display: inline-flex; align-items: center; gap: 6px;
    background: var(--card); border: 1px solid var(--line);
    border-radius: 999px; padding: 4px 12px; font-size: 12.5px; color: var(--muted);
  }
  .badge b { color: var(--ink); font-weight: 600; }

  /* KPI cards */
  .kpis {
    display: grid; grid-template-columns: repeat(6, 1fr);
    gap: 14px; margin-bottom: 22px;
  }
  .kpi {
    background: var(--card); border: 1px solid var(--line);
    border-radius: var(--radius); padding: 16px 16px 14px; box-shadow: var(--shadow);
  }
  .kpi .k-label { font-size: 12px; color: var(--muted); margin-bottom: 8px; }
  .kpi .k-value { font-size: 26px; font-weight: 700; letter-spacing: .5px; }
  .kpi .k-unit { font-size: 13px; color: var(--muted); font-weight: 500; margin-left: 2px; }
  .kpi.accent .k-value { color: var(--brand); }
  .kpi .k-hint { font-size: 11px; color: var(--muted); margin-top: 6px; line-height: 1.4; }

  /* Tabs */
  .tabs {
    display: flex; gap: 4px; border-bottom: 1px solid var(--line); margin-bottom: 20px;
  }
  .tab {
    appearance: none; border: none; background: transparent; cursor: pointer;
    padding: 11px 18px; font-size: 14.5px; color: var(--muted);
    border-bottom: 2px solid transparent; margin-bottom: -1px; font-family: inherit;
  }
  .tab:hover { color: var(--ink); }
  .tab.active { color: var(--brand); border-bottom-color: var(--brand); font-weight: 600; }

  .panel { display: none; }
  .panel.active { display: block; }
  .card {
    background: var(--card); border: 1px solid var(--line);
    border-radius: var(--radius); box-shadow: var(--shadow); padding: 18px;
  }

  /* DAG */
  .dag-toolbar { display: flex; align-items: center; gap: 10px; margin-bottom: 12px; }
  .switch { display: inline-flex; align-items: center; gap: 7px; color: var(--muted); font-size: 13px; cursor: pointer; }
  .legend { display: flex; gap: 16px; margin-left: auto; flex-wrap: wrap; }
  .legend .item { display: inline-flex; align-items: center; gap: 7px; font-size: 12.5px; color: var(--muted); }
  .legend .swatch { width: 26px; height: 0; border-top-width: 2.5px; border-top-style: solid; }
  .mini-btn {
    border: 1px solid var(--line); background: #fff; color: var(--ink);
    border-radius: 8px; padding: 5px 12px; font-size: 12.5px; cursor: pointer;
  }
  .mini-btn:hover { border-color: var(--brand); color: var(--brand); }
  .dag-hint { font-size: 12.5px; color: var(--muted); }
  .dag-scroll { overflow: auto; border: 1px solid var(--line); border-radius: 12px; background: #fbfcfe; }
  svg.dag { display: block; }
  .dag-node {
    width: 100%; height: 100%; background: #fff;
    border: 1px solid var(--line); border-radius: 12px; overflow: hidden;
    box-shadow: 0 2px 8px rgba(15,23,42,.08);
    display: flex; flex-direction: column; padding: 0;
    cursor: grab; user-select: none; -webkit-user-select: none;
  }
  .dag-node.dragging { cursor: grabbing; box-shadow: 0 8px 22px rgba(15,23,42,.22); }
  .dag-node .bar { height: 5px; background: var(--accent, var(--brand)); }
  .dag-node .nid-row { display: flex; align-items: center; justify-content: space-between; padding: 8px 12px 0; }
  .dag-node .nid { font-size: 11px; color: var(--muted); font-weight: 600; letter-spacing: .5px; padding: 0; }
  .dag-node .lvl { font-size: 10px; font-weight: 700; color: var(--brand); background: rgba(79,110,247,.12); border-radius: 6px; padding: 1px 6px; letter-spacing: .3px; white-space: nowrap; }
  .dag-node .nname { font-size: 13.5px; font-weight: 700; padding: 2px 12px; line-height: 1.35; }
  .dag-node .nagent { font-size: 12px; color: var(--ink); padding: 4px 12px 0; display: flex; align-items: center; gap: 5px; }
  .dag-node .ntime { font-size: 11px; color: var(--muted); padding: 2px 12px 8px; margin-top: auto; }
  .dag-node.cp { border-color: var(--critical); box-shadow: 0 0 0 2px rgba(245,158,11,.18), 0 4px 14px rgba(245,158,11,.18); }
  svg.dag .edge { fill: none; stroke-width: 1.5; transition: opacity .18s ease; }
  svg.dag .edge.dependency { stroke: #e2e8f0; }
  svg.dag .edge.critical { stroke: var(--critical); stroke-width: 2.2; }
  /* 默认只画关键链和每个任务的主依赖（真正决定其开始时间的前驱），
     其余依赖在悬停任务时临时展开；取消勾选可查看全部。 */
  svg.dag.essential-only .edge:not(.essential),
  svg.dag.essential-only .dot:not(.essential) { display: none; }
  svg.dag.essential-only.focusing .edge.related,
  svg.dag.essential-only.focusing .dot.related { display: inline; }
  svg.dag.dim .edge:not(.critical) { opacity: .1; }
  svg.dag.dim .dag-node:not(.cp) { opacity: .4; }
  /* hover 聚焦：无关节点/连线淡出，相关项高亮，便于查看单个任务上下游 */
  svg.dag.focusing .edge { opacity: .1; }
  svg.dag.focusing .edge.related { opacity: 1; }
  svg.dag foreignObject { transition: opacity .18s ease; }
  svg.dag.focusing foreignObject { opacity: .3; }
  svg.dag.focusing foreignObject.related { opacity: 1; }
  /* 终点圆点：柔和指示每条线“流向”哪个节点，替代生硬箭头 */
  svg.dag .dot { transition: opacity .18s ease; }
  svg.dag .dot.dependency { fill: #cbd5e1; }
  svg.dag .dot.critical { fill: var(--critical); }
  svg.dag.focusing .dot { opacity: .1; }
  svg.dag.focusing .dot.related { opacity: 1; }
  /* 流向动画：虚线沿路径向目标节点流动，运动方向即执行先后 */
  svg.dag.flowing .edge.dependency { stroke: #cbd5e1; }
  svg.dag.flowing .edge { stroke-dasharray: 6 7; animation: dashflow .9s linear infinite; }
  svg.dag.flowing .edge.critical { animation-duration: .7s; }
  @keyframes dashflow { to { stroke-dashoffset: -13; } }

  /* Tooltip */
  #tooltip {
    position: fixed; z-index: 50; pointer-events: none; display: none;
    background: #0f172a; color: #f8fafc; border-radius: 10px;
    padding: 12px 14px; max-width: 320px; font-size: 12.5px; box-shadow: 0 10px 30px rgba(0,0,0,.3);
  }
  #tooltip .tt-title { font-weight: 700; font-size: 13.5px; margin-bottom: 6px; }
  #tooltip .tt-row { display: flex; gap: 8px; margin-top: 3px; }
  #tooltip .tt-k { color: #94a3b8; min-width: 56px; flex: none; }
  #tooltip .tt-v { color: #e2e8f0; }

  /* Gantt：每个 Agent 一条泳道，内部按并发数拆子车道；等待段用斜纹 */
  .gantt { border: 1px solid var(--line); border-radius: 12px; overflow: hidden; }
  .gantt-toolbar { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; margin-bottom: 12px; }
  .gantt-toolbar .grow { margin-left: auto; }
  .gantt-scroll { overflow-x: auto; }
  .gantt-canvas { min-width: 940px; }
  .gantt .g-head { display: flex; position: relative; height: 32px; background: #f8fafc; border-bottom: 1px solid var(--line); }
  .gantt .g-label-col { width: 176px; flex: none; }
  .gantt .g-head-label { display: flex; align-items: center; font-size: 11.5px; color: var(--muted); font-weight: 600; padding-left: 14px; }
  .gantt .g-unit { position: absolute; right: 8px; top: 8px; font-size: 11px; color: var(--muted); }
  .gantt .g-track-area { position: relative; flex: 1; min-width: 0; }
  .gantt .tick { position: absolute; top: 0; bottom: 0; border-left: 1px solid var(--line); font-size: 11px; color: var(--muted); padding-left: 5px; padding-top: 7px; white-space: nowrap; }
  .gantt .tick.end { border-left-style: dashed; color: var(--ink); font-weight: 700; }
  .gantt .g-row { display: flex; min-height: 46px; border-bottom: 1px solid var(--line); }
  .gantt .g-row:last-child { border-bottom: none; }
  .gantt .g-row.idle { opacity: .56; background: #fcfdff; }
  .gantt .g-agent {
    width: 176px; flex: none; display: flex; align-items: flex-start; gap: 8px;
    padding: 12px; border-right: 1px solid var(--line); background: #f8fafc; font-size: 13px; font-weight: 600;
  }
  .gantt .g-agent .g-name { line-height: 1.25; }
  .gantt .g-agent .g-sub { display: block; font-size: 10.5px; color: var(--muted); font-weight: 500; margin-top: 3px; }
  .gantt .g-dot { width: 9px; height: 9px; border-radius: 50%; flex: none; margin-top: 4px; }
  .gantt .g-lane { position: relative; flex: 1; min-width: 0; }
  .gantt .block {
    position: absolute; height: 26px; border-radius: 7px;
    display: flex; align-items: center; justify-content: center; padding: 0 4px;
    font-size: 10px; font-weight: 600; letter-spacing: .2px;
    color: #fff; white-space: nowrap; overflow: hidden; cursor: default;
    box-shadow: inset 0 0 0 1px rgba(255,255,255,.22);
  }
  .gantt .block.cp { box-shadow: 0 0 0 2px var(--critical), inset 0 0 0 1px rgba(255,255,255,.3); }
  .gantt .block.is-traced { outline: 3px solid var(--ink); outline-offset: 2px; z-index: 1; }
  .gantt .block.late { background: repeating-linear-gradient(135deg, #ef4444, #ef4444 7px, #b91c1c 7px, #b91c1c 14px) !important; }
  .gantt .wait {
    position: absolute; height: 26px; border-radius: 7px;
    background: repeating-linear-gradient(135deg, #fef3c7, #fef3c7 6px, #fde68a 6px, #fde68a 12px);
    border: 1px dashed #d97706; color: #92400e;
    display: flex; align-items: center; justify-content: center;
    font-size: 9.5px; font-weight: 700; overflow: hidden; white-space: nowrap;
  }
  .gantt .wait.resource { background: repeating-linear-gradient(135deg, #fee2e2, #fee2e2 6px, #fecaca 6px, #fecaca 12px); border-color: #dc2626; color: #991b1b; }
  .gantt.hide-wait .wait { display: none; }
  .gantt .deadline {
    position: absolute; top: 2px; bottom: 2px; width: 0; border-left: 2px dashed #dc2626; z-index: 3;
  }
  .gantt .deadline::after {
    content: "截止"; position: absolute; top: -1px; left: 3px; font-size: 9px; color: #b91c1c;
    background: #fff; padding: 0 2px; border-radius: 3px;
  }
  .gantt .lane-guide { position: absolute; left: 0; right: 0; border-top: 1px dashed #eef2f7; }
  .gantt-legend { display: flex; gap: 16px; flex-wrap: wrap; font-size: 11.5px; color: var(--muted); margin-top: 10px; }
  .gantt-legend .lg { display: inline-flex; align-items: center; gap: 6px; }
  .gantt-legend .sw { width: 18px; height: 9px; border-radius: 3px; display: inline-block; }

  /* Waves */
  .waves { display: flex; gap: 0; align-items: stretch; overflow-x: auto; padding-bottom: 6px; }
  .wave {
    min-width: 210px; flex: none; background: #f8fafc; border: 1px solid var(--line);
    border-radius: 12px; padding: 14px; margin-right: 34px; position: relative;
  }
  .wave:not(:last-child)::after {
    content: "→"; position: absolute; right: -28px; top: 50%; transform: translateY(-50%);
    font-size: 22px; color: var(--muted);
  }
  .wave .w-head { display: flex; align-items: center; gap: 8px; margin-bottom: 10px; }
  .wave .w-name { font-weight: 700; font-size: 14.5px; }
  .pill { font-size: 11px; border-radius: 999px; padding: 2px 9px; font-weight: 600; }
  .pill.par { background: #dbeafe; color: #1d4ed8; }
  .pill.seq { background: #f1f5f9; color: #475569; }
  .wave .w-meta { font-size: 12px; color: var(--muted); margin-bottom: 10px; }
  .wave .w-task { background: #fff; border: 1px solid var(--line); border-radius: 9px; padding: 8px 10px; margin-bottom: 7px; }
  .wave .w-task .t-name { font-weight: 600; font-size: 13px; }
  .wave .w-task .t-sub { font-size: 11.5px; color: var(--muted); margin-top: 2px; display: flex; align-items: center; gap: 6px; }
  .wave .w-task .mini-dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; }

  /* Metrics detail */
  .metric-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
  .metric-box h3 { margin: 0 0 12px; font-size: 14.5px; }
  .m-row { display: flex; justify-content: space-between; padding: 7px 0; border-bottom: 1px dashed var(--line); font-size: 13px; }
  .m-row:last-child { border-bottom: none; }
  .m-row .m-k { color: var(--muted); }
  .m-row .m-v { font-weight: 600; }
  .m-note { font-size: 12px; color: var(--muted); background: #f8fafc; border-radius: 8px; padding: 8px 12px; margin: 0 0 10px; }
  table.util { width: 100%; border-collapse: collapse; font-size: 12.5px; }
  table.util th, table.util td { text-align: left; padding: 8px 6px; border-bottom: 1px solid var(--line); }
  table.util th { color: var(--muted); font-weight: 600; }
  .bar-track { background: var(--line); border-radius: 999px; height: 8px; width: 110px; overflow: hidden; display: inline-block; vertical-align: middle; }
  .bar-fill { height: 100%; border-radius: 999px; }

  /* Warnings */
  .warnings { margin-top: 20px; }
  .warning-box {
    background: #fffbeb; border: 1px solid #fde68a; color: #92400e;
    border-radius: 12px; padding: 14px 16px;
  }
  .warning-box h3 { margin: 0 0 8px; font-size: 14px; }
  .warning-box li { margin: 4px 0; }

  /* Section titles & generic data table */
  .sec-title { margin: 0 0 6px; font-size: 15.5px; }
  .sec-sub { color: var(--muted); font-size: 12.5px; margin: 0 0 14px; }
  .table-scroll { overflow-x: auto; }
  table.data-table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
  table.data-table th, table.data-table td {
    text-align: left; padding: 9px 10px; border-bottom: 1px solid var(--line); white-space: nowrap;
  }
  table.data-table th { color: var(--muted); font-weight: 600; background: #f8fafc; }
  table.data-table tr.crit-row td { background: #fffbeb; font-weight: 600; }
  .tag {
    display: inline-block; font-size: 11px; font-weight: 700; border-radius: 999px;
    padding: 2px 9px;
  }
  .tag.error { background: #fee2e2; color: #b91c1c; }
  .tag.warning { background: #fef3c7; color: #92400e; }
  .tag.ok { background: #dcfce7; color: #15803d; }
  .tag.fail { background: #fee2e2; color: #b91c1c; }
  .pct-row { display: flex; align-items: center; gap: 10px; margin: 9px 0; }
  .pct-row .p-label { width: 64px; flex: none; color: var(--muted); font-size: 12.5px; }
  .pct-row .p-track { flex: 1; background: var(--line); border-radius: 999px; height: 10px; overflow: hidden; }
  .pct-row .p-fill { height: 100%; border-radius: 999px; background: var(--brand); }
  .pct-row .p-val { width: 64px; flex: none; text-align: right; font-weight: 600; font-size: 12.5px; }
  .stat-line { display: flex; justify-content: space-between; padding: 8px 0; border-bottom: 1px dashed var(--line); font-size: 13px; }
  .stat-line .s-k { color: var(--muted); }
  .stat-line .s-v { font-weight: 600; }
  .pareto-scroll { overflow-x: auto; }

  /* 新手引导卡片 */
  .onboarding {
    background: linear-gradient(135deg, #eef2ff 0%, #f5f3ff 100%);
    border: 1px solid #e0e7ff; border-radius: var(--radius);
    padding: 18px 20px; margin-bottom: 22px; position: relative;
  }
  .onboarding .ob-title { font-weight: 700; font-size: 15px; margin: 0 40px 12px 0; color: #3730a3; }
  .onboarding .ob-steps { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; }
  .onboarding .ob-step { display: flex; gap: 10px; align-items: flex-start; font-size: 12.5px; color: #475569; }
  .onboarding .ob-num {
    flex: none; width: 22px; height: 22px; border-radius: 50%; background: var(--brand);
    color: #fff; font-weight: 700; font-size: 12px; display: flex; align-items: center; justify-content: center;
  }
  .onboarding .ob-close {
    position: absolute; top: 12px; right: 14px; border: none; background: transparent;
    color: #64748b; cursor: pointer; font-size: 18px; line-height: 1; padding: 2px 6px;
  }
  .onboarding .ob-close:hover { color: var(--ink); }

  /* 项目概览 */
  .overview {
    background: var(--card); border: 1px solid var(--line); border-radius: var(--radius);
    box-shadow: var(--shadow); padding: 20px 22px; margin-bottom: 22px;
  }
  .overview .ov-title { font-size: 16px; font-weight: 700; margin: 0 0 16px; display: flex; align-items: center; gap: 8px; }
  .overview .ov-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 14px; }
  .overview .ov-item { background: #f8fafc; border-radius: 10px; padding: 14px; }
  .overview .ov-cap { font-size: 12px; color: var(--muted); margin-bottom: 4px; }
  .overview .ov-big { font-size: 22px; font-weight: 700; line-height: 1.2; }
  .overview .ov-big small { font-size: 12px; color: var(--muted); font-weight: 500; }
  .overview .ov-note { font-size: 11.5px; color: var(--muted); margin-top: 6px; line-height: 1.5; }
  .overview .ov-verdict {
    margin-top: 16px; padding: 12px 14px; border-radius: 10px;
    font-size: 13px; display: flex; gap: 10px; align-items: flex-start; line-height: 1.55;
  }
  .overview .ov-verdict.good { background: #f0fdf4; color: #166534; }
  .overview .ov-verdict.mid { background: #fffbeb; color: #92400e; }

  /* 视图说明条 */
  .view-guide {
    background: #f8fafc; border-left: 3px solid var(--brand); border-radius: 8px;
    padding: 10px 14px; font-size: 12.5px; color: #475569; margin-bottom: 16px; line-height: 1.55;
  }
  .view-guide b { color: var(--ink); }

  /* 技术细节折叠 */
  details.tech {
    background: var(--card); border: 1px solid var(--line); border-radius: 10px;
    padding: 10px 16px; margin-bottom: 18px;
  }
  details.tech summary { cursor: pointer; font-size: 13px; color: var(--muted); font-weight: 600; }
  details.tech .tech-body { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 12px; }

  /* 帮助按钮与弹窗 */
  .help-fab {
    position: fixed; right: 24px; bottom: 24px; z-index: 90;
    border: none; background: var(--brand); color: #fff; cursor: pointer;
    border-radius: 999px; padding: 12px 20px; font-size: 14px; font-weight: 600;
    box-shadow: 0 6px 20px rgba(99,102,241,.4); font-family: inherit;
  }
  .help-fab:hover { background: #4f46e5; }
  .modal-mask {
    position: fixed; inset: 0; background: rgba(15,23,42,.45); display: none;
    align-items: center; justify-content: center; z-index: 100; padding: 20px;
  }
  .modal-mask.show { display: flex; }
  .modal {
    background: #fff; border-radius: 16px; max-width: 660px; width: 100%;
    max-height: 85vh; overflow-y: auto; padding: 26px;
  }
  .modal h2 { margin: 0 0 6px; font-size: 19px; }
  .modal .modal-sub { color: var(--muted); font-size: 13px; margin: 0 0 18px; }
  .modal h4 { margin: 18px 0 8px; font-size: 14px; }
  .gloss-item { padding: 8px 0; border-bottom: 1px solid var(--line); font-size: 13px; }
  .gloss-item b { color: var(--brand); }
  .modal-close { float: right; border: none; background: transparent; font-size: 22px; cursor: pointer; color: var(--muted); margin: -6px -6px 0 0; }

  @media (max-width: 1100px) { .kpis { grid-template-columns: repeat(3, 1fr); } .metric-grid { grid-template-columns: 1fr; } .overview .ov-grid { grid-template-columns: repeat(2,1fr); } }
  @media (max-width: 640px) { .kpis { grid-template-columns: repeat(2, 1fr); } .onboarding .ob-steps { grid-template-columns: 1fr; } .overview .ov-grid { grid-template-columns: 1fr; } }
  .dag-node:focus-visible, .gantt .block:focus-visible, .tab:focus-visible {
    outline: 3px solid rgba(99,102,241,.55); outline-offset: 2px;
  }
  @media (prefers-reduced-motion: reduce) {
    svg.dag.flowing .edge { animation: none; }
    * { scroll-behavior: auto !important; }
  }
  @media print {
    body { background: #fff; }
    .wrap { max-width: none; padding: 0; }
    .tabs, .dag-toolbar, .gantt-toolbar, .help-fab, .onboarding, .view-guide { display: none !important; }
    .panel { display: block !important; break-inside: avoid; }
    .card, .overview, .kpis { box-shadow: none; }
    .kpi { break-inside: avoid; }
  }
</style>
</head>
<body>
<div class="wrap">
  <header class="top">
    <h1>Agent 编排可视化报告</h1>
    <p class="req" id="req"></p>
  </header>

  <div class="onboarding" id="onboarding">
    <button class="ob-close" id="obClose" title="关闭引导">×</button>
    <div class="ob-title">👋 第一次使用？先花 30 秒看懂这份项目计划</div>
    <div class="ob-steps">
      <div class="ob-step"><span class="ob-num">1</span><span>先看下方「项目概览」，快速了解工期、参与人数和整体结论</span></div>
      <div class="ob-step"><span class="ob-num">2</span><span>「编排流程图」用圆点和上下位置，展示任务的先后顺序</span></div>
      <div class="ob-step"><span class="ob-num">3</span><span>切换上方标签，可查看甘特图、阶段、浮动等不同细节</span></div>
      <div class="ob-step"><span class="ob-num">4</span><span>遇到不懂的词，点右下角「使用帮助」查看通俗解释</span></div>
    </div>
  </div>

  <div class="overview" id="overview">
    <div class="ov-title">📋 项目概览</div>
    <div class="ov-grid" id="ovGrid"></div>
    <div class="ov-verdict" id="ovVerdict"></div>
  </div>

  <details class="tech">
    <summary>⚙️ 技术参数（运行模式、算法等，普通用户可忽略）</summary>
    <div class="tech-body" id="badges"></div>
  </details>

  <div class="kpis" id="kpis"></div>

  <div class="tabs" id="tabs">
    <button class="tab active" data-tab="dag">编排流程图</button>
    <button class="tab" data-tab="gantt">执行甘特图</button>
    <button class="tab" data-tab="waves">阶段波次</button>
    <button class="tab" data-tab="float">浮动分析</button>
    <button class="tab" data-tab="metrics">质量指标</button>
    <span id="extraTabs" style="display:contents"></span>
  </div>

  <section class="panel active" id="panel-dag">
    <div class="card">
      <div class="view-guide">
        <b>怎么看：</b>任务从上往下执行，越靠上越早开始；卡片右上角 L1、L2 表示它属于第几波。默认画<b>关键链 + 每个任务的主依赖</b>（前驱中完成最晚、真正决定它开始时间的那条），避免完整依赖图挤成一团；鼠标悬停任务会展开它的直接上下游，取消勾选“必要依赖”可查看全部依赖。可直接拖动卡片，圆点指向后续任务。
      </div>
      <div class="dag-toolbar">
        <label class="switch"><input type="checkbox" id="cpToggle" checked> 必要依赖</label>
        <label class="switch"><input type="checkbox" id="flowToggle"> 流向动画</label>
        <button type="button" class="mini-btn" id="dagReset">重置布局</button>
        <span class="dag-hint" id="dagHint">关键链 + 主依赖；取消勾选可看全部</span>
        <div class="legend">
          <span class="item"><span class="swatch" style="border-top-color:#94a3b8"></span>主依赖（悬停展开全部）</span>
          <span class="item"><span class="swatch" style="border-top-color:#f59e0b"></span>关键链（实际排期）</span>
        </div>
      </div>
      <div class="dag-scroll"><svg class="dag essential-only" id="dagSvg" xmlns="http://www.w3.org/2000/svg"></svg></div>
    </div>
  </section>

  <section class="panel" id="panel-gantt">
    <div class="card">
      <div class="view-guide">
        <b>怎么看：</b>每一行是一个角色，行高会随该角色同时承接的任务数自动增加子车道；彩色块是真实 HEFT 占用区间，<b>斜纹段</b>是等待（橙＝等并发槽/可用时间，红＝等 CPU 等多维资源），<b>红色虚线</b>是任务截止期。块上的“关键链”描边与 DAG 一致。
      </div>
      <div class="gantt-toolbar">
        <label class="switch"><input type="checkbox" id="ganttIdleToggle"> 显示未分配角色</label>
        <label class="switch"><input type="checkbox" id="ganttWaitToggle" checked> 显示等待段</label>
        <button type="button" class="mini-btn" id="ganttExport">导出任务 CSV</button>
        <button type="button" class="mini-btn" id="reportPrint">打印 / 另存 PDF</button>
        <span class="dag-hint grow">时间单位：工作日；横轴终点固定为 HEFT 总工期</span>
      </div>
      <p class="sec-sub" id="ganttTaskLocation" role="status" hidden></p>
      <div class="gantt" id="gantt"></div>
    </div>
  </section>

  <section class="panel" id="panel-waves">
    <div class="card">
      <div class="view-guide">
        <b>怎么看：</b>「波次」是按依赖分出的同层任务组，不是“所有成员一定能同时做”。标签显示该层在真实排期里的峰值并发；若显示“同层（实际无重叠）”，说明它们虽无依赖，但被 Agent 容量或资源串行化了。
      </div>
      <div class="waves" id="waves"></div>
    </div>
  </section>

  <section class="panel" id="panel-metrics">
    <div class="view-guide">
      <b>怎么看：</b>这里是对这份计划的「量化体检」。利用率越高说明角色越忙、人力越不浪费；负载均衡看各角色分到的活儿是否平均。
    </div>
    <div class="metric-grid">
      <div class="card metric-box"><h3>工期与并行度</h3><div id="mLeft"></div></div>
      <div class="card metric-box"><h3>角色利用率与负载</h3><div id="mRight"></div></div>
    </div>
  </section>

  <section class="panel" id="panel-float">
    <div class="card">
      <h3 class="sec-title">任务缓冲分析：哪些任务能拖、哪些不能拖</h3>
      <div class="view-guide">
        <b>怎么看：</b>前 5 列是<b>不含资源/交接的 CPM 理想值</b>，只用来判断结构上的零缓冲；第 6 列起才是 HEFT 真实排期。<b>TF＝0 不等于实际关键</b>——资源等待会让一个 TF 很大的任务实际逾期。请重点看「实际自由缓冲」和「截止余量」，负值表示已经拖不动或已逾期。
      </div>
      <p class="sec-sub" id="floatSummary"></p>
      <div class="table-scroll"><table class="data-table" id="floatTable"></table></div>
    </div>
  </section>

  <div id="extraPanels"></div>

  <div class="warnings" id="warningsWrap" style="display:none">
    <div class="warning-box">
      <h3>⚠ 编排告警</h3>
      <ul id="warningList"></ul>
    </div>
  </div>
</div>

<div id="tooltip"></div>

<button class="help-fab" id="helpFab">❓ 使用帮助</button>
<div class="modal-mask" id="helpMask">
  <div class="modal">
    <button class="modal-close" id="helpClose">×</button>
    <h2>使用帮助与名词解释</h2>
    <p class="modal-sub">这份报告回答四件事：项目要做哪些任务、谁来做、按什么顺序、多久能完成。下面用大白话解释常见名词。</p>
    <h4>核心名词</h4>
    <div class="gloss-item"><b>任务（T01、T02…）</b>：项目里要完成的一件具体工作。</div>
    <div class="gloss-item"><b>角色 / Agent</b>：负责执行任务的人或系统，如产品经理、后端开发。</div>
    <div class="gloss-item"><b>依赖</b>：一个任务必须等另一个做完才能开始，就像先打地基再盖楼。</div>
    <div class="gloss-item"><b>关键链</b>：从实际排期反推的一串“卡住开始时间”的约束（依赖、交接、同 Agent 资源）。它和总工期一样长；任何一个环节延迟，整个项目就会延迟。</div>
    <div class="gloss-item"><b>关键链（HEFT）</b>：在真实 Agent 并发与资源约束下，决定最终工期的任务链，可能包含“等资源/等槽位”的等待；它与只按工作量算出的 CPM 关键路径不一定相同。</div>
    <div class="gloss-item"><b>CPM 关键路径</b>：只按工作量算出的理想最长路径，不考虑资源与效率差异；用于结构分析和浮动计算，不能直接当作可拖天数。</div>
    <div class="gloss-item"><b>波次 / 阶段</b>：把任务按依赖分成的同层批次。同层只代表“没有硬依赖”，能不能同时做要看 Agent 容量与实际排期。</div>
    <div class="gloss-item"><b>工作日（人天）</b>：一个人工作一天的工作量；HEFT 区间还会除以 Agent 效率。</div>
    <h4>缓冲分析里的字母</h4>
    <div class="gloss-item"><b>ES / EF</b>：CPM 理想的最早开始 / 最早完成时间。</div>
    <div class="gloss-item"><b>LS / LF</b>：CPM 理想的最晚开始 / 最晚完成而不影响工期的时间。</div>
    <div class="gloss-item"><b>TF 总缓冲</b>：CPM 下最多能拖多久而不影响总工期；不含资源等待，不能直接当作实际可拖天数。</div>
    <div class="gloss-item"><b>实际自由缓冲</b>：在已经排好的 HEFT 计划里，不推后任何后继任务还能拖多久。</div>
    <div class="gloss-item"><b>截止余量</b>：任务截止期减实际完成时间；负数就是已经逾期。</div>
    <h4>质量指标里的词</h4>
    <div class="gloss-item"><b>利用率</b>：角色真正有任务在跑的时间占比；只在承接了任务的角色间求平均，闲置角色单列。</div>
    <div class="gloss-item"><b>负载均衡（CV / 基尼系数）</b>：衡量承接任务的角色忙闲是否平均，数字越小越均衡；含闲置角色的 CV 只作审计参考。</div>
    <div class="gloss-item"><b>健康度</b>：综合在岗利用率、在岗均衡与并发利用给出的 0–1 评分，越高整体越理想。</div>
  </div>
</div>

<script>
const DATA = /*__DATA__*/;
const plan = DATA.plan;
const tasks = DATA.tasks;
const agents = DATA.agents;
const traceTaskId = new URLSearchParams(window.location.search).get("task");

const SVGNS = "http://www.w3.org/2000/svg";
const assignByTask = {};
plan.assignments.forEach(a => { assignByTask[a.task_id] = a; });
const CP = new Set(plan.critical_path);

const agentOf = id => (assignByTask[id] || {}).agent_id || "";
const agentColor = id => (agents[id] || {}).color || "#64748b";
const agentName = id => (agents[id] || {}).name || id;
const taskName = id => (tasks[id] || {}).name || id;
const task = id => tasks[id] || {};
const fmt = n => Number(n).toFixed(1);
/* 所有拼进 innerHTML 的动态文本都必须先转义：任务名/验收/告警来自 LLM。 */
const esc = value => String(value == null ? "" : value)
  .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
  .replace(/"/g, "&quot;").replace(/'/g, "&#39;");

/* ---------- Header ---------- */
document.getElementById("req").textContent = plan.requirement || "（无需求描述）";
const meta = plan.meta || {};
const badgeDefs = [
  ["运行模式", meta.mode], ["调度策略", plan.policy],
  ["任务数", plan.assignments.length], ["Agent 数", Object.keys(agents).length || new Set(plan.assignments.map(a=>a.agent_id)).size],
  ["LLM 尝试", meta.llm_attempts], ["耗时", meta.duration_ms != null ? meta.duration_ms + " ms" : null]
];
document.getElementById("badges").innerHTML = badgeDefs
  .filter(d => d[1] !== null && d[1] !== undefined)
  .map(d => `<span class="badge">${esc(d[0])} <b>${esc(d[1])}</b></span>`).join("");

/* ---------- 项目概览（大白话，但每个数字都有口径） ---------- */
const m = plan.metrics || {};
const ovPar = m.parallelism || {};
const ovUtil = m.utilization || {};
const ovAgentCount = ovUtil.agents_total || Object.keys(agents).length;
const ovEngaged = ovUtil.agents_engaged != null ? ovUtil.agents_engaged : ovAgentCount;
const ovIdle = ovUtil.agents_idle != null ? ovUtil.agents_idle : Math.max(0, ovAgentCount - ovEngaged);
const ovAvgConcurrency = ovPar.avg_concurrency != null ? ovPar.avg_concurrency : ovPar.avg_parallelism;
const ovCpm = (plan.stats && plan.stats.cpm_makespan != null)
  ? plan.stats.cpm_makespan
  : Math.max(...Object.values(plan.float_analysis || {}).map(f => Number(f.ef) || 0), 0);
const lateTasks = Object.values(plan.float_analysis || {}).filter(f => f.is_late);
const waitTasks = plan.assignments.filter(a =>
  ["capacity", "resource", "availability", "release"].includes(a.wait_kind));
const ovItems = [
  { cap: "HEFT 排期工期", big: m.makespan, unit: "个工作日", note: ovCpm != null ? "无资源约束的 CPM 估算为 " + fmt(ovCpm) + " 天，差异来自效率、交接与资源等待" : "已计入效率、交接与资源等待" },
  { cap: "任务 / 角色", big: plan.assignments.length + " / " + ovAgentCount, unit: "", note: "实际承接任务的角色 " + ovEngaged + " 个，闲置 " + ovIdle + " 个" },
  { cap: "关键链任务", big: ovPar.critical_tasks, unit: "个", note: "按实际排期反推，任一处卡住都会推迟总工期" },
  { cap: "平均同时进行", big: ovAvgConcurrency, unit: "个任务", note: "时间加权平均；峰值 " + (ovPar.peak_concurrency || 0) + " 个" }
];
document.getElementById("ovGrid").innerHTML = ovItems.map(it =>
  `<div class="ov-item">
     <div class="ov-cap">${esc(it.cap)}</div>
     <div class="ov-big">${esc(it.big)}<small> ${esc(it.unit)}</small></div>
     <div class="ov-note">${esc(it.note)}</div>
   </div>`).join("");

const ovVerdict = document.getElementById("ovVerdict");
const verdictIssues = [];
if (plan.warnings && plan.warnings.length) verdictIssues.push(`有 ${plan.warnings.length} 条编排告警需要核对`);
if (lateTasks.length) verdictIssues.push(`${lateTasks.length} 个任务已超过截止期`);
if (waitTasks.length) verdictIssues.push(`${waitTasks.length} 个任务在等并发槽、资源、可用性或到达时间`);
if (ovIdle > 0) verdictIssues.push(`${ovIdle} 个角色未分到任务，不等于“全员空闲”`);
ovVerdict.className = "ov-verdict " + (verdictIssues.length ? "mid" : "good");
ovVerdict.innerHTML = `<span><b>排期口径：</b>HEFT 在真实 Agent 容量、效率、交接与多维资源约束下排出 <b>${esc(m.makespan)}</b> 个工作日；关键链 <b>${esc(ovPar.critical_tasks)}</b> 个任务，在岗 <b>${esc(ovEngaged)}/${esc(ovAgentCount)}</b> 个角色，平均同时做 <b>${esc(ovAvgConcurrency)}</b> 个任务。<br>
  ${verdictIssues.length ? "⚠️ " + esc(verdictIssues.join("；")) + "。" : "✅ 当前没有逾期、等待或未分配告警；仍建议按关键链逐项核对。"}</span>`;

/* ---------- KPI ---------- */
function healthLevel(h) {
  if (h >= 0.8) return ["优秀", "#15803d"];
  if (h >= 0.6) return ["良好", "#65a30d"];
  if (h >= 0.4) return ["一般", "#ca8a04"];
  return ["待优化", "#dc2626"];
}
const hl = healthLevel(m.health_score);
const meanEngaged = ovUtil.mean_engaged != null ? ovUtil.mean_engaged : ovUtil.mean;
const kpiDefs = [
  { label: "HEFT 总工期", value: m.makespan, unit: "工作日", hint: "含效率、交接与资源等待" },
  { label: "关键链任务", value: ovPar.critical_tasks, unit: "个", hint: "实际排期反推，不是 CPM 零浮动数" },
  { label: "平均同时任务", value: ovAvgConcurrency, unit: "个", hint: "时间加权并发，不是总工作量/工期" },
  { label: "在岗利用率", value: (meanEngaged*100).toFixed(0), unit: "%", hint: `仅统计承接任务的 ${ovEngaged}/${ovAgentCount} 个角色` },
  { label: "等待 / 逾期", value: `${waitTasks.length} / ${lateTasks.length}`, unit: "个", hint: "等并发槽/资源/可用性/到达 / 超过截止期" },
  { level: true, label: "整体评级", value: hl[0], hint: "0.35 在岗利用率 + 0.35 在岗均衡 + 0.30 并发利用；综合 " + m.health_score }
];
document.getElementById("kpis").innerHTML = kpiDefs.map(d =>
  `<div class="kpi ${d.level?"accent":""}">
     <div class="k-label">${esc(d.label)}</div>
     <div class="k-value" ${d.level?`style="color:${hl[1]}"`:""}>${esc(d.value)}<span class="k-unit">${esc(d.unit||"")}</span></div>
     <div class="k-hint">${esc(d.hint)}</div>
   </div>`).join("");

/* ---------- Tabs（事件委托，兼容动态 Tab） ---------- */
document.getElementById("tabs").addEventListener("click", ev => {
  const btn = ev.target.closest(".tab");
  if (!btn) return;
  document.querySelectorAll(".tab").forEach(b => b.classList.remove("active"));
  document.querySelectorAll(".panel").forEach(p => p.classList.remove("active"));
  btn.classList.add("active");
  const panel = document.getElementById("panel-" + btn.dataset.tab);
  if (panel) panel.classList.add("active");
});

/* ---------- 新手引导（可关闭，记住选择） ---------- */
const onboarding = document.getElementById("onboarding");
try {
  if (localStorage.getItem("orch_guide_closed") === "1") onboarding.style.display = "none";
} catch (_) {}
document.getElementById("obClose").addEventListener("click", () => {
  onboarding.style.display = "none";
  try { localStorage.setItem("orch_guide_closed", "1"); } catch (_) {}
});

/* ---------- 帮助弹窗 ---------- */
const helpMask = document.getElementById("helpMask");
function openHelp() { helpMask.classList.add("show"); }
function closeHelp() { helpMask.classList.remove("show"); }
document.getElementById("helpFab").addEventListener("click", openHelp);
document.getElementById("helpClose").addEventListener("click", closeHelp);
helpMask.addEventListener("click", ev => { if (ev.target === helpMask) closeHelp(); });
document.addEventListener("keydown", ev => { if (ev.key === "Escape") closeHelp(); });

/* ---------- Tooltip ---------- */
const tip = document.getElementById("tooltip");
function showTip(html, ev) {
  tip.innerHTML = html; tip.style.display = "block"; moveTip(ev);
}
function moveTip(ev) {
  if (!ev || ev.clientX == null || ev.clientY == null) {
    tip.style.left = "24px"; tip.style.top = "96px"; return;
  }
  let x = ev.clientX + 16, y = ev.clientY + 16;
  if (x + 320 > window.innerWidth) x = ev.clientX - 330;
  if (y + 200 > window.innerHeight) y = window.innerHeight - 210;
  tip.style.left = x + "px"; tip.style.top = y + "px";
}
function hideTip() { tip.style.display = "none"; }
function taskTip(id) {
  const t = task(id), a = assignByTask[id];
  const rows = [
    ["模块", t.module], ["优先级", t.priority], ["工作量", t.effort ? t.effort + " 人天" : ""],
    ["指派", a ? agentName(a.agent_id) : ""],
    ["HEFT 区间", a ? "第 " + fmt(a.start) + "–" + fmt(a.finish) + " 天（" + fmt(a.duration) + " 天）" : ""],
    ["数据就绪", a && a.data_ready ? "第 " + fmt(a.data_ready) + " 天" : ""],
    ["等待", a && a.wait_reason ? a.wait_reason : ""],
    ["指派依据", a ? (a.overridden ? "算法改派：" + (a.override_reason || "") : "沿用建议 / HEFT 评分 " + (a.score ? a.score.total_score : "-")) : ""],
    ["截止期", t.deadline ? "第 " + fmt(t.deadline) + " 天" : ""],
    ["资源", t.resources && Object.keys(t.resources).length ? Object.entries(t.resources).map(([k,v]) => k + "=" + v).join("、") : ""],
    ["验收", t.acceptance], ["描述", t.description]
  ].filter(r => r[1]).map(r => `<div class="tt-row"><span class="tt-k">${esc(r[0])}</span><span class="tt-v">${esc(r[1])}</span></div>`).join("");
  return `<div class="tt-title">${esc(id)} · ${esc(taskName(id))}</div>${rows}`;
}

/* ---------- DAG（竖式 / 精简连线 / 节点可拖拽） ---------- */
const DAG = { NW: 220, NH: 96, GX: 28, GY: 56, PAD: 32 };
let dagPos = {};        // id -> {x, y}
let dagFo = {};         // id -> foreignObject
let dagEdgeRecs = [];   // {path, from, to}
let dragging = null;    // 拖拽会话

function dagLayout() {
  const { NW, NH, GX, GY, PAD } = DAG;
  let rows = (plan.stages || [])
    .map(s => (s && Array.isArray(s.nodes) ? s.nodes : []))
    .filter(row => row.length);
  if (!rows.length) {
    // 旧快照/外部调用可能没有 stages，按节点 level 兜底，避免 SVG 空白。
    const byLevel = new Map();
    (plan.nodes || []).forEach(node => {
      if (!node || !node.id) return;
      const level = Number.isFinite(Number(node.level)) ? Number(node.level) : 0;
      if (!byLevel.has(level)) byLevel.set(level, []);
      byLevel.get(level).push(node.id);
    });
    rows = Array.from(byLevel.keys()).sort((a, b) => a - b).map(level => byLevel.get(level));
  }
  if (!rows.length) {
    rows = [(plan.nodes || []).map(node => node && node.id).filter(Boolean)];
  }
  const rowWidths = rows.map(nodes => nodes.length * NW + (nodes.length - 1) * GX);
  const maxW = Math.max(...rowWidths, 0);
  const pos = {};
  rows.forEach((nodes, ri) => {
    const y = PAD + ri * (NH + GY);
    const x0 = PAD + (maxW - rowWidths[ri]) / 2;
    nodes.forEach((id, ni) => { pos[id] = { x: x0 + ni * (NW + GX), y }; });
  });
  return {
    pos,
    width: PAD * 2 + maxW,
    height: PAD * 2 + rows.length * NH + (rows.length - 1) * GY,
  };
}

function edgeD(from, to) {
  const { NW, NH } = DAG;
  const p1 = dagPos[from], p2 = dagPos[to];
  if (!p1 || !p2) return "";
  const sx = p1.x + NW / 2, sy = p1.y + NH;
  const tx = p2.x + NW / 2, ty = p2.y;
  // 垂直对齐时走直线，避免控制点造成的轻微扭曲
  if (Math.abs(sx - tx) < 0.5) {
    return `M ${sx} ${sy} L ${tx} ${ty}`;
  }
  // 柔和 S 形：控制点垂直，张力统一并限制范围，弯曲优雅、不突兀
  const gap = Math.max(ty - sy, 1);
  const c = Math.min(Math.max(gap * 0.5, 28), 90);
  return `M ${sx} ${sy} C ${sx} ${sy + c}, ${tx} ${ty - c}, ${tx} ${ty}`;
}

function edgeEnd(from, to) {
  const { NW } = DAG;
  const p2 = dagPos[to];
  if (!p2) return null;
  return { x: p2.x + NW / 2, y: p2.y };
}

function redrawEdges() {
  dagEdgeRecs.forEach(rec => {
    rec.path.setAttribute("d", edgeD(rec.from, rec.to));
    const end = edgeEnd(rec.from, rec.to);
    if (end) { rec.dot.setAttribute("cx", end.x); rec.dot.setAttribute("cy", end.y - 3); }
  });
}

function focusNode(id) {
  const svg = document.getElementById("dagSvg");
  const related = new Set([id]);
  dagEdgeRecs.forEach(rec => {
    if (rec.from === id) { rec.path.classList.add("related"); rec.dot.classList.add("related"); related.add(rec.to); }
    if (rec.to === id) { rec.path.classList.add("related"); rec.dot.classList.add("related"); related.add(rec.from); }
  });
  related.forEach(rid => { const fo = dagFo[rid]; if (fo) fo.classList.add("related"); });
  svg.classList.add("focusing");
}

function clearFocus() {
  const svg = document.getElementById("dagSvg");
  svg.classList.remove("focusing");
  dagEdgeRecs.forEach(rec => { rec.path.classList.remove("related"); rec.dot.classList.remove("related"); });
  Object.values(dagFo).forEach(fo => fo.classList.remove("related"));
}

function edgeKey(from, to) {
  return `${from}\u0000${to}`;
}

function essentialEdgeKeys() {
  // 优先消费后端 finalize_plan 的统一标记；旧 plan 没有标记时才在前端
  // 按同一规则兜底，避免结果页和报告各选一套“必要依赖”。
  if (plan.edges.every(e => typeof e.essential === "boolean")) {
    return new Set(plan.edges.filter(e => e.essential).map(e => edgeKey(e.from, e.to)));
  }
  // 必要线 = 实际关键链 + 每个任务的主依赖（前驱中完成最晚的那条）。
  // 其余直接依赖仍然保留在数据里，只是在画布上默认收起。
  const keys = new Set();
  plan.edges.filter(e => e.critical).forEach(e => keys.add(edgeKey(e.from, e.to)));
  const incoming = new Map();
  plan.edges.forEach(e => {
    if (!incoming.has(e.to)) incoming.set(e.to, []);
    incoming.get(e.to).push(e);
  });
  const finishOf = e => {
    const a = assignByTask[e.from];
    return a && Number.isFinite(Number(a.finish)) ? Number(a.finish) : 0;
  };
  incoming.forEach(edges => {
    const primary = edges.slice().sort((a, b) =>
      finishOf(b) - finishOf(a) ||
      (b.critical ? 1 : 0) - (a.critical ? 1 : 0)
    )[0];
    if (primary) keys.add(edgeKey(primary.from, primary.to));
  });
  return keys;
}

function renderDag() {
  const svg = document.getElementById("dagSvg");
  svg.innerHTML = "";
  const { NW, NH } = DAG;
  const layout = dagLayout();
  dagPos = layout.pos;
  dagFo = {};
  dagEdgeRecs = [];
  svg.setAttribute("width", layout.width);
  svg.setAttribute("height", layout.height);
  svg.setAttribute("viewBox", `0 0 ${layout.width} ${layout.height}`);

  // 任务层级（波次）映射，用于节点徽章
  const levelOf = {};
  (plan.stages || []).forEach((s, i) => {
    (s && Array.isArray(s.nodes) ? s.nodes : []).forEach(n => { levelOf[n] = i + 1; });
  });
  if (!Object.keys(levelOf).length) {
    (plan.nodes || []).forEach(n => {
      if (!n || !n.id) return;
      levelOf[n.id] = Number.isFinite(Number(n.level)) ? Number(n.level) + 1 : 1;
    });
  }

  // edges：柔和曲线 + 终点圆点（指示流向），普通边淡、关键边强调
  const edgeLayer = document.createElementNS(SVGNS, "g");
  svg.appendChild(edgeLayer);
  const essentialKeys = essentialEdgeKeys();
  plan.edges.forEach(e => {
    const essential = essentialKeys.has(edgeKey(e.from, e.to));
    const cls = ["edge", e.kind];
    if (e.critical) cls.push("critical");
    if (essential) cls.push("essential");
    const path = document.createElementNS(SVGNS, "path");
    path.setAttribute("class", cls.join(" "));
    edgeLayer.appendChild(path);
    const dotCls = ["dot", e.kind];
    if (e.critical) dotCls.push("critical");
    if (essential) dotCls.push("essential");
    const dot = document.createElementNS(SVGNS, "circle");
    dot.setAttribute("r", 3);
    dot.setAttribute("class", dotCls.join(" "));
    edgeLayer.appendChild(dot);
    dagEdgeRecs.push({ path, dot, from: e.from, to: e.to });
  });

  // nodes
  const nodeLayer = document.createElementNS(SVGNS, "g");
  svg.appendChild(nodeLayer);
  Object.keys(dagPos).forEach(id => {
    const p = dagPos[id], aid = agentOf(id), color = agentColor(aid);
    const fo = document.createElementNS(SVGNS, "foreignObject");
    fo.setAttribute("x", p.x); fo.setAttribute("y", p.y);
    fo.setAttribute("width", NW); fo.setAttribute("height", NH);
    const div = document.createElement("div");
    const a = assignByTask[id] || {};
    const scheduleText = a.start != null
      ? `HEFT ${fmt(a.start)}–${fmt(a.finish)}`
      : "未排期";
    div.innerHTML = `<div class="dag-node ${CP.has(id) ? "cp" : ""}" tabindex="0" role="button"
        aria-label="${esc(id + " " + taskName(id) + "，" + agentName(aid) + "，" + scheduleText)}"
        style="--accent:${esc(color)}">
        <div class="bar"></div>
        <div class="nid-row"><span class="nid">${esc(id)}</span><span class="lvl">L${esc(levelOf[id])}</span></div>
        <div class="nname">${esc(taskName(id))}</div>
        <div class="nagent">${esc((agents[aid] || {}).icon || "•")} ${esc(agentName(aid))}</div>
        <div class="ntime">${esc(scheduleText)}</div>
      </div>`;
    const nodeEl = div.firstElementChild;
    nodeEl.dataset.id = id;
    nodeEl.addEventListener("mouseenter", ev => {
      if (dragging) return;
      showTip(taskTip(id), ev);
      focusNode(id);
    });
    nodeEl.addEventListener("focus", ev => {
      showTip(taskTip(id), ev);
      focusNode(id);
    });
    nodeEl.addEventListener("blur", () => { hideTip(); clearFocus(); });
    nodeEl.addEventListener("keydown", ev => {
      if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); showTip(taskTip(id), ev); focusNode(id); }
    });
    nodeEl.addEventListener("mousemove", moveTip);
    nodeEl.addEventListener("mouseleave", () => { hideTip(); clearFocus(); });
    nodeEl.addEventListener("pointerdown", onNodePointerDown);
    fo.appendChild(nodeEl);
    nodeLayer.appendChild(fo);
    dagFo[id] = fo;
  });
  redrawEdges();
  const hint = document.getElementById("dagHint");
  if (hint) {
    const criticalCount = plan.edges.filter(e => e.critical).length;
    const essentialCount = plan.edges.filter(e =>
      essentialKeys.has(edgeKey(e.from, e.to))
    ).length;
    hint.textContent = `精简显示 ${essentialCount} 条（含 ${criticalCount} 条关键链）；全部依赖 ${plan.edges.length} 条，取消勾选查看；悬停任务展开上下游`;
  }
}

function onNodePointerDown(ev) {
  const el = ev.currentTarget, id = el.dataset.id;
  ev.preventDefault();
  hideTip();
  el.classList.add("dragging");
  try { el.setPointerCapture(ev.pointerId); } catch (_) {}
  dragging = {
    id, pointerId: ev.pointerId, el,
    startX: ev.clientX, startY: ev.clientY,
    origX: dagPos[id].x, origY: dagPos[id].y,
  };
}

document.addEventListener("pointermove", ev => {
  if (!dragging || ev.pointerId !== dragging.pointerId) return;
  const nx = dragging.origX + (ev.clientX - dragging.startX);
  const ny = dragging.origY + (ev.clientY - dragging.startY);
  dagPos[dragging.id] = { x: nx, y: ny };
  const fo = dagFo[dragging.id];
  fo.setAttribute("x", nx); fo.setAttribute("y", ny);
  redrawEdges();
});

function endDrag(ev) {
  if (!dragging || ev.pointerId !== dragging.pointerId) return;
  try { dragging.el.releasePointerCapture(ev.pointerId); } catch (_) {}
  dragging.el.classList.remove("dragging");
  dragging = null;
}
document.addEventListener("pointerup", endDrag);
document.addEventListener("pointercancel", endDrag);

renderDag();

document.getElementById("cpToggle").addEventListener("change", ev => {
  const svg = document.getElementById("dagSvg");
  svg.classList.toggle("essential-only", ev.target.checked);
  clearFocus();
});
document.getElementById("dagReset").addEventListener("click", () => renderDag());
document.getElementById("flowToggle").addEventListener("change", ev => {
  document.getElementById("dagSvg").classList.toggle("flowing", ev.target.checked);
});

/* ---------- Gantt ---------- */
function packLanes(entries) {
  // 区间图着色：把重叠的任务放到不同子车道，避免旧版“同 Agent 完全重叠”
  const lanes = [];
  const placed = [];
  entries.slice().sort((a, b) => (a.start - b.start) || (a.finish - b.finish))
    .forEach(entry => {
      let lane = lanes.findIndex(lastFinish => lastFinish <= entry.start + 1e-6);
      if (lane < 0) { lane = lanes.length; lanes.push(entry.finish); }
      else { lanes[lane] = entry.finish; }
      placed.push({ entry, lane });
    });
  return { placed, laneCount: Math.max(1, lanes.length) };
}

function renderGantt() {
  const showIdle = document.getElementById("ganttIdleToggle")?.checked !== false;
  const showWait = document.getElementById("ganttWaitToggle")?.checked !== false;
  const allEntries = Object.values(plan.timeline || {}).flat();
  const deadlines = Object.values(tasks).map(t => Number(t.deadline)).filter(n => Number.isFinite(n) && n > 0);
  const makespan = Math.max(m.makespan || 0, ...allEntries.map(e => e.finish || 0), 0) || 1;
  const axisMax = Math.max(makespan, ...deadlines, 1);

  const tickSet = new Set();
  // 时间轴默认约 6 个刻度，而不是每 10 天一格：减少贯穿全图的竖向网格线。
  const rawStep = axisMax / 6;
  const magnitude = 10 ** Math.floor(Math.log10(Math.max(rawStep, 0.1)));
  const residual = rawStep / magnitude;
  const niceFactor = residual <= 1 ? 1 : residual <= 2 ? 2 : residual <= 5 ? 5 : 10;
  const step = Math.max(0.1, niceFactor * magnitude);
  for (let t = 0; t <= axisMax + 0.001; t += step) tickSet.add(Math.round(t * 100) / 100);
  tickSet.add(Math.round(makespan * 100) / 100);
  tickSet.add(Math.round(axisMax * 100) / 100);
  const ticks = Array.from(tickSet).sort((a, b) => a - b);
  // 终点与相邻刻度太近时去掉中间刻度，避免标签叠在一起
  const minGap = Math.max(1, step * 0.45);
  const visibleTicks = ticks.filter(t =>
    t === 0 || t === axisMax || t === makespan ||
    (Math.abs(t - makespan) >= minGap && Math.abs(t - axisMax) >= minGap)
  );

  const head = `<div class="g-head"><div class="g-label-col g-head-label">角色 / 容量</div><div class="g-track-area">
      ${visibleTicks.map(t => `<div class="tick ${Math.abs(t - makespan) < 0.01 ? "end" : ""}" style="left:${(t/axisMax*100)}%">${fmt(t)}</div>`).join("")}
      <span class="g-unit">工作日 →</span>
    </div></div>`;

  const agentIds = Object.keys(plan.timeline || {}).sort((a, b) => {
    const sa = Math.min(...(plan.timeline[a] || []).map(e => e.start), Infinity);
    const sb = Math.min(...(plan.timeline[b] || []).map(e => e.start), Infinity);
    return (sa - sb) || agentName(a).localeCompare(agentName(b));
  });

  const rows = agentIds.map(aid => {
    const entries = (plan.timeline[aid] || []).slice();
    if (!showIdle && !entries.length) return "";
    const color = agentColor(aid);
    const { placed, laneCount } = packLanes(entries);
    const rowHeight = Math.max(46, laneCount * 34 + 10);
    const guides = Array.from({ length: Math.max(0, laneCount - 1) }, (_, i) =>
      `<div class="lane-guide" style="top:${(i + 1) * 34}px"></div>`).join("");
    const blocks = placed.map(({ entry, lane }) => {
      const left = entry.start / axisMax * 100;
      const width = Math.max((entry.finish - entry.start) / axisMax * 100, 0.9);
      const isCp = CP.has(entry.task_id);
      const t = task(entry.task_id);
      const late = Number.isFinite(Number(t.deadline)) && Number(t.deadline) > 0 && entry.finish > Number(t.deadline) + 1e-6;
      const top = 6 + lane * 34;
      const waitLeft = (entry.data_ready || 0) / axisMax * 100;
      const waitWidth = Math.max((entry.start - (entry.data_ready || 0)) / axisMax * 100, 0);
      const waitLabel = entry.wait_kind === "resource"
        ? "等资源"
        : entry.wait_kind === "availability"
          ? "等可用"
          : entry.wait_kind === "release"
            ? "等到达"
            : entry.wait_kind === "dependency"
              ? "等前置"
              : "等槽位";
      const wait = showWait && entry.wait_reason && waitWidth > 0.12
        ? `<div class="wait ${entry.wait_kind === "resource" ? "resource" : ""}"
              style="left:${waitLeft}%;width:${waitWidth}%;top:${top}px"
              data-id="${esc(entry.task_id)}" data-wait="1"
              title="${esc(entry.wait_reason)}">${waitLabel}</div>`
        : "";
      return `${wait}<div class="block ${isCp ? "cp" : ""} ${late ? "late" : ""}${entry.task_id === traceTaskId ? " is-traced" : ""}"
          style="left:${left}%;width:${width}%;top:${top}px;background:${esc(color)}"
          data-id="${esc(entry.task_id)}" tabindex="0"
          aria-label="${esc(entry.task_id + " " + taskName(entry.task_id) + "，第 " + fmt(entry.start) + " 到 " + fmt(entry.finish) + " 天" + (late ? "，已逾期" : ""))}">${esc(entry.task_id)}${late ? " ⚠" : ""}</div>`;
    }).join("");
    const taskCount = entries.length;
    const peak = taskCount ? laneCount : 0;
    const deadlineMarks = [...new Set(
      entries
        .map(entry => Number(task(entry.task_id).deadline))
        .filter(value => Number.isFinite(value) && value > 0)
    )].sort((a, b) => a - b).map(value =>
      `<div class="deadline" style="left:${(value / axisMax * 100)}%"
           title="${esc("截止期：第 " + fmt(value) + " 天")}"></div>`
    ).join("");
    return `<div class="g-row ${taskCount ? "" : "idle"}" style="height:${rowHeight}px">
        <div class="g-agent"><span class="g-dot" style="background:${esc(color)}"></span>
          <span class="g-name">${esc(agentName(aid))}<span class="g-sub">并发 ${peak}/${esc((agents[aid] || {}).capacity || "?")} · ${taskCount} 个任务</span></span></div>
        <div class="g-lane" style="height:${rowHeight}px">${deadlineMarks}${guides}${blocks}</div>
      </div>`;
  }).join("");

  const gantt = document.getElementById("gantt");
  gantt.innerHTML = `<div class="gantt-scroll"><div class="gantt-canvas">${head}${rows}</div></div>
    <div class="gantt-legend">
      <span class="lg"><span class="sw" style="background:#6366f1"></span>任务占用</span>
      <span class="lg"><span class="sw" style="background:repeating-linear-gradient(135deg,#fef3c7,#fef3c7 4px,#fde68a 4px,#fde68a 8px)"></span>等待槽位 / 可用 / 前置</span>
      <span class="lg"><span class="sw" style="background:repeating-linear-gradient(135deg,#fee2e2,#fee2e2 4px,#fecaca 4px,#fecaca 8px)"></span>等待资源</span>
      <span class="lg"><span class="sw" style="background:#fff;border:2px dashed #dc2626"></span>截止期</span>
      <span class="lg"><span class="sw" style="background:#fff;border:2px solid #f59e0b"></span>关键链</span>
    </div>`;
  gantt.classList.toggle("hide-wait", !showWait);
  gantt.querySelectorAll(".block").forEach(b => {
    const id = b.dataset.id;
    b.addEventListener("mouseenter", ev => showTip(taskTip(id), ev));
    b.addEventListener("mousemove", moveTip);
    b.addEventListener("mouseleave", hideTip);
    b.addEventListener("focus", ev => showTip(taskTip(id), ev));
    b.addEventListener("blur", hideTip);
  });
  gantt.querySelectorAll(".wait").forEach(w => {
    w.addEventListener("mouseenter", ev => showTip(`<div class="tt-title">等待原因</div><div class="tt-row"><span class="tt-v">${esc(w.dataset.wait || w.textContent)}</span></div>`, ev));
    w.addEventListener("mouseleave", hideTip);
  });
}
renderGantt();
if (traceTaskId) {
  document.querySelector('[data-tab="gantt"]').click();
  const block = document.querySelector("#gantt .block.is-traced");
  const status = document.getElementById("ganttTaskLocation");
  status.hidden = false;
  status.textContent = block ? `已定位：${traceTaskId} · ${taskName(traceTaskId)}`
    : `当前排期中没有任务 ${traceTaskId}。`;
  block?.scrollIntoView({ block: "nearest", inline: "center" });
}
document.getElementById("ganttIdleToggle")?.addEventListener("change", renderGantt);
document.getElementById("ganttWaitToggle")?.addEventListener("change", renderGantt);
document.getElementById("ganttExport")?.addEventListener("click", () => {
  const rows = [["task_id", "task_name", "agent", "start", "finish", "duration", "data_ready", "wait_kind", "wait_reason", "deadline"]];
  plan.assignments.slice().sort((a, b) => a.start - b.start).forEach(a => {
    const t = task(a.task_id);
    rows.push([a.task_id, taskName(a.task_id), agentName(a.agent_id), a.start, a.finish, a.duration, a.data_ready, a.wait_kind, a.wait_reason, t.deadline ?? ""]);
  });
  const csv = rows.map(row => row.map(cell => `"${String(cell ?? "").replace(/"/g, '""')}"`).join(",")).join("\r\n");
  const blob = new Blob(["\ufeff" + csv], { type: "text/csv;charset=utf-8" });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = "orchestration-schedule.csv";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
});
document.getElementById("reportPrint")?.addEventListener("click", () => window.print());

/* ---------- Waves ---------- */
function renderWaves() {
  document.getElementById("waves").innerHTML = (plan.stages || []).map(s => {
    const tasksHtml = (s.nodes || []).map(id => {
      const aid = agentOf(id);
      const a = assignByTask[id] || {};
      const wait = a.wait_reason
        ? `<div class="t-sub" style="color:#b45309">⏳ ${esc(a.wait_reason)}</div>` : "";
      return `<div class="w-task">
          <div class="t-name">${esc(id)} · ${esc(taskName(id))}</div>
          <div class="t-sub"><span class="mini-dot" style="background:${esc(agentColor(aid))}"></span>
            ${esc(agentName(aid))} · ${a.start != null ? "第 " + fmt(a.start) + "–" + fmt(a.finish) + " 天" : "未排期"}</div>
          ${wait}
        </div>`;
    }).join("");
    const peak = s.parallel ? (s.peak || 0) : 0;
    const label = peak > 1 ? `同层并发 ${peak}` : "同层（实际无重叠）";
    return `<div class="wave">
        <div class="w-head"><span class="w-name">${esc(s.name)}</span>
          <span class="pill ${peak > 1 ? "par" : "seq"}">${esc(label)}</span></div>
        <div class="w-meta">工作量 ${esc(s.effort)} 人天 · 成员 ${(s.nodes || []).length} 个 · ${s.start != null ? "第 " + fmt(s.start) + "–" + fmt(s.finish) + " 天" : "待排期"}${s.waiting ? " · " + s.waiting + " 个等待" : ""}</div>
        ${tasksHtml}
      </div>`;
  }).join("");
}
renderWaves();

/* ---------- Metrics ---------- */
function renderMetrics() {
  const par = m.parallelism || {};
  const util = m.utilization || {};
  const lb = m.load_balance || {};
  const leftRows = [
    ["HEFT 总工期", m.makespan + " 工作日"],
    ["CPM 估算（无资源）", (ovCpm != null ? fmt(ovCpm) : "—") + " 工作日"],
    ["关键链任务", (par.critical_tasks || 0) + " 个（约束链接 " + (par.critical_links || 0) + " 条）"],
    ["总工作量", m.total_effort + " 人天"],
    ["平均同时任务", (par.avg_concurrency != null ? par.avg_concurrency : par.avg_parallelism) + " 个"],
    ["并发时间占比", ((par.parallel_time_ratio || 0) * 100).toFixed(0) + "%"],
    ["在岗 / 总角色", (util.agents_engaged || 0) + " / " + (util.agents_total || 0)]
  ];
  document.getElementById("mLeft").innerHTML = leftRows.map(r =>
    `<div class="m-row"><span class="m-k">${esc(r[0])}</span><span class="m-v">${esc(r[1])}</span></div>`).join("");

  const stats = m.agent_stats || {};
  let table = `<table class="util"><tr><th>角色</th><th>任务</th><th>忙碌占比</th><th>容量利用</th></tr>`;
  Object.keys(stats).forEach(aid => {
    const item = stats[aid] || {};
    const u = item.utilization || 0;
    const cap = item.slot_utilization || 0;
    const idle = !item.tasks;
    table += `<tr${idle ? ' style="color:#94a3b8"' : ""}><td>${esc(agentName(aid))}${idle ? "（闲置）" : ""}</td><td>${item.tasks || 0}</td>
      <td><span class="bar-track"><span class="bar-fill" style="width:${Math.min(u*100,100)}%;background:${esc(agentColor(aid))}"></span></span>
      ${(u*100).toFixed(0)}%</td>
      <td><span class="bar-track"><span class="bar-fill" style="width:${Math.min(cap*100,100)}%;background:#94a3b8"></span></span>
      ${(cap*100).toFixed(0)}%</td></tr>`;
  });
  table += `</table>`;
  document.getElementById("mRight").innerHTML =
    `<p class="m-note">「忙碌占比」＝有任务在跑的时间 / 总工期；「容量利用」＝已分配任务时长 /（总工期 × 并发容量）。CV 只在承接了任务的角色之间比较，闲置角色单列，避免把“没人可分”误判成“分配不均”。</p>
     <div class="m-row"><span class="m-k">在岗角色 CV</span><span class="m-v">${esc(lb.cv)}</span></div>
     <div class="m-row"><span class="m-k">全员 CV（含闲置，审计用）</span><span class="m-v">${esc(lb.cv_all)}</span></div>
     <div class="m-row"><span class="m-k">基尼系数</span><span class="m-v">${esc(lb.gini)}</span></div>
     <div style="margin-top:10px">${table}</div>`;
}
renderMetrics();

/* ---------- Float (CPM vs HEFT) ---------- */
function renderFloat() {
  const fa = plan.float_analysis || {};
  const ids = Object.keys(fa);
  const criticalCount = ids.filter(id => fa[id].is_critical).length;
  const chainCount = ids.filter(id => fa[id].schedule_critical).length;
  const late = ids.filter(id => fa[id].is_late).length;
  const cpmDuration = Math.max(...ids.map(id => fa[id].ef), 0);
  const heftDuration = m.makespan || 0;
  document.getElementById("floatSummary").textContent =
    `CPM 理想工期 ${fmt(cpmDuration)} 天，HEFT 实际排期 ${fmt(heftDuration)} 天；` +
    `CPM 零缓冲 ${criticalCount} 个，实际关键链 ${chainCount} 个，已逾期 ${late} 个。` +
    "TF/FF 是不含资源与交接的 CPM 值，只能作为理想基准；真正能不能拖，要看「实际自由缓冲」和「截止余量」。";
  const head = "<tr><th>任务</th><th>名称</th><th>CPM ES</th><th>CPM EF</th><th>TF</th><th>实际开始</th><th>实际完成</th><th>实际偏差</th><th>实际自由缓冲</th><th>截止余量</th><th>CPM 关键</th><th>关键链</th><th>状态</th></tr>";
  const rows = ids.map(id => {
    const d = fa[id] || {};
    const status = d.is_late
      ? '<span class="tag error">已逾期</span>'
      : d.wait_kind === "resource"
        ? '<span class="tag warning">等资源</span>'
        : d.wait_kind === "capacity"
          ? '<span class="tag warning">等槽位</span>'
          : d.wait_kind === "availability"
          ? '<span class="tag warning">等可用</span>'
          : d.wait_kind === "release"
            ? '<span class="tag warning">等到达</span>'
            : d.wait_kind === "dependency"
              ? '<span class="tag warning">等前置</span>'
              : '<span class="tag ok">按计划</span>';
    const slack = d.deadline_slack == null ? "—" : fmt(d.deadline_slack);
    return `<tr class="${d.schedule_critical ? "crit-row" : ""}">
      <td>${esc(id)}</td><td>${esc(taskName(id))}</td>
      <td>${fmt(d.es)}</td><td>${fmt(d.ef)}</td><td>${fmt(d.tf)}</td>
      <td>${d.actual_start != null ? fmt(d.actual_start) : "—"}</td>
      <td>${d.actual_finish != null ? fmt(d.actual_finish) : "—"}</td>
      <td>${d.start_delta != null ? fmt(d.start_delta) : "—"}</td>
      <td>${d.schedule_free_float != null ? fmt(d.schedule_free_float) : "—"}</td>
      <td>${slack}</td>
      <td>${d.is_critical ? '<span class="tag warning">CPM 关键</span>' : "—"}</td>
      <td>${d.schedule_critical ? '<span class="tag error">关键链</span>' : "—"}</td>
      <td>${status}</td>
    </tr>`;
  }).join("");
  document.getElementById("floatTable").innerHTML = head + rows;
}
renderFloat();

/* ---------- Extra analysis panels ---------- */
const extras = DATA.extras || {};
const extraPanels = document.getElementById("extraPanels");
const extraTabs = document.getElementById("extraTabs");
function addExtra(tabKey, label, html) {
  const btn = document.createElement("button");
  btn.className = "tab";
  btn.dataset.tab = tabKey;
  btn.textContent = label;
  extraTabs.appendChild(btn);
  const section = document.createElement("section");
  section.className = "panel";
  section.id = "panel-" + tabKey;
  section.innerHTML = html;
  extraPanels.appendChild(section);
}

/* 风险分析：蒙特卡洛 */
if (extras.risk) {
  const r = extras.risk;
  const pct = r.percentiles || {};
  const maxP = Math.max(...Object.values(pct), 1);
  const pctHtml = ["P50", "P80", "P90", "P95"].map(k => {
    const v = pct[k] || 0;
    return `<div class="pct-row"><span class="p-label">${k}</span>
      <span class="p-track"><span class="p-fill" style="width:${(v / maxP * 100).toFixed(1)}%"></span></span>
      <span class="p-val">${fmt(v)}</span></div>`;
  }).join("");
  const hist = r.histogram || { counts: [], min: 0, max: 0 };
  const maxCount = Math.max(...hist.counts, 1);
  const histHtml = hist.counts.map(c =>
    `<div style="flex:1;display:flex;align-items:flex-end;justify-content:center;height:120px">
      <div title="${c}" style="width:70%;background:var(--brand);border-radius:4px 4px 0 0;height:${(c / maxCount * 100).toFixed(1)}%"></div></div>`
  ).join("");
  const onTime = r.on_time_probability != null
    ? `<div class="stat-line"><span class="s-k">按期概率（≤ ${fmt(r.deadline)}）</span><span class="s-v">${(r.on_time_probability * 100).toFixed(1)}%</span></div>` : "";
  addExtra("risk", "风险分析", `<div class="card">
    <h3 class="sec-title">蒙特卡洛工期分布（${r.iterations} 次模拟）</h3>
    <p class="sec-sub">期望 ${fmt(r.mean)} 人天 · 标准差 ${fmt(r.std)}</p>
    ${onTime}
    <div style="margin:14px 0 6px">${pctHtml}</div>
    <div style="display:flex;gap:2px;align-items:flex-end;border-bottom:1px solid var(--line);margin-top:18px">${histHtml}</div>
    <div style="display:flex;justify-content:space-between;font-size:11px;color:var(--muted);margin-top:4px">
      <span>${fmt(hist.min)}</span><span>${fmt(hist.max)}</span></div>
  </div>`);
}

/* WBS 质量 */
if (extras.quality) {
  const q = extras.quality;
  const summary = [
    ["合规分", q.score + " / 100"],
    ["结论", q.passed ? '<span class="tag ok">通过</span>' : '<span class="tag fail">未通过</span>'],
  ].map(x => `<div class="stat-line"><span class="s-k">${x[0]}</span><span class="s-v">${x[1]}</span></div>`).join("");
  const issueRows = (q.issues || []).map(i =>
    `<tr><td><span class="tag ${esc(i.severity)}">${i.severity === "error" ? "错误" : "警告"}</span></td>
     <td>${esc(i.rule)}</td><td>${esc(i.task_id)}</td><td style="white-space:normal">${esc(i.message)}</td></tr>`).join("");
  addExtra("quality", "WBS 质量", `<div class="card">
    <h3 class="sec-title">WBS 质量校验（PMI 实践标准）</h3>
    ${summary}
    <div class="table-scroll" style="margin-top:12px"><table class="data-table">
      <tr><th>级别</th><th>规则</th><th>任务</th><th>说明</th></tr>${issueRows}
    </table></div>
  </div>`);
}

/* 模拟执行 */
if (extras.execution) {
  const e = extras.execution;
  const summary = [
    ["计划工期", fmt(e.planned_makespan)],
    ["实际工期", fmt(e.actual_makespan)],
    ["成功 / 失败", e.success_count + " / " + e.failed_count],
    ["总重试次数", e.total_retries],
    ["是否按期", e.on_time ? '<span class="tag ok">是</span>' : '<span class="tag fail">否</span>'],
  ].map(x => `<div class="stat-line"><span class="s-k">${x[0]}</span><span class="s-v">${x[1]}</span></div>`).join("");
  const execRows = Object.keys(e.executions || {}).map(id => {
    const x = e.executions[id];
    const failed = x.state === "failed";
    return `<tr class="${failed ? 'crit-row' : ''}"><td>${esc(id)}</td><td>${esc(taskName(id))}</td>
      <td><span class="tag ${failed ? 'fail' : 'ok'}">${failed ? '失败' : '成功'}</span></td>
      <td>${x.attempts}</td><td>${x.retries}</td>
      <td>${fmt(x.actual_start)} ~ ${fmt(x.actual_finish)}</td></tr>`;
  }).join("");
  addExtra("execution", "模拟执行", `<div class="card">
    <h3 class="sec-title">离散事件模拟执行</h3>
    ${summary}
    <div class="table-scroll" style="margin-top:12px"><table class="data-table">
      <tr><th>任务</th><th>名称</th><th>状态</th><th>尝试</th><th>重试</th><th>实际区间</th></tr>${execRows}
    </table></div>
  </div>`);
}

/* 成本权衡 */
if (extras.tradeoffs && extras.tradeoffs.length) {
  const pts = extras.tradeoffs;
  const rows = pts.map(p =>
    `<tr><td>${esc(p.label)}</td><td>${fmt(p.makespan)}</td><td>${fmt(p.cost)}</td></tr>`).join("");
  const W = 480, H = 290, P = 52;
  const mVals = pts.map(p => p.makespan), cVals = pts.map(p => p.cost);
  const minM = Math.min(...mVals), maxM = Math.max(...mVals);
  const minC = Math.min(...cVals), maxC = Math.max(...cVals);
  // 用数据 min/max 加边距，放大接近点之间的视觉差异
  const padM = (maxM - minM) * 0.3 || maxM * 0.02;
  const padC = (maxC - minC) * 0.3 || maxC * 0.02;
  const loM = minM - padM, hiM = maxM + padM;
  const loC = minC - padC, hiC = maxC + padC;
  const sx = v => P + ((v - loM) / (hiM - loM)) * (W - 2 * P);
  const sy = v => H - P - ((v - loC) / (hiC - loC)) * (H - 2 * P);
  const dots = pts.map((p, i) => {
    const x = sx(p.makespan), y = sy(p.cost);
    // 标签上下错位，避免相邻点文字重叠
    const ty = y + (i % 2 === 1 ? -10 : 14);
    return `<circle cx="${x}" cy="${y}" r="6" fill="var(--brand)"></circle>
      <text x="${x + 9}" y="${ty}" font-size="11" fill="var(--muted)">${esc(p.label)}</text>`;
  }).join("");
  const svg = `<svg viewBox="0 0 ${W} ${H}" style="width:100%;max-width:540px">
    <line x1="${P}" y1="${H - P}" x2="${W - P}" y2="${H - P}" stroke="var(--line)"/>
    <line x1="${P}" y1="${P}" x2="${P}" y2="${H - P}" stroke="var(--line)"/>
    <text x="${P}" y="${H - 26}" font-size="10" fill="var(--muted)">${fmt(loM)}</text>
    <text x="${W - P}" y="${H - 26}" font-size="10" fill="var(--muted)" text-anchor="end">${fmt(hiM)}</text>
    <text x="${W / 2}" y="${H - 8}" font-size="11" fill="var(--muted)" text-anchor="middle">工期 makespan →</text>
    <text x="14" y="${H / 2}" font-size="11" fill="var(--muted)" text-anchor="middle" transform="rotate(-90 14 ${H / 2})">成本 →</text>
    ${dots}</svg>`;
  addExtra("tradeoffs", "成本权衡", `<div class="card">
    <h3 class="sec-title">工期-成本多目标权衡</h3>
    <p class="sec-sub">不同权重组合得到的方案点，越靠近左下角越优。</p>
    <div class="pareto-scroll">${svg}</div>
    <div class="table-scroll" style="margin-top:12px"><table class="data-table">
      <tr><th>方案</th><th>工期</th><th>成本</th></tr>${rows}
    </table></div>
  </div>`);
}

/* ---------- Warnings ---------- */
if (plan.warnings && plan.warnings.length) {
  document.getElementById("warningsWrap").style.display = "block";
  document.getElementById("warningList").innerHTML =
    plan.warnings.map(w => `<li>${esc(w)}</li>`).join("");
}
</script>
</body>
</html>
"""
