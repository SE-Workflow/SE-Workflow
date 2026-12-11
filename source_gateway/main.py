"""Deploy on the idea2req side with read-only access to its exports."""
import hmac
import json
import os
import re
from hashlib import sha256
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import Response

from .contract import read_approved_spec, read_design_handoff


def create_app(outputs: Path, token: str = "") -> FastAPI:
    root = outputs.resolve()

    def authenticate(authorization: str | None = Header(None)):
        if token and not hmac.compare_digest((authorization or "").encode(), f"Bearer {token}".encode()):
            raise HTTPException(401, "来源 API Token 无效。")

    app = FastAPI(title="idea2req 只读导出", dependencies=[Depends(authenticate)])

    def read(directory: Path, filename: str):
        file = directory / filename
        if file.is_symlink() or not file.is_file():
            raise HTTPException(404, "来源尚未导出此文件。")
        try:
            raw = file.read_bytes()
            return json.loads(raw), raw
        except (OSError, ValueError):
            raise HTTPException(503, "来源文件不可读，请检查导出状态。")

    def run(project_id: str):
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", project_id):
            raise HTTPException(404, "来源项目不存在。")
        directory = root / project_id
        if directory.is_symlink():
            raise HTTPException(404, "来源项目不存在。")
        record, _ = read(directory, "Run.json")
        if record.get("run_id") != project_id:
            raise HTTPException(409, "运行编号与导出目录不一致。")
        return directory, record

    def verified_export(directory, record, item):
        if record["mode"] != "model" or item["status"] != "frozen":
            raise HTTPException(409, "规格尚未正式审批冻结。")
        filename = f"RequirementsSpec-v{item['version']:03}.json"
        data, raw = read(directory, filename)
        try:
            spec = read_approved_spec(data, record["run_id"])
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        if (spec.version != item["version"] or spec.approval_id != item.get("approval_id")
                or spec.validation_digest != item.get("approval_digest")):
            raise HTTPException(409, "导出清单与规格文件的版本或审批记录不一致，请重新导出。")
        if spec.workflow_profile == "core":
            try:
                handoff_data, _ = read(directory, "handoff.json")
                handoff = read_design_handoff(handoff_data, spec)
                artifacts = {entry["artifact_id"]: entry for entry in record.get("artifacts", [])}
                design = artifacts.get(handoff.design_artifact_id, {})
                approval = design.get("approval_info") or {}
                if (record["stage"] != "COMPLETED" or design.get("status") != "approved"
                        or design.get("digest") != handoff.design_digest
                        or approval.get("decision_id") != handoff.design_approval_id
                        or artifacts.get(handoff.requirements_artifact_id, {}).get("status") != "approved"
                        or not any(entry["kind"] == "handoff" and entry["status"] == "approved"
                                   for entry in artifacts.values())):
                    raise ValueError("交接所依据的需求或设计版本已失效。")
                raw = (json.dumps(data | {"design_handoff": handoff.model_dump(mode="json")}, ensure_ascii=False) + "\n").encode("utf-8")
            except (HTTPException, ValueError) as exc:
                raise HTTPException(409, "请重新导出当前已批准的需求与设计版本。") from exc
        return filename, raw

    def eligible(directory, record, item):
        try:
            verified_export(directory, record, item)
        except HTTPException:
            return False
        return True

    @app.get("/api/integration/projects")
    def projects():
        if not root.is_dir():
            raise HTTPException(503, "请在来源服务配置 IDEA2REQ_OUTPUTS。")
        rows = []
        for directory in sorted(root.iterdir()):
            if directory.is_symlink() or not (directory / "Run.json").is_file():
                continue
            _, record = run(directory.name)
            name = ""
            if (directory / "IdeaBrief.json").is_file():
                brief, _ = read(directory, "IdeaBrief.json")
                titles = brief.get("fields", {}).get("title") or []
                name = titles[0].get("value", "") if titles else ""
            rows.append({"id": directory.name, "name": name or directory.name, "mode": record["mode"],
                         "stage": record["stage"], "version_count": len(record.get("specs", []))})
        return rows

    prefix = "/api/integration/projects/{project_id}/requirements"

    @app.get(prefix + "/versions")
    def list_versions(project_id: str):
        directory, record = run(project_id)
        return [{"version": str(item["version"]), "status": item["status"], "mode": record["mode"],
                 "approval_id": item.get("approval_id"), "eligible": eligible(directory, record, item)}
                for item in sorted(record.get("specs", []), key=lambda item: item["version"], reverse=True)]

    @app.get(prefix + "/{version}")
    def specification(project_id: str, version: str):
        directory, record = run(project_id)
        available = sorted(record.get("specs", []), key=lambda item: item["version"], reverse=True)
        if version == "latest-approved":
            for row in available:
                try:
                    filename, raw = verified_export(directory, record, row)
                    break
                except HTTPException:
                    continue
            else:
                raise HTTPException(409, "来源项目暂无已审批的真实需求规格。")
        else:
            row = next((s for s in available if str(s["version"]) == version), None)
            if not row:
                raise HTTPException(404, "来源项目没有该需求版本。")
            filename, raw = verified_export(directory, record, row)
        # Transmit the original bytes, preserving the file's exact SHA-256.
        return Response(raw, media_type="application/json", headers={
            "X-Source-Project": project_id, "X-Source-File": filename,
            "X-Content-SHA256": sha256(raw).hexdigest(), "Cache-Control": "no-store"})

    return app


app = create_app(Path(os.getenv("IDEA2REQ_OUTPUTS") or "outputs"), os.getenv("SOURCE_API_TOKEN", ""))
