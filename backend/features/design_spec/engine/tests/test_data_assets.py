import json

import pytest

from idea2req.artifacts import handoff_data, latest
from idea2req.config import Settings
from idea2req.inputs import import_document, load_input
from idea2req.reports import artifact_document, export
from idea2req.schemas import DesignHandoffV2WithData, Stage
from idea2req.store import StateStore
from idea2req.workflow import create_run
from test_core_workflow import advance, decide, reach

IDEA = (
    "名称：校园图书\n目标：管理图书并支持按书名和作者搜索\n用户：学生\n"
    "范围：查询和搜索图书\n验收：能按书名和作者找到图书"
)
BOOKS = "书名\t作者\n三体\t刘慈欣\n活着\t余华\n"


def config():
    cfg = Settings()
    cfg.workflow.mode = "core"
    cfg.workflow.spec_schema_version = 2
    cfg.model.retries = 0
    return cfg


def test_structured_text_is_detected_as_data_and_carried_to_handoff(tmp_path):
    store = StateStore(tmp_path / "test.db")
    document = import_document(tmp_path, "books.txt", BOOKS.encode())
    state = create_run(store, IDEA, "mock", config(), document_ids=[document.input_id])

    assert len(state.data_assets) == 1
    assert state.data_assets[0].input_id == document.input_id
    assert state.data_assets[0].origin == "user"

    state = reach(store, state)
    assert state.stage == Stage.COMPLETED
    assert state.data_needs and state.data_needs[0].name == "图书目录"
    assert state.data_needs[0].status == "provided"
    assert state.data_assets[0].need_id == state.data_needs[0].need_id
    assert state.document_cursor == 0 and not state.document_citations
    assert any("初始数据 图书目录" in row for row in state.specs[-1].data_requirements)
    idea = latest(state, "idea")
    assert idea is not None
    art, body = artifact_document(store, state, idea)
    assert art["data_needs"][0]["status"] == "provided"
    assert "## 运行数据需求" in body

    handoff = handoff_data(state)
    assert isinstance(handoff, DesignHandoffV2WithData)
    assert handoff.data_assets[0].input_id == document.input_id

    folder = tmp_path / "export"
    export(state, folder, store)
    assets = json.loads((folder / "DataAssets.json").read_text(encoding="utf-8"))
    assert assets[0]["name"] == "books.txt"
    assert "三体" in assets[0]["content"]
    assert (folder / "data_assets" / "DA-001-books.txt").exists()


@pytest.mark.parametrize("choice", ["skip", "generate", "provide"])
def test_data_choice_is_asked_once_and_resolved(tmp_path, choice):
    store = StateStore(tmp_path / "test.db")
    state = create_run(store, IDEA, "mock", config())
    state = advance(store, state)

    assert state.stage == Stage.WAITING_FOR_USER
    need = state.data_needs[0]
    assert need.status == "pending" and need.necessity == "required"
    assert state.brief is not None and not state.brief.questions

    item = {"need_id": need.need_id, "action": choice}
    selected = None
    if choice == "provide":
        selected = import_document(tmp_path, "books.txt", BOOKS.encode())
        item["input_id"] = selected.input_id
    decide(store, state, "clarify", "已选择数据来源", data_choices=[item])

    state = advance(store, state)
    assert state.stage != Stage.WAITING_FOR_USER
    assert state.data_needs[0].status == {
        "skip": "skipped", "generate": "generated", "provide": "provided",
    }[choice]
    asset = next((row for row in state.data_assets if row.need_id == need.need_id), None)
    if choice == "skip":
        assert asset is None
    elif choice == "generate":
        assert asset is not None and asset.origin == "generated"
        assert asset.rows == 5 and len(asset.sample) == 3
        ref, _ = load_input(tmp_path, asset.input_id)
        assert ref.source == "data"
        assert "三体" not in json.dumps(load_input(tmp_path, asset.input_id)[1], ensure_ascii=False)
    else:
        assert asset is not None and asset.origin == "user"
        assert selected is not None
        assert asset.input_id == selected.input_id
