"""TaskPlan → Studio plan 桥接与任务分解面板测试。"""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest.mock import patch

import app as app_module
from engine.taskplan_bridge import plan_from_taskplan
from engine.orchestrator_bridge import ExternalOrchestrationError

FIXTURE = (
    Path(__file__).resolve().parent.parent
    / "integrations"
    / "se_workflow_studio"
    / "fixtures"
    / "course-demo"
    / "TaskPlan.json"
)


class TaskPlanBridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.task_plan = json.loads(FIXTURE.read_text(encoding="utf-8"))

    def test_taskplan_maps_to_current_plan(self) -> None:
        plan = plan_from_taskplan(self.task_plan)
        self.assertEqual(plan["meta"]["engine"], "task-decomposition")
        self.assertEqual(plan["meta"]["task_plan_id"], self.task_plan["plan_id"])
        self.assertEqual(len(plan["nodes"]), len(self.task_plan["tasks"]))
        self.assertGreaterEqual(len(plan["edges"]), 1)
        self.assertTrue(plan["stages"])
        self.assertEqual(plan["task_decomposition"]["plan_id"], self.task_plan["plan_id"])
        self.assertIn("agent_document", plan)
        first = next(node for node in plan["nodes"] if node["id"] == "T01")
        self.assertEqual(first["agent"], "pm")
        self.assertGreater(first["effort"], 0)

    def test_taskplan_has_heft_snapshot_and_traceability(self) -> None:
        plan = plan_from_taskplan(self.task_plan)
        snapshot = plan.get("orchestration")
        self.assertIsInstance(snapshot, dict)
        self.assertFalse(snapshot.get("stale"))
        self.assertIsNotNone(plan["stats"]["schedule_makespan"])
        self.assertEqual(plan["stats"]["heft_assigned"], len(plan["nodes"]))
        self.assertTrue(plan["critical_path"])
        self.assertEqual(plan["stats"]["schedule_critical_nodes"], len(plan["critical_path"]))
        first = next(node for node in plan["nodes"] if node["id"] == "T01")
        self.assertIn("主责承接", first["role"])
        self.assertEqual(first["owner_role"], "产品经理")
        self.assertTrue(first["requirement_ids"])
        self.assertTrue(first["acceptance_ids"])
        self.assertIsNotNone(first["scheduled_start"])
        self.assertIsNotNone(first["scheduled_finish"])

    def test_taskplan_heft_failure_leaves_no_mixed_schedule(self) -> None:
        with patch(
            "engine.taskplan_bridge.orchestrate_from_plan",
            side_effect=ExternalOrchestrationError("HEFT unavailable"),
        ):
            plan = plan_from_taskplan(self.task_plan)
        self.assertIsNone(plan["stats"]["schedule_makespan"])
        self.assertEqual(plan["stats"]["heft_assigned"], 0)
        self.assertEqual(plan["stats"]["schedule_critical_nodes"], 0)
        self.assertIsNone(plan["nodes"][0]["scheduled_start"])
        self.assertTrue(any("HEFT 编排失败" in item for item in plan["warnings"]))

    def test_taskplan_has_wbs_document(self) -> None:
        plan = plan_from_taskplan(self.task_plan, orchestrate=False)
        markdown = plan["agent_document"]["markdown"]
        self.assertIn("Agent 编排任务文档", markdown)
        self.assertIn("T01", markdown)
        self.assertTrue(plan["task_decomposition"]["work_packages"])


class TaskDecompositionPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.task_plan = json.loads(FIXTURE.read_text(encoding="utf-8"))
        cls.client = app_module.app.test_client()

    def test_workspace_shows_demo_task_plan(self) -> None:
        response = self.client.get("/?task_plan=course-demo")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn('id="task-decomposition"', html)
        self.assertIn("decomposition-result", html)
        self.assertIn("T01", html)

    def test_import_route_creates_result_plan(self) -> None:
        with patch("app.ensure_task_decomposition_backend"), patch(
            "app.task_decomposition_call", return_value=self.task_plan
        ):
            response = self.client.get(
                f"/tools/taskplan/{self.task_plan['plan_id']}/import"
            )
        self.assertEqual(response.status_code, 302)
        location = response.headers["Location"]
        self.assertIn("/result/", location)
        plan_id = location.rstrip("/").split("/")[-1]
        plan = app_module.store.get(plan_id)
        self.assertIsNotNone(plan)
        self.assertEqual(plan["meta"]["task_plan_id"], self.task_plan["plan_id"])
        page = self.client.get(location)
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn("task-decomposition", html)
        self.assertIn("decomposition-result", html)

    def test_demo_download(self) -> None:
        response = self.client.get("/tools/decomposition/course-demo/download/md")
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/markdown", response.mimetype)
        self.assertIn("# 项目任务分解计划", response.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
