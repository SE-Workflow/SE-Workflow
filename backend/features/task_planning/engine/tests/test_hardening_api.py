"""M5 独立 API 加固回归：导入重算、审批修订/冻结、审计 trail、存储 CAS。"""

from __future__ import annotations

import copy
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from taskplan_service.api import create_app  # noqa: E402
from taskplan_service.api_store import TaskPlanStore, TaskPlanStoreError  # noqa: E402

SPEC_TEXT = (
    "# 登录设计\n\n"
    "## 需求\n\n"
    "- FR-001 系统必须支持邮箱登录。\n"
    "验收：登录成功返回 200，错误密码返回 401。\n"
)


class HardeningApiTests(unittest.TestCase):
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

    def _generate(self) -> dict:
        response = self.client.post(
            "/api/v1/task-plans/from-spec",
            json={
                "spec_text": SPEC_TEXT,
                "project_name": "加固",
                "acceptance_contract": {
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
                },
            },
        )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        return response.get_json()["data"]

    def test_import_drops_forged_conclusions(self) -> None:
        generated = self._generate()
        forged = copy.deepcopy(generated["task_plan"])
        forged["plan_id"] = "forged-standalone"
        forged["validation_result"]["execution_ready"] = True
        forged["validation_result"]["approval"] = {
            "decision": "approved",
            "reviewer": "attacker",
        }
        response = self.client.post(
            "/api/v1/task-plans/import", json={"task_plan": forged}
        )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        read = self.client.get("/api/v1/task-plans/forged-standalone")
        stored = read.get_json()["data"]["task_plan"]
        self.assertFalse(stored["validation_result"]["execution_ready"])
        self.assertIsNone(stored["validation_result"].get("approval"))

    def test_approve_bumps_revision_and_leaves_queryable_trail(self) -> None:
        generated = self._generate()
        plan_id = generated["plan_id"]
        revision = generated["task_plan"]["revision"]
        approved = self.client.post(
            f"/api/v1/task-plans/{plan_id}/approve",
            json={"reviewer": "qa-lead", "scope": "预发", "revision": revision},
        )
        self.assertEqual(approved.status_code, 200, approved.get_data(as_text=True))
        self.assertEqual(approved.get_json()["data"]["revision"], revision + 1)
        stale = self.client.post(
            f"/api/v1/task-plans/{plan_id}/approve",
            json={"reviewer": "qa-lead", "scope": "预发", "revision": revision},
        )
        self.assertEqual(stale.status_code, 409)
        trail = self.client.get(f"/api/v1/task-plans/{plan_id}/approvals")
        self.assertEqual(trail.status_code, 200)
        history = trail.get_json()["data"]["history"]
        self.assertTrue(history)
        self.assertEqual(history[-1]["decision"], "approved")
        self.assertEqual(history[-1]["reviewer"], "qa-lead")

    def test_frozen_plan_rejects_approval(self) -> None:
        generated = self._generate()
        plan_id = generated["plan_id"]
        frozen = self.client.post(
            f"/api/v1/task-plans/{plan_id}/freeze",
            json={"revision": generated["task_plan"]["revision"]},
        )
        self.assertEqual(frozen.status_code, 200, frozen.get_data(as_text=True))
        approved = self.client.post(
            f"/api/v1/task-plans/{plan_id}/approve",
            json={"reviewer": "qa-lead", "scope": "预发"},
        )
        self.assertEqual(approved.status_code, 400)
        self.assertIn("冻结", approved.get_json()["error"])

    def test_freeze_recomputes_tampered_stored_validation(self) -> None:
        generated = self._generate()
        plan_id = generated["plan_id"]
        store = TaskPlanStore(self.base / "data")
        record = store.get_record(plan_id)
        assert record is not None
        record["task_plan"]["validation_result"]["execution_ready"] = True
        store.update(record)
        frozen = self.client.post(
            f"/api/v1/task-plans/{plan_id}/freeze",
            json={"revision": record["task_plan"]["revision"]},
        )
        self.assertEqual(frozen.status_code, 200, frozen.get_data(as_text=True))
        validation = frozen.get_json()["data"]["task_plan"]["validation_result"]
        self.assertFalse(validation["execution_ready"])

    def test_store_update_compare_and_swap(self) -> None:
        generated = self._generate()
        plan_id = generated["plan_id"]
        store = TaskPlanStore(self.base / "data")
        record = store.get_record(plan_id)
        assert record is not None
        revision = record["record_revision"]

        def attempt(index: int):
            candidate = copy.deepcopy(record)
            candidate["task_plan"]["summary"] = f"写者{index}"
            try:
                store.update(candidate, expected_record_revision=revision)
                return "ok"
            except TaskPlanStoreError as exc:
                return "conflict" if exc.status == 409 else f"error:{exc.status}"

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt, [1, 2]))
        self.assertEqual(sorted(results), ["conflict", "ok"])


if __name__ == "__main__":
    unittest.main()
