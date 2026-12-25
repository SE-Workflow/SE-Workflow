from .schemas import FlowState, Stage

WAITING = {Stage.WAITING_FOR_USER, Stage.HUMAN_ESCALATION, Stage.HUMAN_APPROVAL,
           Stage.PROPOSAL_APPROVAL, Stage.REVIEW_APPROVAL, Stage.DESIGN_APPROVAL}
TERMINAL = {Stage.COMPLETED, Stage.FAILED, Stage.CANCELLED}

EDGES = {
    Stage.INITIALIZED: {Stage.IDEA_CLARIFICATION},
    Stage.IDEA_CLARIFICATION: {Stage.WAITING_FOR_USER, Stage.DISCUSSION},
    Stage.WAITING_FOR_USER: {Stage.IDEA_CLARIFICATION},
    Stage.DISCUSSION: {Stage.CONSENSUS_CHECK, Stage.SOLUTION_GENERATION},
    Stage.CONSENSUS_CHECK: {Stage.DISCUSSION, Stage.HUMAN_ESCALATION},
    Stage.HUMAN_ESCALATION: {Stage.DISCUSSION, Stage.SOLUTION_REVISION},
    Stage.SOLUTION_GENERATION: {Stage.SOLUTION_VALIDATION},
    Stage.SOLUTION_VALIDATION: {Stage.SOLUTION_REVISION, Stage.INDEPENDENT_REVIEW},
    Stage.INDEPENDENT_REVIEW: {Stage.REVIEW_AGGREGATION},
    Stage.REVIEW_AGGREGATION: {Stage.SOLUTION_REVISION, Stage.REQUIREMENTS_GENERATION, Stage.HUMAN_ESCALATION},
    Stage.SOLUTION_REVISION: {Stage.SOLUTION_GENERATION, Stage.SOLUTION_VALIDATION},
    Stage.REQUIREMENTS_GENERATION: {Stage.REQUIREMENTS_VALIDATION},
    Stage.REQUIREMENTS_VALIDATION: {Stage.REQUIREMENTS_GENERATION, Stage.HUMAN_APPROVAL},
    Stage.HUMAN_APPROVAL: {Stage.COMPLETED, Stage.REQUIREMENTS_GENERATION, Stage.SOLUTION_REVISION},
    Stage.COMPLETED: {Stage.REQUIREMENTS_GENERATION},
}

CORE_EDGES = EDGES | {
    Stage.WAITING_FOR_USER: {Stage.IDEA_CLARIFICATION, Stage.DISCUSSION},
    Stage.DISCUSSION: {Stage.CONSENSUS_CHECK, Stage.SOLUTION_GENERATION},
    Stage.SOLUTION_VALIDATION: {Stage.PROPOSAL_APPROVAL, Stage.INDEPENDENT_REVIEW},
    Stage.PROPOSAL_APPROVAL: {Stage.INDEPENDENT_REVIEW, Stage.SOLUTION_REVISION, Stage.SOLUTION_VALIDATION,
                              Stage.DISCUSSION, Stage.IDEA_CLARIFICATION},
    Stage.REVIEW_AGGREGATION: {Stage.SOLUTION_REVISION, Stage.REVIEW_APPROVAL},
    Stage.SOLUTION_REVISION: {Stage.SOLUTION_GENERATION, Stage.SOLUTION_VALIDATION, Stage.REVIEW_APPROVAL},
    Stage.REVIEW_APPROVAL: {Stage.REQUIREMENTS_GENERATION, Stage.SOLUTION_REVISION, Stage.DISCUSSION,
                            Stage.IDEA_CLARIFICATION},
    Stage.HUMAN_APPROVAL: {Stage.DESIGN_GENERATION, Stage.REQUIREMENTS_GENERATION, Stage.REQUIREMENTS_VALIDATION,
                           Stage.SOLUTION_REVISION},
    Stage.DESIGN_GENERATION: {Stage.DESIGN_VALIDATION},
    Stage.DESIGN_VALIDATION: {Stage.DESIGN_APPROVAL, Stage.DESIGN_GENERATION},
    Stage.DESIGN_APPROVAL: {Stage.COMPLETED, Stage.DESIGN_GENERATION, Stage.DESIGN_VALIDATION,
                            Stage.REQUIREMENTS_GENERATION},
    Stage.COMPLETED: {Stage.REQUIREMENTS_GENERATION, Stage.DESIGN_GENERATION},
}

STAGE_GROUPS = {
    "idea": {Stage.INITIALIZED, Stage.IDEA_CLARIFICATION, Stage.WAITING_FOR_USER},
    "discussion": {Stage.DISCUSSION, Stage.CONSENSUS_CHECK, Stage.HUMAN_ESCALATION},
    "proposal": {Stage.SOLUTION_GENERATION, Stage.SOLUTION_VALIDATION, Stage.SOLUTION_REVISION, Stage.PROPOSAL_APPROVAL},
    "review": {Stage.INDEPENDENT_REVIEW, Stage.REVIEW_AGGREGATION, Stage.REVIEW_APPROVAL},
    "requirements": {Stage.REQUIREMENTS_GENERATION, Stage.REQUIREMENTS_VALIDATION, Stage.HUMAN_APPROVAL},
    "design": {Stage.DESIGN_GENERATION, Stage.DESIGN_VALIDATION, Stage.DESIGN_APPROVAL, Stage.COMPLETED},
}


def is_core(state: FlowState) -> bool:
    return state.configuration.get("workflow", {}).get("mode") == "core"


def stage_group(state: FlowState, stage: Stage | None = None) -> str | None:
    stage = stage or state.stage
    if stage in {Stage.FAILED, Stage.CANCELLED}:
        stage = state.failed_stage
    if stage == Stage.HUMAN_ESCALATION and state.escalation == "review":
        return "review"
    if stage == Stage.COMPLETED and not is_core(state):
        return "requirements"
    return next((name for name, allowed in STAGE_GROUPS.items() if stage in allowed), None)


APPROVED_INPUTS = {
    Stage.DISCUSSION: ("idea",),
    Stage.SOLUTION_GENERATION: ("idea", "discussion"),
    Stage.SOLUTION_REVISION: ("idea", "discussion"),
    Stage.INDEPENDENT_REVIEW: ("proposal",),
    Stage.REQUIREMENTS_GENERATION: ("proposal", "review"),
    Stage.DESIGN_GENERATION: ("requirements",),
    Stage.COMPLETED: ("requirements", "design", "handoff"),
}


def check_inputs(state: FlowState, stage: Stage) -> None:
    if is_core(state) and stage in APPROVED_INPUTS:
        from .artifacts import require_current

        for kind in APPROVED_INPUTS[stage]:
            require_current(state, kind)


def move(state: FlowState, target: Stage, *, retry: bool = False) -> None:
    source = state.stage
    core = is_core(state)
    if target == Stage.FAILED and source not in WAITING | TERMINAL:
        state.failed_stage = source
    elif target == Stage.CANCELLED and source not in {Stage.COMPLETED, Stage.CANCELLED}:
        state.failed_stage = state.failed_stage if source == Stage.FAILED else source
    elif retry and source == Stage.FAILED and state.failed_stage is not None and target not in WAITING | TERMINAL:
        repairs = {Stage.SOLUTION_VALIDATION, Stage.SOLUTION_GENERATION, Stage.SOLUTION_REVISION}
        if target != state.failed_stage and (core or {target, state.failed_stage} - repairs):
            raise ValueError("重试只能恢复失败节点")
    elif target not in (CORE_EDGES if core else EDGES).get(source, set()):
        raise ValueError(f"流程状态不允许从 {source} 跳到 {target}")
    check_inputs(state, target)
    state.stage = target
