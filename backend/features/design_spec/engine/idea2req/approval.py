"""Validation shared by the workflow and the read-only TaskPlan sources."""
import json
import re
from hashlib import sha256

from .schemas import HumanDecision, RequirementsSpec, RequirementsSpecV2


def spec_digest(spec: RequirementsSpec) -> str:
    content = spec.model_dump(mode="json", exclude={"status", "approval_id", "validation_digest"},
                              exclude_none=True, exclude_defaults=True)
    # A clock-based default can equal the stored timestamp during the same clock tick.
    # Always hash the actual timestamps while retaining the legacy static-default encoding.
    dates = spec.model_dump(mode="json", include={"authored_on", "human_decisions"})
    content["authored_on"] = dates["authored_on"]
    if isinstance(spec, RequirementsSpecV2):
        for entry in content["requirements"]:
            entry.pop("status", None)
    for record, dated in zip(content["human_decisions"], dates["human_decisions"], strict=True):
        record["at"] = dated["at"]
    content["human_decisions"] = [
        record for record in content["human_decisions"]
        if record["action"] != "approve" or record["target"] != f"SRS-{spec.version:03}"
    ]
    canonical = json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(canonical.encode("utf-8")).hexdigest()


def spec_integrity_errors(spec: RequirementsSpec) -> list[str]:
    errors = list(spec.traceability.errors)
    if isinstance(spec, RequirementsSpecV2):
        from .spec_v2 import requirement_errors

        errors.extend(requirement_errors(spec))
    matrix = spec.traceability
    if matrix.spec_version != spec.version or matrix.coverage != 1:
        errors.append("需求追溯矩阵的版本或覆盖率无效")
    if {requirement.details.kind for requirement in spec.requirements} != {"FR", "NFR"}:
        errors.append("需求规格须包含 FR 和 NFR")
    rows = {row.requirement_id: row for row in matrix.rows}
    req_ids = {req.requirement_id for req in spec.requirements}
    if len(req_ids) != len(spec.requirements) or rows.keys() != req_ids or len(rows) != len(matrix.rows):
        errors.append("需求编号重复或追溯行与需求编号不匹配")
    if any(fact.value not in fact.quote for fact in spec.confirmed_sources.values()):
        errors.append("用户原文来源缺少确认事实对应的摘录")
    for source in spec.document_sources:
        fact = spec.confirmed_sources.get(source.source_id)
        if fact is None or fact.quote != source.quote or source.part < 1:
            errors.append("文档来源与确认事实不一致")
    for requirement in spec.requirements:
        req_id, details = requirement.requirement_id, requirement.details
        if re.fullmatch(rf"{details.kind}-[0-9]{{3,}}", req_id) is None:
            errors.append(f"{req_id} 需求编号格式无效")
        test_ids = [test.test_id for test in requirement.tests]
        if ([test.criterion for test in requirement.tests] != details.acceptance
                or test_ids != [f"AC-{req_id}-{index:02}" for index in range(1, len(details.acceptance) + 1)]):
            errors.append(f"{req_id} 验收标准与验收编号不匹配")
        row = rows.get(req_id)
        if (row is None or row.test_ids != test_ids or not details.solution_sections
                or set(row.section_ids) != set(details.solution_sections)
                or row.proposal_id != f"SP-{spec.proposal_version:03}"
                or not (row.decision_ids or row.human_decision_ids or row.input_source_ids)
                or set(row.input_source_ids) != set(details.source_ids) & spec.confirmed_sources.keys()
                or any(req_id not in matrix.reverse.get(key, ()) for key in [*test_ids, *row.input_source_ids])):
            errors.append(f"{req_id} 的追溯链不完整")
    if issues := [item.issue_id for item in spec.open_issues if item.critical]:
        errors.append("仍有阻断交接的待确认事项 " + "、".join(issues))
    return list(dict.fromkeys(errors))


def approval_record(spec: RequirementsSpec) -> HumanDecision | None:
    records = [record for record in spec.human_decisions if record.decision_id == spec.approval_id]
    if len(records) != 1:
        return None
    record, = records
    if record.action != "approve" or record.target != f"SRS-{spec.version:03}":
        return None
    return record


def frozen_spec_errors(spec: RequirementsSpec, run_id: str, *, allow_mock: bool = False) -> list[str]:
    errors = [*spec.validation_errors, *spec_integrity_errors(spec)]
    if spec.status != "frozen" or spec.run_id != run_id or (spec.run_mode != "model" and not allow_mock):
        errors.append("规格须为本运行正式冻结的版本")
    approval = approval_record(spec)
    if not approval or not re.fullmatch(r"HD-[0-9]{3,}", approval.decision_id):
        errors.append("审批编号或审批版本不匹配")
    elif approval.spec_digest != spec.validation_digest or approval.spec_digest != spec_digest(spec):
        errors.append("规格内容与审批时查看的版本不一致，或缺少内容指纹")
    return errors
