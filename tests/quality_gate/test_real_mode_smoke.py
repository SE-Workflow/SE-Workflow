"""M6 真实 LLM 模式冒烟测试。

默认跳过：这些用例会真实调用大模型并产生费用。显式设置环境变量 `SE_REAL_SMOKE=1`
并配好密钥后才执行。

存在的原因：其余 700 多个用例在清空密钥的条件下也能全绿，说明真实链路此前
没有任何自动化覆盖——真实模式特有的缺陷因此可以长期留在主干。本文件专门覆盖
「只有真实模型才会暴露」的三段：结构化输出契约、真实分解质量、编排报告完整性。
"""
import asyncio
import os
from pathlib import Path

import pytest

from backend.shared.config import MAX_TASKS, MIN_TASKS
from backend.shared.engine import generate

REPO_ROOT = Path(__file__).resolve().parents[2]
REQUIREMENT = "校园二手交易平台：学生发布闲置、按校区和分类搜索、站内私聊议价、线下自提"

pytestmark = pytest.mark.skipif(
    os.getenv("SE_REAL_SMOKE") != "1",
    reason="真实模式冒烟需显式设置 SE_REAL_SMOKE=1（会实际调用大模型并产生费用）",
)


def _m1_settings():
    from idea2req import config
    config.load_environment()
    return config.load_settings(
        REPO_ROOT / "backend" / "features" / "design_spec" / "engine" / "config" / "settings.yaml"
    )


def _studio_configured():
    from backend.shared.config import load_settings
    return load_settings().configured


class TestRealStructuredOutput:
    """真实模型必须能按 Pydantic 契约返回，这是 1-1/1-2 类缺陷的直接探针。"""

    def test_idea_clarification_returns_valid_contract(self):
        from idea2req import config, model
        from idea2req.schemas import IdeaDraft, IdeaField

        settings = _m1_settings()
        if not config.api_key():
            pytest.skip("未配置 MODEL_API_KEY")

        async def call():
            client = model.make_openai_client(settings.model)
            try:
                gateway = model.ModelGateway(client, settings.model)
                return await gateway.ask(
                    "idea_clarifier", "idea",
                    {"raw_idea": REQUIREMENT, "supplements": [], "previous_fields": {}},
                    IdeaDraft, on_call=lambda record: None,
                )
            finally:
                await client.close()

        draft = asyncio.run(call())
        title = draft.fields.get(IdeaField.TITLE) or []
        goals = draft.fields.get(IdeaField.GOALS) or []
        target_users = draft.fields.get(IdeaField.TARGET_USERS) or []
        assert title and title[0].value.strip()
        assert isinstance(goals, list) and goals
        assert isinstance(target_users, list) and target_users
        assert not hasattr(draft, "utterance_id")


class TestRealDecomposition:
    def test_generate_produces_valid_graph(self):
        if not _studio_configured():
            pytest.skip("未配置 LLM_API_KEY")
        plan = generate(REQUIREMENT)
        assert MIN_TASKS <= len(plan["nodes"]) <= MAX_TASKS
        ids = {n["id"] for n in plan["nodes"]}
        assert all(e["from"] in ids and e["to"] in ids for e in plan["edges"])
        assert set(plan["critical_path"]) <= ids
        assert plan["meta"].get("degraded") is False

    def test_requirement_is_understood_not_echoed(self):
        if not _studio_configured():
            pytest.skip("未配置 LLM_API_KEY")
        plan = generate(REQUIREMENT)
        summary = plan["requirement"].get("summary") or ""
        assert summary and summary != REQUIREMENT
        assert plan["requirement"].get("platforms")


class TestRealOrchestration:
    def test_orchestration_report_covers_all_tasks(self):
        if not _studio_configured():
            pytest.skip("未配置 LLM_API_KEY")
        from backend.shared.engine.orchestrator_bridge import ensure_schedule_snapshot, external_snapshot, orchestrate_from_plan

        plan = ensure_schedule_snapshot(generate(REQUIREMENT))
        snapshot = external_snapshot(orchestrate_from_plan(plan))
        ids = {n["id"] for n in plan["nodes"]}
        assert {a["task_id"] for a in snapshot["plan"]["assignments"]} == ids
        assert snapshot["metrics"]["makespan"] > 0
        assert not snapshot.get("degraded") and snapshot["meta"].get("llm_degraded") is not True
