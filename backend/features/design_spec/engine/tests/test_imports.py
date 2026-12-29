import io
import json
import stat
from typing import Literal
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from idea2req.artifacts import handoff_data
from idea2req.config import Settings
from idea2req.inputs import MB, import_document, load_input
from idea2req.input_analysis import check_fact, evidence
from idea2req.project_inputs import import_zip, inventory
from idea2req.reports import export
from idea2req.schemas import DesignHandoffV2, IdeaFact, IncrementalHandoff, Stage
from idea2req.store import StateStore
from idea2req.workflow import create_run
from test_core_workflow import SIMPLE, EditedMock, advance, reach


def archive(files):
    out = io.BytesIO()
    with ZipFile(out, "w", compression=ZIP_DEFLATED) as z:
        for path, content in files.items():
            z.writestr(path, content)
    return out.getvalue()


def config(version: Literal[1, 2] = 1):
    cfg = Settings()
    cfg.workflow.mode = "core"
    cfg.workflow.spec_schema_version = version
    cfg.model.retries = 0
    return cfg


@pytest.mark.parametrize("name,data", [("x.pdf", b"invalid"), ("empty.txt", b" \n"),
                                         ("x.docx", b"x"), ("x.txt", b"x"*(4*MB + 1)),
                                         ("test.md", b"api_key=never-print-this")])
def test_invalid_documents(tmp_path, name, data):
    with pytest.raises(ValueError) as failure:
        import_document(tmp_path, name, data)
    assert "never-print" not in str(failure.value)


def test_docx_pdf_and_hash(tmp_path):
    xml = ('<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           '<w:body><w:p><w:r><w:t>目标：课程管理</w:t></w:r></w:p></w:body></w:document>')
    doc = import_document(tmp_path, "a.docx", archive({"word/document.xml": xml}))
    assert load_input(tmp_path, doc.input_id)[1][0]["text"] == "目标：课程管理"
    writer = PdfWriter()
    page = writer.add_blank_page(width=200, height=200)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 10 Tf 20 80 Td (Inventory) Tj ET")
    page[NameObject("/Contents")] = stream
    out = io.BytesIO()
    writer.write(out)
    pdf = import_document(tmp_path, "b.pdf", out.getvalue())
    assert load_input(tmp_path, pdf.input_id)[1] == [{"location": "第 1 页", "text": "Inventory"}]
    writer.encrypt("test-only")
    out = io.BytesIO()
    writer.write(out)
    with pytest.raises(ValueError, match="加密"):
        import_document(tmp_path, "b.pdf", out.getvalue())
    (tmp_path / "inputs" / (doc.input_id + ".json")).write_bytes(b"{}")
    with pytest.raises(ValueError, match="指纹"):
        load_input(tmp_path, doc.input_id)


@pytest.mark.parametrize("name", ["../a.py", "/a.py", "folder/../a.py", "C:/test.ts", "a\\..\\x.py"])
def test_zip_paths(tmp_path, name):
    with pytest.raises(ValueError):
        import_zip(tmp_path, "test.zip", archive({name: "text"}))


def test_zip_limits(tmp_path):
    link = ZipInfo("a.py")
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    with pytest.raises(ValueError, match="链接"):
        import_zip(tmp_path, "test.zip", archive({link: "target"}))
    with pytest.raises(ValueError, match="压缩比"):
        import_zip(tmp_path, "test.zip", archive({"a.py": b"x" * (2*MB)}))


def test_batched_inventory_skips_secrets_and_does_not_execute(tmp_path):
    def forbidden():
        pytest.fail("excluded file was read")
    entries = [(p, forbidden) for p in [".git/HEAD", ".env", "secret.py", "node_modules/x.js", "key.pem"]]
    entries += [(f"src/{i}.py", lambda: b"raise SystemExit(1)") for i in range(241)]
    ref = inventory(tmp_path, "example", "directory", entries)
    assert ref.count == 241 and ref.batches == 3 and ref.skipped == 5
    assert "SystemExit" not in json.dumps(load_input(tmp_path, ref.input_id)[1])


def test_large_project_and_documents_keep_raw_inputs_out_of_later_calls(tmp_path):
    store = StateStore(tmp_path / "test.db")
    entries = [(f"src/module_{n}.py", lambda: b"print('internal project body')") for n in range(130)]
    project = inventory(tmp_path, "large", "directory", entries)
    first = import_document(tmp_path, "brief.txt", SIMPLE.encode())
    second = import_document(tmp_path, "more.md", ("ignored content " * 600).encode())
    state = create_run(store, "物品", "mock", config(), project_id=project.input_id,
                       document_ids=[first.input_id, second.input_id])
    assert state.profile == "rigorous" and len(state.profile_history[0].reasons) >= 3
    batches = []

    def verify(task, reply):
        payload = json.dumps(task)
        assert "internal project body" not in payload and "module_99.py" not in payload
        if task["job"] == "core_document":
            batches.append(task["data"]["untrusted_text"])
        else:
            assert "ignored content" not in payload
        if task["job"] == "core_proposal":
            assert task["data"]["existing_project"]["status"] == "assessed"
        return reply

    state = advance(store, state, EditedMock(verify))
    assert state.stage == Stage.PROPOSAL_APPROVAL, state.error
    assert len(batches) == first.count + second.count and max(map(len, batches)) <= 4000


def test_project_fingerprint_and_exclusion(tmp_path):
    payload = archive({"src/orders.py": "@app.post('/orders')", "src/main.py": "api_key='unsafe-value'",
                       ".git/HEAD": "ignored", "dist/app.js": "ignore", "src/.env": "ignored"})
    ref = import_zip(tmp_path, "system.zip", payload)
    assert ref.count == 1 and ref.skipped == 4
    assert "unsafe-value" not in (tmp_path / "inputs" / (ref.input_id + ".json")).read_text(encoding="utf-8")
    assert import_zip(tmp_path, "same.zip", payload).sha256 == ref.sha256
    (tmp_path / "inputs" / (ref.input_id + ".json")).write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="指纹"):
        create_run(StateStore(tmp_path / "test.db"), SIMPLE, "mock", config(), project_id=ref.input_id)


@pytest.mark.parametrize("version", [1, 2])
def test_document_project_workflow(tmp_path, version: Literal[1, 2]):
    store = StateStore(tmp_path / "test.db")
    doc = import_document(tmp_path, "a.md", ("# 变更\n" + SIMPLE).encode())
    project = import_zip(tmp_path, "app.zip", archive({
        "app/loan.py": "from models import Loan\n@app.get('/loan')\ndef read(): pass",
        "app/models.py": "class Loan: pass",
        "tests/test_loan.py": "from loan import read",
        "app/keys.py": "password=not-logged",
    }))
    state = create_run(store, "优化借还", "mock", config(version), project_id=project.input_id,
                       document_ids=[doc.input_id])
    assert state.project_kind == "existing" and state.profile == "standard"
    assert "not-logged" not in state.model_dump_json()
    state = reach(store, state)
    assert len(evidence(state)) == 5 and state.document_cursor == 1
    assert all("变更" in item["location"] for item in evidence(state))
    result = handoff_data(store.load(state.run_id))
    assert isinstance(result, (IncrementalHandoff, DesignHandoffV2))
    assert result.project_impact.status == "assessed"
    assert all(label in result.design_content for label in ["app/loan.py", "/loan", "Loan", "test_loan.py", "增量设计"])
    folder = tmp_path / "export"
    export(state, folder, store)
    assert len(json.loads((folder / "ProjectInventory.json").read_text(encoding="utf-8"))) == 3
    assert (folder / "DocumentSources.json").exists()
    assert len(state.specs[-1].document_sources) == 5
    assert doc.sha256 in (folder / "requirements.md").read_text(encoding="utf-8")


def test_extraction_rejects_invented_source_and_resumes(tmp_path):
    store = StateStore(tmp_path / "test.db")
    doc = import_document(tmp_path, "a.md", ("# A\n" + SIMPLE + "\n# B\n备注").encode())
    state = create_run(store, "借还", "mock", config(), document_ids=[doc.input_id])
    def fake(task, reply):
        if task["job"] == "core_document" and task["data"]["part"] == 2:
            return {"fields": {"scope": [{"value": "不存在", "quote": "不存在"}]}}
        return reply
    state = advance(store, state, EditedMock(fake))
    assert state.stage == Stage.FAILED and state.document_cursor == 1
    assert "文档摘录" in (state.error or "")
    from idea2req.workflow import retry_failed
    retry_failed(store, state)
    calls = []
    def record(task, reply):
        if task["job"] == "core_document":
            calls.append(task["data"]["part"])
        return reply
    state = advance(store, state, EditedMock(record))
    assert calls == [2] and state.document_cursor == 2 and state.stage == Stage.PROPOSAL_APPROVAL


def test_document_citation_ignores_markdown_presentation_and_rejects_wrong_words():
    text = "1. **统一资源台账**：集中管理实验室设备。"
    fact = IdeaFact(
        value="统一资源台账：集中管理实验室设备。",
        quote="1. **统一资源台账**：集中管理实验室设备。",
    )

    check_fact(fact, text)
    assert fact.value == fact.quote
    with pytest.raises(ValueError, match="文档摘录"):
        check_fact(
            IdeaFact(
                value="统一资源管理：集中管理实验室设备。",
                quote="1. **统一资源台账**：集中管理实验室设备。",
            ),
            text,
        )


def test_markdown_document_extraction_aligns_value_and_continues(tmp_path):
    store = StateStore(tmp_path / "test.db")
    source = (
        "1. **统一资源台账**：集中管理实验室、设备、设备分类、开放时段、安全培训要求和设备状态。\n"
        "2. **先准入、后预约、再使用**：未通过前置条件不能直接使用设备。"
    )
    doc = import_document(tmp_path, "goals.md", source.encode("utf-8"))
    state = create_run(store, "借还", "mock", config(), document_ids=[doc.input_id])
    parts = []
    quote = "1. **统一资源台账**：集中管理实验室、设备、设备分类、开放时段、安全培训要求和设备状态。"

    def fake(task, reply):
        if task["job"] == "core_document":
            parts.append(task["data"]["part"])
            return {
                "fields": {
                    "goals": [
                        {
                            "value": "统一资源台账：集中管理实验室、设备、设备分类、开放时段、安全培训要求和设备状态。",
                            "quote": quote,
                        }
                    ]
                }
            }
        return reply

    state = advance(store, state, EditedMock(fake))
    assert parts == [1]
    assert state.stage != Stage.FAILED
    assert state.document_cursor == 1
    citation = state.document_citations[0]
    assert citation.fact.value == citation.fact.quote == quote
    assert citation.fact.quote in source
