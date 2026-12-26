"""Standalone M5 V2 API regression tests.

Only the formal workflow API remains. Legacy V1 synchronous generation and
TaskPlan CRUD endpoints must not be exposed.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from taskplan_service.api import BODY_LIMIT, create_app  # noqa: E402
from taskplan_service.graph_contract import schema  # noqa: E402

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

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_catalog_health_schema_and_openapi(self) -> None:
        catalog = self.client.get("/api/v1")
        self.assertEqual(catalog.status_code, 200)
        self.assertTrue(catalog.get_json()["ok"])
        paths = {item["path"] for item in catalog.get_json()["data"]["endpoints"]}
        self.assertIn("/api/v1/task-plans/workflows", paths)
        self.assertNotIn("/api/v1/task-plans/from-spec", paths)
        self.assertNotIn("/api/v1/task-plans/generate", paths)
        self.assertEqual(catalog.get_json()["data"]["workflow_api"], "/api/v1/task-plans/workflows")

        health = self.client.get("/api/v1/health")
        self.assertEqual(health.status_code, 200)
        data = health.get_json()["data"]
        self.assertTrue(data["m5_available"])
        self.assertEqual(data["engine"], "spec2plan-m5-v2")
        self.assertEqual(data["taskplan_schema_version"], "2.0.0")
        alias = self.client.get("/api/v1/task-plans/health")
        self.assertEqual(alias.status_code, 200)
        self.assertEqual(alias.get_json()["data"]["engine"], "spec2plan-m5-v2")

        schema_response = self.client.get("/api/v1/task-plans/schema")
        self.assertEqual(schema_response.status_code, 200)
        self.assertEqual(schema_response.get_json(), schema())

        openapi = self.client.get("/api/v1/openapi.json").get_json()
        self.assertEqual(openapi["info"]["version"], "2.0.0")
        self.assertNotIn("/task-plans/from-spec", openapi["paths"])
        self.assertIn("/task-plans/workflows", openapi["paths"])
        self.assertEqual(self.client.get("/api/v1/docs").status_code, 200)

    def test_legacy_v1_endpoints_are_removed(self) -> None:
        for method, path in (
            ("post", "/api/v1/task-plans/from-spec"),
            ("post", "/api/v1/task-plans/from-handoff"),
            ("post", "/api/v1/task-plans/generate"),
            ("post", "/api/v1/task-plans/import"),
            ("post", "/api/v1/task-plans/legacy-id/freeze"),
            ("post", "/api/v1/task-plans/legacy-id/resequence"),
            ("post", "/api/v1/task-plans/legacy-id/approve"),
            ("get", "/api/v1/task-plans/legacy-id"),
            ("get", "/api/v1/task-plans/legacy-id/documents/json"),
            ("get", "/api/v1/spec-insights"),
        ):
            response = getattr(self.client, method)(path, json={} if method == "post" else None)
            self.assertIn(response.status_code, (404, 405), f"{method.upper()} {path}")

    def test_api_key_required_for_remote_and_body_limit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app = create_app(
                testing=True,
                data_dir=root / "data",
                settings_dir=root / "settings",
                api_key="secret-key",
            )
            client = app.test_client()
            self.assertEqual(client.get("/api/v1/health").status_code, 200)
            remote_headers = {"REMOTE_ADDR": "203.0.113.8"}
            self.assertEqual(
                client.get("/api/v1/model-providers", headers=remote_headers).status_code, 401
            )
            bad = client.get(
                "/api/v1/model-providers",
                headers={**remote_headers, "X-API-Key": "wrong"},
            )
            self.assertEqual(bad.status_code, 401)
            good = client.get(
                "/api/v1/model-providers",
                headers={**remote_headers, "X-API-Key": "secret-key"},
            )
            self.assertEqual(good.status_code, 200)
            too_large = client.post(
                "/api/v1/model-providers",
                data=b"x" * (BODY_LIMIT + 1),
                content_type="application/json",
                headers={**remote_headers, "X-API-Key": "secret-key"},
            )
            self.assertEqual(too_large.status_code, 413)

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

        routing = self.client.put(
            "/api/v1/model-routing",
            json={
                "revision": 0,
                "purposes": {
                    "spec_semantic_review": {"provider_id": "local", "model": "stub-model"},
                    "task_graph_generation": {"provider_id": "local", "max_tokens": 32768},
                    "task_graph_revision": {"provider_id": "local"},
                    "task_graph_review": {"provider_id": "local"},
                },
            },
        )
        self.assertEqual(routing.status_code, 200, routing.get_data(as_text=True))
        routing_view = routing.get_json()["data"]
        self.assertEqual(
            routing_view["purposes"]["task_graph_generation"]["provider_id"], "local"
        )
        self.assertEqual(routing_view["purposes"]["task_graph_generation"]["max_tokens"], 32768)

        conflict = self.client.put(
            "/api/v1/model-routing",
            json={"revision": 0, "purposes": {"task_graph_generation": {"provider_id": "local"}}},
        )
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(conflict.get_json()["code"], "routing_conflict")

    def test_workflow_endpoint_is_the_only_generation_entry(self) -> None:
        response = self.client.post(
            "/api/v1/task-plans/workflows",
            json={"spec_text": "# Demo\n## 需求\n- FR-001 必须记录请求。\n验收：返回编号。"},
        )
        self.assertEqual(response.status_code, 422, response.get_data(as_text=True))
        problem = response.get_json()["data"]["problem"]
        self.assertEqual(problem["stage_id"], "input")
        self.assertIn("设计规格", response.get_data(as_text=True))

    def test_v2_task_plan_read_and_document_download(self) -> None:
        from taskplan_service.graph_store import Versions

        fixture = ROOT / "tests" / "fixtures" / "legacy-taskplan-v2.json"
        plan = json.loads(fixture.read_text(encoding="utf-8"))
        plan_id = plan["metadata"]["plan_id"]
        store = Versions(self.app.extensions["taskplan_api"]["data_dir"])
        snapshot = {
            "id": plan_id,
            "sequence": 1,
            "revision": 1,
            "status": "awaiting_approval",
            "title": plan["source"]["project_name"],
            "origin": "test",
            "source": plan["source"],
            "graph": {
                "modules": plan["modules"],
                "work_packages": plan["work_packages"],
                "tasks": plan["tasks"],
                "dependencies": plan["dependencies"],
            },
            "graph_hash": plan["metadata"]["graph_hash"],
            "plan": plan,
            "problem": None,
        }
        store.reserve(snapshot)
        store.save(snapshot)

        read_resp = self.client.get(f"/api/v1/task-plans/{plan_id}")
        self.assertEqual(read_resp.status_code, 200)
        read_payload = read_resp.get_json()
        self.assertTrue(read_payload["ok"])
        self.assertEqual(read_payload["data"]["metadata"]["plan_id"], plan_id)

        raw_json = self.client.get(f"/api/v1/task-plans/{plan_id}/documents/json?sequence=1")
        self.assertEqual(raw_json.status_code, 200)
        self.assertIn('filename="TaskPlan.json"', raw_json.headers.get("Content-Disposition", ""))
        parsed = raw_json.get_json()
        self.assertEqual(parsed["metadata"]["plan_id"], plan_id)
        self.assertNotIn("request_id", parsed)

        tasks_md = self.client.get(f"/api/v1/task-plans/{plan_id}/documents/md?doc=tasks&sequence=1")
        self.assertEqual(tasks_md.status_code, 200)
        self.assertIn("text/markdown", tasks_md.mimetype)
        self.assertIn("# Tasks", tasks_md.get_data(as_text=True))

        orch_md = self.client.get(f"/api/v1/task-plans/{plan_id}/documents/md?doc=orchestration")
        self.assertEqual(orch_md.status_code, 200)
        self.assertIn("# Task Orchestration", orch_md.get_data(as_text=True))

        bad_fmt = self.client.get(f"/api/v1/task-plans/{plan_id}/documents/xml")
        self.assertEqual(bad_fmt.status_code, 400)

    def test_v2_imports_do_not_load_legacy_spec2plan_modules(self) -> None:
        code = (
            "import sys; "
            f"sys.path.insert(0, {str(ROOT)!r}); "
            "import taskplan_service.api, taskplan_service.graph_api, taskplan_service.graph_workflow; "
            "forbidden = {"
            "'spec2plan.analysis', 'spec2plan.decompose', 'spec2plan.governance', "
            "'spec2plan.pipeline', 'spec2plan.render', 'spec2plan.spec_parser', "
            "'spec2plan.taxonomy', 'spec2plan.topology', 'spec2plan.orchestrate', "
            "'spec2plan.plugins.model_review.review'}; "
            "leaked = sorted(forbidden & set(sys.modules)); "
            "assert not leaked, f'V1 modules leaked into V2 runtime: {leaked}'"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)


if __name__ == "__main__":
    unittest.main()