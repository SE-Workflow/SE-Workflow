import pytest

from idea2req.config import Settings
from idea2req.human import actions
from idea2req.profile_router import discussion_policy, select_profile
from idea2req.store import StateStore
from idea2req.workflow import create_run
from test_core_workflow import SIMPLE, EditedMock, advance, decide, reach


@pytest.fixture
def setup_run(tmp_path):
    settings = Settings()
    settings.workflow.mode = "core"
    return StateStore(tmp_path / "profiles.db"), settings


@pytest.mark.parametrize("signal", ["登录", "退款", "隐私", "病历", "合规", "删除数据", "不可逆迁移",
                                    "生产部署", "外部集成", "信息安全", "OAuth", "external API"])
def test_risk_cannot_be_silently_downgraded(setup_run, signal):
    store, settings = setup_run
    state = create_run(store, signal, "mock", settings)
    select_profile(state, settings.workflow, "quick")
    assert state.profile == "rigorous" and state.profile_history[-1].risks
    assert discussion_policy(state, settings.workflow) == [4, 5]


def test_thresholds_documents_and_explicit_depth(setup_run):
    store, settings = setup_run
    limits = settings.workflow
    limits.quick_max_chars, limits.rigorous_min_chars = 5, 10
    for raw, expected in [("一" * 5, "quick"), ("一" * 6, "standard"), ("一" * 10, "rigorous"),
                          ("严格分析", "rigorous")]:
        assert create_run(store, raw, "mock", settings).profile == expected
    state = create_run(store, "笔记", "mock", settings)
    state.document_ids = ["a", "b"]
    select_profile(state, limits)
    assert state.profile == "rigorous"
    limits.project_kind = "existing"
    limits.profile = "quick"
    with pytest.raises(ValueError, match="基线分析"):
        create_run(store, "笔记", "mock", settings)


@pytest.mark.parametrize("override", [None, "quick"])
def test_model_upgrade_user_choice_and_approval_gate(setup_run, override):
    store, settings = setup_run
    settings.workflow.profile = override
    state = create_run(store, SIMPLE, "mock", settings)
    assert state.profile == "quick" and discussion_policy(state, settings.workflow) == [2, 3]

    def upgrade(task, reply):
        if task["job"] == "core_idea":
            return reply | {"suggested_profile": "rigorous"}
        return reply

    state = advance(store, state, EditedMock(upgrade))
    assert "approve-proposal" in actions(state), state.error
    saved = store.load(state.run_id)
    assert saved.profile == (override or "rigorous")
    assert [row.recommended for row in saved.profile_history] == ["quick", "rigorous"]
    assert saved.profile_history[-1].requested == override
    select_profile(saved, settings.workflow, "quick")
    assert saved.profile_history[-1].recommended == "rigorous"


def test_risk_in_clarification_upgrades_and_adds_semantic_check(setup_run):
    store, settings = setup_run
    state = advance(store, create_run(store, "名称：借还", "mock", settings))
    assert state.profile == "quick" and "clarify" in actions(state)
    decide(store, state, "clarify", SIMPLE + "\n约束：登录后使用")
    jobs = []

    def record(task, reply):
        jobs.append(task["job"])
        return reply

    state = reach(store, state, client=EditedMock(record))
    assert state.profile == "rigorous" and "core_srs_check" in jobs
    assert any(row.topic == "risks" for row in state.meeting.agenda)
    assert state.profile_history[-1].risks == ["身份与权限"]
