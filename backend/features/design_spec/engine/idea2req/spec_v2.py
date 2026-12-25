"""Build v2 contracts from the same approved sources as the legacy projections."""
from .schemas import (
    DataContract, DesignConcern, DesignDecision, DesignModule, DesignModuleV2, DesignReview, DesignSpecV2, EntityContent,
    InterfaceContent, InterfaceContract, ModuleContracts, NfrContract, ProjectImpact,
    RequirementV2, RequirementsSpecV2, VerificationPlan, V2_SECTIONS,
)


def requirement_v2(entry, row, version, status):
    details = entry.details
    method = "场景验收" if details.kind == "FR" else f"{details.category} 专项验证"
    steps = [*details.preconditions, *details.normal_flow]
    if details.kind == "FR":
        steps.insert(len(details.preconditions), "提供输入 " + "、".join(details.inputs))
        steps.append("记录输出 " + "、".join(details.outputs))
    else:
        steps.append("记录观测值并逐项对照验收标准")
    probe = " → ".join(steps)
    return RequirementV2(
        **entry.model_dump(), version=version, status=status,
        decision_ids=list(dict.fromkeys([*row.decision_ids, *row.human_decision_ids])),
        verification_method=method, probe=probe,
        evidence_required=[f"{test.test_id} 的输入、实际结果和通过判定" for test in entry.tests],
    )


def set_status(spec, status):
    spec.status = status
    if isinstance(spec, RequirementsSpecV2):
        for entry in spec.requirements:
            entry.status = status


def requirement_errors(spec):
    errors = []
    rows = {row.requirement_id: row for row in spec.traceability.rows}
    for entry in spec.requirements:
        key = entry.requirement_id
        row = rows.get(key)
        if not row:
            errors.append(f"{key} 缺少追溯行")
            continue
        expected = set(row.decision_ids + row.human_decision_ids)
        allowed = expected.union(row.input_source_ids)
        if (not entry.details.source_ids or set(entry.details.source_ids) - allowed
                or len(set(entry.details.source_ids)) != len(entry.details.source_ids)
                or len(entry.decision_ids) != len(expected)
                or set(entry.decision_ids) != expected
                or any(key not in spec.traceability.reverse.get(ref, []) for ref in allowed)):
            errors.append(f"{key} 的来源或决策未绑定到追溯记录")
        if entry.version != spec.version or entry.status != spec.status:
            errors.append(f"{key} 版本或状态与规格不一致")
        if (not entry.probe.strip() or not entry.evidence_required or not entry.verification_method.strip()
                or len(entry.evidence_required) != len(entry.tests)):
            errors.append(f"{key} 缺少验证依据")
    return errors


def plans(spec):
    tests, targets = [], []
    for req in spec.requirements:
        for test, evidence in zip(req.tests, req.evidence_required, strict=True):
            tests.append(VerificationPlan(
                test_id="TEST-" + test.test_id.removeprefix("AC-"), requirement_id=req.requirement_id,
                acceptance_id=test.test_id, type=req.verification_method, description=req.details.name,
                probe=req.probe, expected=test.criterion, evidence_required=[evidence], phase="验收测试",
            ))
        if req.details.kind == "NFR":
            targets.append(NfrContract(
                nfr_id=req.requirement_id, requirement_id=req.requirement_id, category=req.details.category,
                priority=req.details.priority, target="；".join(req.details.acceptance),
                measurement=req.probe, verification_method=req.verification_method,
            ))
    return tests, targets


def contract_inputs(design):
    """Expose contract content for editing, keeping identifiers host-owned."""
    interfaces = {row.interface_id: row for row in design.interfaces}
    entities = {row.entity_id: row for row in design.data_models}
    return {m.key: ModuleContracts(
        interfaces=[InterfaceContent(**interfaces[key].model_dump(include=set(InterfaceContent.model_fields)))
                    for key in m.interface_ids],
        entities=[EntityContent(**entities[key].model_dump(include=set(EntityContent.model_fields)))
                  for key in m.data_ids],
        interface_na_reason=m.interface_na_reason, data_na_reason=m.data_na_reason, risks=m.risks,
    ) for m in design.modules}


def module_contracts(spec, modules, contracts):
    requirements = {entry.requirement_id: entry for entry in spec.requirements}
    if set(contracts) != {module.key for module in modules}:
        raise ValueError("设计契约与模块清单不一致")
    result, interfaces, entities = [], [], []
    for module in modules:
        contract = contracts[module.key]
        suffix = module.design_id.removeprefix("DES-")
        api_ids, data_ids = [], []
        for i, entry in enumerate(contract.interfaces, 1):
            key = f"API-{suffix}-{i:02}"
            api_ids.append(key)
            interfaces.append(InterfaceContract(interface_id=key, module_id=module.design_id, **entry.model_dump()))
        for i, entry in enumerate(contract.entities, 1):
            key = f"DATA-{suffix}-{i:02}"
            data_ids.append(key)
            entities.append(DataContract(entity_id=key, requirement_ids=module.requirement_ids, **entry.model_dump()))
        linked = [requirements[key] for key in module.requirement_ids]
        result.append(DesignModuleV2(
            **module.model_dump(), responsibility="；".join(module.responsibilities), risks=contract.risks,
            interface_ids=api_ids, data_ids=data_ids, interface_na_reason=contract.interface_na_reason,
            data_na_reason=contract.data_na_reason,
            acceptance_ids=[test.test_id for req in linked for test in req.tests],
            evidence_refs=list(dict.fromkeys(ref for req in linked for ref in req.details.source_ids)),
        ))
    return result, interfaces, entities


def build_v2(state, base, contracts):
    spec = state.specs[-1]
    if state.project_kind == "existing" and (not state.project_id or not state.project_impact
            or state.project_impact.status != "assessed" or not state.project_impact.baseline
            or not state.project_impact.impact):
        raise ValueError("已有项目须先提供已核实的项目基线与影响分析")
    modules, interfaces, entities = module_contracts(spec, base.modules, contracts)
    tests, nfr = plans(spec)
    agenda = {row.agenda_id: row for row in state.meeting.agenda}
    decisions = []
    for decision in state.meeting.active_decisions:
        topic = agenda[decision.agenda_id]
        decisions.append(DesignDecision(
            decision_id=decision.decision_id, title=topic.title, context=topic.question,
            options=list(dict.fromkeys([turn.claim for turn in state.meeting.transcript
                                       if turn.agenda_item == topic.agenda_id and turn.stance == "propose"]
                                      + [decision.decision])),
            decision=decision.decision,
            rationale=decision.rationale or "依据 " + "、".join(decision.basis or [topic.agenda_id]),
            consequences=decision.impacts or decision.constraints or [
                "约束关联需求 " + "、".join(spec.traceability.reverse[decision.decision_id])],
            status=decision.status, related_requirement_ids=spec.traceability.reverse[decision.decision_id],
        ))
    all_ids = [req.requirement_id for req in spec.requirements]
    concerns = []

    def concern(kind, text, owner, mitigation, ids, status="open"):
        concerns.append(DesignConcern(
            item_id=f"ITEM-{len(concerns)+1:03}", kind=kind, description=text,
            severity="待评估", owner=owner, status=status, related_requirement_ids=ids,
            mitigation=mitigation, resolution="待核实",
        ))

    for risk in spec.risks:
        concern("risk", risk.description, "项目负责人", risk.mitigation, all_ids)
    for module in modules:
        for risk in module.risks:
            concern("risk", risk, module.name, "；".join(base.sections["errors"]), module.requirement_ids)
    for assumption in spec.assumptions:
        concern("assumption", assumption, "需求负责人", "验收前核实假设", all_ids)
    for issue in spec.open_issues:
        concern("open_issue", issue.summary, issue.decision_owner, "复核对应议题 " + issue.agenda_id,
                all_ids, issue.status)
    return DesignSpecV2(
        **base.model_dump(exclude={"modules"}), schema_version=2, requirements_digest=spec.validation_digest,
        scope_in=spec.overview.scope_in, scope_out=spec.overview.scope_out, modules=modules,
        interfaces=interfaces, data_models=entities, nonfunctional=nfr, verification_plan=tests,
        decisions=decisions, concerns=concerns,
        project_impact=state.project_impact or ProjectImpact(
            status="not_applicable", reason="新建项目没有已有系统基线", baseline=[], impact=[]),
        handoff_checklist=["核对冻结的需求版本和指纹", "核对设计审批与模块依赖", "按验收编号执行验证并收集证据"],
    )


def design_v2_errors(design, spec):
    errors = []
    if design.requirements_digest != spec.validation_digest:
        errors.append("设计所引用的需求指纹已变化")
    if set(design.sections) != set(V2_SECTIONS):
        errors.append("设计章节不符合固定模板")
    if (design.scope_in, design.scope_out) != (spec.overview.scope_in, spec.overview.scope_out):
        errors.append("设计范围与冻结需求不一致")
    if (design.verification_plan, design.nonfunctional) != plans(spec):
        errors.append("验收、验证计划或非功能目标与冻结需求不一致")
    ids = {entry.requirement_id for entry in spec.requirements}
    if ({row.decision_id for row in design.decisions} !=
            {key for req in spec.requirements for key in req.decision_ids if key.startswith("DEC-")}
            or any(row.related_requirement_ids != spec.traceability.reverse.get(row.decision_id)
                   for row in design.decisions)):
        errors.append("设计决策未关联到有效需求")
    if any(set(row.related_requirement_ids) - ids for row in design.concerns):
        errors.append("风险或未决项引用未知需求")
    for rows, field in [(design.decisions, "decision_id"), (design.concerns, "item_id"),
                        (design.interfaces, "interface_id"), (design.data_models, "entity_id")]:
        if len({getattr(row, field) for row in rows}) != len(rows):
            errors.append(f"{field} 重复")
    try:
        modules = [DesignModule(**m.model_dump(include=set(DesignModule.model_fields))) for m in design.modules]
        expected = module_contracts(spec, modules, contract_inputs(design))
        if expected != (design.modules, design.interfaces, design.data_models):
            errors.append("模块、接口、数据或验收映射不一致")
    except (KeyError, ValueError) as exc:
        errors.append(f"设计契约引用无效 {exc}")
    return errors


def module_material(design, key):
    module = next((m for m in design.modules if m.design_id == key), None)
    if not module:
        return None
    return {"module": module.model_dump(mode="json"),
            "interfaces": [row.model_dump(mode="json") for row in design.interfaces if row.module_id == key],
            "data": [row.model_dump(mode="json") for row in design.data_models if row.entity_id in module.data_ids]}


async def review_design(flow, design, spec):
    requirements = {req.requirement_id: req.model_dump(mode="json") for req in spec.requirements}

    def texts(value):
        if isinstance(value, str):
            yield value
        elif isinstance(value, (dict, list)):
            for child in value.values() if isinstance(value, dict) else value:
                yield from texts(child)

    def check(result):
        for row in result.findings:
            if row.design_id not in design.traceability.get(row.requirement_id, []):
                raise ValueError("设计评审引用的模块与需求不匹配")
            material = [module_material(design, row.design_id), requirements[row.requirement_id], design.sections]
            if not any(row.evidence in text for text in texts(material)):
                raise ValueError("设计评审须提供可核实的原文")

    return await flow._ask("design_reviewer", "core_design_review", {
        "design": design.model_dump(mode="json"), "requirements": requirements,
    }, DesignReview, check=check)
