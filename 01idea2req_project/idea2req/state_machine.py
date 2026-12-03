from .schemas import FlowState, Stage

WAITING = {Stage.WAITING_FOR_USER, Stage.HUMAN_ESCALATION, Stage.HUMAN_APPROVAL}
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
    Stage.SOLUTION_REVISION: {Stage.SOLUTION_GENERATION},
    Stage.REQUIREMENTS_GENERATION: {Stage.REQUIREMENTS_VALIDATION},
    Stage.REQUIREMENTS_VALIDATION: {Stage.REQUIREMENTS_GENERATION, Stage.HUMAN_APPROVAL},
    Stage.HUMAN_APPROVAL: {Stage.COMPLETED, Stage.REQUIREMENTS_GENERATION, Stage.SOLUTION_REVISION},
}


def move(state: FlowState, target: Stage) -> None:
    source = state.stage
    if target == Stage.FAILED and source not in WAITING | TERMINAL:
        state.stage = target
    elif target == Stage.CANCELLED and source not in {Stage.COMPLETED, Stage.CANCELLED}:
        state.stage = target
    elif target in EDGES.get(source, set()):
        state.stage = target
    else:
        raise ValueError(f"流程状态不允许从 {source} 跳到 {target}")
