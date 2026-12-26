"""M5 V2 阻塞修复提案协议：提案不直接改工件，人工确认后才应用并继续执行。"""

from copy import deepcopy
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from graph_fixture import REVIEW, graph, sample
from test_task_refinement import model, replies
from test_review_convergence import opinion, response
from taskplan_service import start_workflow
from taskplan_service.graph_workflow import Workflow, initial

SEMANTIC_BLOCK = {
    "passed": False,
    "summary": "发现阻塞",
    "blockers": ["AC-003 无法验证"],
    "warnings": [],
    "items": [
        {
            "item_id": "R1",
            "type": "logic_gap",
            "severity": "blocker",
            "nodes": ["DES-001"],
            "message": "AC-003 无法验证",
            "fix_suggestion": "补充可验证的拒绝结果",
        }
    ],
}

OVERLAP = response(opinion("responsibility_overlap", "T02", "T03", message="职责重叠需明确边界"))


def transition(row, action, **kwargs):
    request = {
        **dict(action=action, actor="测试", reason="确认修复", confirmed=True),
        **kwargs,
    }
    return Workflow(model=model()).run(initial(row, request, row), request, row)


def blocked_semantics():
    with replies(SEMANTIC_BLOCK):
        row = start_workflow(sample(), model=model(), test=True)
    assert row["status"] == "blocked" and row["problem"]["stage_id"] == "semantics"
    return row


def blocked_review():
    with replies(REVIEW, graph(), OVERLAP):
        row = start_workflow(sample(), model=model(), test=True)
    assert row["status"] == "blocked" and row["problem"]["stage_id"] == "review"
    return row


def test_sdd_repair_is_proposal_then_confirmed_and_continues():
    blocked = blocked_semantics()
    before_spec = blocked["input"]["spec_text"]
    repaired_spec = before_spec.replace(
        "**职责**\n",
        "**职责**\n\n- 明确拒绝路径的可验证结果，保持既有需求与验收边界。\n",
        1,
    )
    assert repaired_spec != before_spec
    proposal = {
        "status": "proposal",
        "target": "sdd",
        "summary": "补齐拒绝路径说明",
        "content": repaired_spec,
        "questions": [],
    }
    with replies(proposal) as calls:
        waiting = transition(blocked, "repair")
    assert waiting["status"] == "awaiting_repair_confirmation"
    assert waiting["problem"] is None
    assert waiting["input"]["spec_text"] == before_spec  # 确认前不改正式工件
    assert waiting["repair"]["status"] == "proposal"
    assert waiting["repair"]["content"] == repaired_spec
    assert waiting["history"][-1]["action"] == "repair"
    assert calls.call_count == 1
    request = json.loads(calls.call_args_list[0].args[1][1]["content"])
    assert request["target"] == "sdd" and request["base_artifact"] == before_spec

    with replies(REVIEW, graph(), REVIEW) as calls:
        done = transition(waiting, "repair_confirm", repair_id=waiting["repair"]["id"])
    assert done["status"] == "waiting_confirmation", done["problem"]
    assert done["input"]["spec_text"] == repaired_spec
    assert done["graph"]["tasks"][0]["task_id"] == "T01"
    assert done["repair"] is None
    assert done["history"][-1]["action"] == "repair_confirm"
    assert done["history"][-1]["repair"]["decision"]["actor"] == "测试"
    assert calls.call_count == 3


def test_graph_repair_question_answer_reject_and_confirm_continue():
    blocked = blocked_review()
    old_graph = deepcopy(blocked["graph"])
    questions = {
        "status": "needs_human",
        "target": "graph",
        "summary": "需要确认 T02 与 T03 的职责边界",
        "content": None,
        "questions": ["T02 与 T03 各自负责什么？"],
    }
    with replies(questions) as calls:
        asked = transition(blocked, "repair")
    assert asked["status"] == "awaiting_repair_input"
    assert asked["problem"] is None
    assert asked["graph"] == old_graph
    assert asked["repair"]["questions"] == questions["questions"]
    assert calls.call_count == 1
    assert json.loads(calls.call_args_list[0].args[1][1]["content"])["base_artifact"] == old_graph

    fixed = graph()
    fixed["tasks"][1]["task_description"] += "，仅负责会话校验，不处理订单过滤"
    proposal1 = {
        "status": "proposal",
        "target": "graph",
        "summary": "明确 T02 职责边界",
        "content": fixed,
        "questions": [],
    }
    with replies(proposal1) as calls:
        proposed = transition(
            asked,
            "repair_answer",
            answers=["T02 仅负责会话校验，T03 负责 CSV 序列化与订单过滤"],
            repair_id=asked["repair"]["id"],
        )
    assert proposed["status"] == "awaiting_repair_confirmation"
    assert proposed["graph"] == old_graph  # 提案确认前不替换正式任务图
    first_content = deepcopy(proposed["repair"]["content"])
    assert first_content["tasks"][1]["task_description"].endswith("不处理订单过滤")
    assert first_content["tasks"][1]["source_refs"][0]["line"] != 888
    payload = json.loads(calls.call_args_list[0].args[1][1]["content"])
    assert payload["feedback_history"]["answers"][0]["answers"][0].startswith("T02 仅负责")
    assert payload["base_artifact"] == old_graph

    fixed2 = deepcopy(fixed)
    fixed2["tasks"][1]["task_description"] += "，并保留全部既有验收"
    proposal2 = {
        "status": "proposal",
        "target": "graph",
        "summary": "保留既有验收并明确职责边界",
        "content": fixed2,
        "questions": [],
    }
    with replies(proposal2) as calls:
        revised = transition(
            proposed,
            "repair_reject",
            feedback="请保留全部既有验收标准",
            repair_id=proposed["repair"]["id"],
        )
    assert revised["status"] == "awaiting_repair_confirmation"
    assert revised["repair"]["rejections"][0]["feedback"] == "请保留全部既有验收标准"
    assert revised["repair"]["content"]["tasks"][1]["task_description"].endswith("并保留全部既有验收")
    assert revised["graph"] == old_graph
    reject_payload = json.loads(calls.call_args_list[0].args[1][1]["content"])
    assert reject_payload["base_kind"] == "prior_proposal"
    assert reject_payload["base_artifact"] == first_content
    assert reject_payload["feedback_history"]["rejections"][0]["feedback"] == "请保留全部既有验收标准"

    with replies(REVIEW) as calls:
        accepted = transition(
            revised,
            "repair_confirm",
            repair_id=revised["repair"]["id"],
            reason="确认修改并继续",
        )
    assert accepted["status"] == "waiting_confirmation", accepted["problem"]
    assert accepted["graph"] == revised["repair"]["content"]
    assert accepted["graph"]["tasks"][1]["task_description"].endswith("并保留全部既有验收")
    assert accepted["graph_hash"]
    assert accepted["repair"] is None
    assert accepted["history"][-1]["repair"]["decision"]["reason"] == "确认修改并继续"
    assert calls.call_count == 1
    assert accepted["stages"]["review"]["revision"] == accepted["revision"]
    assert accepted["stages"]["input"]["revision"] == accepted["revision"]


def test_repair_cancel_restores_original_problem():
    blocked = blocked_review()
    questions = {
        "status": "needs_human",
        "target": "graph",
        "summary": "需要补充信息",
        "content": None,
        "questions": ["请补充说明"],
    }
    with replies(questions):
        asked = transition(blocked, "repair")
    cancelled = transition(asked, "repair_cancel", actor="测试")
    assert cancelled["status"] == "blocked"
    assert cancelled["problem"] == blocked["problem"]
    assert cancelled["repair"] is None
    assert cancelled["graph"] == blocked["graph"]
    assert cancelled["history"][-1]["repair"]["status"] == "cancelled"


def test_input_stage_block_repair_can_rebuild_valid_sdd_and_continue():
    broken = deepcopy(sample())
    broken["spec_text"] = "# 无效规格\n\n缺少需求与设计模块。"
    blocked = start_workflow(broken, model=model(), test=True)
    assert blocked["status"] == "blocked" and blocked["problem"]["stage_id"] == "input"
    assert blocked["source"] is None
    repaired_text = sample()["spec_text"]
    proposal = {
        "status": "proposal",
        "target": "sdd",
        "summary": "恢复完整 SDD 结构",
        "content": repaired_text,
        "questions": [],
    }
    with replies(proposal):
        waiting = transition(blocked, "repair")
    assert waiting["status"] == "awaiting_repair_confirmation"
    with replies(REVIEW, graph(), REVIEW):
        done = transition(waiting, "repair_confirm", repair_id=waiting["repair"]["id"])
    assert done["status"] == "waiting_confirmation", done["problem"]
    assert done["input"]["spec_text"] == repaired_text
    assert done["source"]["metadata"]


def test_upstream_module1_version_is_not_rewritten_by_m5_repair():
    blocked = blocked_semantics()
    row = deepcopy(blocked)
    row["input"]["run_id"] = "run-upstream"
    row["input"].pop("spec_text", None)
    with pytest.raises(ValueError, match="模块 1 审批版本"):
        transition(row, "repair")


def test_sdd_repair_supports_minimal_edits_without_full_rewrite():
    blocked = blocked_semantics()
    before_spec = blocked["input"]["spec_text"]
    anchor = "**职责**\n"
    assert before_spec.count(anchor) >= 1
    proposal = {
        "status": "proposal",
        "target": "sdd",
        "summary": "通过最小补丁补齐拒绝路径说明",
        "content": None,
        "edits": [
            {
                "old_text": anchor,
                "new_text": anchor + "\n- 明确拒绝路径的可验证结果，保持既有需求与验收边界。\n",
                "reason": "补充可验证的拒绝结果",
            }
        ],
        "questions": [],
    }
    with replies(proposal) as calls:
        waiting = transition(blocked, "repair")
    assert waiting["status"] == "awaiting_repair_confirmation", waiting.get("problem")
    assert waiting["input"]["spec_text"] == before_spec
    assert waiting["repair"]["content"] != before_spec
    assert "明确拒绝路径的可验证结果" in waiting["repair"]["content"]
    request = json.loads(calls.call_args_list[0].args[1][1]["content"])
    assert request["base_artifact"] == before_spec
    with replies(REVIEW, graph(), REVIEW):
        done = transition(waiting, "repair_confirm", repair_id=waiting["repair"]["id"])
    assert done["status"] == "waiting_confirmation", done.get("problem")
    assert "明确拒绝路径的可验证结果" in done["input"]["spec_text"]


def test_sdd_repair_rejects_ambiguous_edit():
    blocked = blocked_semantics()
    proposal = {
        "status": "proposal",
        "target": "sdd",
        "summary": "补丁锚点不唯一",
        "content": None,
        "edits": [{"old_text": "GET /orders.csv", "new_text": "GET /orders.csv", "reason": "测试歧义锚点"}],
        "questions": [],
    }
    with replies(proposal, proposal) as calls:
        failed = transition(blocked, "repair")
    assert failed["status"] == "blocked"
    assert "唯一出现" in failed["problem"]["repair_error"]
    assert failed["problem"]["stage_id"] == "semantics"
    assert calls.call_count == 2


def test_failed_repair_request_keeps_original_problem_for_retry():
    from spec2plan.plugins.model_review.client import LLMError
    from unittest.mock import patch

    blocked = blocked_semantics()
    original = deepcopy(blocked["problem"])
    with patch(
        "taskplan_service.graph_model.chat_completion",
        side_effect=LLMError("model_network", "远程主机强迫关闭连接"),
    ):
        failed = transition(blocked, "repair")
    assert failed["status"] == "blocked"
    assert failed["problem"]["stage_id"] == original["stage_id"]
    assert failed["problem"]["detail"] == original["detail"]
    assert "远程主机强迫关闭连接" in failed["problem"]["repair_error"]
    assert failed["history"][-1]["repair"]["status"] == "failed"
    assert failed["repair"] is None

    repaired_spec = blocked["input"]["spec_text"].replace(
        "**职责**\n", "**职责**\n\n- 明确拒绝路径的可验证结果。\n", 1
    )
    with replies(
        {
            "status": "proposal",
            "target": "sdd",
            "summary": "重试修复",
            "content": repaired_spec,
            "questions": [],
        }
    ) as calls:
        retried = transition(failed, "repair")
    assert retried["status"] == "awaiting_repair_confirmation"
    payload = json.loads(calls.call_args_list[0].args[1][1]["content"])
    assert payload["problem"]["detail"] == original["detail"]
    assert "repair_error" not in payload["problem"]


def test_repair_answer_must_cover_all_questions():
    blocked = blocked_review()
    questions = {
        "status": "needs_human",
        "target": "graph",
        "summary": "需要补充信息",
        "content": None,
        "questions": ["问题一", "问题二"],
    }
    with replies(questions):
        asked = transition(blocked, "repair")
    with pytest.raises(ValueError, match="逐项回答全部"):
        transition(asked, "repair_answer", answers=["只回答一题"])


def test_graph_repair_retry_receives_all_handoff_errors():
    broken = graph()
    broken["tasks"][0]["task_outputs"].append("仅输出简称")
    broken["dependencies"][0]["predecessor_deliverable"] = "仅输出简称"
    broken["dependencies"].pop()
    with replies(REVIEW, broken):
        blocked = start_workflow(sample(), model=model(), test=True)
    assert blocked["status"] == "blocked"
    assert blocked["problem"]["stage_id"] == "dag"
    assert "共 2 项依赖与交接错误" in blocked["problem"]["detail"]

    still_bad = deepcopy(broken)
    fixed = graph()
    bad_proposal = {
        "status": "proposal",
        "target": "graph",
        "summary": "仍未修完交接",
        "content": still_bad,
        "questions": [],
    }
    good_proposal = {
        "status": "proposal",
        "target": "graph",
        "summary": "补齐全部交接并对齐 deliverables",
        "content": fixed,
        "questions": [],
    }
    with replies(bad_proposal, good_proposal) as calls:
        repaired = transition(blocked, "repair")
    assert repaired["status"] == "awaiting_repair_confirmation", repaired.get("problem")
    assert calls.call_count == 2
    retry_payload = json.loads(calls.call_args_list[1].args[1][1]["content"])
    err_text = retry_payload["output_validation_error"]
    assert "共 2 项依赖与交接错误" in err_text
    assert "仅出现在 task_outputs" in err_text
    assert "缺少前置交付物" in err_text