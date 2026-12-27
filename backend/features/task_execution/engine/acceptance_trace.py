"""Trace frozen acceptance criteria without inferring matches from list order."""
from collections import defaultdict
import re


def source_checks(plan):
    requirements = (plan.get("source") or {}).get("requirements") or {}
    if not isinstance(requirements, dict):
        requirements = {}
    definitions = {}
    owners = defaultdict(list)
    tasks = defaultdict(set)
    for rid, requirement in requirements.items():
        acceptance = requirement.get("acceptance") if isinstance(requirement, dict) else None
        if not isinstance(acceptance, dict):
            continue
        for key, text in acceptance.items():
            owners[key].append(rid)
            definitions[key] = text.strip() if isinstance(text, str) else ""
    nodes = plan.get("tasks") or []
    known = {node["task_id"] for node in nodes if node.get("task_id")}
    for row in [*nodes, *(plan.get("traceability_matrix") or [])]:
        if not isinstance(row, dict):
            continue
        for key in row.get("acceptance_ids") or []:
            if row.get("task_id") in known:
                tasks[key].add(row["task_id"])
    return [
        {"id": key, "text": definitions.get(key, "") if len(owners[key]) == 1 else "",
         "requires_command": True, "requirement_ids": owners[key], "task_ids": sorted(tasks[key])}
        for key in sorted(set(definitions) | set(tasks))
    ]


def link_local_checks(checks, sources, task_id):
    # One task can contribute to many ACs. Only verbatim matches identify a local check.
    for check in checks:
        check["source_acceptance_ids"] = [
            row["id"] for row in sources if task_id in row["task_ids"]
            and row["text"] and row["text"] == check["text"]
        ]


def trace_delivery(report, sources):
    index = {row["id"]: row for row in sources}
    for check in report["checks"]:
        key = check["acceptance_id"]
        if key not in index:
            continue
        source = index[key]
        check.update(requirement_ids=source["requirement_ids"], task_ids=source["task_ids"])
        if not check["passed"]:
            continue
        # A shared command needs an observable result for each AC, not just exit 0.
        for event in reversed(check["tool_evidence"]):
            if event["tool"] != "run_command" or not event["passed"]:
                continue
            ids = event["args"].get("acceptance_ids", [])
            output = str(event["result"].get("output") or "")
            outcomes = re.findall(rf"(?m)^\s*{re.escape(key)}\s+(PASS|FAIL|SKIP)\s*$", output)
            if outcomes and outcomes != ["PASS"]:
                check.update(passed=False, error=f"{key} 的测试输出包含失败、跳过或重复结果")
                report.update(passed=False, summary=check["error"])
                break
            if outcomes or len(set(ids).intersection(index)) == 1:
                check["command_result"] = {
                    "turn": event.get("turn"), "exit_code": event["result"]["exit_code"],
                    "observation": f"{key} PASS" if outcomes else "独立命令通过",
                }
                break
        else:
            check.update(passed=False, error=f"合并命令缺少 {key} 的独立通过记录")
            report.update(passed=False, summary=check["error"])
