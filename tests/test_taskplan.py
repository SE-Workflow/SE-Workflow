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

    def test_planner_shows_demo_task_plan(self) -> None:
        response = self.client.get("/tools/planner?task_plan=course-demo",follow_redirects=True)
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
        plan_id = location.split("#",1)[0].rstrip("/").split("/")[-1]
        plan = app_module.store.get(plan_id)
        self.assertIsNotNone(plan)
        self.assertEqual(plan["meta"]["task_plan_id"], self.task_plan["plan_id"])
        page = self.client.get(location)
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn("task-decomposition", html)
        self.assertIn("decomposition-result", html)

    def test_workspace_is_overview_and_decomposition_links_use_planner(self):
        home=self.client.get('/').get_data(as_text=True)
        self.assertNotIn('id="task-decomposition"',home)
        self.assertIn('/tools/planner#task-decomposition',home)
        link=self.client.get('/tools/decomposition?run='+'a'*32+'&version=2')
        self.assertEqual(link.status_code,409)  # Unknown/unapproved source never starts a model call.
        previous=self.client.get('/tools/decomposition/course-demo')
        self.assertIn('/tools/planner?',previous.headers['Location'])

    def test_demo_download(self) -> None:
        response = self.client.get("/tools/decomposition/course-demo/download/md")
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/markdown", response.mimetype)
        self.assertIn("# 项目任务分解计划", response.get_data(as_text=True))

    def test_navigation_resumes_last_viewed_and_switches_in_result_page(self):
        import tempfile
        from engine.store import PlanStore
        with tempfile.TemporaryDirectory() as directory, patch('app.store',PlanStore(Path(directory))):
            client=app_module.app.test_client()
            empty=client.get('/tools/planner')
            self.assertEqual(empty.status_code,200)
            self.assertIn('还没有可以继续的任务',empty.get_data(as_text=True))
            plan=plan_from_taskplan(self.task_plan)
            app_module.store.save('first-project',plan)
            import copy
            app_module.store.save('second-project',copy.deepcopy(plan))
            viewed=client.get('/result/first-project')
            self.assertIn('切换项目',viewed.get_data(as_text=True))
            self.assertIn('last_task_plan=',viewed.headers['Set-Cookie'])
            resumed=client.get('/tools/planner')
            self.assertIn('/result/first-project',resumed.headers['Location'])
            switched=client.get('/tools/planner?plan_id=second-project',follow_redirects=True)
            self.assertIn('second-project',switched.request.path)
            self.assertIn('/result/second-project',client.get('/tools/planner').headers['Location'])

    def test_demo_continues_to_orchestration_without_backend(self):
        with patch('app.ensure_task_decomposition_backend') as backend, patch('app.task_decomposition_call') as call:
            response = self.client.get('/tools/taskplan/course-demo/import',follow_redirects=True)
        self.assertEqual(response.status_code,200)
        backend.assert_not_called()
        call.assert_not_called()
        html = response.get_data(as_text=True)
        self.assertIn('课程任务编排演示',html)
        self.assertIn('aria-controls="pane-execution"',html)
        before_execution, execution = html.split('id="pane-execution"',1)
        self.assertIn('id="btn-open-execution"',before_execution)
        self.assertNotIn('id="btn-execute"',before_execution)
        self.assertIn('id="btn-execute"',execution)
        self.assertIn('id="execution-download"',execution)
        plan_id = response.request.path.rsplit('/',1)[-1]
        self.assertTrue(app_module.store.get(plan_id)['meta']['mock_demo'])
        edited = self.client.get(f'/api/plan/{plan_id}').get_json()['plan']
        edited['nodes'][0]['name'] += '（已编辑）'
        edited['meta'].pop('mock_demo')
        edited['meta'].pop('engine_label')
        saved = self.client.put(f'/api/plan/{plan_id}', json={'plan': edited})
        self.assertEqual(saved.status_code, 200)
        self.assertTrue(saved.get_json()['plan']['meta']['mock_demo'])
        self.assertTrue(app_module.store.get(plan_id)['meta']['mock_demo'])
        from dataclasses import replace
        from config import load_settings
        with patch('app.load_settings',return_value=replace(load_settings(),execution_backend='simulated')):
            started = self.client.post(f'/api/plan/{plan_id}/execution/start',json={})
            self.assertEqual(started.status_code,200)
            state = started.get_json()
            for _ in range(100):
                if state['status']!='running':break
                state=self.client.post(f'/api/plan/{plan_id}/execution/step').get_json()
            self.assertEqual(state['status'],'completed')
        with patch('app.load_settings',return_value=replace(load_settings(),execution_backend='http',execution_endpoint='http://unused.invalid')):
            self.assertEqual(self.client.post(f'/api/plan/{plan_id}/execution/start',json={}).status_code,400)


if __name__ == "__main__":
    unittest.main()
