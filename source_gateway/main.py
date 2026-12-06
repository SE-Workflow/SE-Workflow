"""Deploy on the idea2req side with read-only access to its exports."""
import hmac
import json
import os
import re
from hashlib import sha256
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import Response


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

    def versions(record):
        return sorted(({"version": str(item["version"]), "status": item["status"],
                        "approval_id": item.get("approval_id"), "mode": record["mode"],
                        "eligible": record["mode"] == "model" and item["status"] == "frozen"
                                    and bool(item.get("approval_id"))}
                       for item in record.get("specs", [])), key=lambda item: int(item["version"]), reverse=True)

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
        return versions(run(project_id)[1])

    @app.get(prefix + "/{version}")
    def specification(project_id: str, version: str):
        directory, record = run(project_id)
        available = versions(record)
        if version == "latest-approved":
            row = next((s for s in available if s["eligible"]), None)
            if not row:
                raise HTTPException(409, "来源项目暂无已审批的真实需求规格。")
        else:
            row = next((s for s in available if s["version"] == version), None)
            if not row:
                raise HTTPException(404, "来源项目没有该需求版本。")
        if not row["eligible"]:
            raise HTTPException(409, "规格须来自真实运行，且已冻结并具有审批编号。")
        filename = f"RequirementsSpec-v{int(row['version']):03}.json"
        spec, raw = read(directory, filename)
        if (spec.get("status") != "frozen" or spec.get("approval_id") != row["approval_id"]
                or str(spec.get("version")) != row["version"] or spec.get("run_mode") != "model"):
            raise HTTPException(409, "导出清单与规格文件的版本或审批记录不一致，请重新导出。")
        # Transmit the original bytes, preserving the file's exact SHA-256.
        return Response(raw, media_type="application/json", headers={
            "X-Source-Project": project_id, "X-Source-File": filename,
            "X-Content-SHA256": sha256(raw).hexdigest(), "Cache-Control": "no-store"})

    return app


app = create_app(Path(os.getenv("IDEA2REQ_OUTPUTS") or "outputs"), os.getenv("SOURCE_API_TOKEN", ""))
