"""M6 契约测试：core 模式状态机与产物门禁。

生产配置 `config/settings.yaml` 里 `workflow.mode: core`，`move()` 因此走
`CORE_EDGES` 而不是 `EDGES`。`test_state_machine_boundary.py` 的转移矩阵建立在
`EDGES` 上（构造状态时 configuration 为空），所以 core 图与产物门禁此前没有
任何行为级覆盖。本文件专门补这一段，并钉住两张图的差异点。
"""
import pytest

from idea2req import state_machine as sm
from idea2req.schemas import FlowState, Stage

ALL = list(Stage)
EDGES = {src: set(dsts) for src, dsts in sm.EDGES.items()}
CORE = {src: set(dsts) for src, dsts in sm.CORE_EDGES.items()}
NON_TERMINAL = [s for s in ALL if s not in sm.TERMINAL]


def _stage_name(stage: Stage) -> str:
    return stage.name


def make_state(stage, core=True):
    """按 workflow.mode 构造 FlowState，用于切换 core / 标准两张图。"""
    state = FlowState(
        run_id="0" * 32, raw_idea="core 模式契约测试", mode="mock",
        configuration={"workflow": {"mode": "core"}} if core else {},
        libraries={},
    )
    state.stage = stage
    return state


def attempt(stage, target, *, core=True, **kwargs):
    state = make_state(stage, core)
    try:
        sm.move(state, target, **kwargs)
        return None, state
    except ValueError as error:
        return str(error), state


# ---------------------------------------------------------------- 两张图的差异

STANDARD_ONLY = sorted(
    (src, dst) for src, dsts in EDGES.items() for dst in dsts if dst not in CORE.get(src, set())
)
CORE_ONLY = sorted(
    (src, dst) for src, dsts in CORE.items() for dst in dsts if dst not in EDGES.get(src, set())
)


@pytest.mark.parametrize("src,dst", STANDARD_ONLY,
                         ids=[f"{s.name}->{d.name}" for s, d in STANDARD_ONLY])
def test_standard_only_edge_is_rejected_in_core_mode(src, dst):
    """标准图独有的边在 core 下不再成立，必须被明确拒绝而不是静默放行。"""
    message, state = attempt(src, dst, core=True)
    assert message and "不允许" in message
    assert state.stage == src


@pytest.mark.parametrize("src,dst", CORE_ONLY,
                         ids=[f"{s.name}->{d.name}" for s, d in CORE_ONLY])
def test_core_only_edge_is_rejected_in_standard_mode(src, dst):
    """反向：core 新增的边在标准模式下仍然不被接受，证明模式确实切换了图。"""
    message, state = attempt(src, dst, core=False)
    assert message and "不允许" in message
    assert state.stage == src


def test_completion_requires_design_stage_in_core_mode():
    """生产配置下审批通过不能直接完成，必须经设计审批。"""
    assert Stage.COMPLETED in EDGES[Stage.HUMAN_APPROVAL]
    assert Stage.COMPLETED not in CORE[Stage.HUMAN_APPROVAL]
    assert CORE[Stage.DESIGN_APPROVAL] >= {Stage.COMPLETED}


# ---------------------------------------------------------------- 等待态出口

@pytest.mark.parametrize("stage", sorted(sm.WAITING, key=_stage_name))
def test_every_waiting_state_has_declared_core_exits(stage):
    """六个等待态都必须有显式出口，不允许出现死等的节点。"""
    assert stage in CORE
    assert CORE[stage], f"{stage.name} 在 core 图中没有出口"


def test_new_approval_waiting_exits_are_pinned():
    """三个新增审批节点的出口写死成契约；改动即契约变更，需要评审。"""
    assert CORE[Stage.PROPOSAL_APPROVAL] == {
        Stage.INDEPENDENT_REVIEW, Stage.SOLUTION_REVISION, Stage.SOLUTION_VALIDATION,
        Stage.DISCUSSION, Stage.IDEA_CLARIFICATION,
    }
    assert CORE[Stage.REVIEW_APPROVAL] == {
        Stage.REQUIREMENTS_GENERATION, Stage.SOLUTION_REVISION, Stage.DISCUSSION,
        Stage.IDEA_CLARIFICATION,
    }
    assert CORE[Stage.DESIGN_APPROVAL] == {
        Stage.COMPLETED, Stage.DESIGN_GENERATION, Stage.DESIGN_VALIDATION,
        Stage.REQUIREMENTS_GENERATION,
    }


def test_waiting_set_membership():
    assert sm.WAITING == {
        Stage.WAITING_FOR_USER, Stage.HUMAN_ESCALATION, Stage.HUMAN_APPROVAL,
        Stage.PROPOSAL_APPROVAL, Stage.REVIEW_APPROVAL, Stage.DESIGN_APPROVAL,
    }
    assert not (sm.WAITING & sm.TERMINAL)


# ---------------------------------------------------------------- 产物门禁

GATED = sorted(sm.APPROVED_INPUTS, key=lambda s: s.name)


def _legal_core_source(target):
    return next(src for src, dsts in CORE.items() if target in dsts)


@pytest.mark.parametrize("target", GATED, ids=[s.name for s in GATED])
def test_core_mode_blocks_transition_without_required_artifact(target):
    """core 模式下进入这些节点必须有已审批工件，缺工件要报门禁而不是放行。"""
    source = _legal_core_source(target)
    message, state = attempt(source, target, core=True)
    assert message is not None, f"{source.name}->{target.name} 本应被工件门禁拦住"
    assert "工件" in message
    assert state.stage == source


def _shared_source(target):
    """返回在标准图与 core 图中都合法的入口，用于差分验证门禁只在 core 生效。"""
    return next((src for src, dsts in EDGES.items() if target in dsts and target in CORE.get(src, set())), None)


DIFFERENTIAL_GATES = [t for t in GATED if _shared_source(t)]


def test_five_gated_stages_have_shared_legal_entries():
    """差分用例依赖这些共同入口；图改动导致数量变化时应显式暴露。"""
    assert len(DIFFERENTIAL_GATES) == 5


@pytest.mark.parametrize("target", DIFFERENTIAL_GATES, ids=[s.name for s in DIFFERENTIAL_GATES])
def test_artifact_gate_applies_only_in_core_mode(target):
    """同一条合法边：标准模式直接通过，core 模式必须被工件门禁拦住。"""
    source = _shared_source(target)
    assert source is not None
    standard_message, standard_state = attempt(source, target, core=False)
    assert standard_message is None, f"标准模式本应放行 {source.name}->{target.name}：{standard_message}"
    assert standard_state.stage == target

    core_message, core_state = attempt(source, target, core=True)
    assert core_message is not None and "工件" in core_message
    assert core_state.stage == source


def test_gate_is_declared_for_completion_inputs():
    assert set(sm.APPROVED_INPUTS[Stage.COMPLETED]) == {"requirements", "design", "handoff"}


# ---------------------------------------------------------------- 重试语义

def test_retry_only_restores_the_failed_stage():
    state = make_state(Stage.SOLUTION_GENERATION, core=False)
    sm.move(state, Stage.FAILED)
    assert state.failed_stage == Stage.SOLUTION_GENERATION
    sm.move(state, Stage.SOLUTION_GENERATION, retry=True)
    assert state.stage == Stage.SOLUTION_GENERATION


def test_retry_to_other_stage_is_rejected():
    state = make_state(Stage.SOLUTION_GENERATION, core=False)
    sm.move(state, Stage.FAILED)
    with pytest.raises(ValueError, match="重试只能恢复失败节点"):
        sm.move(state, Stage.DISCUSSION, retry=True)
    assert state.stage == Stage.FAILED


def test_without_retry_flag_failed_state_cannot_move_directly():
    state = make_state(Stage.SOLUTION_GENERATION, core=False)
    sm.move(state, Stage.FAILED)
    with pytest.raises(ValueError, match="不允许"):
        sm.move(state, Stage.SOLUTION_GENERATION)


def test_retry_flag_does_not_bypass_edge_check_outside_failed():
    state = make_state(Stage.INITIALIZED, core=False)
    with pytest.raises(ValueError, match="不允许"):
        sm.move(state, Stage.DISCUSSION, retry=True)
    assert state.stage == Stage.INITIALIZED


# ---------------------------------------------------------------- 结构不变量

def test_core_graph_keys_and_targets_are_valid():
    assert set(CORE) == set(NON_TERMINAL) | {Stage.COMPLETED}
    for src, dsts in CORE.items():
        assert src not in sm.TERMINAL or src == Stage.COMPLETED
        assert dsts <= set(ALL)
        assert src not in dsts, f"{src.name} 存在自环"


def test_stage_groups_partition_non_terminal_states():
    groups = sm.STAGE_GROUPS
    union = set().union(*groups.values())
    assert union == set(NON_TERMINAL) | {Stage.COMPLETED}
    names = list(groups)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            assert not (groups[a] & groups[b]), f"{a} 与 {b} 重叠"


def test_is_core_reads_configuration_mode():
    assert sm.is_core(make_state(Stage.INITIALIZED, core=True)) is True
    assert sm.is_core(make_state(Stage.INITIALIZED, core=False)) is False
