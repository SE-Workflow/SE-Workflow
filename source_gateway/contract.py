"""Load the Idea2Req interchange contract in standalone source deployments."""
import sys
import re
from pathlib import Path

from pydantic import ValidationError

_IDEA2REQ = Path(__file__).resolve().parents[1] / "01idea2req_project"
if str(_IDEA2REQ) not in sys.path:
    sys.path.append(str(_IDEA2REQ))

from idea2req.approval import frozen_spec_errors
from idea2req.schemas import DesignHandoff, RequirementsSpec


def read_approved_spec(data: dict, project_id: str) -> RequirementsSpec:
    try:
        spec = RequirementsSpec.model_validate(data)
    except ValidationError as exc:
        raise ValueError("规格缺少正式交接所需的内容、追溯或审批字段。") from exc
    if errors := frozen_spec_errors(spec, project_id):
        raise ValueError("；".join(errors))
    return spec


def read_design_handoff(data, spec: RequirementsSpec) -> DesignHandoff:
    handoff = DesignHandoff.model_validate(data)
    expected = {entry.requirement_id: entry.details.acceptance for entry in spec.requirements}
    ids = {module.design_id for module in handoff.design_modules}
    if (handoff.workflow_id != spec.run_id or handoff.run_mode != spec.run_mode
            or handoff.requirements_version != spec.version
            or handoff.requirements_artifact_id != f"SRS-{spec.version:03}"
            or handoff.design_artifact_id != f"SDD-{handoff.design_version:03}"
            or not re.fullmatch(r"[a-f0-9]{64}", handoff.design_digest)
            or not re.fullmatch(r"HD-[0-9]{3,}", handoff.design_approval_id)
            or not ids or len(ids) != len(handoff.design_modules)
            or handoff.requirement_ids != list(expected) or handoff.acceptance_criteria != expected
            or set(spec.constraints) - set(handoff.constraints)):
        raise ValueError("设计交接与已审批的需求版本或验收编号不一致。")
    design_map = {key: [] for key in expected}
    for module in handoff.design_modules:
        for key in module.requirement_ids:
            if key not in design_map or module.design_id in design_map[key]:
                raise ValueError("设计交接引用未知或重复的需求编号。")
            design_map[key].append(module.design_id)
    if handoff.traceability != design_map:
        raise ValueError("设计交接的模块和追踪矩阵不一致。")
    return handoff
