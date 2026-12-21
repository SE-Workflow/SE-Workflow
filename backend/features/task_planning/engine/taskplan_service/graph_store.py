"""Append-only revisions, including failed attempts. Short transactions outside provider IO."""

import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path


class Conflict(ValueError):
    pass


class Versions:
    def __init__(self, directory):
        self.path = Path(directory) / "graph-versions.sqlite3"

    @contextmanager
    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=10)
        try:
            with db:
                db.execute("""CREATE TABLE IF NOT EXISTS snapshots(
                    id TEXT, seq INTEGER, stamp REAL, status TEXT, title TEXT, body TEXT,
                    PRIMARY KEY(id,seq))""")
                yield db
        finally:
            db.close()

    def get(self, pid, sequence=None):
        with self.connect() as db:
            row = db.execute(
                "SELECT body FROM snapshots WHERE id=? AND (? IS NULL OR seq=?) ORDER BY seq DESC LIMIT 1",
                (pid, sequence, sequence),
            ).fetchone()
        return json.loads(row[0]) if row else None

    def recent(self):
        with self.connect() as db:
            rows = db.execute("""SELECT id,title,status FROM snapshots s WHERE seq =
                (SELECT max(seq) FROM snapshots WHERE id=s.id) ORDER BY stamp DESC LIMIT 20""").fetchall()
        return [dict(id=k, title=title, status=status) for k, title, status in rows]

    def reserve(self, state):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute(
                "SELECT seq,status,stamp FROM snapshots WHERE id=? ORDER BY seq DESC LIMIT 1",
                (state["id"],),
            ).fetchone()
            if current and (
                current[0] != state["sequence"] - 1
                or current[1] == "running"
                and time.time() - current[2] < 360
            ):
                raise Conflict("已有操作进行中或版本已更新，请刷新")
            db.execute(
                "INSERT INTO snapshots VALUES(?,?,?,?,?,?)",
                (
                    state["id"],
                    state["sequence"],
                    time.time(),
                    "running",
                    "校验中",
                    json.dumps(state, ensure_ascii=False),
                ),
            )

    def save(self, state):
        title = str(
            (state.get("source") or {}).get("project_name")
            or state["input"].get("project_name")
            or "待修订规格"
        )
        with self.connect() as db:
            cursor = db.execute(
                """UPDATE snapshots SET body=?,status=?,title=?,stamp=? WHERE id=? AND seq=?
                                AND status='running' AND seq=(SELECT max(seq) FROM snapshots WHERE id=?)""",
                (
                    json.dumps(state, ensure_ascii=False, allow_nan=False),
                    state["status"],
                    title[:90],
                    time.time(),
                    state["id"],
                    state["sequence"],
                    state["id"],
                ),
            )
            if cursor.rowcount != 1:
                raise Conflict("版本已锁定，不允许覆盖")
