import os
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import NAMESPACE_URL, uuid4, uuid5

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException
from sqlalchemy import (JSON, Column, ForeignKey, Integer, MetaData, String, Table, Text,
                        UniqueConstraint, create_engine, event, select, update)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .documents.markdown import render
from .models import ConnectionInput, Specification
from .services.analysis import analyze

meta = MetaData()
connections = Table("source_connections", meta, Column("id", String(40), primary_key=True),
    Column("config", JSON, nullable=False), Column("token", Text, nullable=False),
    Column("tested_at", String), Column("test_status", String, nullable=False))
projects = Table("projects", meta, Column("id", String(40), primary_key=True),
    Column("next_version", Integer, nullable=False), Column("current_snapshot", String(40)))
snapshots = Table("requirement_snapshots", meta, Column("id", String(40), primary_key=True),
    Column("project_id", ForeignKey("projects.id"), nullable=False), Column("connection_id", ForeignKey("source_connections.id"), nullable=False),
    Column("hash", String(64), nullable=False), Column("first_synced_at", String, nullable=False),
    Column("synced_at", String, nullable=False), Column("catalog", JSON, nullable=False),
    Column("spec", JSON, nullable=False), Column("original", Text, nullable=False))
plans = Table("task_plans", meta, Column("id", String(40), primary_key=True),
    Column("project_id", ForeignKey("projects.id"), nullable=False), Column("snapshot_id", ForeignKey("requirement_snapshots.id"), nullable=False),
    Column("version", Integer, nullable=False), Column("revision", Integer, nullable=False), Column("catalog", JSON, nullable=False),
    Column("request_id", String(140), unique=True), Column("payload", JSON, nullable=False),
    UniqueConstraint("project_id", "version"))
documents = Table("plan_documents", meta, Column("plan_id", ForeignKey("task_plans.id"), primary_key=True),
    Column("revision", Integer, primary_key=True), Column("at", String, nullable=False),
    Column("status", String, nullable=False), Column("markdown", Text, nullable=False))


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def one(db, table, key):
    row = db.execute(select(table).where(table.c.id == key)).mappings().first()
    if row is None:
        raise HTTPException(404, "记录不存在。")
    return row


def make_cipher(settings):
    if settings.encryption_key:
        return Fernet(settings.encryption_key)
    path = settings.storage / "connection.key"
    if not path.exists():
        with NamedTemporaryFile(dir=settings.storage, delete=False) as f:
            temp = Path(f.name)
            f.write(Fernet.generate_key())
        try:
            os.link(temp, path)
        except FileExistsError:
            pass
        finally:
            temp.unlink()
    return Fernet(path.read_bytes())


class Store:
    def __init__(self, settings):
        settings.storage.mkdir(parents=True, exist_ok=True)
        self.cipher = make_cipher(settings)
        self.engine = create_engine(settings.database_url, pool_pre_ping=True)
        if self.engine.dialect.name == "sqlite":
            @event.listens_for(self.engine, "connect")
            def pragmas(conn, record):
                conn.execute("PRAGMA foreign_keys=ON")
                conn.execute("PRAGMA busy_timeout=15000")
        meta.create_all(self.engine)
        self.insert = pg_insert if self.engine.dialect.name == "postgresql" else sqlite_insert

    def connection_public(self, row):
        return {**row["config"], "id": row["id"], "has_token": bool(row["token"]),
                "tested_at": row["tested_at"], "test_status": row["test_status"]}

    def connect(self, config: ConnectionInput, key=None):
        key = key or uuid4().hex
        secret = self.cipher.encrypt(config.token.encode()).decode() if config.token else ""
        with self.engine.begin() as db:
            stmt = self.insert(connections).values(id=key, config=config.model_dump(exclude={"token"}), token=secret,
                                                    test_status="untested")
            db.execute(stmt.on_conflict_do_nothing(index_elements=["id"]))
            return self.connection_public(one(db, connections, key))

    def configured(self):
        with self.engine.connect() as db:
            return [self.connection_public(r) for r in db.execute(select(connections)).mappings()]

    def credentials(self, key):
        with self.engine.connect() as db:
            row = one(db, connections, key)
            try:
                token = self.cipher.decrypt(row["token"].encode()).decode() if row["token"] else ""
            except InvalidToken:
                raise HTTPException(503, "连接密钥与数据库不匹配，请恢复此工作区的连接密钥。")
            return ConnectionInput(**row["config"], token=token)

    def tested(self, key, status):
        with self.engine.begin() as db:
            db.execute(update(connections).where(connections.c.id == key).values(tested_at=now(), test_status=status))

    def sync(self, connection_id, source, digest, original):
        project_id = uuid5(NAMESPACE_URL, f"{connection_id}/{source.project_id}").hex
        key = uuid5(NAMESPACE_URL, f"{project_id}/{source.version or ''}/{digest}").hex
        stamp = now()
        fields = dict(id=key, project_id=project_id, connection_id=connection_id, source_project_id=source.project_id,
            project_name=source.project_name, filename=source.filename, version=source.version, status=source.status,
            approval_id=source.approval_id, summary=source.summary, hash=digest, requirement_count=len(source.requirements))
        with self.engine.begin() as db:
            db.execute(self.insert(projects).values(id=project_id, next_version=0).on_conflict_do_nothing(index_elements=["id"]))
            # Write first to serialize pointer updates on both SQLite and PostgreSQL.
            db.execute(update(projects).where(projects.c.id == project_id).values(next_version=projects.c.next_version))
            previous = one(db, projects, project_id)["current_snapshot"]
            stmt = self.insert(snapshots).values(id=key, project_id=project_id, connection_id=connection_id,
                hash=digest, synced_at=stamp, first_synced_at=stamp, catalog=fields, original=original, spec=source.model_dump())
            db.execute(stmt.on_conflict_do_update(index_elements=["id"], set_={"synced_at": stamp}))
            db.execute(update(projects).where(projects.c.id == project_id).values(current_snapshot=key))
            return {**fields, "synced_at": stamp, "change": "first" if not previous else "unchanged" if previous == key else "changed"}

    def snapshot_list(self):
        with self.engine.connect() as db:
            rows = db.execute(select(snapshots.c.catalog, snapshots.c.synced_at).order_by(snapshots.c.synced_at.desc()))
            return [{**catalog, "synced_at": stamp} for catalog, stamp in rows]

    def snapshot(self, key):
        with self.engine.connect() as db:
            return dict(one(db, snapshots, key))

    def catalog(self, project_id=None):
        query = select(plans.c.catalog).order_by(plans.c.version.desc())
        if project_id:
            query = query.where(plans.c.project_id == project_id)
        with self.engine.connect() as db:
            return sorted(db.execute(query).scalars(), key=lambda p: p["created_at"], reverse=True)

    def plan(self, key):
        with self.engine.connect() as db:
            return one(db, plans, key)["payload"]

    def replay(self, db, request_id, snapshot_id):
        if request_id:
            row = db.execute(select(plans.c.snapshot_id, plans.c.payload).where(plans.c.request_id == request_id)).first()
            if row:
                if row.snapshot_id != snapshot_id:
                    raise HTTPException(409, "生成请求编号已用于其他需求快照。")
                return row.payload

    @staticmethod
    def summary(plan):
        return {k: plan[k] for k in ("plan_id", "project_id", "snapshot_id", "plan_version", "revision", "status",
                "source_requirement_version", "source_requirement_hash", "created_at", "updated_at", "reason")} | {
                "project_name": plan["source"]["project_name"], "task_count": len(plan["tasks"])}

    def add_document(self, db, plan):
        db.execute(self.insert(documents).values(plan_id=plan["plan_id"], revision=plan["revision"],
            at=plan["updated_at"], status=plan["status"], markdown=render(plan)).on_conflict_do_nothing())

    def create_plan(self, snapshot, content, reason, request_id=None, base=None):
        source = Specification.model_validate(snapshot["spec"])
        derived = analyze(content, source)
        project_id = snapshot["project_id"]
        with self.engine.begin() as db:
            # Acquiring this project row first serializes version allocation and copy-on-edit.
            db.execute(update(projects).where(projects.c.id == project_id).values(next_version=projects.c.next_version))
            if saved := self.replay(db, request_id, snapshot["id"]):
                return saved
            if base:
                row = one(db, plans, base[0])
                if row["revision"] != base[1]:
                    raise HTTPException(409, "所编辑的计划已变更，请刷新。")
            n = db.execute(update(projects).where(projects.c.id == project_id)
                           .values(next_version=projects.c.next_version + 1).returning(projects.c.next_version)).scalar_one()
            history = [{"version": c["plan_version"], "source_version": c["source_requirement_version"],
                        "created_at": c["created_at"], "reason": c["reason"], "status": c["status"]}
                       for c in db.execute(select(plans.c.catalog).where(plans.c.project_id == project_id)
                                           .order_by(plans.c.version)).scalars()]
            stamp = now()
            history.append(dict(version=n, source_version=source.version, created_at=stamp, reason=reason, status="draft"))
            plan = {**content.model_dump(), **derived, "plan_id": uuid4().hex, "project_id": project_id,
                    "source_project_id": source.project_id, "source_requirement_id": source.document_id,
                    "source_requirement_version": source.version, "source_requirement_hash": snapshot["hash"],
                    "snapshot_id": snapshot["id"], "source": source.model_dump(), "plan_version": n, "revision": 1,
                    "connection_name": one(db, connections, snapshot["connection_id"])["config"]["name"],
                    "created_at": stamp, "updated_at": stamp, "status": "draft", "reason": reason, "history": history,
                    "events": [dict(actor="计划编辑" if base else "AI 分解引擎", at=stamp, status="draft", note=reason)]}
            db.execute(plans.insert().values(id=plan["plan_id"], snapshot_id=snapshot["id"], project_id=project_id,
                version=n, revision=1, request_id=request_id, catalog=self.summary(plan), payload=plan))
            self.add_document(db, plan)
            return plan

    def transition(self, key, request, target):
        with self.engine.begin() as db:
            plan = one(db, plans, key)["payload"]
            if request.revision != plan["revision"]:
                raise HTTPException(409, "计划已变更，请刷新后操作。")
            allowed = {"reviewed": {"draft"}, "changes_requested": {"draft"}, "published": {"reviewed"}}
            if plan["status"] not in allowed[target]:
                raise HTTPException(409, "当前状态不支持此操作。")
            if target != "changes_requested" and not plan["validation_result"]["passed"]:
                raise HTTPException(409, "质量校验未通过，请修正后生成新版本。")
            stamp = now()
            plan.update(status=target, revision=request.revision + 1, updated_at=stamp)
            plan["history"][-1]["status"] = target
            plan["events"].append(dict(actor=request.actor, at=stamp, status=target, note=request.note))
            updated = db.execute(update(plans).where(plans.c.id == key, plans.c.revision == request.revision).values(
                revision=plan["revision"], payload=plan, catalog=self.summary(plan)))
            if updated.rowcount != 1:
                raise HTTPException(409, "另一操作已变更此版本。")
            self.add_document(db, plan)
            return plan

    def document_list(self, key):
        with self.engine.connect() as db:
            one(db, plans, key)
            query = select(documents.c.revision, documents.c.at, documents.c.status).where(
                documents.c.plan_id == key).order_by(documents.c.revision.desc())
            return [dict(r) for r in db.execute(query).mappings()]

    def document(self, key, revision=None):
        with self.engine.connect() as db:
            query = select(documents.c.markdown).where(documents.c.plan_id == key)
            if revision is not None:
                query = query.where(documents.c.revision == revision)
            doc = db.execute(query.order_by(documents.c.revision.desc()).limit(1)).scalar_one_or_none()
            if doc is None:
                raise HTTPException(404, "文档版本不存在。")
            return doc
