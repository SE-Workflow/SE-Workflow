"""为「每日待办」演示案例生成首版 MVP 任务计划。

需求讨论阶段保留真实模型完整产物；实际代码执行聚焦用户确认的首版范围：
增删改任务、完成标记、页面打开时的一次性提醒和 SQLite 持久化。本脚本把
这份首版规格交给 M5，登记验收契约后生成可执行的 TaskPlan，并固化展示用
计划。需求讨论、任务分解、编排、执行仍由平台既有页面串联展示。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.main import app, store  # noqa: E402
from backend.shared.engine.taskplan_bridge import plan_from_taskplan  # noqa: E402
import backend.features.task_planning.adapter  # noqa: E402, F401
from spec2plan.pipeline import GenerationOptions  # noqa: E402
from taskplan_service import service  # noqa: E402

COMMAND = "python -m pytest -q"
ENVIRONMENT = "项目根目录，已安装项目依赖"

ACCEPTANCE = {
    "FR-001": "任务列表能显示任务；创建后任务出现在列表中；编辑后标题、备注和提醒时间更新；删除后任务不再显示。",
    "FR-002": "勾选完成后任务显示已完成状态并持久化；再次操作可恢复未完成；刷新与重启后状态保持。",
    "FR-003": "任务可保存一个提醒时间；页面打开时到点只触发一次页内提醒并尝试浏览器通知；关闭页面不触发，重新打开不补发过期提醒。",
    "FR-004": "应用可在 127.0.0.1:5050 打开中文页面；任务保存在 SQLite 文件，重启 Flask 进程后任务和完成状态仍在。",
    "FR-005": "README 提供启动步骤；python -m pytest -q 通过，覆盖增删改、完成切换、持久化和页面打开时的提醒逻辑。",
    "NFR-001": "项目仅使用 Flask、SQLite 与原生前端，不要求登录、不依赖外部服务，不包含重复提醒、优先级、搜索和排序。",
}


def mvp_plan_id() -> str:
    return hashlib.sha256(
        b"se-workflow/demo/daily-todo/mvp-plan/v1"
    ).hexdigest()[:32]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case-dir", default=str(ROOT / "demo_cases" / "daily-todo"))
    parser.add_argument("--plan-id", default=mvp_plan_id())
    parser.add_argument("--granularity", choices=("coarse", "medium", "fine"), default="coarse")
    args = parser.parse_args()
    case_dir = Path(args.case_dir)
    spec_path = case_dir / "mvp_spec.md"
    spec_text = spec_path.read_text(encoding="utf-8-sig")
    requirements_meta_path = case_dir / "requirements_meta.json"
    requirement_run_id = ""
    if requirements_meta_path.is_file():
        requirement_run_id = str(
            (json.loads(requirements_meta_path.read_text(encoding="utf-8-sig")) or {}).get(
                "run_id"
            )
            or ""
        )
    contract = {
        "source": "每日待办首版验收契约",
        "requirements": {
            req_id: [
                {
                    "text": text,
                    "method": "Test",
                    "commands": [COMMAND],
                    "environment": ENVIRONMENT,
                }
            ]
            for req_id, text in ACCEPTANCE.items()
        },
    }
    bundle = service.generate_from_spec(
        spec_text,
        project_name="每日待办",
        source_name="daily-todo-mvp.md",
        plan_id=args.plan_id,
        options=GenerationOptions(
            acceptance_contract=contract,
            acceptance_contract_label="每日待办首版验收契约",
            granularity=args.granularity,
        ),
    )
    task_plan = bundle.task_plan
    validation = task_plan.get("validation_result") or {}
    print(
        "initial validation:",
        {key: validation.get(key) for key in (
            "passed",
            "execution_ready",
            "audit_status",
            "release_status",
            "readiness_status",
            "requirement_coverage",
            "acceptance_total",
            "acceptance_covered",
        )},
        "tasks",
        len(task_plan.get("tasks") or []),
        flush=True,
    )
    if not validation.get("passed"):
        print("task plan structural validation failed")
        return 3
    studio = plan_from_taskplan(task_plan)
    studio.setdefault("meta", {})
    studio["meta"]["engine_label"] = "首版范围 · Spec2Plan 任务分解与编排"
    studio["meta"]["plan_id"] = args.plan_id
    if requirement_run_id:
        studio["meta"]["source_requirement_run_id"] = requirement_run_id
    store.save(args.plan_id, studio)
    if validation.get("execution_gate", {}).get("requires_human_approval"):
        client = app.test_client()
        approval = client.post(
            f"/api/plan/{args.plan_id}/approval",
            json={
                "reviewer": "演示案例验收人",
                "scope": "每日待办首版 MVP 整体验收",
                "note": "演示案例预生成时人工核对首版范围、验收条件与验证入口后放行。",
                "basis": "演示案例构建脚本；验证入口已显式登记，但尚未执行验收。",
            },
        )
        approval_payload = approval.get_json() or {}
        print(
            "approval",
            approval.status_code,
            approval_payload.get("error") or approval_payload.get("code") or "ok",
            flush=True,
        )
        if approval.status_code != 200:
            return 4
    plan = store.get(args.plan_id)
    if not isinstance(plan, dict):
        print("plan was not saved")
        return 5
    validation = (plan.get("task_decomposition") or {}).get("validation_result") or {}
    if not validation.get("execution_ready"):
        print("plan is still not execution ready", validation.get("guidance"))
        print(
            "release blockers:",
            (validation.get("release_baseline") or {}).get("blockers"),
        )
        return 6
    plan.setdefault("meta", {})["plan_id"] = args.plan_id
    (case_dir / "plan.json").write_text(
        json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (case_dir / "plan_meta.json").write_text(
        json.dumps(
            {
                "plan_id": args.plan_id,
                "requirement_run_id": requirement_run_id,
                "scope": "mvp",
                "task_count": len(plan.get("nodes") or []),
                "validation": validation,
                "acceptance_contract": contract,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    verification_plan = {
        "source": contract["source"],
        "requirements": {
            req_id: {
                "method": entries[0]["method"],
                "statement": entries[0]["text"],
                "commands": list(entries[0]["commands"]),
                "environment": entries[0]["environment"],
            }
            for req_id, entries in contract["requirements"].items()
            if entries
        },
    }
    (case_dir / "verification_plan.json").write_text(
        json.dumps(verification_plan, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(
        "saved MVP plan fixture with",
        len(plan.get("nodes") or []),
        "tasks; execution_ready =",
        validation.get("execution_ready"),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
