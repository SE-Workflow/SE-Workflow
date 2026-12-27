"""面向下游测试的执行运行交接数据。"""

from __future__ import annotations


def was_interrupted(session: dict, record_source: str) -> bool:
    """只有已经离开内存、且最后一次保存仍未结束的会话才视为中断。"""
    return record_source == "saved" and session.get("status") in {"running", "waiting_human", "archiving"}


def run_report(session: dict, record_source: str) -> dict:
    tasks = []
    for task_id, task in session["tasks"].items():
        attempt = task.get("attempts", 0)
        history = task.get("history") or []
        last_attempt = history[-1] if history and history[-1].get("attempt") == attempt else {}
        verification = last_attempt.get("verification") or {}
        if record_source == "m5":
            verification = (task.get("result") or {}).get("verification") or {}
        results = {
            check["acceptance_id"]: check
            for check in verification.get("checks") or []
            if check.get("acceptance_id")
        }
        tasks.append({
            "task_id": task_id,
            "status": task.get("status"),
            "attempt": attempt,
            "passed": verification.get("passed") if results else None,
            "usage": task.get("usage", {}),
            "attempt_log": task.get("attempt_log", []),
            "stages": verification.get("stages", {}),
            "checks": verification.get("checks", []) if record_source == "m5" else [
                results.get(criterion["id"]) or {
                    "acceptance_id": criterion["id"],
                    "item": criterion["text"],
                    "passed": None,
                    "evidence": "",
                    "tool_evidence": [],
                    "error": "",
                }
                for criterion in task.get("acceptance_checks") or []
            ],
        })

    delivery = session.get("delivery") or {}
    delivery_checks = [check for check in delivery.get("checks") or [] if check.get("acceptance_id")]
    status = session.get("status")
    phase = session.get("phase")
    interruption = None
    if delivery.get("passed") is True and (session.get("deliverable") or {}).get("status") == "failed":
        status = "archive_failed"
    elif was_interrupted(session, record_source):
        if (session.get("deliverable") or {}).get("status") == "publishing":
            phase = "archiving"
        task_id = session.get("current_task")
        task = session["tasks"].get(task_id, {})
        interruption = {
            "last_status": status,
            "phase": phase,
            "task_id": task_id,
            "task_name": task.get("name"),
            "attempt": task.get("attempts") or None,
        }
        status = "interrupted"
    events = session.get("events") or []
    return {
        "usage": session.get("usage", {}),
        "schema_version": "execution-run/v1",
        "run_id": session["run_id"],
        "plan_id": session["plan_id"],
        "plan_version": session.get("plan_version"),
        "execution_mode": session["execution_mode"],
        "status": status,
        "phase": phase,
        "interruption": interruption,
        "record_source": record_source,
        "started_at": session.get("started_at"),
        "finished_at": session.get("finished_at"),
        "last_saved_at": session.get("last_saved_at") or (events[-1].get("at") if events else None),
        "recent_events": [
            {key: event[key] for key in ("at", "kind", "title", "detail", "task_id", "attempt") if key in event}
            for event in events[-20:]
        ],
        "verification": {
            "tasks": tasks,
            "delivery": {
                "status": delivery.get("status"),
                "passed": delivery.get("passed") if delivery_checks else None,
                "checks": delivery_checks,
            },
        },
    }
