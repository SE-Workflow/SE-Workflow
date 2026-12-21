"""Standalone M5 API regression tests.

They run against the in-process Flask app and a temporary data/settings
directory; no real model endpoint is contacted.  Model advisory calls are
patched at the adapter boundary so the tests verify prompt/response handling,
provenance and storage rather than a vendor SDK.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from taskplan_service.api import BODY_LIMIT, create_app  # noqa: E402

SPEC_TEXT = (
    "# 登录设计\n\n"
    "## 需求\n\n"
    "- FR-001 系统必须支持邮箱登录。\n"
    "验收：登录成功返回 200，错误密码返回 401。\n"
    "- FR-002 系统必须记录登录审计日志。\n"
    "验收：审计日志包含用户、时间、结果。\n"
)

HANDOFF = {
    "workflow_id": "a" * 32,
    "run_mode": "mock",
    "requirements_artifact_id": "req-1",
    "requirements_version": 1,
    "design_artifact_id": "des-1",
    "design_version": 1,
    "design_digest": "digest",
    "design_content": (
        "## 总体设计\n\n系统由登记、审批两部分组成。\n\n"
        "### DES-001 登记\n\n**关联需求** - FR-001\n\n登记申请并校验必填项。\n"
    ),
    "design_modules": [
        {
            "design_id": "DES-001",
            "name": "登记",
            "requirement_ids": ["FR-001"],
            "responsibilities": ["登记申请"],
            "interfaces": ["审批服务"],
            "acceptance": ["必填项缺失时拒绝提交"],
        }
    ],
    "requirement_ids": ["FR-001"],
    "traceability": {"FR-001": ["DES-001"]},
    "constraints": ["所有审批动作必须留痕"],
}

HANDOFF_SPEC = {
    "project_id": "a" * 32,
    "version": 1,
    "run_mode": "mock",
    "overview": {
        "product_name": "请假审批",
        "core_value": "让请假申请可追踪",
        "target_users": ["员工"],
        "scope_in": ["提交申请"],
        "scope_out": ["薪资计算"],
    },
    "constraints": ["审批记录不得被覆盖"],
    "requirements": [
        {
            "requirement_id": "FR-001",
            "details": {
                "name": "提交请假申请",
                "description": "员工填写起止时间并提交，系统校验时间冲突。",
                "priority": "P0",
                "module": "登记",
                "kind": "functional",
            },
            "tests": [
                {"test_id": "AC-FR-001-01", "criterion": "时间冲突时拒绝提交并提示冲突区间。"}
            ],
        }
    ],
}


class StandaloneApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.app = create_app(
            testing=True,
            data_dir=base / "data",
            settings_dir=base / "settings",
            concurrency_limit=2,
        )
        self.client = self.app.test_client()
        self.base = base

    def tearDown(self) -> None:
        self.tmp.cleanup()

    # ------------------------------------------------------------------ basics
    def test_catalog_health_schema_and_openapi(self) -> None:
        catalog = self.client.get("/api/v1")
        self.assertEqual(catalog.status_code, 200)
        self.assertTrue(catalog.get_json()["ok"])
        self.assertIn("/api/v1/task-plans/from-spec", {
            item["path"] for item in catalog.get_json()["data"]["endpoints"]
        })

        health = self.client.get("/api/v1/health")
        self.assertEqual(health.status_code, 200)
        data = health.get_json()["data"]
        self.assertTrue(data["m5_available"])
        self.assertEqual(data["taskplan_schema_version"], "1.0.0")
        alias = self.client.get("/api/v1/task-plans/health")
        self.assertEqual(alias.status_code, 200)
        self.assertEqual(alias.get_json()["data"]["engine"], "spec2plan")

        schema = self.client.get("/api/v1/task-plans/schema")
        self.assertEqual(schema.status_code, 200)
        self.assertEqual(schema.get_json()["$schema"], "https://json-schema.org/draft/2020-12/schema")
        self.assertNotIn("ok", schema.get_json())

        openapi = self.client.get("/api/v1/openapi.json")
        self.assertEqual(openapi.status_code, 200)
        self.assertIn("/task-plans/from-spec", openapi.get_json()["paths"])
        self.assertIn("/model-providers", openapi.get_json()["paths"])
        docs = self.client.get("/api/v1/docs")
        self.assertIn("Spec2Plan M5 API", docs.get_data(as_text=True))

    def test_manual_approval_turns_conditional_plan_executable(self) -> None:
        contract = {
            "requirements": {
                "FR-001": [
                    {
                        "text": "登录成功返回 200 且包含会话 Cookie",
                        "method": "Test",
                        "commands": ["pytest tests/test_auth.py -q"],
                        "probes": ["harness/login.ok"],
                    }
                ],
                "FR-002": [
                    {
                        "text": "审计日志包含用户、时间、结果",
                        "method": "Test",
                        "commands": ["pytest tests/test_audit.py -q"],
                        "probes": ["harness/audit.ok"],
                    }
                ],
            }
        }
        response = self.client.post(
            "/api/v1/task-plans/from-spec",
            json={"spec_text": SPEC_TEXT, "acceptance_contract": contract},
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        task_plan = response.get_json()["data"]["task_plan"]
        plan_id = task_plan["plan_id"]
        validation = task_plan["validation_result"]
        self.assertTrue(validation["passed"])
        self.assertFalse(validation["execution_ready"])
        approved = self.client.post(
            f"/api/v1/task-plans/{plan_id}/approve",
            json={
                "reviewer": "qa-lead",
                "scope": "内部预发环境",
                "note": "审计条件项已人工确认",
            },
        )
        self.assertEqual(approved.status_code, 200, approved.get_json())
        body = approved.get_json()["data"]
        self.assertTrue(body["execution_ready"])
        self.assertEqual(body["approval"]["reviewer"], "qa-lead")
        self.assertTrue(body["task_plan"]["validation_result"]["execution_ready"])

    def test_spec_alias_and_filename_are_accepted(self) -> None:
        response = self.client.post(
            "/api/v1/task-plans/from-spec",
            json={
                "design_spec": "# 别名规格\n\n系统必须支持健康检查。\n",
                "filename": "alias-spec.md",
            },
        )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        task_plan = response.get_json()["data"]["task_plan"]
        self.assertEqual(task_plan["source"]["filename"], "alias-spec.md")
        self.assertGreaterEqual(len(task_plan["tasks"]), 1)

    def test_generate_read_downloads_and_freeze(self) -> None:
        response = self.client.post(
            "/api/v1/task-plans/from-spec",
            json={"spec_text": SPEC_TEXT, "project_name": "登录"},
        )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        payload = response.get_json()["data"]
        plan_id = payload["plan_id"]
        self.assertEqual(payload["task_plan_id"], plan_id)
        self.assertEqual(payload["validation"]["requirement_coverage"], 100.0)

        read = self.client.get(f"/api/v1/task-plans/{plan_id}")
        self.assertEqual(read.status_code, 200)
        self.assertEqual(read.get_json()["data"]["task_plan"]["plan_id"], plan_id)

        orchestration = self.client.get(f"/api/v1/task-plans/{plan_id}/orchestration")
        self.assertEqual(orchestration.status_code, 200)
        self.assertEqual(
            orchestration.get_json()["data"]["orchestration"]["engine"],
            "spec2plan",
        )
        validation = self.client.get(f"/api/v1/task-plans/{plan_id}/validation")
        self.assertEqual(validation.status_code, 200)
        self.assertIn("checks", validation.get_json()["data"]["validation_result"])

        raw = self.client.get(f"/api/v1/task-plans/{plan_id}/documents/json")
        self.assertEqual(raw.status_code, 200)
        self.assertEqual(raw.mimetype, "application/json")
        downloaded = json.loads(raw.get_data(as_text=True))
        self.assertEqual(downloaded["plan_id"], plan_id)
        self.assertNotIn("ok", downloaded)

        md = self.client.get(f"/api/v1/task-plans/{plan_id}/documents/md?doc=orchestration")
        self.assertEqual(md.status_code, 200)
        markdown = md.get_data(as_text=True)
        self.assertTrue(markdown.strip())
        self.assertTrue(markdown.lstrip().startswith("---"))
        self.assertNotIn('"ok":', markdown)

        frozen = self.client.post(
            f"/api/v1/task-plans/{plan_id}/freeze",
            json={"revision": payload["task_plan"]["revision"], "note": "test"},
        )
        self.assertEqual(frozen.status_code, 200, frozen.get_data(as_text=True))
        self.assertTrue(frozen.get_json()["data"]["task_plan"]["lifecycle"]["frozen"])
        self.assertEqual(frozen.get_json()["data"]["revision"], 2)

        stale = self.client.post(
            f"/api/v1/task-plans/{plan_id}/freeze",
            json={"revision": 1},
        )
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.get_json()["code"], "revision_conflict")

    def test_import_validate_and_duplicate(self) -> None:
        generated = self.client.post(
            "/api/v1/task-plans/from-spec",
            json={"spec_text": SPEC_TEXT},
        ).get_json()["data"]["task_plan"]
        imported = json.loads(json.dumps(generated))
        imported["plan_id"] = "imported-plan"
        imported["revision"] = 1

        response = self.client.post("/api/v1/task-plans/import", json={"task_plan": imported})
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        self.assertEqual(response.get_json()["data"]["plan_id"], "imported-plan")

        duplicate = self.client.post("/api/v1/task-plans/import", json={"task_plan": imported})
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(duplicate.get_json()["code"], "plan_exists")

        validate = self.client.post("/api/v1/task-plans/validate", json={"task_plan": imported})
        self.assertEqual(validate.status_code, 200)
        self.assertTrue(validate.get_json()["data"]["valid"])

    def test_from_handoff(self) -> None:
        response = self.client.post(
            "/api/v1/task-plans/from-handoff?mode=legacy-preview",
            json={
                "handoff": HANDOFF,
                "spec": HANDOFF_SPEC,
                "project_name": "请假审批",
                "run_id": "a" * 32,
            },
        )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        data = response.get_json()["data"]
        self.assertGreaterEqual(len(data["task_plan"]["tasks"]), 2)
        self.assertEqual(data["validation"]["requirement_coverage"], 100.0)

    # ------------------------------------------------------------------ auth / limits
    def test_api_key_and_remote_default_deny(self) -> None:
        keyed = create_app(
            testing=False,
            api_key="test-key",
            data_dir=self.base / "keyed-data",
            settings_dir=self.base / "keyed-settings",
        )
        client = keyed.test_client()
        self.assertEqual(client.get("/api/v1/health").status_code, 200)
        self.assertEqual(client.get("/api/v1/model-providers").status_code, 401)
        self.assertEqual(
            client.post("/api/v1/task-plans/from-spec", json={"spec_text": SPEC_TEXT}).status_code,
            401,
        )
        authorized = client.post(
            "/api/v1/task-plans/from-spec",
            headers={"X-API-Key": "test-key"},
            json={"spec_text": SPEC_TEXT},
        )
        self.assertEqual(authorized.status_code, 200)

        open_local = create_app(
            testing=False,
            api_key="",
            data_dir=self.base / "remote-data",
            settings_dir=self.base / "remote-settings",
        )
        remote = open_local.test_client()
        response = remote.get(
            "/api/v1/model-providers",
            environ_base={"REMOTE_ADDR": "10.1.2.3"},
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.get_json()["code"], "auth_required")

    def test_forwarded_remote_is_not_treated_as_loopback_without_trust(self) -> None:
        proxy_app = create_app(
            testing=False,
            api_key="",
            data_dir=self.base / "proxy-data",
            settings_dir=self.base / "proxy-settings",
        )
        client = proxy_app.test_client()
        response = client.get(
            "/api/v1/model-providers",
            environ_base={"REMOTE_ADDR": "127.0.0.1"},
            headers={"X-Forwarded-For": "10.1.2.3"},
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.get_json()["code"], "auth_required")

        proxy_app.config["TASKPLAN_TRUST_PROXY"] = "1"
        proxy_app.config["TASKPLAN_TRUSTED_PROXIES"] = "127.0.0.1"
        trusted = client.get(
            "/api/v1/model-providers",
            environ_base={"REMOTE_ADDR": "127.0.0.1"},
            headers={"X-Forwarded-For": "127.0.0.1"},
        )
        self.assertEqual(trusted.status_code, 200)

    def test_generation_busy_returns_429(self) -> None:
        slots = self.app.extensions["taskplan_api"]["generation_slots"]
        self.assertTrue(slots.acquire(blocking=False))
        self.assertTrue(slots.acquire(blocking=False))
        try:
            response = self.client.post(
                "/api/v1/task-plans/from-spec",
                json={"spec_text": SPEC_TEXT},
            )
        finally:
            slots.release()
            slots.release()
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.get_json()["code"], "generation_busy")

    # ------------------------------------------------------------------ provider / routing
    def test_provider_and_purpose_routing(self) -> None:
        provider_payload = {
            "revision": 0,
            "active_provider": "local",
            "providers": [
                {
                    "id": "local",
                    "name": "本地 Stub",
                    "base_url": "http://127.0.0.1:11434/v1",
                    "model": "stub-model",
                    "json_mode": True,
                    "temperature": 0.1,
                    "max_tokens": 32768,
                    "timeout_seconds": 10,
                }
            ],
        }
        saved = self.client.put("/api/v1/model-providers", json=provider_payload)
        self.assertEqual(saved.status_code, 200, saved.get_data(as_text=True))
        view = saved.get_json()["data"]
        self.assertEqual(view["revision"], 1)
        self.assertEqual(view["providers"][0]["id"], "local")
        self.assertEqual(view["providers"][0]["max_tokens"], 32768)
        self.assertFalse(view["providers"][0]["has_key"])
        self.assertNotIn("api_key", view["providers"][0])

        routing = self.client.put(
            "/api/v1/model-routing",
            json={
                "revision": 0,
                "purposes": {
                    "spec_insights": {"provider_id": "local", "model": "stub-model"},
                    "task_graph_revision": {"provider_id": "local", "max_tokens": 32768},
                    "plan_review": {"provider_id": "local"},
                },
            },
        )
        self.assertEqual(routing.status_code, 200, routing.get_data(as_text=True))
        routing_view = routing.get_json()["data"]
        self.assertEqual(routing_view["purposes"]["spec_insights"]["provider_id"], "local")
        self.assertEqual(routing_view["purposes"]["task_graph_revision"]["max_tokens"], 32768)
        self.assertEqual(routing_view["revision"], 1)

        conflict = self.client.put(
            "/api/v1/model-routing",
            json={"revision": 0, "purposes": {"spec_insights": {"provider_id": "local"}}},
        )
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(conflict.get_json()["code"], "routing_conflict")

    # ------------------------------------------------------------------ advisory
    def _configure_local_routing(self) -> None:
        self.client.put(
            "/api/v1/model-providers",
            json={
                "revision": 0,
                "active_provider": "local",
                "providers": [
                    {
                        "id": "local",
                        "name": "本地 Stub",
                        "base_url": "http://127.0.0.1:11434/v1",
                        "model": "stub-model",
                    }
                ],
            },
        )
        self.client.put(
            "/api/v1/model-routing",
            json={
                "revision": 0,
                "purposes": {
                    "spec_insights": {"provider_id": "local"},
                    "plan_review": {"provider_id": "local"},
                },
            },
        )

    @staticmethod
    def _fake_response(payload: dict) -> dict:
        return {
            "content": json.dumps(payload, ensure_ascii=False),
            "model": "stub-model",
            "finish_reason": "stop",
            "usage": {"input_tokens": 10, "output_tokens": 10, "known": True},
            "latency_ms": 12.5,
        }

    def test_spec_insights_is_grounded_advisory(self) -> None:
        generated = self.client.post(
            "/api/v1/task-plans/from-spec",
            json={"spec_text": SPEC_TEXT},
        ).get_json()["data"]
        plan_id = generated["plan_id"]
        self._configure_local_routing()
        fake = self._fake_response(
            {
                "summary": "规格有两条需求。",
                "ambiguities": [
                    {
                        "category": "missing_acceptance",
                        "message": "FR-002 的验收未说明日志保存期限。",
                        "quote": "审计日志包含用户、时间、结果。",
                        "recommendation": "补充保存期限。",
                    }
                ],
                "candidate_requirements": [
                    {
                        "name": "登录失败锁定",
                        "description": "连续失败后锁定账号。",
                        "quote": "错误密码返回 401。",
                        "priority": "P1",
                    }
                ],
                "acceptance_gaps": [
                    {
                        "requirement_id": "FR-002",
                        "reason": "缺少保存期限。",
                        "quote": "审计日志包含用户、时间、结果。",
                    }
                ],
            }
        )
        with patch("taskplan_service.model_advisory.chat_completion", return_value=fake):
            response = self.client.post(
                "/api/v1/spec-insights",
                json={"plan_id": plan_id},
            )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        advisory = response.get_json()["data"]["advisory"]
        self.assertTrue(advisory["advisory"])
        self.assertTrue(advisory["does_not_change_plan"])
        self.assertEqual(advisory["provider_id"], "local")
        self.assertTrue(advisory["ambiguities"][0]["quote_in_source"])
        self.assertTrue(advisory["acceptance_gaps"][0]["valid_reference"])

        rows = self.client.get(f"/api/v1/task-plans/{plan_id}/advisories").get_json()["data"]["advisories"]
        self.assertEqual(len(rows), 1)

    def test_plan_review_keeps_plan_unchanged_and_flags_unknown_ids(self) -> None:
        generated = self.client.post(
            "/api/v1/task-plans/from-spec",
            json={"spec_text": SPEC_TEXT},
        ).get_json()["data"]
        plan_id = generated["plan_id"]
        first_task_id = generated["task_plan"]["tasks"][0]["task_id"]
        before_validation = json.loads(json.dumps(generated["validation"]))
        self._configure_local_routing()
        fake = self._fake_response(
            {
                "summary": "有一个覆盖缺口。",
                "coverage_score": 88,
                "findings": [
                    {
                        "severity": "major",
                        "category": "coverage",
                        "message": "疑似缺少直接实现任务。",
                        "evidence": "任务图",
                        "task_ids": [first_task_id, "T-UNKNOWN"],
                        "requirement_ids": ["FR-002", "FR-999"],
                        "recommendation": "人工核对。",
                    }
                ],
            }
        )
        with patch("taskplan_service.model_advisory.chat_completion", return_value=fake):
            response = self.client.post(
                f"/api/v1/task-plans/{plan_id}/review",
                json={"purpose": "plan_review", "persist": True},
            )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        advisory = response.get_json()["data"]["advisory"]
        self.assertEqual(advisory["coverage_score"], 88)
        finding = advisory["findings"][0]
        self.assertEqual(finding["task_ids"], [first_task_id])
        self.assertEqual(finding["unknown_task_ids"], ["T-UNKNOWN"])
        self.assertEqual(finding["unknown_requirement_ids"], ["FR-999"])
        self.assertFalse(finding["valid_reference"])

        after = self.client.get(f"/api/v1/task-plans/{plan_id}").get_json()["data"]["task_plan"]
        self.assertEqual(after["validation_result"], before_validation)
        self.assertEqual(len(after["tasks"]), len(generated["task_plan"]["tasks"]))
        rows = self.client.get(f"/api/v1/task-plans/{plan_id}/advisories").get_json()["data"]["advisories"]
        self.assertEqual(len(rows), 1)

    def test_spec_mismatch_is_rejected_for_stored_plan(self) -> None:
        generated = self.client.post(
            "/api/v1/task-plans/from-spec",
            json={"spec_text": SPEC_TEXT},
        ).get_json()["data"]
        plan_id = generated["plan_id"]
        self._configure_local_routing()
        response = self.client.post(
            f"/api/v1/task-plans/{plan_id}/review",
            json={"spec_text": "# 另一个规格\n\n- FR-001 完全不同。"},
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.get_json()["code"], "spec_mismatch")

        insights = self.client.post(
            "/api/v1/spec-insights",
            json={
                "plan_id": plan_id,
                "spec_text": "# 另一个规格\n\n- FR-001 完全不同。",
            },
        )
        self.assertEqual(insights.status_code, 409)
        self.assertEqual(insights.get_json()["code"], "spec_mismatch")

    def test_from_spec_model_review_failure_does_not_fail_generation(self) -> None:
        response = self.client.post(
            "/api/v1/task-plans/from-spec",
            json={"spec_text": SPEC_TEXT, "model_review": True},
        )
        # No provider is configured in this test; review is advisory and the
        # deterministic plan must still be returned.
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        data = response.get_json()["data"]
        self.assertTrue(data["plan_id"])
        self.assertEqual(data["advisory"]["status"], "failed")
        self.assertTrue(any("模型复核失败" in item for item in data["warnings"]))

    def test_body_limit(self) -> None:
        response = self.client.post(
            "/api/v1/task-plans/from-spec",
            data=b"x" * (BODY_LIMIT + 1),
            content_type="application/json",
            environ_base={"CONTENT_LENGTH": str(BODY_LIMIT + 1)},
        )
        self.assertEqual(response.status_code, 413)
        self.assertEqual(response.get_json()["code"], "body_too_large")


if __name__ == "__main__":
    unittest.main()
