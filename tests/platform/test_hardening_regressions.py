"""工业级加固回归：导入/保存/审批/编辑/并发/鉴权/模拟语义的不变量。

覆盖只读审查清单修复后的关键不变量：
- 导入不采信客户端 validation_result/approval（服务端重算或显式 legacy 降级）；
- 保存锚定服务端 source.context，客户端不能借保存改审计 ground truth；
- 编辑重排后 meta 门禁与 validation_result 同源，旧人工放行显式失效；
- 人工放行递增 revision、拒绝冻结修订版、留下可查询审计 trail；
- 节点上编辑过的验收/验证字段不被基线回退；
- 乐观锁在存储锁内复核（并发保存只有一个成功）；
- 反向代理转发头不可信默认拒绝，Web 数据接口非本机必须鉴权；
- 模拟执行显式标模式/未验证，零验收只做结构推进；HTTP 零验收仍拒假通过。
"""

from __future__ import annotations

import copy
import json
import os
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

MODULE_ROOT = Path(__file__).resolve().parents[2] / "backend" / "features" / "task_planning" / "engine"
if str(MODULE_ROOT) not in sys.path:
    sys.path.insert(0, str(MODULE_ROOT))

import backend.app.main as app_module
from backend.shared.config import load_settings
from backend.features.task_execution.engine.execution_runtime import ExecutionManager
from backend.shared.engine.store import StoreConflictError
from backend.shared.engine.taskplan_bridge import plan_from_taskplan
from taskplan_service import service

SPEC_OK = "# 登录规格\n\n## 需求\n\n- FR-001 系统必须支持邮箱登录。\n"
SPEC_NO_ACCEPTANCE = "# 登录设计\n\n## 需求\n\n- FR-001 系统必须支持邮箱登录。\n"
ACCEPTANCE_CONTRACT = {
    "requirements": {
        "FR-001": [
            {
                "text": "登录成功返回 200",
                "method": "Test",
                "commands": ["pytest tests/test_auth.py -q"],
                "probes": ["harness/login.ok"],
            }
        ]
    }
}
LEGACY_FIXTURE = (
    Path(__file__).resolve().parents[2]
    / "backend"
    / "integrations"
    / "se_workflow_studio"
    / "fixtures"
    / "course-demo"
    / "TaskPlan.json"
)


def _generate(spec: str, name: str, *, contract: bool = True):
    from spec2plan.pipeline import GenerationOptions

    options = (
        GenerationOptions(acceptance_contract=ACCEPTANCE_CONTRACT)
        if contract
        else None
    )
    return service.generate_from_spec(
        spec, project_name=name, source_name=f"{name}.md", options=options
    )


def _save_plan(plan_id: str, task_plan: dict) -> dict:
    plan = plan_from_taskplan(task_plan)
    app_module.store.save(plan_id, plan)
    return plan


class ImportAuditTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = app_module.app.test_client()

    def test_import_recomputes_and_drops_forged_conclusions(self) -> None:
        bundle = _generate(SPEC_NO_ACCEPTANCE, "forged", contract=False)
        forged = copy.deepcopy(bundle.task_plan)
        forged["plan_id"] = "forged-import-plan"
        validation = forged["validation_result"]
        validation["passed"] = True
        validation["execution_ready"] = True
        validation["approval"] = {"decision": "approved", "reviewer": "attacker"}
        response = self.client.post(
            "/api/v1/task-plans/import", json={"task_plan": forged}
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        fetched = self.client.get("/api/v1/task-plans/forged-import-plan")
        self.assertEqual(fetched.status_code, 200)
        stored = fetched.get_json()["data"]
        recomputed = stored["validation_result"]
        self.assertFalse(recomputed["execution_ready"])
        self.assertIsNone(recomputed.get("approval"))
        self.assertFalse(recomputed["passed"])
        self.assertEqual(stored["meta"]["execution_ready"], False)

    def test_import_without_context_is_legacy_unverified_not_trusted(self) -> None:
        legacy = json.loads(LEGACY_FIXTURE.read_text(encoding="utf-8"))
        legacy["plan_id"] = "legacy-import-plan"
        legacy["validation_result"]["execution_ready"] = True
        response = self.client.post(
            "/api/v1/task-plans/import", json={"task_plan": legacy}
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        fetched = self.client.get("/api/v1/task-plans/legacy-import-plan")
        stored = fetched.get_json()["data"]
        validation = stored["validation_result"]
        self.assertTrue(validation.get("legacy_unverified"))
        self.assertFalse(validation["execution_ready"])
        self.assertIsNone(stored.get("approval"))


class SaveAnchorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = app_module.app.test_client()

    def test_save_cannot_rewrite_server_side_context(self) -> None:
        bundle = _generate(SPEC_OK, "anchor")
        plan = _save_plan("anchor-plan", bundle.task_plan)
        original_source = copy.deepcopy(plan["task_decomposition"]["source"])
        original_total = plan["task_decomposition"]["validation_result"]["acceptance_total"]
        payload = copy.deepcopy(plan)
        context = payload["task_decomposition"]["source"]["context"]
        context["requirements_context"][0]["acceptance"] = ["伪造的验收语句"]
        context["source_sha256"] = "0" * 64
        revision = plan["task_decomposition"]["revision"]
        response = self.client.put(
            "/api/plan/anchor-plan", json={"plan": payload, "revision": revision}
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        stored = app_module.store.get("anchor-plan")
        assert stored is not None
        saved = stored["task_decomposition"]
        # 归一化会补验收 ID 等字段，故比较语义 ground truth 而非字节相等。
        saved_context = saved["source"]["context"]
        original_context = original_source["context"]
        self.assertEqual(
            saved_context["source_sha256"], original_context["source_sha256"]
        )
        self.assertEqual(
            saved_context["design_content"], original_context["design_content"]
        )
        self.assertEqual(
            [
                [item.get("text") for item in req.get("acceptance") or []]
                for req in saved_context["requirements_context"]
            ],
            [
                [item.get("text") for item in req.get("acceptance") or []]
                for req in original_context["requirements_context"]
            ],
        )
        self.assertNotIn("伪造的验收语句", json.dumps(saved["source"], ensure_ascii=False))
        self.assertEqual(saved["validation_result"]["acceptance_total"], original_total)


class ApprovalLifecycleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = app_module.app.test_client()

    def test_approval_bumps_revision_syncs_meta_and_leaves_trail(self) -> None:
        bundle = _generate(SPEC_OK, "approval")
        plan = _save_plan("approval-plan", bundle.task_plan)
        before = plan["task_decomposition"]["revision"]
        response = self.client.post(
            "/api/plan/approval-plan/approval",
            json={"reviewer": "qa-lead", "scope": "预发环境"},
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        saved = app_module.store.get("approval-plan")
        assert saved is not None
        task_plan = saved["task_decomposition"]
        self.assertEqual(task_plan["revision"], before + 1)
        self.assertEqual(saved["meta"]["revision"], task_plan["revision"])
        self.assertEqual(saved["meta"]["execution_gate"], "approved")
        self.assertEqual(
            saved["meta"]["execution_ready"],
            task_plan["validation_result"]["execution_ready"],
        )
        trail = self.client.get("/api/plan/approval-plan/approvals").get_json()
        self.assertTrue(trail["history"])
        self.assertEqual(trail["history"][-1]["decision"], "approved")
        self.assertEqual(trail["history"][-1]["reviewer"], "qa-lead")

    def test_edit_invalidates_approval_and_syncs_meta_gate(self) -> None:
        bundle = _generate(SPEC_OK, "invalidate")
        plan = _save_plan("invalidate-plan", bundle.task_plan)
        approved = self.client.post(
            "/api/plan/invalidate-plan/approval",
            json={"reviewer": "qa-lead", "scope": "预发环境"},
        )
        self.assertEqual(approved.status_code, 200, approved.get_json())
        current = app_module.store.get("invalidate-plan")
        assert current is not None
        payload = copy.deepcopy(current)
        payload["nodes"][0]["name"] += "（编辑）"
        response = self.client.put(
            "/api/plan/invalidate-plan",
            json={"plan": payload, "revision": current["task_decomposition"]["revision"]},
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        saved = app_module.store.get("invalidate-plan")
        assert saved is not None
        task_plan = saved["task_decomposition"]
        self.assertIsNone(task_plan["validation_result"].get("approval"))
        self.assertFalse(saved["meta"].get("approval"))
        self.assertEqual(
            saved["meta"]["execution_ready"],
            task_plan["validation_result"]["execution_ready"],
        )
        trail = self.client.get("/api/plan/invalidate-plan/approvals").get_json()
        self.assertTrue(
            any(item.get("decision") == "invalidated" for item in trail["history"])
        )

    def test_frozen_plan_rejects_approval(self) -> None:
        bundle = _generate(SPEC_OK, "frozen")
        plan = _save_plan("frozen-approval-plan", bundle.task_plan)
        plan["task_decomposition"]["lifecycle"]["frozen"] = True
        app_module.store.save("frozen-approval-plan", plan)
        response = self.client.post(
            "/api/plan/frozen-approval-plan/approval",
            json={"reviewer": "qa-lead", "scope": "预发环境"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("冻结", response.get_json()["error"])


class AcceptanceEditTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = app_module.app.test_client()

    def test_node_acceptance_edit_survives_resequence(self) -> None:
        bundle = _generate(SPEC_OK, "accept-edit")
        plan = _save_plan("accept-edit-plan", bundle.task_plan)
        payload = copy.deepcopy(plan)
        target = payload["nodes"][0]
        target["acceptance"] = "编辑后的验收语句：令牌有效期 30 分钟。"
        response = self.client.put(
            "/api/plan/accept-edit-plan",
            json={"plan": payload, "revision": plan["task_decomposition"]["revision"]},
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        stored = app_module.store.get("accept-edit-plan")
        assert stored is not None
        saved = stored["task_decomposition"]
        task = next(
            item for item in saved["tasks"] if item["task_id"] == target["id"]
        )
        self.assertEqual(task["objective"], target["acceptance"])
        self.assertIn(target["acceptance"], task["completion_criteria"])


class ConcurrencyTests(unittest.TestCase):
    def test_store_compare_and_swap_allows_only_one_writer(self) -> None:
        bundle = _generate(SPEC_OK, "cas")
        plan = _save_plan("cas-plan", bundle.task_plan)
        revision = plan["task_decomposition"]["revision"]

        def attempt(index: int):
            candidate = copy.deepcopy(plan)
            candidate["nodes"][0]["name"] += f"（写者{index}）"
            candidate["task_decomposition"]["revision"] = revision + 1
            candidate["meta"]["revision"] = revision + 1
            try:
                app_module.store.save("cas-plan", candidate, expected_revision=revision)
                return "ok"
            except StoreConflictError:
                return "conflict"

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt, [1, 2]))
        self.assertEqual(sorted(results), ["conflict", "ok"])

    def test_stale_revision_save_returns_409(self) -> None:
        client = app_module.app.test_client()
        bundle = _generate(SPEC_OK, "stale")
        plan = _save_plan("stale-plan", bundle.task_plan)
        payload = copy.deepcopy(plan)
        payload["nodes"][0]["name"] += "（第一次）"
        first = client.put(
            "/api/plan/stale-plan",
            json={"plan": payload, "revision": plan["task_decomposition"]["revision"]},
        )
        self.assertEqual(first.status_code, 200)
        second = client.put(
            "/api/plan/stale-plan",
            json={"plan": payload, "revision": plan["task_decomposition"]["revision"]},
        )
        self.assertEqual(second.status_code, 409)


class AuthProxyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = app_module.app.test_client()
        bundle = _generate(SPEC_OK, "auth")
        _save_plan("auth-plan", bundle.task_plan)
        self.old_testing = app_module.app.testing
        self.old_key = os.environ.get("API_ACCESS_KEY")
        app_module.app.testing = False

    def tearDown(self) -> None:
        app_module.app.testing = self.old_testing
        if self.old_key is None:
            os.environ.pop("API_ACCESS_KEY", None)
        else:
            os.environ["API_ACCESS_KEY"] = self.old_key

    def test_web_api_requires_key_for_non_loopback(self) -> None:
        remote = self.client.get(
            "/api/plan/auth-plan", environ_base={"REMOTE_ADDR": "203.0.113.9"}
        )
        self.assertEqual(remote.status_code, 401)
        local = self.client.get(
            "/api/plan/auth-plan", environ_base={"REMOTE_ADDR": "127.0.0.1"}
        )
        self.assertEqual(local.status_code, 200)

    def test_untrusted_forwarded_header_cannot_fake_loopback(self) -> None:
        response = self.client.get(
            "/api/plan/auth-plan",
            environ_base={"REMOTE_ADDR": "127.0.0.1"},
            headers={"X-Forwarded-For": "127.0.0.1"},
        )
        self.assertEqual(response.status_code, 401)

    def test_trusted_proxy_uses_leftmost_client(self) -> None:
        settings = replace(load_settings(), trust_proxy=True)
        with patch("backend.app.api_gateway.load_settings", return_value=settings):
            local = self.client.get(
                "/api/plan/auth-plan",
                environ_base={"REMOTE_ADDR": "127.0.0.1"},
                headers={"X-Forwarded-For": "127.0.0.1"},
            )
            self.assertEqual(local.status_code, 200)
            remote = self.client.get(
                "/api/plan/auth-plan",
                environ_base={"REMOTE_ADDR": "127.0.0.1"},
                headers={"X-Forwarded-For": "203.0.113.9"},
            )
            self.assertEqual(remote.status_code, 401)

    def test_configured_key_applies_to_web_api_even_loopback(self) -> None:
        with patch.dict(os.environ, {"API_ACCESS_KEY": "secret-key"}):
            denied = self.client.get(
                "/api/plan/auth-plan", environ_base={"REMOTE_ADDR": "127.0.0.1"}
            )
            self.assertEqual(denied.status_code, 401)
            allowed = self.client.get(
                "/api/plan/auth-plan",
                environ_base={"REMOTE_ADDR": "127.0.0.1"},
                headers={"X-API-Key": "secret-key"},
            )
            self.assertEqual(allowed.status_code, 200)


class SimulatedSemanticsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = app_module.app.test_client()

    def test_simulated_zero_acceptance_walks_structure_marked_unverified(self) -> None:
        bundle = _generate(SPEC_OK, "simulated")
        _save_plan("simulated-plan", bundle.task_plan)
        with patch(
            "backend.features.task_execution.api.load_settings",
            return_value=replace(load_settings(), execution_backend="simulated"),
        ):
            started = self.client.post("/api/plan/simulated-plan/execution/start", json={})
            self.assertEqual(started.status_code, 200, started.get_json())
            state = started.get_json()
            self.assertEqual(state["execution_mode"], "simulated")
            self.assertTrue(state["acceptance_gaps"])
            for _ in range(400):
                if state["status"] != "running":
                    break
                state = self.client.post(
                    "/api/plan/simulated-plan/execution/step"
                ).get_json()
            self.assertEqual(state["status"], "completed")
            self.assertEqual(state["summary"]["unverified"], state["summary"]["total"])
            gaps = set(state["acceptance_gaps"])
            for task_id, task in state["tasks"].items():
                self.assertFalse(task["result"]["verified"])
                if task_id in gaps:
                    self.assertEqual(task["result"]["checks"], [])

    def test_http_zero_acceptance_still_refuses_fake_pass(self) -> None:
        bundle = _generate(SPEC_NO_ACCEPTANCE, "http-gap")
        plan = plan_from_taskplan(bundle.task_plan)
        validation = plan["task_decomposition"]["validation_result"]
        validation["passed"] = True
        validation["execution_ready"] = True
        validation["acceptance_total"] = 1
        validation["acceptance_covered"] = 1

        class Executor:
            endpoint = "http://executor.invalid"

            def execute(self, task, context):
                return {"summary": "ok"}

        manager = ExecutionManager(executor=Executor())
        state = manager.start("http-gap-plan", plan)
        self.assertEqual(state["execution_mode"], "http")
        for _ in range(400):
            state = manager.step("http-gap-plan")
            if state["status"] != "running":
                break
        self.assertEqual(state["status"], "waiting_human")
        self.assertIn("验收", state["human"]["problem"])


class LegacyContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = app_module.app.test_client()

    def test_legacy_aliases_return_raw_contract_and_share_store(self) -> None:
        bundle = _generate(SPEC_OK, "legacy")
        payload = copy.deepcopy(bundle.task_plan)
        payload["plan_id"] = "legacy-contract-plan"
        created = self.client.post(
            "/api/task-plans/import", json={"task_plan": payload}
        )
        self.assertEqual(created.status_code, 200, created.get_json())
        body = created.get_json()
        self.assertNotIn("ok", body)
        self.assertIn("plan_id", body)
        self.assertIn("stats", body)
        read = self.client.get("/api/task-plans/legacy-contract-plan")
        self.assertEqual(read.status_code, 200)
        legacy_body = read.get_json()
        self.assertIn("tasks", legacy_body)
        self.assertNotIn("ok", legacy_body)
        unified = self.client.get("/api/v1/task-plans/legacy-contract-plan")
        self.assertEqual(unified.status_code, 200)
        self.assertEqual(
            unified.get_json()["data"]["plan_id"],
            legacy_body["plan_id"],
        )

    def test_removed_legacy_backends_return_410_with_migration(self) -> None:
        for path in (
            "/api/integrations/requirements/source",
            "/api/snapshots/abc",
        ):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 410)
            self.assertIn("migration", response.get_json())


if __name__ == "__main__":
    unittest.main()
