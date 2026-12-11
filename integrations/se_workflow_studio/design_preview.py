"""Create an offline TaskPlan preview from the same approved handoff."""

from datetime import UTC, datetime

from backend.app.models import Module, PlanContent, Specification, Task, WorkPackage
from backend.app.services.analysis import analyze


def mock_taskplan(spec, handoff, plan_id):
    source = Specification(
        project_id=handoff.workflow_id, project_name=spec.overview.product_name, document_id=handoff.design_artifact_id,
        filename=f"{handoff.design_artifact_id}.json", version=str(spec.version), status="approved", approval_id=spec.approval_id,
        summary=spec.overview.core_value, context={"design_handoff": handoff.model_dump(mode="json")},
        requirements=[{"id": item.requirement_id, "title": item.details.name, "kind": item.details.kind,
                       "description": item.details.description,
                       "acceptance": [{"id": case.test_id, "text": case.criterion} for case in item.tests]}
                      for item in spec.requirements],
    )
    requirements = {item.id: item for item in source.requirements}
    module_ids = {module.key: f"T{index:02}" for index, module in enumerate(handoff.design_modules, 1)}
    specs = [(module.design_id, module.name, module.responsibilities, module.requirement_ids,
              [module_ids[key] for key in module.depends_on]) for module in handoff.design_modules]
    if exemptions := [key for key, ids in handoff.traceability.items() if not ids]:
        specs.append(("VALIDATION", "验收交付约束", ["核对不涉及软件实现的交付约束"], exemptions, []))
    modules, packages, tasks = [], [], []
    for index, (design_id, name, responsibilities, refs, dependencies) in enumerate(specs, 1):
        group, package, task_id = f"M{index:02}", f"W{index:02}", f"T{index:02}"
        cases = [case for ref in refs for case in requirements[ref].acceptance]
        artifacts = [f"{design_id} 对应的交付与验收记录"]
        modules.append(Module(module_id=group, title=name, objective=responsibilities[0],
                              responsibilities=responsibilities, deliverables=artifacts))
        packages.append(WorkPackage(module_id=group, work_package_id=package, title=name,
                                    objective=responsibilities[0], scope=responsibilities, deliverables=artifacts))
        tasks.append(Task(task_id=task_id, module_id=group, work_package_id=package, title=f"{task_id} 交付{name}",
                          description="；".join(responsibilities), objective=responsibilities[0],
                          requirement_ids=refs, acceptance_ids=[case.id for case in cases], steps=responsibilities,
                          inputs=[f"{handoff.design_artifact_id} · {design_id}"], outputs=artifacts, deliverables=artifacts,
                          dependencies=dependencies, owner_role="质量保障" if design_id == "VALIDATION" else "后端开发",
                          priority="P1", estimated_effort=8, completion_criteria=[case.text for case in cases],
                          acceptance_criteria=[case.text for case in cases], status="todo", risks=[]))
    content = PlanContent(summary="Mock · 基于本次已审批设计的任务预览", modules=modules, work_packages=packages,
                          tasks=tasks, assumptions=["工时为离线演示值"], risks=[])
    stamp = datetime.now(UTC).isoformat(timespec="seconds")
    return content.model_dump(mode="json") | analyze(content, source) | {
        "plan_id": plan_id, "project_id": source.project_id, "source_project_id": source.project_id,
        "source_requirement_version": source.version, "source_requirement_hash": spec.validation_digest,
        "source": source.model_dump(mode="json"), "connection_name": "SE Workflow Studio · Mock",
        "revision": 1, "plan_version": 1, "status": "draft", "created_at": stamp, "updated_at": stamp,
        "reason": "离线设计交接预览", "history": [{"version": 1, "source_version": source.version,
                                                   "created_at": stamp, "reason": "离线设计交接预览", "status": "draft"}],
    }
