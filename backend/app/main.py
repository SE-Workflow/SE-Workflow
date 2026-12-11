from contextlib import asynccontextmanager
from uuid import NAMESPACE_URL, uuid5

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from sqlalchemy.exc import IntegrityError

from .database import Store
from .integrations.source import RequirementSourceClient, safe_endpoint, validated_snapshot
from .models import (ConnectionInput, EditRequest, GenerateRequest, Model, PublishRequest,
                     ReviewRequest, SourceRequest, Text)
from .services.llm import Planner
from .settings import Settings


class TestRequest(Model):
    connection_id: Text


def create_app(settings=None, source_transport=None, model_transport=None):
    cfg = settings or Settings()

    @asynccontextmanager
    async def lifespan(app):
        store = Store(cfg)
        app.state.store = store
        if cfg.source_url:
            config = ConnectionInput(base_url=cfg.source_url)
            safe_endpoint(config, cfg)
            store.connect(config, uuid5(NAMESPACE_URL, "env:" + cfg.source_url).hex)
        try:
            yield
        finally:
            store.engine.dispose()

    app = FastAPI(title="Task Decomposition System", version="1.0.0", lifespan=lifespan)
    planner = Planner(cfg, model_transport)

    @app.exception_handler(RequestValidationError)
    async def malformed(request, exc):
        # Validation responses must never echo a write-only integration token.
        fields = [".".join(map(str, e["loc"][1:])) + " " + e["msg"] for e in exc.errors()]
        return JSONResponse({"detail": "请求字段无效：" + "；".join(fields)}, status_code=422)

    def store() -> Store:
        return app.state.store

    def client(key):
        config = store().credentials(key)
        if key == uuid5(NAMESPACE_URL, "env:" + cfg.source_url).hex and config.base_url == cfg.source_url:
            config.token = cfg.source_token
        return RequirementSourceClient(config, cfg, source_transport)

    prefix = "/api/integrations/requirements"
    base = "/api/task-plans"

    @app.get("/api/health")
    def health():
        return {"status": "ok", "model_configured": cfg.model_ready}

    @app.post(prefix + "/connect", status_code=201)
    def connect(body: ConnectionInput):
        safe_endpoint(body, cfg)
        return store().connect(body)

    @app.get(prefix + "/connections")
    def connection_list():
        rows = store().configured()
        for row in rows:
            if cfg.source_url and row["id"] == uuid5(NAMESPACE_URL, "env:" + cfg.source_url).hex:
                row["has_token"] = bool(cfg.source_token)
        return rows

    def read_projects(key):
        remote = client(key)
        try:
            rows = remote.projects()
        except HTTPException:
            store().tested(key, "failed")
            raise
        store().tested(key, "connected")
        return rows

    @app.post(prefix + "/test")
    def test_connection(body: TestRequest):
        return {"connected": True, "project_count": len(read_projects(body.connection_id))}

    @app.get(prefix + "/projects")
    def projects(connection_id: str):
        return read_projects(connection_id)

    @app.get(prefix + "/{project_id}/versions")
    def versions(project_id: str, connection_id: str):
        return client(connection_id).versions(project_id)

    @app.post(prefix + "/sync")
    def sync(body: SourceRequest):
        spec, digest, raw = client(body.connection_id).fetch(body.project_id, body.version, body.design_version)
        return store().sync(body.connection_id, spec, digest, raw)

    @app.get("/api/snapshots")
    def snapshots():
        return store().snapshot_list()

    @app.get("/api/snapshots/{key}")
    def snapshot(key: str):
        row = store().snapshot(key)
        return {**row["catalog"], "synced_at": row["synced_at"], "source": row["spec"]}

    @app.get("/api/snapshots/{key}/file")
    def original(key: str):
        row = store().snapshot(key)
        return Response(row["original"], media_type="application/json", headers={
            "Content-Disposition": 'attachment; filename="RequirementsSpec.json"'})

    @app.post(base + "/generate", status_code=201)
    def generate(body: GenerateRequest):
        snapshot = store().snapshot(body.snapshot_id)
        with store().engine.connect() as db:
            if saved := store().replay(db, body.request_id, body.snapshot_id):
                return saved
        spec = validated_snapshot(snapshot, store().credentials(snapshot["connection_id"]).field_map)
        handoff = spec.context.get("design_handoff")
        if handoff:
            _, digest, _ = client(snapshot["connection_id"]).fetch(spec.project_id, spec.version, handoff["design_version"])
            if digest != snapshot["hash"]:
                raise HTTPException(409, "上游设计或需求已更新，请重新同步已审批版本。")
        content = planner.generate(spec)
        try:
            return store().create_plan(snapshot, content, body.reason, body.request_id)
        except IntegrityError:
            if body.request_id:
                with store().engine.connect() as db:
                    if saved := store().replay(db, body.request_id, body.snapshot_id):
                        return saved
            raise

    @app.get(base)
    def catalog(project_id: str | None = None):
        return store().catalog(project_id)

    @app.get(base + "/{key}")
    def plan(key: str):
        return store().plan(key)

    @app.get(base + "/{key}/tasks")
    def tasks(key: str):
        return plan(key)["tasks"]

    @app.get(base + "/{key}/dependencies")
    def dependencies(key: str):
        return plan(key)["dependencies"]

    @app.get(base + "/{key}/traceability")
    def traceability(key: str, requirement_id: str | None = None):
        rows = plan(key)["traceability_matrix"]
        return [r for r in rows if not requirement_id or r["requirement_id"] == requirement_id]

    @app.put(base + "/{key}", status_code=201)
    def edit(key: str, body: EditRequest):
        original = plan(key)
        return store().create_plan(store().snapshot(original["snapshot_id"]), body.content,
            f"由 V{original['plan_version']} 派生：{body.reason}", base=(key, body.revision))

    @app.post(base + "/{key}/review")
    def review(key: str, body: ReviewRequest):
        return store().transition(key, body, "reviewed" if body.decision == "approve" else "changes_requested")

    @app.post(base + "/{key}/publish")
    def publish(key: str, body: PublishRequest):
        return store().transition(key, body, "published")

    @app.post(base + "/{key}/documents/generate")
    def regenerate_document(key: str):
        with store().engine.begin() as db:
            current = store().plan(key)
            store().add_document(db, current)
        return {"plan_id": key, "revision": current["revision"]}

    @app.get(base + "/{key}/documents")
    def docs(key: str):
        return store().document_list(key)

    @app.get(base + "/{key}/documents/preview", response_class=PlainTextResponse)
    def preview(key: str, revision: int | None = Query(None, ge=1)):
        return PlainTextResponse(store().document(key, revision), media_type="text/markdown")

    @app.get(base + "/{key}/documents/download")
    def download(key: str, revision: int | None = Query(None, ge=1)):
        return Response(store().document(key, revision), media_type="text/markdown",
                        headers={"Content-Disposition": 'attachment; filename="TaskPlan.md"'})

    return app


app = create_app()
