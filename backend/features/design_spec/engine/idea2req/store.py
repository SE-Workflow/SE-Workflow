import json
import sqlite3
import os
from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path
from typing import Any

from .schemas import FlowState, utc_now


class ConcurrentUpdate(RuntimeError):
    pass


class StateStore:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS runs (
                    run_id TEXT PRIMARY KEY, revision INTEGER NOT NULL, stage TEXT NOT NULL,
                    at TEXT NOT NULL, state TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS snapshots (
                    run_id TEXT NOT NULL REFERENCES runs(run_id), revision INTEGER NOT NULL,
                    stage TEXT NOT NULL, at TEXT NOT NULL, state TEXT NOT NULL,
                    kind TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY (run_id, revision)
                );
            """)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return db

    def create(self, state: FlowState) -> None:
        at, payload = utc_now().isoformat(), state.model_dump_json()
        with closing(self._connect()) as db, db:
            db.execute("INSERT INTO runs VALUES (?, ?, ?, ?, ?)",
                       (state.run_id, 0, state.stage, at, payload))
            db.execute("INSERT INTO snapshots VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (state.run_id, 0, state.stage, at, payload, "created",
                        state.profile_history[0].model_dump_json() if state.profile_history else "{}"))

    def save(self, state: FlowState, kind: str, data: dict[str, Any] | None = None) -> None:
        revision = state.revision + 1
        at = utc_now().isoformat()
        payload = state.model_copy(update={"revision": revision}).model_dump_json()
        with closing(self._connect()) as db, db:
            update = db.execute(
                "UPDATE runs SET revision=?, stage=?, at=?, state=? WHERE run_id=? AND revision=?",
                (revision, state.stage, at, payload, state.run_id, state.revision),
            )
            if update.rowcount != 1:
                raise ConcurrentUpdate("流程已在另一进程更新，请重新读取当前状态")
            db.execute("INSERT INTO snapshots VALUES (?, ?, ?, ?, ?, ?, ?)", (
                state.run_id, revision, state.stage, at, payload, kind,
                json.dumps(data if data is not None else {}, ensure_ascii=False),
            ))
        state.revision = revision

    def load(self, run_id: str, revision: int | None = None) -> FlowState:
        with closing(self._connect()) as db:
            if revision is None:
                row = db.execute("SELECT state FROM runs WHERE run_id=?", (run_id,)).fetchone()
            else:
                row = db.execute(
                    "SELECT state FROM snapshots WHERE run_id=? AND revision=?", (run_id, revision)
                ).fetchone()
        if row is None:
            raise LookupError(f"找不到流程或快照 {run_id}" + ("" if revision is None else f" / {revision}"))
        return FlowState.model_validate_json(row["state"])

    @contextmanager
    def claim(self, run_id: str):
        """Hold a per-run file lock for a worker segment. The OS releases it on exit."""
        directory = self.path.with_suffix(self.path.suffix + ".workers")
        directory.mkdir(exist_ok=True)
        lock_path = directory / sha256(run_id.encode("utf-8")).hexdigest()
        with lock_path.open("a+b") as lock:
            try:
                if os.name == "nt":
                    import msvcrt

                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise ConcurrentUpdate("此流程已有执行中的工作进程") from exc
            yield

    def runs(self) -> list[dict]:
        with closing(self._connect()) as db:
            return [dict(row) for row in db.execute(
                "SELECT run_id, revision, stage, at FROM runs ORDER BY at DESC"
            )]

    def events(self, run_id: str, kind: str | None = None) -> list[dict]:
        sql = "SELECT revision, stage, at, kind, data FROM snapshots WHERE run_id=?"
        args = (run_id,)
        if kind is not None:
            sql += " AND kind=?"
            args += (kind,)
        with closing(self._connect()) as db:
            return [dict(row) | {"data": json.loads(row["data"])}
                    for row in db.execute(sql + " ORDER BY revision", args)]
