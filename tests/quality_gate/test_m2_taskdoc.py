"""M6 契约测试：任务文档（真实实现 engine/agent_document.py 与文档接口）。

覆盖产品实际交付的文档链路：编排文档生成、用户编辑保留与失效标记、重新生成，
以及对外接口的一致性。不再针对占位参考实现建立契约。
"""
import pytest

from backend.app.main import app
from backend.shared.engine import generate
from backend.shared.engine.agent_document import generate_agent_document
from backend.shared.engine.orchestrator_bridge import ensure_schedule_snapshot

REQUIREMENT = "校园二手交易平台：发布闲置、按校区搜索、站内私聊、线下自提"


@pytest.fixture(scope="module")
def plan():
    return ensure_schedule_snapshot(generate(REQUIREMENT, force_mock=True))


@pytest.fixture(scope="module")
def stored_plan():
    client = app.test_client()
    created = client.post("/api/analyze", json={"requirement": REQUIREMENT, "mock": True})
    assert created.status_code == 200, created.get_json()
    body = created.get_json()
    return client, body["plan_id"], body["plan"]


class TestDocumentGeneration:
    def test_document_covers_every_task(self, plan):
        doc = generate_agent_document(plan)
        for node in plan["nodes"]:
            assert node["id"] in doc["markdown"]

    def test_document_carries_handoff_and_window(self, plan):
        doc = generate_agent_document(plan)
        assert "下游交接" in doc["markdown"]
        assert doc["edited"] is False
        assert doc["stale"] is False
        assert doc["generated_at"]

    def test_document_names_every_agent(self, plan):
        doc = generate_agent_document(plan)
        for agent in plan["agents"]:
            assert agent["name"] in doc["markdown"]

    def test_document_follows_task_graph_changes(self, plan):
        import copy
        from backend.shared.engine import validate_saved_plan
        before = generate_agent_document(plan)["markdown"]
        reduced = copy.deepcopy(plan)
        victim = reduced["nodes"][-1]["id"]
        reduced["nodes"] = [n for n in reduced["nodes"] if n["id"] != victim]
        reduced["edges"] = [e for e in reduced["edges"] if victim not in (e["from"], e["to"])]
        normalized = validate_saved_plan(reduced)
        after = generate_agent_document(normalized)["markdown"]
        assert f"#### {victim}" not in after
        assert len(after) < len(before)


class TestDocumentApi:
    def test_get_document(self, stored_plan):
        client, plan_id, _ = stored_plan
        response = client.get(f"/api/plan/{plan_id}/document")
        assert response.status_code == 200, response.get_json()
        doc = response.get_json()["document"]
        assert doc["markdown"].startswith("# Agent 编排任务文档")

    def test_edit_is_preserved_and_marked_stale(self, stored_plan):
        client, plan_id, plan = stored_plan
        saved = client.put(f"/api/plan/{plan_id}/document",
                           json={"markdown": "# 人工定稿\n\n保留这段文字。"})
        assert saved.status_code == 200, saved.get_json()
        doc = saved.get_json()["document"]
        assert doc["edited"] is True
        assert "人工定稿" in doc["markdown"]

        empty = client.put(f"/api/plan/{plan_id}/document", json={"markdown": "   "})
        assert empty.status_code == 400

        current_plan = client.get(f"/api/plan/{plan_id}").get_json()["plan"]
        current_plan["nodes"] = current_plan["nodes"][:-1]
        after = client.put(f"/api/plan/{plan_id}", json={"plan": current_plan})
        assert after.status_code == 200, after.get_json()
        document = client.get(f"/api/plan/{plan_id}/document").get_json()["document"]
        assert document["stale"] is True
        assert "人工定稿" in document["markdown"]

    def test_regenerate_replaces_manual_text(self, stored_plan):
        client, plan_id, _ = stored_plan
        response = client.post(f"/api/plan/{plan_id}/document/regenerate", json={})
        assert response.status_code == 200, response.get_json()
        doc = response.get_json()["document"]
        assert doc["edited"] is False
        assert doc["stale"] is False
        assert "人工定稿" not in doc["markdown"]

    def test_unknown_plan_is_404(self):
        client = app.test_client()
        assert client.get("/api/plan/" + "0" * 32 + "/document").status_code == 404
