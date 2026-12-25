from hashlib import sha256

import pytest
from pydantic import ValidationError

from idea2req.config import ROOT, Settings, load_settings
from idea2req.core_human import actions, editable
from idea2req.reports import artifact_document, export
from idea2req.schemas import ArtifactRecord, FlowState, Stage
from idea2req.store import StateStore


def test_studio_budgets_match_defaults():
    configured = load_settings(ROOT / "config" / "settings.yaml").workflow
    defaults = Settings().workflow
    for field in ("max_stage_calls", "max_context_chars", "max_output_tokens", "max_agenda_tokens",
                  "max_review_revisions", "max_validation_revisions", "max_unchanged_rounds",
                  "max_issue_attempts", "max_auto_revisions", "max_human_reopens",
                  "max_design_revisions", "max_stalled_revisions", "max_idea_clarification_rounds"):
        assert getattr(configured, field) == getattr(defaults, field)


def test_v1_studio_snapshot_preserves_known_metadata():
    config = {"workflow": {"mode": "core", "max_output_tokens": 50000, "max_stage_calls": 90},
              "model": {"job_timeouts": {"core_review": 240}}}
    ref = dict(artifact_id="IDEA-001", kind="idea", version=1, files={}, baseline={},
               proposal_version=None, traceability=None)
    raw = dict(run_id="old", raw_idea="项目", mode="mock", configuration=config, libraries={},
               core_proposal_links_work=None, issue_review_batches={}, readonly=False, change={},
               artifacts=[dict(**ref, workflow_id="old", status="active", input_artifacts=[],
                               source_revision=1, digest="old")])
    state = FlowState.model_validate(raw)
    assert state.schema_version == 1 and state.project_kind == "new" and not state.document_ids
    assert FlowState.model_validate_json(state.model_dump_json()) == state
    assert state.artifacts[0].baseline == {}
    limits = Settings.for_run(state.configuration).workflow
    assert (limits.max_stage_calls, limits.max_output_tokens) == (90, 50000)
    assert state.configuration == config
    with pytest.raises(ValidationError):
        FlowState.model_validate(raw | {"unrecognized": True})
    with pytest.raises(ValidationError):
        Settings.model_validate({"workflow": config["workflow"]})


def test_file_backed_v1_export_uses_only_verified_local_history(tmp_path):
    store = StateStore(tmp_path / "workflows.sqlite3")
    content = "# 历史需求".encode()
    digest = sha256(content).hexdigest()
    item = ArtifactRecord(artifact_id="SRS-001", version=1, kind="requirements", workflow_id="old",
                          status="approved", source_revision=1, digest="old", input_artifacts=[],
                          files={"spec.md": digest}, traceability={})
    state = FlowState(run_id="old", mode="mock", stage=Stage.COMPLETED, raw_idea="想法", libraries={},
                      configuration={"workflow": {"mode": "core"}}, artifacts=[item],
                      change={"history": "untrusted"})
    directory = tmp_path / "workflows.sdd-history" / sha256(b"old").hexdigest()[:16]
    directory.mkdir(parents=True)
    path = directory / digest
    path.write_bytes(content)
    data, body = artifact_document(store, state, item)
    assert "历史需求" in body and editable("requirements", data) is None and not actions(state)
    export(state, tmp_path / "export", store)
    assert "历史需求" in (tmp_path / "export" / "requirements.md").read_text(encoding="utf-8")
    path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="摘要不一致"):
        artifact_document(store, state, item)
    assert item.files is not None
    item.files["spec.md"] = "../invalid"
    with pytest.raises(ValueError, match="摘要格式"):
        artifact_document(store, state, item)
