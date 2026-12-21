"""面向下游测试的执行运行交接数据。"""

from __future__ import annotations


def run_report(session: dict, record_source: str) -> dict:
    tasks = []
    for task_id, task in session["tasks"].items():
        attempt = task.get("attempts", 0)
        history = task.get("history") or []
        last_attempt = history[-1] if history and history[-1].get("attempt") == attempt else {}
        verification = last_attempt.get("verification") or {}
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
            "checks": [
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
    if delivery.get("passed") is True and (session.get("deliverable") or {}).get("status") == "failed":
        status = "archive_failed"
    return {
        "schema_version": "execution-run/v1",
        "run_id": session["run_id"],
        "plan_id": session["plan_id"],
        "plan_version": session.get("plan_version"),
        "execution_mode": session["execution_mode"],
        "status": status,
        "record_source": record_source,
        "started_at": session.get("started_at"),
        "finished_at": session.get("finished_at"),
        "verification": {
            "tasks": tasks,
            "delivery": {
                "status": delivery.get("status"),
                "passed": delivery.get("passed") if delivery_checks else None,
                "checks": delivery_checks,
            },
        },
    }
