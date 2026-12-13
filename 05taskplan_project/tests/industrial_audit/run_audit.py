"""对真实工业规格批量运行 M5，输出可比较的审计 JSON。

不修改生成器，只记录事实：
- 解析路径与需求/验收数量
- WBS 任务分布、追溯缺口、依赖与排期指标
- 审计/就绪/发布门禁
- 明显的结构异常（重复键、空来源、实现任务无需求等）

运行：
    python tests/industrial_audit/run_audit.py
"""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPO = Path(__file__).resolve().parents[3]
MODULE_ROOT = Path(__file__).resolve().parents[2]
for path in (REPO, MODULE_ROOT):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from taskplan_service import service  # noqa: E402

CORPUS = ROOT / "tests" / "fixtures" / "industrial_specs"
SOURCES = CORPUS / "sources.json"
OUT = ROOT / "tests" / "industrial_audit" / "results"


def _phase_counts(tasks: list[dict]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for task in tasks:
        phase = str(task.get("phase") or "unknown")
        counts[phase] = counts.get(phase, 0) + 1
    return counts


def _unique(values: list[str]) -> bool:
    return len(values) == len(set(values))


def _normalize_text(value: str) -> str:
    """去掉 Markdown 装饰与空白，避免把反引号/换行当成伪造引文。"""
    import re

    value = re.sub(r"`+", "", value)
    value = re.sub(r"[*_]{1,3}", "", value)
    # Markdown 链接的显示文本与目标 URL 不应把“引文不在原文”误判成伪造：
    # 产品会保留显示文本、去掉链接目标，审计也要按同一语义比较。
    value = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", value)
    value = re.sub(r"\[([^\]]+)\]", r"\1", value)
    # 只去掉规格里常见的行内 HTML 标签；不能写泛化的 <...>，否则会把
    # “x < y ... > z”这类代码表达式之间的大段原文误删。
    value = re.sub(
        r"</?(?:br|tt|code|b|i|em|strong|p|li|ul|ol)\s*/?>",
        "",
        value,
        flags=re.IGNORECASE,
    )
    value = re.sub(r"\s+", "", value)
    return value


def _source_ref_issues(task: dict, source_text: str, line_count: int) -> list[str]:
    issues = []
    refs = task.get("source_refs") or []
    if not refs:
        issues.append("no_source_refs")
    normalized_source = _normalize_text(source_text)
    for ref in refs:
        line = ref.get("line")
        quote = str(ref.get("quote") or "").strip()
        section = str(ref.get("section") or "")
        if not isinstance(line, int) or line < 1 or line > line_count:
            issues.append(f"line_out_of_range:{line}")
        if quote and _normalize_text(quote) not in normalized_source:
            issues.append("quote_not_in_source")
        if "软件设计规格" in section:
            issues.append("synthetic_section")
    return issues


def _requirement_quality(reqs: list[dict]) -> list[str]:
    issues = []
    titles = [str(r.get("title") or "").strip() for r in reqs]
    if not _unique(titles):
        issues.append("duplicate_requirement_titles")
    for req in reqs:
        title = str(req.get("title") or "").strip()
        desc = str(req.get("description") or "").strip()
        if not title:
            issues.append(f"empty_title:{req.get('id')}")
        elif title[0].islower() and not title.startswith(("e.g.", "i.e.")):
            issues.append(f"mid_sentence_title:{req.get('id')}")
        if len(desc) < 12:
            issues.append(f"short_description:{req.get('id')}")
    return sorted(set(issues))


def _dag_issues(plan: dict) -> dict:
    tasks = list(plan.get("tasks") or [])
    dependency = plan.get("dependencies") or {}
    edges = list(dependency.get("edges") or [])
    assignments = {
        row.get("task_id"): row for row in (plan.get("orchestration") or {}).get("assignments") or []
    }
    node_set = set(dependency.get("nodes") or [])
    task_ids = {t.get("task_id") for t in tasks}
    edge_pairs = [(str(e.get("source")), str(e.get("target"))) for e in edges]
    declared_pairs = {
        (str(dep), str(t.get("task_id")))
        for t in tasks for dep in (t.get("dependencies") or [])
    }
    invalid_edges = [
        pair for pair in edge_pairs if pair[0] not in node_set or pair[1] not in node_set
    ]
    duplicate_edges = sorted({pair for pair in edge_pairs if edge_pairs.count(pair) > 1})
    missing_edges = sorted(declared_pairs - set(edge_pairs))
    extra_edges = sorted(set(edge_pairs) - declared_pairs)
    # Kahn 拓扑排序仅用于环检测，不改变计划。
    indegree = {node: 0 for node in node_set}
    adjacency = {node: [] for node in node_set}
    for source, target in edge_pairs:
        if source in adjacency and target in indegree:
            adjacency[source].append(target)
            indegree[target] += 1
    queue = [node for node, degree in indegree.items() if degree == 0]
    visited = []
    while queue:
        node = queue.pop()
        visited.append(node)
        for target in adjacency[node]:
            indegree[target] -= 1
            if indegree[target] == 0:
                queue.append(target)
    cycles = [node for node, degree in indegree.items() if degree > 0]
    unscheduled = sorted(task_ids - set(assignments))
    precedence_violations = []
    for source, target in edge_pairs:
        left, right = assignments.get(source), assignments.get(target)
        if not left or not right:
            continue
        if float(right.get("start") or 0) < float(left.get("finish") or 0) - 1e-6:
            precedence_violations.append([source, target])
    max_finish = max((float(row.get("finish") or 0) for row in assignments.values()), default=0)
    makespan = float((plan.get("orchestration") or {}).get("makespan") or 0)
    critical = list((plan.get("orchestration") or {}).get("critical_path") or [])
    critical_bad_links = [
        [critical[index], critical[index + 1]]
        for index in range(len(critical) - 1)
        if (critical[index], critical[index + 1]) not in set(edge_pairs)
    ]
    return {
        "invalid_edges": invalid_edges,
        "duplicate_edges": duplicate_edges,
        "missing_task_dependency_edges": missing_edges,
        "extra_edges_not_in_tasks": extra_edges,
        "cycle_nodes": cycles,
        "unscheduled_tasks": unscheduled,
        "precedence_violations": precedence_violations,
        "makespan_mismatch": abs(max_finish - makespan) > 1e-6,
        "max_finish": round(max_finish, 6),
        "critical_path_bad_links": critical_bad_links,
    }


def analyze_one(row: dict) -> dict:
    path = CORPUS / row["file"]
    text = path.read_text(encoding="utf-8-sig")
    line_count = text.count("\n") + 1
    started = time.perf_counter()
    record: dict = {
        "id": row["id"],
        "title": row["title"],
        "kind": row["kind"],
        "format": row["format"],
        "repo": row["repo"],
        "revision": row["revision"],
        "license": row["license"],
        "url": row["url"],
        "bytes": len(text.encode("utf-8")),
        "lines": line_count,
        "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
    }
    try:
        bundle = service.generate_from_spec(
            text,
            source_name=row["file"],
            project_name=row["title"],
        )
        plan = bundle.task_plan
        record["elapsed_s"] = round(time.perf_counter() - started, 3)
        source = plan.get("source") or {}
        reqs = list(source.get("requirements") or [])
        tasks = list(plan.get("tasks") or [])
        validation = plan.get("validation_result") or {}
        orchestration = plan.get("orchestration") or {}
        metrics = orchestration.get("metrics") or {}
        dependency = plan.get("dependencies") or {}
        edges = list(dependency.get("edges") or [])
        warnings = list(bundle.warnings or [])
        task_ref_issues = {
            t.get("task_id"): _source_ref_issues(t, text, line_count) for t in tasks
        }
        docs = plan.get("documents") or {}
        dag = _dag_issues(plan)
        route = "generic"
        if any("输入规格缺少标准需求编号" in w for w in warnings):
            route = "fallback_text"
        elif any("规格没有可识别的需求条目" in w for w in warnings):
            route = "fallback_no_requirements"
        record.update({
            "route": route,
            "project": (
                plan.get("summary", {}).get("project")
                if isinstance(plan.get("summary"), dict) else source.get("project_name")
            ) or source.get("project_name"),
            "document_id": source.get("document_id"),
            "source_status": source.get("status"),
            "requirements": len(reqs),
            "acceptance_total": validation.get("acceptance_total"),
            "acceptance_covered": validation.get("acceptance_covered"),
            "requirements_without_acceptance": validation.get("requirements_without_acceptance") or [],
            "tasks": len(tasks),
            "task_titles_at_60_chars": sum(
                1 for t in tasks if len(str(t.get("title") or "")) >= 60
            ),
            "task_acceptance_generic": sum(
                1 for t in tasks
                if "完成并通过验收" in " ".join(t.get("acceptance_criteria") or [])
                or "按验收条件核对" in " ".join(t.get("steps") or [])
            ),
            "source_refs_total": sum(len(t.get("source_refs") or []) for t in tasks),
            "tasks_without_source_refs": sum(1 for t in tasks if not t.get("source_refs")),
            "tasks_quote_not_in_source": sum(
                1 for issues in task_ref_issues.values() if "quote_not_in_source" in issues
            ),
            "tasks_synthetic_source_section": sum(
                1 for issues in task_ref_issues.values() if "synthetic_section" in issues
            ),
            "task_source_ref_issue_examples": [
                {"task_id": task_id, "issues": issues}
                for task_id, issues in task_ref_issues.items() if issues
            ][:8],
            "documents_bytes": {
                "tasks_md": len(str(docs.get("tasks_md") or "")),
                "orchestration_md": len(str(docs.get("orchestration_md") or "")),
            },
            "schema_version": plan.get("schema_version"),
            "plan_version": plan.get("plan_version"),
            "lifecycle": plan.get("lifecycle"),
            "phase_counts": _phase_counts(tasks),
            "verification_tasks": sum(1 for t in tasks if t.get("phase") == "verification"),
            "verification_with_commands": sum(
                1 for t in tasks if t.get("phase") == "verification"
                and (t.get("verification_commands") or t.get("verification_probes"))
            ),
            "implementation_tasks_without_requirement": [
                t.get("task_id") for t in tasks
                if t.get("phase") == "implementation" and not (t.get("requirement_ids") or [])
            ],
            "support_tasks": sum(1 for t in tasks if t.get("support_requirement_ids")),
            "gap_tasks": sum(1 for t in tasks if t.get("verification_gap")),
            "edges": len(edges),
            "dag": dag,
            "tasks_without_assignment": len(dag["unscheduled_tasks"]),
            "makespan": orchestration.get("makespan"),
            "critical_path_length": len(orchestration.get("critical_path") or []),
            "total_effort": metrics.get("total_effort"),
            "avg_parallelism": metrics.get("avg_parallelism"),
            "max_task_effort": max((float(t.get("estimated_effort") or 0) for t in tasks), default=0),
            "duplicate_stable_keys": len({
                t.get("stable_key") for t in tasks if t.get("stable_key")
            }) != len([t.get("stable_key") for t in tasks if t.get("stable_key")]),
            "duplicate_task_ids": not _unique([str(t.get("task_id")) for t in tasks]),
            "passed": validation.get("passed"),
            "structural_passed": validation.get("structural_passed"),
            "execution_ready": validation.get("execution_ready"),
            "score": validation.get("score"),
            "audit_score": validation.get("audit_score"),
            "audit_status": validation.get("audit_status"),
            "readiness_status": validation.get("readiness_status"),
            "readiness_score": validation.get("readiness_score"),
            "release_status": validation.get("release_status"),
            "requirement_coverage": validation.get("requirement_coverage"),
            "acceptance_coverage": validation.get("acceptance_coverage"),
            "unverified_source_refs": len(validation.get("unverified_source_refs") or []),
            "derived_source_refs": validation.get("derived_source_refs"),
            "uncovered_requirements": validation.get("uncovered_requirements") or [],
            "uncovered_acceptance": validation.get("uncovered_acceptance") or [],
            "acceptance_id_collisions": validation.get("acceptance_id_collisions") or [],
            "issues": validation.get("issues") or [],
            "blockers": validation.get("blockers") or [],
            "warnings": warnings,
            "requirement_quality": _requirement_quality(reqs),
            "task_quality": sorted({
                issue for task in tasks
                for issue in _source_ref_issues(task, text, line_count)
            }),
            "duplicate_requirement_ids": not _unique([str(r.get("id")) for r in reqs]),
            "sample_requirements": [
                {"id": r.get("id"), "title": r.get("title"), "acceptance": len(r.get("acceptance") or [])}
                for r in reqs[:12]
            ],
            "sample_tasks": [
                {
                    "id": t.get("task_id"),
                    "phase": t.get("phase"),
                    "title": t.get("title"),
                    "req": t.get("requirement_ids") or [],
                    "acceptance": len(t.get("acceptance_criteria") or []),
                    "source_refs": len(t.get("source_refs") or []),
                    "effort": t.get("estimated_effort"),
                }
                for t in tasks[:15]
            ],
            "task_titles": [t.get("title") for t in tasks],
        })
        # 形式化不一致：passed 但审计/发布门禁未通过。单独列为事实，不擅自判定。
        record["passed_but_not_execution_ready"] = bool(
            record["passed"] and not record["execution_ready"]
        )
    except Exception as exc:  # noqa: BLE001 - 审计需要保留每个失败
        record["elapsed_s"] = round(time.perf_counter() - started, 3)
        record["error"] = f"{type(exc).__name__}: {exc}"
        record["traceback"] = traceback.format_exc(limit=8)
    return record


def aggregate(rows: list[dict]) -> dict:
    ok = [r for r in rows if not r.get("error")]
    failed = [r for r in rows if r.get("error")]
    return {
        "specs": len(rows),
        "ok": len(ok),
        "failed": len(failed),
        "failed_ids": [r["id"] for r in failed],
        "by_route": {route: sum(1 for r in ok if r["route"] == route) for route in sorted({r["route"] for r in ok})},
        "zero_requirements": [r["id"] for r in ok if r["requirements"] == 0],
        "zero_tasks": [r["id"] for r in ok if r["tasks"] == 0],
        "zero_acceptance": [r["id"] for r in ok if (r["acceptance_total"] or 0) == 0],
        "no_verification_task": [r["id"] for r in ok if r["requirements"] and not r["verification_tasks"]],
        "structurally_passed": [r["id"] for r in ok if r["structural_passed"]],
        "execution_ready": [r["id"] for r in ok if r["execution_ready"]],
        "passed_but_not_execution_ready": [r["id"] for r in ok if r["passed_but_not_execution_ready"]],
        "source_ref_issues": [r["id"] for r in ok if r["task_quality"]],
        "requirement_quality_issues": [r["id"] for r in ok if r["requirement_quality"]],
        "duplicate_requirement_ids": [r["id"] for r in ok if r["duplicate_requirement_ids"]],
        "implementation_without_requirement": [
            {"id": r["id"], "task_ids": r["implementation_tasks_without_requirement"]}
            for r in ok if r["implementation_tasks_without_requirement"]
        ],
        "dag_invalid_edges": [r["id"] for r in ok if r["dag"]["invalid_edges"]],
        "dag_duplicate_edges": [r["id"] for r in ok if r["dag"]["duplicate_edges"]],
        "dag_missing_task_edges": [
            {"id": r["id"], "count": len(r["dag"]["missing_task_dependency_edges"])}
            for r in ok if r["dag"]["missing_task_dependency_edges"]
        ],
        "dag_cycles": [r["id"] for r in ok if r["dag"]["cycle_nodes"]],
        "dag_unscheduled": [r["id"] for r in ok if r["dag"]["unscheduled_tasks"]],
        "dag_precedence_violations": [
            {"id": r["id"], "count": len(r["dag"]["precedence_violations"])}
            for r in ok if r["dag"]["precedence_violations"]
        ],
        "dag_makespan_mismatch": [r["id"] for r in ok if r["dag"]["makespan_mismatch"]],
        "dag_critical_path_bad_links": [
            {"id": r["id"], "links": r["dag"]["critical_path_bad_links"]}
            for r in ok if r["dag"]["critical_path_bad_links"]
        ],
        "makespans": [r["makespan"] for r in ok if r["makespan"] is not None],
        "task_counts": [r["tasks"] for r in ok],
        "median_tasks": statistics.median([r["tasks"] for r in ok]) if ok else None,
        "median_audit_score": statistics.median(
            [r["audit_score"] for r in ok if isinstance(r["audit_score"], (int, float))]
        ) if ok else None,
        "total_downloaded_bytes": sum(r["bytes"] for r in rows),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ids", default="", help="逗号分隔的规格 ID；默认全部")
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()
    source_rows = json.loads(SOURCES.read_text(encoding="utf-8"))["specs"]
    if args.ids:
        wanted = {x.strip() for x in args.ids.split(",") if x.strip()}
        source_rows = [r for r in source_rows if r["id"] in wanted]
    if args.limit:
        source_rows = source_rows[: args.limit]
    OUT.mkdir(parents=True, exist_ok=True)
    results = []
    for index, row in enumerate(source_rows, 1):
        print(f"[{index}/{len(source_rows)}] {row['id']} ...", file=sys.stderr, flush=True)
        result = analyze_one(row)
        results.append(result)
        status = "ERR" if result.get("error") else (
            f"req={result['requirements']} tasks={result['tasks']} "
            f"audit={result['audit_score']}/{result['audit_status']}"
        )
        print(f"  {status}  {result.get('elapsed_s')}s", file=sys.stderr, flush=True)
    report = {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "aggregate": aggregate(results), "results": results}
    path = OUT / "audit.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\n写入 {path}")
    print(json.dumps(report["aggregate"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
