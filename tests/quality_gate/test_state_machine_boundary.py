"""M6 契约测试：idea2req 状态机边界（EDGES / WAITING / TERMINAL 与 move 的特殊规则）。"""
from collections import deque

import pytest

from idea2req import state_machine as sm
from idea2req.schemas import FlowState, Stage

ALL = list(Stage)
ACTIVE = [s for s in ALL if s not in sm.WAITING | sm.TERMINAL]
EDGES = {src: set(dsts) for src, dsts in sm.EDGES.items()}
LEGAL = sorted((src, dst) for src, dsts in EDGES.items() for dst in dsts)
ILLEGAL = sorted(
    (src, dst)
    for src in ALL
    for dst in ALL
    if dst not in EDGES.get(src, set()) and dst not in (Stage.FAILED, Stage.CANCELLED)
)


def state_at(stage):
    state = FlowState(
        run_id="0" * 32, raw_idea="状态机边界测试", mode="mock", configuration={}, libraries={}
    )
    state.stage = stage
    return state


@pytest.mark.parametrize("src,dst", LEGAL, ids=[f"{s}->{d}" for s, d in LEGAL])
def test_declared_edge_moves(src, dst):
    state = state_at(src)
    sm.move(state, dst)
    assert state.stage == dst


@pytest.mark.parametrize("src,dst", ILLEGAL, ids=[f"{s}->{d}" for s, d in ILLEGAL])
def test_undeclared_transition_rejected_without_mutation(src, dst):
    state = state_at(src)
    with pytest.raises(ValueError):
        sm.move(state, dst)
    assert state.stage == src


@pytest.mark.parametrize("src", ALL, ids=[str(s) for s in ALL])
def test_failed_only_from_active_stages(src):
    state = state_at(src)
    if src in ACTIVE:
        sm.move(state, Stage.FAILED)
        assert state.stage == Stage.FAILED
    else:
        with pytest.raises(ValueError):
            sm.move(state, Stage.FAILED)
        assert state.stage == src


@pytest.mark.parametrize("src", ALL, ids=[str(s) for s in ALL])
def test_cancelled_from_everywhere_except_completed_and_cancelled(src):
    state = state_at(src)
    if src in (Stage.COMPLETED, Stage.CANCELLED):
        with pytest.raises(ValueError):
            sm.move(state, Stage.CANCELLED)
        assert state.stage == src
    else:
        sm.move(state, Stage.CANCELLED)
        assert state.stage == Stage.CANCELLED


@pytest.mark.parametrize("stage", ALL, ids=[str(s) for s in ALL])
def test_no_self_loop(stage):
    state = state_at(stage)
    with pytest.raises(ValueError):
        sm.move(state, stage)
    assert state.stage == stage


def test_stage_partition():
    assert not (sm.WAITING & sm.TERMINAL)
    assert sm.WAITING | sm.TERMINAL | set(ACTIVE) == set(ALL)
    assert set(sm.CORE_EDGES) == (set(ALL) - sm.TERMINAL) | {Stage.COMPLETED}
    assert EDGES[Stage.COMPLETED] == {Stage.REQUIREMENTS_GENERATION}
    for dsts in EDGES.values():
        assert dsts <= set(ALL)


#  pinned contract: human wait states may only exit through these edges;
#  a change here is a contract change and must be reviewed, not silently absorbed.
def test_human_waiting_exits():
    assert EDGES[Stage.WAITING_FOR_USER] == {Stage.IDEA_CLARIFICATION}
    assert EDGES[Stage.HUMAN_ESCALATION] == {Stage.DISCUSSION, Stage.SOLUTION_REVISION}
    assert EDGES[Stage.HUMAN_APPROVAL] == {
        Stage.COMPLETED,
        Stage.REQUIREMENTS_GENERATION,
        Stage.SOLUTION_REVISION,
    }


def test_every_stage_reachable_from_initialized():
    reached = {Stage.INITIALIZED}
    queue = deque([Stage.INITIALIZED])
    while queue:
        src = queue.popleft()
        targets = set(sm.CORE_EDGES.get(src, set()))
        if src in ACTIVE:
            targets.add(Stage.FAILED)
        if src not in (Stage.COMPLETED, Stage.CANCELLED):
            targets.add(Stage.CANCELLED)
        for dst in targets - reached:
            reached.add(dst)
            queue.append(dst)
    assert reached == set(ALL)
