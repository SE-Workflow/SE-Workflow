"""TaskPlan → Studio plan 桥接与任务分解面板测试。"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

MODULE_ROOT = Path(__file__).resolve().parents[2] / "backend" / "features" / "task_planning" / "engine"
if str(MODULE_ROOT) not in sys.path:
    sys.path.insert(0, str(MODULE_ROOT))

import backend.app.main as app_module
from backend.shared.engine.taskplan_bridge import plan_from_taskplan
from backend.shared.engine.orchestrator_bridge import ExternalOrchestrationError
from taskplan_service import service

FIXTURE = (
    Path(__file__).resolve().parents[2]
    / "backend"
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
        assert isinstance(snapshot, dict)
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
            "backend.shared.engine.taskplan_bridge.orchestrate_from_plan",
            side_effect=ExternalOrchestrationError("HEFT unavailable"),
        ):
            plan = plan_from_taskplan(self.task_plan)
        self.assertIsNone(plan["stats"]["schedule_makespan"])
        self.assertEqual(plan["stats"]["heft_assigned"], 0)
        self.assertEqual(plan["stats"]["schedule_critical_nodes"], 0)
        self.assertIsNone(plan["nodes"][0]["scheduled_start"])
        self.assertTrue(any("外部编排失败" in item for item in plan["warnings"]))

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
        self.assertIn('<div id="root"></div>', html)
        plan_id = response.request.path.rstrip("/").split("/")[-1]
        payload = self.client.get(
            f"/api/plan/{plan_id}/task-decomposition"
        ).get_json()
        self.assertIn("T01", [task["task_id"] for task in payload["task_plan"]["tasks"]])
        context = self.client.get(f"/api/plan/{plan_id}/graph-context").get_json()
        self.assertTrue(context["plan"]["nodes"])

    def test_import_route_creates_result_plan(self) -> None:
        response = self.client.get("/tools/taskplan/course-demo/import")
        self.assertEqual(response.status_code, 302)
        location = response.headers["Location"]
        self.assertIn("/result/", location)
        plan_id = location.split("#",1)[0].rstrip("/").split("/")[-1]
        plan = app_module.store.get(plan_id)
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan["meta"]["task_plan_id"], self.task_plan["plan_id"])
        page = self.client.get(location)
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn('<div id="root"></div>', html)
        payload = self.client.get(
            f"/api/plan/{plan_id}/task-decomposition"
        ).get_json()
        self.assertEqual(payload["task_plan_id"], self.task_plan["plan_id"])
        self.assertIn("T01", [task["task_id"] for task in payload["task_plan"]["tasks"]])

    def test_task_decomposition_api_provides_view_data_and_downloads(self) -> None:
        response = self.client.get("/tools/taskplan/course-demo/import")
        self.assertEqual(response.status_code, 302)
        plan_id = response.headers["Location"].split("#", 1)[0].rstrip("/").split("/")[-1]
        api = self.client.get(f"/api/plan/{plan_id}/task-decomposition")
        self.assertEqual(api.status_code, 200)
        payload = api.get_json()
        self.assertEqual(payload["plan_id"], plan_id)
        self.assertEqual(payload["task_plan_id"], self.task_plan["plan_id"])
        self.assertTrue(payload["is_demo"])
        self.assertFalse(payload["demo_locked"])
        self.assertTrue(payload["task_plan"]["work_packages"])
        self.assertTrue(payload["downloads"]["tasks_md"].startswith("/tools/"))
        self.assertIn("doc=tasks", payload["downloads"]["tasks_md"])
        self.assertEqual(self.client.get("/api/plan/missing-plan/task-decomposition").status_code, 404)

    def test_document_api_provides_island_context(self) -> None:
        response = self.client.get("/tools/taskplan/course-demo/import")
        self.assertEqual(response.status_code, 302)
        plan_id = response.headers["Location"].split("#", 1)[0].rstrip("/").split("/")[-1]
        payload = self.client.get(f"/api/plan/{plan_id}/document").get_json()
        self.assertIn("document", payload)
        self.assertFalse(payload["read_only"])
        self.assertIn("source_design", payload)
        result_html = self.client.get(f"/result/{plan_id}").get_data(as_text=True)
        self.assertIn('<div id="root"></div>', result_html)
        context = self.client.get(f"/api/plan/{plan_id}/graph-context").get_json()
        self.assertIn("agents_catalog", context)
        self.assertIn("task_projects", context)
        self.assertIn("demo_case", context)

        design = app_module._source_design_for_plan(
            {
                "task_decomposition": {
                    "source": {
                        "context": {
                            "design_handoff": {
                                "workflow_id": "a" * 32,
                                "design_version": 2,
                                "design_artifact_id": "SDD-009",
                            }
                        }
                    }
                }
            }
        )
        assert design is not None
        self.assertEqual(design["label"], "SDD-009")
        self.assertEqual(
            design["url"],
            f"/api/requirements/runs/{'a' * 32}/artifacts/design/2?format=md",
        )
        self.assertIsNone(app_module._source_design_for_plan({}))

        demo_plan_id = "fd30a41e79c4db9bf05c9b7e34f2cc41"
        self.assertEqual(self.client.get(f"/api/plan/{demo_plan_id}").status_code, 200)
        demo_document = self.client.get(
            f"/api/plan/{demo_plan_id}/document"
        ).get_json()
        self.assertTrue(demo_document["read_only"])

    def test_execution_context_api_provides_gate_and_island_flags(self) -> None:
        from types import SimpleNamespace

        response = self.client.get("/tools/taskplan/course-demo/import")
        self.assertEqual(response.status_code, 302)
        plan_id = response.headers["Location"].split("#", 1)[0].rstrip("/").split("/")[-1]
        with patch(
            "backend.features.task_execution.api.load_settings",
            return_value=SimpleNamespace(
                execution_backend="simulated",
                execution_configured=False,
            ),
        ):
            payload = self.client.get(
                f"/api/plan/{plan_id}/execution-context"
            ).get_json()
        self.assertEqual(payload["execution_backend"], "simulated")
        self.assertIsNone(payload["execution_block"])
        self.assertIsNone(payload["execution_gate"])
        self.assertFalse(payload["demo_locked"])
        self.assertIn("can_approve", payload)

    def test_graph_context_api_exposes_plan_and_agent_catalog(self) -> None:
        response = self.client.get("/tools/taskplan/course-demo/import")
        self.assertEqual(response.status_code, 302)
        plan_id = response.headers["Location"].split("#", 1)[0].rstrip("/").split("/")[-1]
        payload = self.client.get(
            f"/api/plan/{plan_id}/graph-context"
        ).get_json()
        self.assertEqual(payload["plan_id"], plan_id)
        self.assertTrue(payload["plan"]["nodes"])
        self.assertIn("stats", payload["view"])
        self.assertTrue(payload["agents_catalog"])
        self.assertIn("pm", [agent["id"] for agent in payload["agents_catalog"]])
        self.assertFalse(payload["read_only"])
        self.assertFalse(payload["demo_locked"])
        self.assertIn("demo_case", payload)
        self.assertTrue(payload["task_projects"])

    def test_workspace_is_overview_and_decomposition_links_use_planner(self):
        home=self.client.get('/').get_data(as_text=True)
        self.assertIn('<div id="root"></div>', home)
        link=self.client.get('/tools/decomposition?run='+'a'*32+'&version=2')
        self.assertEqual(link.status_code,409)  # Unknown/unapproved source never starts a model call.
        context=self.client.get('/api/planner/decomposition/context?run='+'a'*32+'&version=2')
        self.assertEqual(context.status_code,409)
        previous=self.client.get('/tools/decomposition/course-demo')
        self.assertIn('/tools/planner?',previous.headers['Location'])

    def test_demo_download(self) -> None:
        response = self.client.get("/tools/decomposition/course-demo/download/md")
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/markdown", response.mimetype or "")
        self.assertIn("# 项目任务分解计划", response.get_data(as_text=True))

    def test_navigation_lists_projects_and_switches_in_result_page(self):
        import tempfile
        from backend.shared.engine.store import PlanStore
        with tempfile.TemporaryDirectory() as directory, patch('backend.app.main.store',PlanStore(Path(directory))):
            client=app_module.app.test_client()
            empty=client.get('/api/planner/context')
            self.assertEqual(empty.status_code,200)
            empty_payload=empty.get_json()
            self.assertEqual(empty_payload['plans'],[])
            self.assertIn('spec_text',empty_payload['form'])
            plan=plan_from_taskplan(self.task_plan)
            app_module.store.save('first-project',plan)
            import copy
            app_module.store.save('second-project',copy.deepcopy(plan))
            viewed=client.get('/result/first-project')
            self.assertIn('<div id="root"></div>',viewed.get_data(as_text=True))
            self.assertIn('last_task_plan=',viewed.headers['Set-Cookie'])
            context=client.get('/api/plan/first-project/graph-context').get_json()
            self.assertIn('first-project',[item['id'] for item in context['task_projects']])
            self.assertIn('second-project',[item['id'] for item in context['task_projects']])
            home=client.get('/api/planner/context')
            self.assertEqual(home.status_code,200)
            self.assertIn('first-project',[item['plan_id'] for item in home.get_json()['plans']])
            switched=client.get('/tools/planner?plan_id=second-project',follow_redirects=True)
            self.assertIn('second-project',switched.request.path)
            self.assertEqual(client.get('/tools/planner').status_code,200)

    def test_demo_continues_to_orchestration_without_backend(self):
        response = self.client.get('/tools/taskplan/course-demo/import',follow_redirects=True)
        self.assertEqual(response.status_code,200)
        html = response.get_data(as_text=True)
        self.assertIn('<div id="root"></div>',html)
        plan_id = response.request.path.rsplit('/',1)[-1]
        context = self.client.get(f'/api/plan/{plan_id}/graph-context').get_json()
        self.assertTrue(context['plan']['meta']['mock_demo'])
        stored = app_module.store.get(plan_id)
        assert stored is not None
        self.assertTrue(stored['meta']['mock_demo'])
        edited = self.client.get(f'/api/plan/{plan_id}').get_json()['plan']
        edited['nodes'][0]['name'] += '（已编辑）'
        edited['meta'].pop('mock_demo')
        edited['meta'].pop('engine_label')
        saved = self.client.put(f'/api/plan/{plan_id}', json={'plan': edited})
        self.assertEqual(saved.status_code, 200)
        self.assertTrue(saved.get_json()['plan']['meta']['mock_demo'])
        stored = app_module.store.get(plan_id)
        assert stored is not None
        self.assertTrue(stored['meta']['mock_demo'])
        from dataclasses import replace
        from backend.shared.config import load_settings
        with patch('backend.features.task_execution.api.load_settings',return_value=replace(load_settings(),execution_backend='simulated')):
            started = self.client.post(f'/api/plan/{plan_id}/execution/start',json={})
            self.assertEqual(started.status_code,200)
            state = started.get_json()
            for _ in range(100):
                if state['status']!='running':break
                state=self.client.post(f'/api/plan/{plan_id}/execution/step').get_json()
            self.assertEqual(state['status'],'completed')
            self.assertEqual(state["execution_mode"], "simulated")
            self.assertEqual(state["summary"]["unverified"], len(state["tasks"]))
            for task in state["tasks"].values():
                self.assertIs(task["result"]["verified"], False)
                self.assertFalse(task["result"]["output"])
                self.assertFalse(task["result"]["artifacts"])
        with patch('backend.features.task_execution.api.load_settings',return_value=replace(load_settings(),execution_backend='http',execution_endpoint='http://unused.invalid')):
            self.assertEqual(self.client.post(f'/api/plan/{plan_id}/execution/start',json={}).status_code,400)

    def test_blocked_m5_plan_cannot_start_and_returns_409(self):
        from spec2plan.pipeline import GenerationOptions

        bundle = service.generate_from_spec(
            "# 登录规格\n\n## 需求\n\n- FR-001 系统必须支持邮箱登录。\n",
            project_name="登录门禁",
            source_name="login-gate.md",
            options=GenerationOptions(
                acceptance_contract={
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
            ),
        )
        plan = plan_from_taskplan(bundle.task_plan, orchestrate=False)
        plan_id = "blocked-m5-plan"
        app_module.store.save(plan_id, plan)
        from dataclasses import replace
        from backend.shared.config import load_settings

        # 模拟执行只验证任务/依赖结构：conditional 计划可以直接演示。
        with patch(
            'backend.features.task_execution.api.load_settings',
            return_value=replace(load_settings(), execution_backend='simulated'),
        ):
            simulated = self.client.post(
                f'/api/plan/{plan_id}/execution/start', json={}
            )
            self.assertEqual(simulated.status_code, 200, simulated.get_json())

        # 真实 HTTP 执行必须通过就绪门禁：未放行 409，人工放行后 200。
        with patch(
            'backend.features.task_execution.api.load_settings',
            return_value=replace(
                load_settings(),
                execution_backend='http',
                execution_endpoint='http://unused.invalid',
            ),
        ):
            response = self.client.post(
                f'/api/plan/{plan_id}/execution/start', json={}
            )
            self.assertEqual(response.status_code, 409)
            payload = response.get_json()
            self.assertEqual(payload.get("code"), "plan_not_execution_ready")

            approved = self.client.post(
                f'/api/plan/{plan_id}/approval',
                json={'reviewer': 'qa-lead', 'scope': '预发环境'},
            )
            self.assertEqual(approved.status_code, 200, approved.get_json())
            self.assertTrue(approved.get_json().get('execution_ready'))
            started = self.client.post(
                f'/api/plan/{plan_id}/execution/start', json={}
            )
            self.assertEqual(started.status_code, 200, started.get_json())

    def test_structure_failed_plan_cannot_start_even_if_execution_ready_true(self):
        from spec2plan.pipeline import GenerationOptions

        bundle = service.generate_from_spec(
            "# 登录规格\n\n## 需求\n\n- FR-001 系统必须支持邮箱登录。\n",
            project_name="结构门禁",
            source_name="structure-gate.md",
            options=GenerationOptions(
                acceptance_contract={
                    "requirements": {
                        "FR-001": [{"text": "登录成功返回 200", "method": "Test"}]
                    }
                }
            ),
        )
        plan = plan_from_taskplan(bundle.task_plan, orchestrate=False)
        validation = plan["task_decomposition"]["validation_result"]
        validation["passed"] = False
        validation["execution_ready"] = True
        plan_id = "structure-failed-plan"
        app_module.store.save(plan_id, plan)
        from dataclasses import replace
        from backend.shared.config import load_settings

        for backend, endpoint in (
            ('simulated', ''),
            ('http', 'http://unused.invalid'),
        ):
            with patch(
                'backend.features.task_execution.api.load_settings',
                return_value=replace(
                    load_settings(),
                    execution_backend=backend,
                    execution_endpoint=endpoint,
                ),
            ):
                response = self.client.post(
                    f'/api/plan/{plan_id}/execution/start', json={}
                )
                self.assertEqual(response.status_code, 409, (backend, response.get_json()))
                self.assertIn('passed=false', response.get_json().get('detail', ''))

    def test_save_without_task_decomposition_keeps_snapshot_and_versions_in_sync(self):
        resp = self.client.post(
            '/tools/planner/from-spec',
            data={'spec_text': '# 规格\n\n## 需求\n\n### REQ-001 登录\n系统必须支持登录。\n验收：登录成功返回令牌。\n'},
        )
        self.assertEqual(resp.status_code, 302)
        import re as _re
        location_match = _re.search(r'/result/([^/?#]+)', resp.headers['Location'])
        assert location_match is not None
        plan_id = location_match.group(1)
        before = self.client.get(f'/api/v1/task-plans/{plan_id}').get_json()['data']
        plan = self.client.get(f'/api/plan/{plan_id}').get_json()['plan']
        old_revision = int(before.get('revision') or 1)
        plan['nodes'][0]['name'] = '编辑后的任务标题'
        plan.pop('task_decomposition', None)  # 旧前端只回传图字段
        saved = self.client.put(f'/api/plan/{plan_id}', json={'plan': plan})
        self.assertEqual(saved.status_code, 200, saved.get_json())
        after = self.client.get(f'/api/v1/task-plans/{plan_id}').get_json()['data']
        self.assertEqual(int(after['revision']), old_revision + 1)
        self.assertEqual(
            int(saved.get_json()['plan']['meta']['revision']), int(after['revision'])
        )
        self.assertIn('编辑后的任务标题', [t.get('title') for t in after['tasks']])

    def test_legacy_snapshot_id_alias_and_removed_source_endpoints(self):
        # snapshot_id 是 run_id 的历史别名：格式错误时错误信息一致，
        # 合法但不存在的 run 返回 409/404 而不是“run_id 必填”。
        resp = self.client.post('/api/v1/task-plans/generate', json={'snapshot_id': 'not-hex'})
        self.assertEqual(resp.status_code, 400)
        self.assertIn('run_id', resp.get_json()['error'])
        legacy = self.client.post('/api/task-plans/generate', json={'snapshot_id': 'not-hex'})
        self.assertEqual(legacy.status_code, 400)
        gone = self.client.post('/api/integrations/requirements/connect', json={})
        self.assertEqual(gone.status_code, 410)
        self.assertEqual(gone.get_json().get('code'), 'legacy_requirements_source_removed')
        snapshots = self.client.get('/api/snapshots')
        self.assertEqual(snapshots.status_code, 410)


if __name__ == "__main__":
    unittest.main()
