"""Run verified M5 releases through Studio's execution engine without changing the release."""

from __future__ import annotations

import json
import logging
import tempfile
import threading
import time
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from flask import Blueprint, current_app, jsonify, request, send_file

import backend.features.task_planning.adapter  # noqa: F401
from backend.features.task_execution.engine.agent_task_executor import AgentTaskExecutor
from backend.features.task_execution.engine.execution_runtime import ExecutionManager
from backend.features.task_execution.engine.task_executor import ExecutorError, HttpTaskExecutor
from backend.shared.config import ROOT, load_settings
from taskplan_service import graph_api
from taskplan_service.graph_documents import verify
from taskplan_service.design_input import digest, prepare, require

bp = Blueprint("m5_execution", __name__)
ACTIVE = ("running", "waiting_human", "stopping")
SIMULATION_DELAY = 0.45
AGENT_RUN_TIMEOUT = 12 * 60 * 60
log = logging.getLogger(__name__)


def display_workspace(path: str | Path) -> str:
    resolved = Path(path).resolve()
    try:
        return resolved.relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return str(resolved)


def checked_plan(row, mode):
    plan = row.get("plan")
    if row["status"] == "demo" and row["origin"] == "course-demo":
        require(mode == "simulated" and row["sequence"] == 0, "课程演示仅允许模拟执行")
        require(plan["validation_result"]["passed"] is True, "演示任务结构无效")
        return plan
    require(
        plan and row["status"] in ("published", "test_approved"), "请先完成发布审批"
    )
    verify(plan)
    meta = plan["metadata"]
    require(
        plan["lifecycle"]["state"] == row["status"]
        and plan["lifecycle"]["frozen"]
        and meta["plan_id"] == row["id"]
        and meta["plan_version"] == row["revision"]
        and meta["graph_hash"] == row["graph_hash"]
        and meta["source_hash"] == row["source"]["sha256"],
        "发布记录与计划不一致，请重新核对版本",
    )
    if mode in ("http", "agent"):
        require(
            row["status"] == "published"
            and meta["origin"] == row["origin"] == "provider"
            and plan["source"]["metadata"].get("run_mode") != "mock",
            "测试数据仅允许模拟执行",
        )
    if row["input"].get("run_id"):
        upstream = current_app.extensions["m5_graph"]["upstream"]
        fresh = prepare(upstream(row["input"]))
        require(
            fresh["sha256"] == meta["source_hash"], "上游审批版本已变化，请重新验证"
        )
    return plan


def execution_plan(plan):
    """Map verified assignments, including M5-only roles. Keep the frozen graph untouched."""
    agents = plan["resource_plan"]["agents"]
    tasks = {t["task_id"]: t for t in plan["tasks"]}
    nodes = []
    for slot in plan["schedule"]["assignments"]:
        t = tasks[slot["task_id"]]
        agent = slot["agent_id"]
        nodes.append(
            dict(
                id=t["task_id"],
                name=t["task_name"],
                agent=agent,
                agent_name=(agents.get(agent) or {}).get("name", agent),
                priority=t["priority"],
                description=t["task_description"],
                acceptance="\n".join(t["acceptance_criteria"]),
            )
        )
    edges = [
        {"from": a, "to": b}
        for a, b in dict.fromkeys(
            (e["source_task_id"], e["target_task_id"]) for e in plan["dependencies"]
        )
    ]
    total = sum(len(r["acceptance"]) for r in plan["source"]["requirements"].values())
    validation = dict(
        passed=plan["validation_result"]["passed"],
        acceptance_total=total,
        execution_ready=plan["lifecycle"]["state"] == "published" and total > 0,
    )
    return dict(
        nodes=nodes,
        edges=edges,
        requirement=plan["source"]["goal"],
        task_decomposition={"validation_result": validation},
    )


class ReleaseManager(ExecutionManager):
    """One isolated executor per run. Never replay an uncertain remote write automatically."""

    def __init__(self, plan=None, executor=None):
        if executor is None:
            max_adjustments = 3
        elif getattr(executor, "execution_mode", "") == "agent":
            retries = getattr(getattr(executor, "settings", None), "agent_max_retries", 0)
            try:
                retries_int = max(0, int(retries))
            except (TypeError, ValueError):
                retries_int = 0
            max_adjustments = 1 + retries_int
        else:
            max_adjustments = 1
        super().__init__(
            executor,
            agent_catalog=(
                plan["resource_plan"]["agents"] if plan is not None else None
            ),
            max_adjustments=max_adjustments,
            block_on_skip=True,
        )
        self.plan = plan
        self.specs = {t["task_id"]: t for t in plan["tasks"]} if plan else {}
        self.agents = (
            plan["resource_plan"]["agents"]
            if plan and (plan.get("resource_plan") or {}).get("agents")
            else {}
        )

    def _prepare_workspace(self, state):
        if self.executor is None or not hasattr(self.executor, "prepare_run"):
            return
        try:
            path = self.executor.prepare_run(state["plan_id"], state["run_id"])
            state["workspace"] = display_workspace(path)
        except Exception as exc:  # noqa: BLE001 - 真正执行时会以任务失败方式反馈
            log.warning("无法准备 M5 执行工作区：%s", exc)

    def begin(self, row, inject):
        mapped = execution_plan(self.plan)
        state = self.start(row["id"], mapped, inject_conflict=inject)
        order = [n["id"] for n in mapped["nodes"]]
        state.update(
            order=order,
            conflict_task=order[0] if inject else None,
            run_id=uuid4().hex,
            sequence=row["sequence"],
            revision=row["revision"],
            graph_hash=row["graph_hash"],
            source_hash=row["source"]["sha256"],
            tick=0,
            endpoint_hash=digest(state.pop("executor_endpoint")),
        )
        self._prepare_workspace(state)
        with self._lock:
            self._sessions[row["id"]] = state
        return state

    def advance(self, state, action="step", note=""):
        pid = state["plan_id"]
        with self._lock:
            self._sessions[pid] = state
            self._session_executors[pid] = self.executor
        self._prepare_workspace(state)
        if action == "step":
            return self.step(pid)
        if action == "stop":
            return self.stop(pid)
        if action == "retry":
            state["conflict_task"] = None
            current = state.get("current_task")
            if current in (state.get("tasks") or {}):
                task = state["tasks"][current]
                task["last_feedback"] = {
                    "result": task.get("result"),
                    "note": str(note or ""),
                }
                task["result"] = None
        return self.decide(pid, action, note)

    def _execute_task(self, task, session):
        if self.executor is None:
            return dict(
                mode="simulated",
                verified=False,
                checks=[],
                artifacts=[],
                output="",
                summary="依赖顺序模拟完成，未调用 Agent 或生成实际交付物。",
            )
        spec = self.specs[task["id"]]
        fields = (
            "task_inputs",
            "deliverables",
            "verification_method",
            "resource_requirements",
            "requirement_ids",
            "acceptance_ids",
            "design_ids",
            "acceptance_criteria",
        )
        context = {key: spec.get(key) for key in fields}
        context.update(
            revision=session["revision"],
            sequence=session["sequence"],
            graph_hash=session["graph_hash"],
            attempt=task["attempts"],
            agent_role=str(
                (self.agents.get(task["agent"]) or {}).get("role")
                or spec.get("owner_role")
                or ""
            ),
            module_id=str(spec.get("module_id") or ""),
            source_quotes=[r["quote"] for r in spec.get("source_refs") or []],
            requirements={
                rid: self.plan["source"]["requirements"][rid]
                for rid in spec.get("requirement_ids") or []
                if rid in self.plan["source"]["requirements"]
            },
            handoffs=[
                {
                    k: e.get(k)
                    for k in (
                        "source_task_id",
                        "predecessor_deliverable",
                        "successor_input",
                    )
                }
                for e in self.plan["dependencies"]
                if e.get("target_task_id") == task["id"]
            ],
        )
        result = super()._execute_task(dict(task, m5=context), session)
        result["verified"] = bool(result.get("checks")) and not self._result_issue(
            result
        )
        if not any(
            result.get(k)
            for k in (
                "output",
                "artifacts",
                "summary",
                "error",
                "needs_human",
                "checks",
            )
        ):
            raise ExecutorError("执行服务未返回任何结果")
        return result

    def _handle_issue(self, session, task, issue):
        if self.executor:
            if getattr(self.executor, "execution_mode", "") == "agent":
                detail = (
                    "内置真实 Agent 执行未通过，已暂停派发。"
                    "请核对失败原因与工作区结果后再决定是否重试。"
                )
                if issue["kind"] == "executor_human" and issue.get("detail"):
                    detail += " " + str(issue["detail"])
                issue["detail"] = detail
                limit = self._max_adjustments(session)
                if issue.get("kind") in {"executor", "executor_human"}:
                    # API 密钥失效、网络错误或显式人工介入不消耗自动返工，直接暂停。
                    task["adjustments"] = max(int(task.get("adjustments") or 0), limit - 1)
                elif int(task.get("adjustments") or 0) + 1 < limit:
                    # 自动返工前保留上一轮失败摘要与验收项，供下一轮定向修复。
                    prev_note = ""
                    if isinstance(task.get("last_feedback"), dict):
                        prev_note = str(task["last_feedback"].get("note") or "")
                    task["last_feedback"] = {
                        "result": task.get("result"),
                        "note": prev_note,
                    }
            else:
                issue["detail"] = "已暂停派发，请核对远端结果后再决定是否重试。" + (
                    issue["detail"] if issue["kind"] == "executor_human" else ""
                )
        return super()._handle_issue(session, task, issue)


@contextmanager
def runs(repo, write=False):
    with repo.connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS m5_runs (
            run TEXT PRIMARY KEY, workflow TEXT NOT NULL, seq INTEGER NOT NULL,
            status TEXT NOT NULL, expires REAL NOT NULL, body TEXT NOT NULL)""")
        db.execute(
            "CREATE INDEX IF NOT EXISTS m5_runs_by_plan ON m5_runs(workflow,seq)"
        )
        if write:
            db.execute("BEGIN IMMEDIATE")
        yield db


def latest(db, pid, run_id=None):
    row = db.execute(
        "SELECT body,expires FROM m5_runs WHERE workflow=? AND (? IS NULL OR run=?) ORDER BY rowid DESC LIMIT 1",
        (pid, run_id, run_id),
    ).fetchone()
    if not row:
        return None
    state = json.loads(row[0])
    if state["status"] in ("running", "stopping") and row[1] < time.time():
        interrupt(state, "执行进程中断或超时，请先核对远端结果。系统不会自动重发。")
        summarize(state)
        db.execute(
            "UPDATE m5_runs SET status='failed',body=? WHERE run=? AND expires=?",
            (json.dumps(state, ensure_ascii=False), state["run_id"], row[1]),
        )
    return state


def interrupt(state, message):
    state.update(
        status="failed", finished_at=time.strftime("%Y-%m-%d %H:%M:%S"), human=None
    )
    if state["current_task"]:
        task = state["tasks"][state["current_task"]]
        task.update(status="failed", finished_at=state["finished_at"])
    state["current_task"] = None
    ExecutionManager._event(state, "执行中断", message)


def summarize(state):
    counts = Counter(t["status"] for t in state["tasks"].values())
    state["summary"] = dict(
        total=len(state["tasks"]),
        **{
            k: counts[k]
            for k in (
                "completed",
                "skipped",
                "blocked",
                "failed",
                "cancelled",
                "pending",
                "running",
                "waiting_human",
            )
        },
    )
    state["summary"]["unverified"] = sum(
        t["status"] == "completed" and not (t["result"] or {}).get("verified")
        for t in state["tasks"].values()
    )


def save(db, state, timeout):
    summarize(state)
    state["tick"] += 1
    db.execute(
        """INSERT INTO m5_runs VALUES(?,?,?,?,?,?)
        ON CONFLICT(run) DO UPDATE SET status=excluded.status,expires=excluded.expires,body=excluded.body""",
        (
            state["run_id"],
            state["plan_id"],
            state["sequence"],
            state["status"],
            time.time() + timeout + 60,
            json.dumps(state, ensure_ascii=False),
        ),
    )


def current_sequence(db, pid):
    return db.execute(
        "SELECT coalesce(max(seq),0) FROM snapshots WHERE id=?", (pid,)
    ).fetchone()[0]


def drive(repo, manager, state, timeout):
    """Run outside request threads. Never hold a DB lock over Agent I/O."""
    pid = state["plan_id"]
    try:
        while state["status"] == "running":
            if not manager.executor:
                time.sleep(SIMULATION_DELAY)
            with runs(repo) as db:
                saved = latest(db, pid)
                if saved["run_id"] != state["run_id"] or saved["status"] not in (
                    "running",
                    "stopping",
                ):
                    return
                stop = (
                    saved["status"] == "stopping"
                    or current_sequence(db, pid) != state["sequence"]
                )
            if stop:
                state = manager.advance(state, "stop")
                manager._event(state, "停止派发", "已收到停止请求或计划版本已更新。")
            else:
                state = manager.advance(state)
            with runs(repo, True) as db:
                saved = latest(db, pid)
                if saved["run_id"] != state["run_id"] or saved["status"] not in (
                    "running",
                    "stopping",
                ):
                    return
                if saved["status"] == "stopping" and state["status"] in (
                    "running",
                    "waiting_human",
                ):
                    state = manager.advance(state, "stop")
                save(db, state, timeout)
    except Exception:
        log.exception("M5 execution interrupted: %s", pid)
        with runs(repo, True) as db:
            saved = latest(db, pid)
            if saved["run_id"] == state["run_id"] and saved["status"] in (
                "running",
                "stopping",
            ):
                interrupt(saved, "执行异常，已停止派发。请核对服务日志与远端结果。")
                save(db, saved, timeout)


def change(repo, row, settings, payload):
    pid = row["id"]
    action = payload.get("action")
    mode = payload.get("mode")
    require(action in ("start", "stop", "retry", "skip", "abort"), "不支持的执行操作")
    require(mode in ("simulated", "http", "agent"), "请选择执行方式")
    require(
        type(payload.get("sequence")) is int and payload["sequence"] == row["sequence"],
        "版本已变化，请刷新",
    )
    executor = None
    manager = ReleaseManager()
    if action not in ("stop", "abort"):
        plan = checked_plan(row, mode)
        if mode == "http":
            require(
                settings.execution_backend == "http" and settings.execution_configured,
                "未配置 HTTP Agent 执行服务",
            )
            if action == "start":
                require(
                    payload.get("confirmed") is True and not payload.get("inject_conflict"),
                    "请确认真实执行，真实模式不支持模拟冲突",
                )
            executor = HttpTaskExecutor(
                settings.execution_endpoint,
                api_key=settings.execution_api_key,
                timeout=settings.execution_timeout,
            )
        elif mode == "agent":
            require(
                bool(getattr(settings, "coding_configured", False)),
                "未配置内置 Agent 执行模型，请先配置 LLM_API_KEY 或 CODING_LLM_API_KEY",
            )
            if action == "start":
                require(
                    payload.get("confirmed") is True and not payload.get("inject_conflict"),
                    "请确认真实执行，真实模式不支持模拟冲突",
                )
            executor = AgentTaskExecutor(settings, plan=plan)
        manager = ReleaseManager(plan, executor)
    timeout = float(getattr(settings, "execution_timeout", 300.0) or 0) if executor else 0
    if executor is not None and getattr(executor, "execution_mode", "") == "agent":
        timeout = max(timeout, AGENT_RUN_TIMEOUT)
    with runs(repo, True) as db:
        require(current_sequence(db, pid) == row["sequence"], "版本已更新，请刷新")
        state = latest(db, pid)
        if action == "start":
            require(
                not state or state["status"] not in ACTIVE,
                "已有执行正在进行或等待人工处理",
            )
            require(
                payload.get("previous_run") == (state or {}).get("run_id"),
                "执行记录已更新，请刷新",
            )
            state = manager.begin(row, bool(payload.get("inject_conflict")))
        else:
            require(
                state
                and state["run_id"] == payload.get("run_id")
                and state["execution_mode"] == mode,
                "执行记录已变化，请刷新",
            )
            if action == "stop" and state["status"] == "running":
                state["status"] = "stopping"
            else:
                require(
                    state["status"] == "waiting_human"
                    and state["tick"] == payload.get("tick"),
                    "当前没有待处理的决定，请刷新",
                )
                if action in ("stop", "abort"):
                    manager = ReleaseManager()
                else:
                    require(
                        state["sequence"] == row["sequence"]
                        and state["graph_hash"] == row["graph_hash"],
                        "原计划已变更，请终止旧执行",
                    )
                    require(
                        state["endpoint_hash"]
                        == digest(executor.endpoint if executor else ""),
                        "执行服务已变更，请终止后重新开始",
                    )
                state = manager.advance(
                    state, action, str(payload.get("note", ""))[:500]
                )
        save(db, state, timeout)
    if state["status"] == "running":
        threading.Thread(
            target=drive,
            args=(repo, manager, state, timeout),
            daemon=True,
            name=f"m5-{state['run_id'][:8]}",
        ).start()


@bp.route("/api/v1/task-plans/workflows/<pid>/execution", methods=["GET", "POST"])
def execution(pid):
    repo = graph_api.versions()
    row = repo.get(pid)
    if not row and (archive := current_app.extensions["m5_graph"].get("archive")):
        row = archive(pid)
    if not row:
        return jsonify(error="未找到任务计划"), 404
    settings = load_settings()
    if request.method == "POST":
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify(error="需要 JSON 请求"), 400
        try:
            change(repo, row, settings, payload)
        except (ValueError, LookupError) as exc:
            return jsonify(error=str(exc)), 409
    selected = request.args.get("run_id") if request.method == "GET" else None
    with runs(repo) as db:
        state = latest(db, pid, selected)
        if selected and not state:
            return jsonify(error="未找到本次执行"), 404
        history = db.execute(
            """SELECT run,seq,status FROM m5_runs WHERE workflow=? ORDER BY rowid DESC LIMIT 30""",
            (pid,),
        ).fetchall()
    if state:
        state.pop("endpoint_hash", None)
    plan_data = row.get("plan") if isinstance(row.get("plan"), dict) else {}
    source_meta = (
        (plan_data.get("source") or {}).get("metadata") or {}
        if isinstance(plan_data, dict)
        else {}
    )
    agent_ready = (
        row["status"] == "published"
        and row.get("origin") == "provider"
        and isinstance(source_meta, dict)
        and source_meta.get("run_mode") != "mock"
        and bool(getattr(settings, "coding_configured", False))
    )
    return jsonify(
        sequence=row["sequence"],
        session=state,
        history=[dict(run_id=r, sequence=s, status=k) for r, s, k in history],
        http_ready=row["status"] == "published"
        and settings.execution_backend == "http"
        and settings.execution_configured,
        agent_ready=agent_ready,
        agent_model=(
            str(getattr(settings, "effective_coding_model", "")) if agent_ready else ""
        ),
    )


@bp.get("/api/v1/task-plans/workflows/<pid>/execution/<run_id>/artifacts")
def download_artifacts(pid, run_id):
    from backend.features.task_execution.engine.agent_workspace import (
        iter_run_artifacts, safe_path_segment, zip_workspace,
    )

    with runs(graph_api.versions()) as db:
        state = latest(db, pid, run_id)
    if not state or state.get("execution_backend") != "agent" or state["status"] != "completed":
        return jsonify(error="没有可下载的执行产物"), 404

    base = Path(load_settings().workspace_root or ROOT / "workspaces").resolve()
    root = base / safe_path_segment(pid) / safe_path_segment(run_id)
    if root.resolve() != root:
        return jsonify(error="工作区路径无效"), 404
    files = list(iter_run_artifacts(root))
    requested = request.args.get("path")
    if requested is not None:
        target = next((path for path in files if path.relative_to(root).as_posix() == requested), None)
        if target is None:
            return jsonify(error="未找到产物"), 404
        response = send_file(target, as_attachment=True, mimetype="application/octet-stream")
    else:
        if not files:
            return jsonify(error="没有可下载的执行产物"), 404
        buffer = tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024)
        try:
            zip_workspace(root, buffer, files=files)
            buffer.seek(0)
            response = send_file(buffer, as_attachment=True, download_name=f"{run_id}.zip")
        except BaseException:
            buffer.close()
            raise
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    return response
