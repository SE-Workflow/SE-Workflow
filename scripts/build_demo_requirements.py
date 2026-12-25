"""生成并完成「每日待办」演示案例的需求流程（真实模型）。

这个脚本是案例构建工具，不属于运行时依赖。它通过平台现有 API 驱动
Idea2Req 的六阶段流程：创建真实模型 run、在人工门按预设边界作出决定，
直到设计规格冻结或流程失败。内容仍由模型生成，脚本只负责“操作者”动作。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.main import app  # noqa: E402


IDEA = """名称：每日待办
背景：个人日常任务经常分散在便签、聊天记录和临时提醒里，容易遗漏。需要一个打开就能用的本地待办网页应用。
目标：提供一个单用户本地网页应用，在一个页面里新增、编辑、删除和完成日常任务；任务可以设置一个指定日期时间的提醒，页面打开时触发浏览器通知和页内提醒；数据保存在本地 SQLite，刷新或重启应用后不丢失。
用户：需要简单管理每日待办的个人用户。
痛点：任务分散、修改麻烦、容易忘记指定时间要做的事。
场景：早上列出当天待办，工作过程中修改或勾选完成，为需要记住的任务设置提醒。
范围：首版包含任务新增、编辑、删除、完成与取消完成标记，每个任务一个一次性日期时间提醒，浏览器通知、页内提醒，SQLite 持久化，中文界面，自动化测试和 README。
约束：Flask + SQLite + 原生前端；单用户本地运行；提醒只在页面打开时生效，关闭页面或应用后不触发；不依赖外部服务；不提供账号登录、多人协作、重复提醒、优先级、搜索、排序和界面内预览。
验收：能够新增、编辑、删除任务；能够勾选完成并取消完成标记；能够为任务设置未来的一次性提醒，页面打开时到点提醒，关闭页面不提醒；任务在重启后仍然存在；任务包含标题、备注、提醒时间和完成状态；自动化测试通过，README 说明如何启动。
干系人：个人用户（验收人）、演示流程操作者。
"""

ACTOR = "演示案例流程"
HUMAN_GATES = {
    "WAITING_FOR_USER",
    "HUMAN_ESCALATION",
    "PROPOSAL_APPROVAL",
    "REVIEW_APPROVAL",
    "HUMAN_APPROVAL",
    "DESIGN_APPROVAL",
}


def request_id() -> str:
    return hashlib.sha256(b"se-workflow/demo/daily-todo/requirements/v1").hexdigest()[:32]


def choose_action(data: dict) -> tuple[str, str, dict] | None:
    state = data.get("state") or {}
    stage = state.get("stage")
    actions = list(data.get("actions") or [])
    extra: dict = {}

    if stage == "COMPLETED":
        return None
    if not actions:
        return None
    if stage == "WAITING_FOR_USER":
        if "accept-idea" in actions:
            return (
                "accept-idea",
                "按原始想法给出的首版边界进入多方讨论；未明确的细节在讨论中记录为假设。",
                extra,
            )
        if "clarify" in actions:
            return (
                "clarify",
                "首版只做单用户本地待办网页应用：Flask + SQLite + 原生前端，单用户，"
                "支持任务增删改、完成标记和页面打开时的一次性日期时间提醒；"
                "不做账号、协作、重复提醒、优先级、搜索、排序、外部服务。",
                extra,
            )
    if stage == "HUMAN_ESCALATION":
        if "decide" in actions:
            return (
                "decide",
                "首版边界按原始想法执行：单用户本地 Web 应用，不引入账号、协作、重复提醒或外部服务；"
                "剩余不确定事项记录为假设，不阻塞首版验收。",
                extra,
            )
    if stage == "PROPOSAL_APPROVAL":
        if "approve-proposal" in actions:
            return (
                "approve-proposal",
                "方案符合首版范围和技术约束，确认进入独立评审。",
                extra,
            )
    if stage == "REVIEW_APPROVAL":
        if "approve-review" in actions:
            return (
                "approve-review",
                "已核对独立评审结论和未决问题，确认进入需求规格生成。",
                extra,
            )
        if "reject-review" in actions:
            return (
                "reject-review",
                "评审仍有未关闭的问题，请按评审意见修订方案后重新评审。",
                extra,
            )
        if "return-discussion" in actions:
            active = [
                entry["decision_id"]
                for entry in (state.get("meeting") or {}).get("consensus", [])
                if entry.get("status") == "confirmed"
            ]
            cards = state.get("scorecards") or []
            needed: list[str] = []
            if cards:
                for review in cards[-1].get("reviews", []):
                    for issue in review.get("issues", []):
                        if issue.get("status") != "open":
                            continue
                        change = issue.get("change_request") or {}
                        for source_id in change.get("source_ids", []):
                            if source_id in active and source_id not in needed:
                                needed.append(source_id)
            if needed:
                extra["decision_id"] = needed[0]
            return (
                "return-discussion",
                "评审提出了需要确认的范围或约束变化，回到讨论核对后继续。",
                extra,
            )
    if stage == "HUMAN_APPROVAL":
        if "approve" in actions:
            return (
                "approve",
                "已核对需求规格、追溯矩阵和校验结果，确认通过并冻结需求。",
                extra,
            )
        if "reject-spec" in actions:
            return (
                "reject-spec",
                "请修复校验反馈中的问题，并重新生成可追溯的需求规格。",
                extra,
            )
    if stage == "DESIGN_APPROVAL":
        if "approve-design" in actions:
            return (
                "approve-design",
                "已核对设计规格与冻结需求的追溯关系，确认通过并冻结设计。",
                extra,
            )
        if "reject-design" in actions:
            return (
                "reject-design",
                "请按设计校验反馈修订设计规格。",
                extra,
            )
    return None


def wait_not_busy(client, run_id: str, timeout: float = 1800.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"/api/requirements/runs/{run_id}")
        if response.status_code == 200:
            data = response.get_json()
            if not data.get("busy"):
                return data
        time.sleep(1.0)
    raise TimeoutError("等待需求流程进入下一人工节点超时")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--request-id", default=request_id())
    parser.add_argument("--max-steps", type=int, default=40)
    args = parser.parse_args()
    client = app.test_client()
    rid = args.request_id
    from uuid import NAMESPACE_URL, uuid5

    run_id = uuid5(NAMESPACE_URL, "se-workflow/requirements/" + rid).hex
    print(f"requirements run_id = {run_id}")
    existing = client.get(f"/api/requirements/runs/{run_id}")
    if existing.status_code != 200:
        created = client.post(
            "/api/requirements/runs",
            json={"idea": IDEA, "mode": "model", "request_id": rid},
        )
        print("create", created.status_code, created.get_json())
        if created.status_code not in {200, 202}:
            return 1
    for step in range(1, args.max_steps + 1):
        data = wait_not_busy(client, run_id)
        state = data.get("state") or {}
        stage = state.get("stage")
        actions = list(data.get("actions") or [])
        print(f"step {step}: stage={stage} busy={data.get('busy')} actions={actions}", flush=True)
        if stage == "COMPLETED":
            print("COMPLETED", flush=True)
            path = ROOT / "demo_cases" / "daily-todo"
            path.mkdir(parents=True, exist_ok=True)
            (path / "requirements_state.json").write_text(
                json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            (path / "requirements_meta.json").write_text(
                json.dumps(
                    {
                        "run_id": run_id,
                        "idea": IDEA,
                        "handoff": data.get("handoff"),
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            return 0
        if stage == "CANCELLED":
            print("CANCELLED", state.get("error"))
            return 2
        if stage == "FAILED":
            if not data.get("can_resume"):
                print("FAILED and not recoverable:", state.get("error"))
                return 3
            payload = {}
            budget = data.get("retry_budget")
            if budget:
                payload["max_stage_calls"] = max(900, int(budget.get("used") or 0) + 300)
            print("retry failed stage:", payload, state.get("error"), flush=True)
            response = client.post(f"/api/requirements/runs/{run_id}/resume", json=payload)
            print("resume", response.status_code, response.get_json() if response.status_code >= 400 else "")
            continue
        if (
            data.get("can_resume")
            and stage not in HUMAN_GATES
            and (not actions or actions == ["cancel"])
        ):
            print("resuming interrupted stage", stage, flush=True)
            response = client.post(f"/api/requirements/runs/{run_id}/resume", json={})
            print("resume", response.status_code, response.get_json() if response.status_code >= 400 else "")
            continue
        gate = data.get("gate") or {}
        choice = choose_action(data)
        if choice is None:
            print("NO ACTION CHOICE; snapshot keys:", sorted(data.keys()), flush=True)
            return 4
        action, note, extra = choice
        payload = {"action": action, "actor": ACTOR, "note": note, **extra}
        payload.update(gate)
        response = client.post(f"/api/requirements/runs/{run_id}/respond", json=payload)
        if response.status_code != 200:
            print(
                "respond failed",
                response.status_code,
                response.get_json(),
                "gate=", gate,
                "extra=", extra,
                flush=True,
            )
            return 5
        print("action:", action, flush=True)
    print("reached max steps")
    return 6


if __name__ == "__main__":
    raise SystemExit(main())
