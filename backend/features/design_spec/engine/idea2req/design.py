"""Build and validate a design against a frozen requirements version."""

import re
from collections.abc import Sequence
from graphlib import CycleError, TopologicalSorter

from .approval import frozen_spec_errors
from .data_assets import data_input_context, data_need_context
from .spec_v2 import build_v2, contract_inputs, design_v2_errors
from .schemas import (
    DesignDraftV2, DesignSpecV2, FixedDesignPlan, ModuleContracts, RequirementsSpecV2, V2_SECTIONS,
    DesignChange, DesignDraft, DesignExemptionDecision, DesignModule, DesignModuleContent, DesignModuleDraft,
    DesignModulePlan, DesignOverview, DesignPlan, DesignSpec, DesignWork, FlowState, RequirementsSpec, SpecPoints,
)


REQUIRED_DESIGN_SECTIONS = ("process", "logic", "errors", "testing")
_AC_DEFINITION = re.compile(r"^\s*(AC-[A-Z]{2,5}-\d{1,4}-\d+)\s*[:：]\s*(.*)$", re.DOTALL)

try:
    from backend.shared.spec_readiness import (
        check_design_module_readiness as _check_design_module_readiness,
        check_requirement_readiness as _check_requirement_readiness,
    )
except ImportError:  # standalone idea2req install outside monorepo
    _FALLBACK_VAGUE_RE = re.compile(
        r"(?i)\b(TBD|TODO|TBC|as appropriate)\b|待定|待补充|视情况而定|酌情处理|尽可能快|适当优化"
    )

    def _check_requirement_readiness(requirement_id, statement, acceptance):
        errors = []
        criteria = [str(item).strip() for item in acceptance if str(item).strip()]
        if not criteria:
            errors.append(f"{requirement_id} 缺少验收条件，请补充可执行验收后再进入任务分解")
        match = _FALLBACK_VAGUE_RE.search(f"{statement or ''}\n" + "\n".join(criteria))
        if match:
            errors.append(f"{requirement_id} 包含无法验证的占位或模糊描述（{match.group(0)}）")
        return errors

    def _check_design_module_readiness(design_id, responsibilities, acceptance):
        errors = []
        resp_items = [str(item).strip() for item in responsibilities if str(item).strip()]
        acc_items = [str(item).strip() for item in acceptance if str(item).strip()]
        if not acc_items:
            errors.append(f"{design_id} 缺少模块验收条件，进入任务分解将被门禁拦截")
        match = _FALLBACK_VAGUE_RE.search("\n".join([*resp_items, *acc_items]))
        if match:
            errors.append(
                f"{design_id} 包含无法验证的占位或模糊描述（{match.group(0)}），进入任务分解将被门禁拦截"
            )
        return errors


def canonical_module_acceptance(acceptance: Sequence[str], criteria: dict[str, str]) -> list[str]:
    """Align module acceptance definitions with frozen SRS criteria.

    M1's design output is also consumed as M5's SDD input. When a requirement is
    owned by several modules, each module may restate the same AC ID. Keep the
    frozen criterion as the shared definition and retain module-specific wording
    as a clearly marked supplement so the design loses no verification detail.
    """
    result: list[str] = []
    for item in acceptance:
        match = _AC_DEFINITION.match(item)
        if not match:
            result.append(item)
            continue
        test_id, detail = match.group(1), match.group(2).strip()
        criterion = criteria.get(test_id)
        if criterion is None:
            result.append(item)
            continue
        result.append(f"{test_id}：{criterion}")
        if detail and detail != criterion:
            result.append(f"{test_id}（模块验收补充）：{detail}")
    return list(dict.fromkeys(result))


def eligible_design_exemptions(spec: RequirementsSpec) -> set[str]:
    return {entry.requirement_id for entry in spec.requirements
            if entry.details.kind == "NFR" and entry.details.priority != "P0"}


def _design_requirements(plan: Sequence[DesignModulePlan], changes: Sequence[DesignChange],
                         spec: RequirementsSpec) -> tuple[set[str], set[str]]:
    modules = {module.key: module for module in plan}
    if len(modules) != len(plan):
        raise ValueError("设计模块 key 不能重复")
    requirements = {entry.requirement_id for entry in spec.requirements}
    covered = set()
    for module in modules.values():
        if set(module.depends_on) - modules.keys() or module.key in module.depends_on:
            raise ValueError(f"{module.key} 引用了未知模块或自身")
        if unknown := set(module.requirement_ids) - requirements:
            raise ValueError(f"{module.key} 引用了未知需求 " + "、".join(sorted(unknown)))
        if len(set(module.requirement_ids)) != len(module.requirement_ids):
            raise ValueError(f"{module.key} 重复引用需求")
        covered.update(module.requirement_ids)
    try:
        TopologicalSorter({key: module.depends_on for key, module in modules.items()}).prepare()
    except CycleError as exc:
        raise ValueError("设计模块存在循环依赖") from exc
    contested = {key for request in changes for key in request.requirement_ids}
    if contested - requirements:
        raise ValueError("需求变更请求必须引用当前需求编号")
    return requirements - covered, contested


def check_design_plan(plan: DesignPlan, spec: RequirementsSpec, exemption_candidates: set[str]) -> set[str]:
    unassigned, contested = _design_requirements(plan.modules, plan.change_requests, spec)
    pending = unassigned - contested
    if missing := pending - exemption_candidates:
        raise ValueError("缺少实现设计 " + "、".join(sorted(missing)))
    return pending


def check_design_draft(draft: DesignDraft, spec: RequirementsSpec) -> None:
    if missing := set(REQUIRED_DESIGN_SECTIONS) - draft.sections.keys():
        raise ValueError("缺少设计章节 " + "、".join(sorted(missing)))
    unassigned, contested = _design_requirements(draft.modules, draft.change_requests, spec)
    eligible = eligible_design_exemptions(spec) & unassigned
    for key in draft.exemptions:
        if key not in eligible:
            raise ValueError(f"{key} 不能作为无需软件设计的约束")
    if missing := unassigned - draft.exemptions.keys() - contested:
        raise ValueError("缺少实现设计 " + "、".join(sorted(missing)))


async def _draft_design_plan(flow, work: DesignWork, spec: RequirementsSpec,
                             context: dict, requirements: dict, prior: dict | None) -> tuple[DesignPlan, dict[str, str]]:
    eligible = eligible_design_exemptions(spec)
    while True:
        plan = work.plan
        if plan is None:
            required = {key for key, decision in work.exemption_decisions.items() if decision.reason is None}
            candidates = eligible - required
            v2 = flow.state.schema_version == 2
            plan = await flow._ask("design_architect", "core_design_fixed_plan" if v2 else "core_design_plan", context | {
                "previous": prior, "exemption_candidates": sorted(candidates),
            }, FixedDesignPlan if v2 else DesignPlan, check=lambda plan: check_design_plan(plan, spec, candidates))
            if v2:
                plan = DesignPlan(**plan.model_dump())
            work.plan = plan
            flow._save("design_plan_saved", {"version": work.version, "modules": len(plan.modules)})

        pending = check_design_plan(plan, spec, eligible)
        for key in sorted(pending - work.exemption_decisions.keys()):
            decision = await flow._ask("design_architect", "core_design_exemption", {
                "requirement": requirements[key], "scope": context["scope"], "constraints": context["constraints"],
                "proposal_constraints": context["proposal_constraints"], "feedback": context["feedback"],
            }, DesignExemptionDecision)
            work.exemption_decisions[key] = decision
            flow._save("design_exemption_checked", {"version": work.version, "requirement_id": key,
                                                    "exempt": decision.reason is not None})

        exemptions = {key: decision.reason for key, decision in work.exemption_decisions.items()
                      if key in pending and decision.reason is not None}
        rejected = sorted(pending - exemptions.keys())
        if not rejected:
            return plan, exemptions
        work.plan = None
        flow._save("design_plan_needs_coverage", {"version": work.version, "requirement_ids": rejected})


async def draft_design(flow, requirements_digest: str) -> DesignDraft:
    state = flow.state
    spec, proposal = state.specs[-1], state.proposals[-1]
    option = next(option for option in proposal.options if option.option_id == proposal.recommended_option_id)
    version, work = len(state.designs) + 1, state.design_work
    if (work is None or work.version != version or work.requirements_version != spec.version
            or work.requirements_digest != requirements_digest):
        work = state.design_work = DesignWork(version=version, requirements_version=spec.version,
                                              requirements_digest=requirements_digest)

    context = {
        **({"schema_version": 2} if state.schema_version == 2 else {}),
        "data_needs": data_need_context(state), "data_inputs": data_input_context(state),
        "requirements_version": spec.version, "scope": spec.overview.model_dump(mode="json"),
        "constraints": spec.constraints, "business_rules": spec.business_rules,
        "data_requirements": spec.data_requirements, "external_interfaces": spec.external_interfaces,
        "proposal_constraints": {"technology": option.technology, "dependencies": option.dependencies,
                                 "architecture": option.architecture},
        "feedback": state.design_feedback,
    }
    requirements = {row.requirement_id: row.model_dump(mode="json") for row in spec.requirements}
    summaries = [{"requirement_id": row.requirement_id, "details": row.details.model_dump(
        mode="json", include={"kind", "name", "description", "priority", "category"},
    )} for row in spec.requirements]
    previous = state.designs[-1] if state.designs else None
    prior = None
    if previous:
        prior = previous.model_dump(mode="json", include=set(DesignOverview.model_fields) | {"exemptions", "change_requests"})
        prior["modules"] = [module.model_dump(mode="json", include=set(DesignModulePlan.model_fields))
                            for module in previous.modules]
        if state.schema_version == 1:
            prior["section_ids"] = list(previous.sections)
    plan, exemptions = await _draft_design_plan(flow, work, spec, context | {"requirements": summaries}, requirements, prior)

    overview = plan.model_dump(mode="json", include=set(DesignOverview.model_fields))
    modules = [module.model_dump(mode="json") for module in plan.modules]
    prior_modules = {module.key: module.model_dump(mode="json", include=set(DesignModuleContent.model_fields))
                     for module in previous.modules} if previous else {}
    for module, descriptor in zip(plan.modules, modules, strict=True):
        if module.key in work.modules:
            continue
        work.modules[module.key] = await flow._ask("design_architect", "core_design_module", context | {
            "overview": overview, "module": descriptor, "modules": modules,
            "requirements": [requirements[key] for key in module.requirement_ids],
            "previous_module": prior_modules.get(module.key),
        }, DesignModuleContent, retry_as_fields=True)
        flow._save("design_module_saved", {"version": version, "module": module.key})

    v2 = state.schema_version == 2
    if v2:
        old = contract_inputs(previous) if previous else {}
        for module, descriptor in zip(plan.modules, modules, strict=True):
            if module.key in work.contracts:
                continue
            work.contracts[module.key] = await flow._ask("design_architect", "core_design_contract", context | {
                "module": descriptor, "content": work.modules[module.key].model_dump(mode="json"),
                "requirements": [requirements[key] for key in module.requirement_ids],
                "previous": old[module.key].model_dump(mode="json") if module.key in old else None,
            }, ModuleContracts)
            flow._save("design_contract_saved", {"version": version, "module": module.key})

    sections = V2_SECTIONS if v2 else dict.fromkeys((*REQUIRED_DESIGN_SECTIONS, *plan.section_ids))
    for section in sections:
        if section in work.sections:
            continue
        field = {"data": "interfaces", "api": "interfaces", "ui": "interfaces", "testing": "acceptance"}.get(
            section, "responsibilities",
        )
        scope = summaries
        if section == "testing":
            scope = [row | {"tests": requirements[row["requirement_id"]]["tests"]} for row in summaries]
        body = await flow._ask("design_architect", "core_design_section", context | {
            "section": section, "overview": overview, "requirements": scope, "exemptions": exemptions,
            "modules": [item | {field: getattr(work.modules[item["key"]], field)} for item in modules],
            "previous_section": previous.sections.get(section, []) if previous else [],
        }, SpecPoints, retry_as_fields=True)
        work.sections[section] = body.items
        flow._save("design_section_saved", {"version": version, "section": section})

    draft_modules = [DesignModuleDraft(**module.model_dump(), **work.modules[module.key].model_dump())
                     for module in plan.modules]
    if v2:
        return DesignDraftV2(
            **overview, contracts=work.contracts, sections=work.sections, exemptions=exemptions,
            change_requests=plan.change_requests, modules=draft_modules,
        )
    return DesignDraft(
        **overview, sections=work.sections, exemptions=exemptions, change_requests=plan.change_requests,
        modules=draft_modules,
    )


def build_design(state: FlowState, draft: DesignDraft) -> DesignSpec:
    spec = state.specs[-1]
    if frozen_spec_errors(spec, state.run_id, allow_mock=True):
        raise ValueError("设计只能基于内容一致的冻结需求规格")
    criteria = {
        test.test_id: test.criterion
        for requirement in spec.requirements
        for test in requirement.tests
    }
    draft = draft.model_copy(update={
        "modules": [
            module.model_copy(update={
                "acceptance": canonical_module_acceptance(module.acceptance, criteria),
            })
            for module in draft.modules
        ],
    })
    check_design_draft(draft, spec)
    prior_ids = {module.key: module.design_id for design in state.designs for module in design.modules}
    next_id = max((int(identifier[4:]) for identifier in prior_ids.values()), default=0) + 1
    modules = []
    for entry in draft.modules:
        identifier = prior_ids.get(entry.key)
        if identifier is None:
            identifier = f"DES-{next_id:03}"
            next_id += 1
        modules.append(DesignModule(design_id=identifier, **entry.model_dump()))
    traceability = {req.requirement_id: [module.design_id for module in modules
                                        if req.requirement_id in module.requirement_ids]
                    for req in spec.requirements}
    base = DesignSpec(version=len(state.designs) + 1, requirements_version=spec.version, modules=modules,
                      traceability=traceability, **draft.model_dump(exclude={"modules", "contracts"}))
    if state.project_impact:
        impact = state.project_impact
        additions = [impact.reason, *impact.impact]
        if state.schema_version == 1:
            additions = [*impact.baseline, *additions]
        else:
            additions = [line for line in additions if line.startswith(("兼容约束", "增量设计", "回归范围"))]
        base.implementation_constraints = list(dict.fromkeys([*base.implementation_constraints, *additions]))
    if state.schema_version == 2:
        if not isinstance(draft, DesignDraftV2) or set(draft.sections) != set(V2_SECTIONS):
            raise ValueError("v2 设计须保留固定章节和模块契约")
        return build_v2(state, base, draft.contracts)
    return base


def design_errors(design: DesignSpec, spec: RequirementsSpec) -> list[str]:
    errors = []
    if design.requirements_version != spec.version:
        errors.append("设计引用的需求版本已变更")
    if len({entry.design_id for entry in design.modules}) != len(design.modules):
        errors.append("设计编号重复")
    expected = {req.requirement_id: [module.design_id for module in design.modules
                                   if req.requirement_id in module.requirement_ids]
                for req in spec.requirements}
    if design.traceability != expected:
        errors.append("设计追溯矩阵与模块来源不一致")
    if isinstance(design, DesignSpecV2) != isinstance(spec, RequirementsSpecV2):
        return ["设计和需求规格格式版本不一致"]
    if isinstance(design, DesignSpecV2):
        errors.extend(design_v2_errors(design, spec))
    raw = design.model_dump(include=set(DesignDraft.model_fields))
    raw["modules"] = [module.model_dump(include=set(DesignModuleDraft.model_fields)) for module in design.modules]
    try:
        check_design_draft(DesignDraft.model_validate(raw), spec)
    except ValueError as exc:
        errors.append(str(exc))
    errors.extend(f"需求变更待人工处理 {'、'.join(change.requirement_ids)} · {change.conflict}"
                  for change in design.change_requests)
    for module in design.modules:
        if module.requirement_ids:
            errors.extend(
                _check_design_module_readiness(
                    module.design_id, module.responsibilities, module.acceptance
                )
            )
    for req in spec.requirements:
        if expected.get(req.requirement_id):
            errors.extend(
                _check_requirement_readiness(
                    req.requirement_id,
                    req.details.description,
                    [test.criterion for test in req.tests],
                )
            )
    return errors
