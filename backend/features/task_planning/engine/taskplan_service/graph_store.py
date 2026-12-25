"""Append-only revisions, including failed attempts. Short transactions outside provider IO."""

import json
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

LEASE_SECONDS = 120.0


def _now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class Conflict(ValueError):
    def __init__(self, message: str, *, code: str | None = None):
        super().__init__(message)
        self.code = code


class Versions:
    def __init__(self, directory, *, lease_seconds=LEASE_SECONDS):
        self.path = Path(directory) / "graph-versions.sqlite3"
        self.lease_seconds = float(lease_seconds)

    @contextmanager
    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=10)
        try:
            db.execute("PRAGMA busy_timeout=10000")
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=NORMAL")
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
                or (
                    current[1] == "running"
                    and time.time() - current[2] < self.lease_seconds
                )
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

    def touch(self, pid, sequence):
        """Refresh lease timestamp for an actively running latest snapshot."""
        with self.connect() as db:
            cursor = db.execute(
                """UPDATE snapshots SET stamp=? WHERE id=? AND seq=?
                   AND status='running' AND seq=(SELECT max(seq) FROM snapshots WHERE id=?)""",
                (time.time(), pid, sequence, pid),
            )
            return cursor.rowcount == 1

    def is_lease_expired(self, pid, sequence):
        with self.connect() as db:
            row = db.execute(
                """SELECT status, stamp FROM snapshots WHERE id=? AND seq=?
                   AND seq=(SELECT max(seq) FROM snapshots WHERE id=?)""",
                (pid, sequence, pid),
            ).fetchone()
        if not row or row[0] != "running":
            return False
        return (time.time() - row[1]) >= self.lease_seconds

    def request_cancel(self, pid, sequence, intent):
        """Record a persistent cancel intent on an active running snapshot without advancing seq."""
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT seq, status, body FROM snapshots WHERE id=? ORDER BY seq DESC LIMIT 1",
                (pid,),
            ).fetchone()
            if not row:
                return None
            if row[0] != sequence:
                raise Conflict("版本已更新，请刷新后再操作")
            if row[1] != "running":
                return None
            body = json.loads(row[2])
            if not isinstance(body.get("cancel_requested"), dict):
                body["cancel_requested"] = dict(intent)
            db.execute(
                "UPDATE snapshots SET body=?, stamp=? WHERE id=? AND seq=? AND status='running'",
                (
                    json.dumps(body, ensure_ascii=False, allow_nan=False),
                    time.time(),
                    pid,
                    sequence,
                ),
            )
            return body

    def cancel_intent(self, pid, sequence):
        with self.connect() as db:
            row = db.execute(
                """SELECT status, body FROM snapshots WHERE id=? AND seq=?
                   AND seq=(SELECT max(seq) FROM snapshots WHERE id=?)""",
                (pid, sequence, pid),
            ).fetchone()
        if not row or row[0] != "running":
            return None
        body = json.loads(row[1])
        intent = body.get("cancel_requested")
        return dict(intent) if isinstance(intent, dict) else None

    def recover_stale_running(
        self, *, reason="服务重启导致上次执行中断，请重新发起操作或回退"
    ):
        """Convert orphaned running snapshots on startup to cancelled (if cancel intent set) or interrupted."""
        if not self.path.exists():
            return []
        recovered = []
        timestamp = _now_iso()
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute("""SELECT id, seq, body FROM snapshots s
                WHERE status='running'
                  AND seq=(SELECT max(seq) FROM snapshots WHERE id=s.id)""").fetchall()
            for pid, seq, raw_body in rows:
                body = json.loads(raw_body)
                intent = body.get("cancel_requested")
                if isinstance(intent, dict):
                    body.pop("cancel_requested", None)
                    body.pop("interrupted", None)
                    body.update(status="cancelled", plan=None, repair=None, problem=None)
                    for stage in (body.get("stages") or {}).values():
                        if isinstance(stage, dict) and stage.get("status") in {
                            "waiting_human",
                            "running",
                        }:
                            stage.update(status="rolled_back", completed_at=timestamp)
                    for call in body.get("calls") or []:
                        if isinstance(call, dict) and call.get("status") == "running":
                            call.update(status="cancelled", error="cancelled")
                    body.setdefault("history", []).append(
                        {
                            "action": "cancel",
                            "sequence": seq,
                            "revision": body.get("revision", 1),
                            "actor": str(intent.get("actor") or "system").strip() or "system",
                            "reason": str(intent.get("reason") or "运行中取消本次任务").strip()
                            or "运行中取消本次任务",
                            "at": intent.get("at") or timestamp,
                            "in_flight": True,
                        }
                    )
                    new_status = "cancelled"
                else:
                    active_stage_id = None
                    active_stage_name = None
                    for stage_id, stage in (body.get("stages") or {}).items():
                        if isinstance(stage, dict) and stage.get("status") == "running":
                            if active_stage_id is None:
                                active_stage_id = stage_id
                                active_stage_name = stage.get("stage_name") or stage_id
                            stage.update(
                                status="interrupted",
                                completed_at=timestamp,
                                errors=[reason],
                                validation_result={"passed": False, "detail": reason},
                            )
                    for call in body.get("calls") or []:
                        if isinstance(call, dict) and call.get("status") == "running":
                            call.update(status="interrupted", error="process_interrupted")
                    if (
                        isinstance(body.get("repair"), dict)
                        and body["repair"].get("status") == "generating"
                    ):
                        body["repair"] = None
                    body.pop("cancel_requested", None)
                    body["status"] = "interrupted"
                    body["problem"] = None
                    body["interrupted"] = {
                        "at": timestamp,
                        "reason": reason,
                        "stage_id": active_stage_id,
                        "stage_name": active_stage_name,
                    }
                    new_status = "interrupted"
                db.execute(
                    "UPDATE snapshots SET body=?, status=?, stamp=? WHERE id=? AND seq=? AND status='running'",
                    (
                        json.dumps(body, ensure_ascii=False, allow_nan=False),
                        new_status,
                        time.time(),
                        pid,
                        seq,
                    ),
                )
                recovered.append({"id": pid, "sequence": seq, "status": new_status})
        return recovered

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
