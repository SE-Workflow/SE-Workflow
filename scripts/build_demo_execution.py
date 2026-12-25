"""使用内置代码 Agent 真实执行「每日待办」演示计划并固化交付物。"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.shared.config import load_settings  # noqa: E402
from backend.features.task_execution.engine.agent_execution import AgentExecutionManager  # noqa: E402


IGNORE = shutil.ignore_patterns(
    ".git",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "*.pyc",
    ".venv",
    "venv",
)
EXAMPLE_EXTRAS = ("打开与测试说明.md", "start_app.bat", "run_tests.bat")


def print_state(state: dict, last_line: str = "") -> str:
    tasks = state.get("tasks") or {}
    counts: dict[str, int] = {}
    for task in tasks.values():
        status = str(task.get("status") or "pending")
        counts[status] = counts.get(status, 0) + 1
    line = (
        f"status={state.get('status')} phase={state.get('phase')} "
        f"current={state.get('current_task')} tasks={counts} "
        f"events={len(state.get('events') or [])} "
        f"usage={(state.get('usage') or {}).get('total_tokens', 0)}"
    )
    if line != last_line:
        print(line, flush=True)
        return line
    return last_line


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--case-dir", default=str(ROOT / "demo_cases" / "daily-todo")
    )
    parser.add_argument("--max-human-retries", type=int, default=3)
    parser.add_argument("--poll-seconds", type=float, default=2.0)
    args = parser.parse_args()
    case_dir = Path(args.case_dir)
    plan_path = case_dir / "plan.json"
    meta_path = case_dir / "plan_meta.json"
    if not plan_path.exists() or not meta_path.exists():
        print("plan fixture not found; demo plan fixture is required for replay")
        return 1
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    plan_meta = json.loads(meta_path.read_text(encoding="utf-8"))
    plan_id = str(plan_meta.get("plan_id") or plan.get("meta", {}).get("plan_id") or "")
    if not plan_id:
        print("missing plan id")
        return 2
    plan.setdefault("meta", {}).pop("demo_case", None)
    settings = replace(load_settings(), execution_backend="agent")
    if not settings.coding_configured:
        print("coding model is not configured")
        return 3
    manager = AgentExecutionManager(
        settings=settings,
        workspace_root=settings.workspace_root,
        # 这个脚本构建 examples/ 下的内置案例，不是正常任务交付物；
        # 不要在 deliverables/ 下再保存一份，避免案例和普通交付物混在一起。
        publish_deliverables=False,
    )
    state = manager.start(plan_id, plan)
    last_line = print_state(state)
    human_rounds = 0
    while True:
        time.sleep(args.poll_seconds)
        state = manager.get(plan_id)
        if state is None:
            print("execution session lost")
            return 4
        last_line = print_state(state, last_line)
        status = state.get("status")
        if status == "waiting_human":
            human = state.get("human") or {}
            print(
                "HUMAN:",
                human.get("task_id"),
                human.get("problem"),
                human.get("detail"),
                flush=True,
            )
            if human_rounds >= args.max_human_retries:
                print("reached max human retries; leaving for inspection", flush=True)
                return 5
            human_rounds += 1
            manager.decide(
                plan_id,
                "retry",
                "演示构建操作者复核失败项后要求重新执行当前任务。",
            )
            continue
        if status in {"completed", "failed", "completed_with_issues", "cancelled"}:
            break
    if state.get("status") != "completed":
        print("execution did not complete successfully", state.get("status"), flush=True)
        print(json.dumps(state.get("delivery"), ensure_ascii=False, indent=2)[:4000])
        # 记录失败现场，便于诊断；不覆盖已通过验收的交付目录。
        (case_dir / "execution_failed.json").write_text(
            json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return 6
    workspace = Path(state.get("workspace") or "")
    if not workspace.is_absolute():
        workspace = ROOT / workspace
    if not workspace.is_dir():
        print("workspace missing", workspace)
        return 7
    destination = ROOT / "examples" / "daily-todo"
    preserved_extras: dict[str, bytes] = {}
    for name in EXAMPLE_EXTRAS:
        extra = destination / name
        if extra.is_file():
            preserved_extras[name] = extra.read_bytes()
    if destination.exists():
        resolved = destination.resolve()
        if ROOT.resolve() not in resolved.parents:
            print("refusing to delete destination outside project", resolved)
            return 8
        shutil.rmtree(resolved)
    destination.mkdir(parents=True, exist_ok=True)
    shutil.copytree(workspace, destination, ignore=IGNORE, dirs_exist_ok=True)
    for name, content in preserved_extras.items():
        (destination / name).write_bytes(content)
    fixture = dict(state)
    fixture["workspace"] = "examples/daily-todo"
    fixture.setdefault("workspace_meta", {})["root"] = str(destination)
    fixture["execution_record"] = "demo_cases/daily-todo/execution.json"
    (case_dir / "execution.json").write_text(
        json.dumps(fixture, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    case = {
        "id": "daily-todo",
        "title": "每日待办",
        "summary": "一个单用户本地待办应用首版：任务增删改、完成标记、页面打开时的一次性提醒和 SQLite 持久化；"
        "从需求讨论、任务分解、Agent 编排一路到真实代码与交付物。",
        "steps": [
            "需求讨论回放",
            "首版任务分解与 Agent 编排",
            "内置代码 Agent 真实执行",
            "独立验收与可运行交付物",
        ],
        "scope": "mvp",
        "scope_note": "需求讨论保留完整记录；本案例代码执行聚焦用户确认的首版 MVP：任务增删改、完成标记、页面打开时的一次性提醒与 SQLite 持久化。",
        "deliverable_label": "Flask + SQLite 可运行应用",
        "workspace": "examples/daily-todo",
        "requirement_run_id": plan_meta.get("requirement_run_id"),
        "plan_id": plan_id,
        "execution_run_id": state.get("run_id"),
    }
    (case_dir / "case.json").write_text(
        json.dumps(case, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("copied deliverable to", destination, flush=True)
    print(
        "tasks:",
        state.get("summary", {}).get("completed"),
        "/",
        state.get("summary", {}).get("total"),
        "delivery:",
        (state.get("delivery") or {}).get("status"),
        flush=True,
    )
    print("execution fixture written to", case_dir / "execution.json", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
