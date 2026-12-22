"""Read the bundled V1 course exercise in the M5 workbench without inventing V2 approvals."""

from __future__ import annotations

import backend.features.task_planning.adapter  # noqa: F401
from backend.shared.engine.agent_document import generate_agent_document
from backend.shared.engine.graph import topological_order
from backend.shared.engine.orchestrator_bridge import ensure_schedule_snapshot
from backend.shared.engine.schema import is_course_demo
from taskplan_service.openspec_input import digest
from taskplan_service.stage_flow import build_stage_flow

from . import DEMO_DIR


def course_view(pid, saved):
    if not saved or not is_course_demo(saved.get("meta")):
        return None
    taskplan = saved.get("task_decomposition")
    if not taskplan or not taskplan.get("tasks"):
        return None
    saved = ensure_schedule_snapshot(saved)
    sched = saved.get("orchestration")
    if not sched or sched.get("stale") or not sched.get("metrics"):
        return None
    document = saved.get("agent_document") or {}
    if not document or (document.get("stale") and not document.get("edited")):
        document = generate_agent_document(saved)
    source = taskplan["source"]
    nodes = {n["id"]: n for n in saved["nodes"]}
    metrics = sched["metrics"]
    tasks = []
    for task in taskplan["tasks"]:
        tid = task["task_id"]
        n = nodes.get(tid)
        if not n:
            return None
        tasks.append(
            dict(
                task_id=tid,
                task_name=n["name"],
                task_description=n["description"],
                module_id=task["module_id"],
                work_package_id=task["work_package_id"],
                task_phase=n.get("phase") or n.get("stage"),
                priority=n["priority"],
                suggested_agent=n["agent"],
                owner_role=task["owner_role"],
                estimated_effort_person_days=n["effort"],
                task_inputs=task["inputs"],
                task_outputs=task["outputs"],
                deliverables=task["deliverables"],
                acceptance_criteria=task["acceptance_criteria"],
                steps=task.get("steps", []),
                verification_method="、".join(task.get("completion_criteria", [])),
                risks=task["risks"],
                requirement_ids=task["requirement_ids"],
                acceptance_ids=task["acceptance_ids"],
                design_ids=n.get("design_ids", []),
                source_refs=[],
                required_skills=n.get("required_skills", []),
            )
        )
    order = topological_order(list(nodes), saved["edges"])
    if not order or len(tasks) != len(nodes):
        return None
    graph = dict(
        modules=[dict(m, name=m["title"]) for m in taskplan["modules"]],
        work_packages=[dict(w, name=w["title"]) for w in taskplan["work_packages"]],
        tasks=tasks,
        dependencies=[
            dict(
                source_task_id=e["from"],
                target_task_id=e["to"],
                dependency_type="FS",
                dependency_reason=e.get("label") or "课程计划中的前置依赖",
            )
            for e in saved["edges"]
        ],
    )
    agents = {a["id"]: a for a in sched["meta"]["agent_profiles"]}
    assignments = sorted(sched["assignments"], key=lambda a: a["start"])
    if (
        len(assignments) != len(tasks)
        or {a["task_id"] for a in assignments} != set(order)
        or any(a["agent_id"] not in agents for a in assignments)
    ):
        return None
    schedule = dict(
        order=order,
        assignments=assignments,
        total_person_days=metrics["total_effort"],
        makespan=metrics["makespan"],
        critical_length=metrics["critical_path_length"],
        phases={x["name"]: x["nodes"] for x in sched["stages"]},
        parallel=[x["nodes"] for x in sched["parallel_groups"]],
    )
    requirements = {
        r["id"]: dict(
            name=r["title"],
            statement=r["description"],
            acceptance={a["id"]: a["text"] for a in r["acceptance"]},
        )
        for r in source["requirements"]
    }
    origin = dict(
        project_name=source["project_name"],
        goal=taskplan["summary"],
        requirements=requirements,
        sha256=digest(source),
        files={},
        metadata={"origin": "course-demo"},
    )
    archived = (DEMO_DIR / "TaskPlan.md").read_text(encoding="utf-8")
    docs = dict(
        tasks_md=(taskplan.get("documents") or {}).get("tasks_md") or archived,
        orchestration_md=document["markdown"],
    )
    resources = dict(
        agents=agents,
        bottlenecks=[],
        conflicts=sched["warnings"],
        utilization={k: a["utilization"] for k, a in metrics["agent_stats"].items()},
    )
    plan = dict(
        **graph,
        source=origin,
        resource_plan=resources,
        schedule=schedule,
        critical_path=sched["critical_path"],
        validation_result=taskplan["validation_result"],
        documents=docs,
        lifecycle=dict(state="demo", frozen=False),
    )
    try:
        stage_flow = build_stage_flow(graph, dict(schedule, critical_path=plan["critical_path"]))
    except (ValueError, KeyError, TypeError, AttributeError):
        stage_flow = None
    return dict(
        id=pid,
        stage_flow=stage_flow,
        status="demo",
        origin="course-demo",
        sequence=0,
        revision=taskplan["plan_version"],
        graph=graph,
        graph_hash=digest(graph),
        source=origin,
        agents=agents,
        plan=plan,
        history=taskplan["history"],
        warnings=saved.get("warnings", []),
        calls=[],
        problem=None,
        stages={"dag": {"validation_result": {"order": order}}},
        edited=bool(saved["meta"].get("edited")),
    )
