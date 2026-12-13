"""Independent TaskPlan store for the standalone M5 API.

The Studio application has its own ``PlanStore`` for its node/edge view.  The
standalone API must not depend on that Studio shape, so this store persists the
public TaskPlan object directly with a small envelope for the source text and
advisory artifacts.  Writes are atomic and plan ids are validated before they
are used as file names.
"""

from __future__ import annotations

import copy
import json
import os
import re
import tempfile
import threading
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from .taskplan_schema import validate_taskplan

STORE_FORMAT = "spec2plan-taskplan-store-v1"
PLAN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
MAX_ADVISORIES = 20


class TaskPlanStoreError(Exception):
    """Stable store error with an HTTP status and machine-readable code."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _default_data_dir() -> Path:
    configured = str(os.environ.get("TASKPLAN_DATA_DIR") or "").strip()
    if configured:
        return Path(configured).expanduser()
    # 安装为 wheel / 只读站点包时，包目录内的 data 不可写；默认落到用户
    # 数据目录，同时允许 TASKPLAN_DATA_DIR 显式覆盖。
    return Path.home() / ".spec2plan" / "taskplans"


class TaskPlanStore:
    """File-backed TaskPlan storage with optimistic record revisions."""

    def __init__(self, directory: Path | str | None = None, *, limit: int = 200):
        self.directory = Path(directory) if directory else _default_data_dir()
        self.limit = max(10, int(limit))
        self._lock = threading.RLock()
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
        except OSError:
            # Read-only deployments can still use the API in one process; a
            # failed write will surface as a 500 instead of silently using RAM.
            pass

    # ------------------------------------------------------------------ paths
    @staticmethod
    def valid_plan_id(plan_id: str) -> bool:
        return bool(PLAN_ID_RE.fullmatch(str(plan_id or "")))

    def _path(self, plan_id: str) -> Path:
        if not self.valid_plan_id(plan_id):
            raise TaskPlanStoreError(400, "invalid_plan_id", "plan_id 非法。")
        return self.directory / f"{plan_id}.json"

    def _write(self, plan_id: str, record: dict[str, Any]) -> None:
        path = self._path(plan_id)
        with self._lock:
            try:
                self.directory.mkdir(parents=True, exist_ok=True)
                fd, temp_name = tempfile.mkstemp(
                    prefix=f".{plan_id}.", suffix=".tmp", dir=str(self.directory)
                )
                os.close(fd)
                temp_path = Path(temp_name)
                try:
                    temp_path.write_text(
                        json.dumps(record, ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )
                    os.replace(temp_path, path)
                finally:
                    if temp_path.exists():
                        try:
                            temp_path.unlink()
                        except OSError:
                            pass
            except OSError as exc:
                raise TaskPlanStoreError(500, "store_write_failed", f"TaskPlan 写入失败：{exc}") from exc
            self._prune()

    def _prune(self) -> None:
        try:
            files = sorted(
                self.directory.glob("*.json"),
                key=lambda item: item.stat().st_mtime,
                reverse=True,
            )
        except OSError:
            return
        for path in files[self.limit :]:
            try:
                path.unlink()
            except OSError:
                pass

    # ------------------------------------------------------------------ read
    def get_record(self, plan_id: str) -> dict[str, Any] | None:
        path = self._path(plan_id)
        with self._lock:
            if not path.is_file():
                return None
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise TaskPlanStoreError(500, "store_unreadable", f"TaskPlan 无法读取：{exc}") from exc
        if not isinstance(payload, dict) or payload.get("format") != STORE_FORMAT:
            raise TaskPlanStoreError(500, "store_format", "TaskPlan 存储格式不受支持。")
        task_plan = payload.get("task_plan")
        if not isinstance(task_plan, dict):
            raise TaskPlanStoreError(500, "store_missing_plan", "TaskPlan 存储缺少 task_plan。")
        return payload

    def get_plan(self, plan_id: str) -> dict[str, Any] | None:
        record = self.get_record(plan_id)
        return copy.deepcopy(record["task_plan"]) if record else None

    def list_plans(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        seen: set[str] = set()
        try:
            files = sorted(
                self.directory.glob("*.json"),
                key=lambda item: item.stat().st_mtime,
                reverse=True,
            )
        except OSError:
            return rows
        for path in files:
            plan_id = path.stem
            if plan_id in seen or not self.valid_plan_id(plan_id):
                continue
            seen.add(plan_id)
            try:
                record = self.get_record(plan_id)
            except TaskPlanStoreError:
                continue
            if not record:
                continue
            plan = record["task_plan"]
            source = plan.get("source") if isinstance(plan.get("source"), dict) else {}
            lifecycle = plan.get("lifecycle") if isinstance(plan.get("lifecycle"), dict) else {}
            rows.append(
                {
                    "plan_id": plan_id,
                    "task_plan_id": str(plan.get("plan_id") or plan_id),
                    "filename": str(source.get("filename") or ""),
                    "status": str(plan.get("status") or ""),
                    "frozen": bool(lifecycle.get("frozen")),
                    "task_count": len(plan.get("tasks") or []),
                    "updated_at": str(record.get("updated_at") or ""),
                }
            )
        return rows

    # ------------------------------------------------------------------ write
    def create(
        self,
        task_plan: dict[str, Any],
        *,
        spec_text: str = "",
        plan_id: str | None = None,
    ) -> dict[str, Any]:
        if not isinstance(task_plan, dict):
            raise TaskPlanStoreError(400, "invalid_task_plan", "task_plan 必须是 JSON 对象。")
        plan = copy.deepcopy(task_plan)
        validate_taskplan(plan)
        requested = str(plan_id or plan.get("plan_id") or "").strip()
        if not requested:
            requested = uuid4().hex
        if not self.valid_plan_id(requested):
            raise TaskPlanStoreError(400, "invalid_plan_id", "plan_id 非法。")
        with self._lock:
            if self._path(requested).exists():
                raise TaskPlanStoreError(409, "plan_exists", f"TaskPlan {requested} 已存在。")
            plan["plan_id"] = requested
            now = _now()
            record = {
                "format": STORE_FORMAT,
                "record_revision": 1,
                "task_plan": plan,
                "spec_text": str(spec_text or ""),
                "advisories": [],
                "created_at": now,
                "updated_at": now,
            }
            self._write(requested, record)
        return record

    def update(
        self,
        record: dict[str, Any],
        *,
        expected_record_revision: int | None = None,
    ) -> dict[str, Any]:
        plan_id = str(record.get("task_plan", {}).get("plan_id") or "")
        if not self.valid_plan_id(plan_id):
            raise TaskPlanStoreError(400, "invalid_plan_id", "plan_id 非法。")
        record = copy.deepcopy(record)
        with self._lock:
            # 乐观锁在锁内复核：读-改-写之间的竞态不能靠 API 层先检查兜底。
            if expected_record_revision is not None:
                current = self.get_record(plan_id)
                if current is None:
                    raise TaskPlanStoreError(404, "plan_not_found", f"TaskPlan {plan_id} 不存在。")
                current_revision = int(current.get("record_revision") or 0)
                if current_revision != int(expected_record_revision):
                    raise TaskPlanStoreError(
                        409,
                        "revision_conflict",
                        f"TaskPlan 已被修改（当前 record_revision={current_revision}）。",
                    )
            record["format"] = STORE_FORMAT
            record["record_revision"] = int(record.get("record_revision") or 0) + 1
            record["updated_at"] = _now()
            self._write(plan_id, record)
        return record

    def add_advisory(self, plan_id: str, advisory: dict[str, Any]) -> dict[str, Any]:
        record = self.get_record(plan_id)
        if record is None:
            raise TaskPlanStoreError(404, "plan_not_found", f"TaskPlan {plan_id} 不存在。")
        rows = list(record.get("advisories") or [])
        rows.append(copy.deepcopy(advisory))
        record["advisories"] = rows[-MAX_ADVISORIES:]
        return self.update(record, expected_record_revision=record.get("record_revision"))

    def get_advisories(self, plan_id: str) -> list[dict[str, Any]]:
        record = self.get_record(plan_id)
        if record is None:
            raise TaskPlanStoreError(404, "plan_not_found", f"TaskPlan {plan_id} 不存在。")
        return list(record.get("advisories") or [])
