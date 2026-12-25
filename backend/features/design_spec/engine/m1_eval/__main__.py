"""File-based adapter for the quality runner. No model calls, approvals or test execution."""
import argparse
import json
from pathlib import Path

from . import load_cases, score


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def summarize(cases, reports):
    modes = {r["mode"] for r in reports}
    if len(modes) != 1:
        raise ValueError("不要混合模拟和模型结果")
    metrics = {}
    for key in reports[0]["metrics"]:
        rows = [r["metrics"][key] for r in reports]
        hit, total = sum(r["matched"] for r in rows), sum(r["total"] for r in rows)
        metrics[key] = {"matched": hit, "total": total, "ratio": hit / total if total else None}
    stages = {}
    for key in reports[0]["stages"]:
        stages[key] = {field: round(sum(r["stages"][key][field] for r in reports), 4)
                       for field in ("calls", "input_tokens", "output_tokens", "active_seconds",
                                     "issues", "open_issues", "verified_closures", "automatic_revisions")}
    return {"dataset": cases[0].dataset, "mode": reports[0]["mode"], "projects": len(reports),
            "tests_indexed": sum(len(c.tests) for c in cases), "metrics": metrics, "stages": stages,
            "runner_reports": sum(r["downstream"] is not None for r in reports)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "score"))
    parser.add_argument("dataset", choices=("RepoGenesis", "E2EDev"))
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--runs", type=Path, help="Root of extracted M1 exports")
    parser.add_argument("--runner", type=Path, help="Optional external test results")
    parser.add_argument("--case", help="Select exactly one project")
    args = parser.parse_args()
    if args.action == "score" and not args.runs:
        parser.error("score requires --runs")
    cases = [c for c in load_cases(args.source, args.dataset) if not args.case or c.case_id == args.case]
    if not cases:
        parser.error("unknown case")
    reports = []
    for case in cases:
        rel = Path(case.dataset) / case.case_id
        if args.action == "prepare":
            write(args.output / rel / "request.json", case.request())
            write(args.output / rel / "manifest.json", case.manifest())
        else:
            runner = json.loads((args.runner / rel / "results.json").read_bytes()) if args.runner else None
            report = score(case, args.runs / rel, runner)
            write(args.output / rel / "report.json", report)
            reports.append(report)
    if reports:
        summary = summarize(cases, reports)
        dest = args.output / args.dataset
        if args.case:
            dest = dest / args.case
        write(dest / "summary.json", summary)
    print(f"{args.dataset} {args.action} {len(cases)}")


if __name__ == "__main__":
    main()
