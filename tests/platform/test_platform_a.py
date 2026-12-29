"""Integration checks for A's real Mock engine behind the platform API."""
import tempfile
import io
import json
import zipfile
import time
import unittest
from unittest.mock import patch
from pathlib import Path

import backend.features.design_spec.api as platform_a
from backend.app.main import app


class RequirementsPlatformTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[2] / "data")
        self.old_root = platform_a.DATA_ROOT
        platform_a.DATA_ROOT = Path(self.temp.name)
        self.client = app.test_client()

    def tearDown(self):
        platform_a.DATA_ROOT = self.old_root
        self.temp.cleanup()

    def wait(self, run_id):
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            response = self.client.get(f"/api/requirements/runs/{run_id}")
            self.assertEqual(response.status_code, 200)
            data = response.get_json()
            if not data["busy"]:
                return data
            time.sleep(.15)
        self.fail("A Mock background workflow did not stop at its human node")

    def test_mock_workflow_review_approval_exports(self):
        config = platform_a.modules()["config"]
        load = config.load_settings

        def compatibility_settings(path):
            settings = load(path)
            settings.workflow.mode = "lightweight"
            return settings

        self.enterContext(patch.object(config, "load_settings", side_effect=compatibility_settings))
        self.assertEqual(self.client.get('/requirements').status_code, 200)
        home=self.client.get('/').get_data(as_text=True)
        self.assertIn('<div id="root"></div>', home)
        workspace=self.client.get('/requirements').get_data(as_text=True)
        self.assertIn('<div id="root"></div>', workspace)
        response = self.client.post('/api/requirements/runs', json={"idea": "课程管理系统", "mode": "mock"})
        self.assertEqual(response.status_code, 202, response.get_json())
        run_id = response.get_json()['run_id']
        data = self.wait(run_id)
        self.assertIsNone(data['handoff'])
        self.assertEqual(data['state']['stage'], 'HUMAN_APPROVAL', data['state'].get('error'))
        self.assertGreater(len(data['state']['meeting']['transcript']), 0)
        self.assertFalse(data['state']['scorecards'][0]['passed'])
        self.assertTrue(data['state']['scorecards'][-1]['passed'])
        endpoint = f'/api/requirements/runs/{run_id}'
        wrong = self.client.post(endpoint+'/respond', json={"action":"approve","actor":"验收","note":"已读","version":999})
        self.assertEqual(wrong.status_code, 409)
        version = data['state']['specs'][-1]['version']
        result = self.client.post(endpoint+'/respond', json={"action":"approve","actor":"测试操作者","note":"仅确认Mock演示","version":version})
        self.assertEqual(result.status_code, 200, result.get_json())
        self.assertEqual(result.get_json()['state']['stage'], 'COMPLETED')
        self.assertEqual(self.client.get(endpoint+'/spec.json').get_json()['status'], 'frozen')
        md = self.client.get(endpoint+'/spec.md')
        self.assertEqual(md.status_code, 200)
        self.assertIn('FR-001', md.get_data(as_text=True))
        self.assertEqual(self.client.get(endpoint+'/spec.json?version=999').status_code,409)
        self.assertEqual(self.client.get(endpoint+'/spec.json?version=bad').status_code,409)
        self.assertEqual(self.client.get(endpoint+f'/spec.json?version={version}').get_json()['version'],version)
        bundle = self.client.get(endpoint+'/artifacts.zip')
        self.assertEqual(bundle.status_code,200)
        with zipfile.ZipFile(io.BytesIO(bundle.data)) as archive:
            expected = {'Run.json','Metrics.json','HumanDecisions.json','IdeaBrief.json',
                        'MeetingRecord.md','OpenIssues.md','RequirementsSpec.md',
                        'RequirementsSpec.json','TraceabilityMatrix.md',
                        'SolutionProposal-v001.md','Scorecard-v001.md'}
            self.assertTrue(expected.issubset(archive.namelist()),archive.namelist())
            exported=json.loads(archive.read('RequirementsSpec.json'))
            self.assertEqual(exported,self.client.get(endpoint+'/spec.json').get_json())
            self.assertEqual(exported['status'],'frozen')
            self.assertFalse(any('.env' in name or '/' in name for name in archive.namelist()))
        self.assertGreater(len(self.client.get(endpoint+'/events').get_json()['events']), 0)
        self.assertEqual(self.client.post(endpoint+'/resume',json={}).status_code,409)
        self.assertEqual(self.client.post(endpoint+'/respond',json={"action":"approve","actor":"验收","note":"重复审批","version":version}).status_code,409)
        demo_handoff = self.client.get(endpoint).get_json()['handoff']
        # 旧 V1 演示计划交接与导入入口已下线，M5 V2 是唯一任务分解入口。
        self.assertIsNone(demo_handoff)

        # Drive the formal route with an offline client. The mode is bound before validation.
        modules = platform_a.modules()
        course = (platform_a.MODULE_ROOT / "examples" / "course_idea.txt").read_text(encoding="utf-8")
        with patch.object(modules["config"], "api_key", return_value="test-key"), patch.object(
                modules["model"], "make_openai_client", side_effect=lambda _: modules["mock"].MockModelClient()):
            formal = self.client.post('/api/requirements/runs', json={"idea": course, "mode": "model"})
            self.assertEqual(formal.status_code, 202, formal.get_json())
            run_id = formal.get_json()['run_id']
            data = self.wait(run_id)
        endpoint = f'/api/requirements/runs/{run_id}'
        self.assertEqual(data['state']['stage'], 'HUMAN_APPROVAL', data['state'].get('error'))
        source = f'/api/integration/projects/{run_id}/requirements'
        version = data['state']['specs'][-1]['version']
        self.assertEqual(self.client.get(f'{source}/{version}').status_code, 409)
        result = self.client.post(endpoint+'/respond', json={"action":"approve","actor":"验收","note":"已读","version":version})
        self.assertEqual(result.status_code, 200, result.get_json())
        approved = self.client.get(f'{source}/{version}')
        self.assertEqual(approved.status_code, 200, approved.get_json())
        self.assertEqual(approved.get_json()["run_id"], run_id)
        handoff = self.client.get(endpoint).get_json()['handoff']
        self.assertEqual(handoff['version'], version)
        destination = self.client.get(handoff['url'], follow_redirects=True)
        self.assertEqual(destination.status_code, 200)
        self.assertIn('<div id="root"></div>', destination.get_data(as_text=True))
        context = self.client.get('/api/planner/decomposition/context', query_string={
            'run': run_id,
            'version': str(version),
        })
        self.assertEqual(context.status_code, 200)
        context_payload = context.get_json()
        self.assertEqual(context_payload['source'], f'{run_id}:{version}')
        self.assertTrue(context_payload['product_name'])
        if context_payload['handoff'] is not None:
            self.assertTrue(context_payload['handoff']['design_modules'])
        self.assertRegex(context_payload['request_id'], r'^[0-9a-f]{32}$')
        self.assertEqual(context_payload['workflow_url'], '/api/v1/task-plans/workflows')

        generated = self.client.post('/tools/planner/decomposition', data={'source':f'{run_id}:{version}', 'request_id':'a'*32})
        self.assertEqual(generated.status_code,404)
        api_generated = self.client.post('/api/planner/decomposition', json={
            'source': f'{run_id}:{version}',
            'request_id': 'a' * 32,
        })
        self.assertEqual(api_generated.status_code, 404)
        legacy_result = self.client.get('/result/' + 'a' * 32)
        self.assertEqual(legacy_result.status_code, 200)
        self.assertIn('<div id="root"></div>', legacy_result.get_data(as_text=True))

        state = platform_a.store().load(run_id)
        state.specs[-1].overview.core_value += ' approval-time modification'
        platform_a.store().save(state, 'test_modified_approval_guard')
        self.assertIsNone(self.client.get(endpoint).get_json()['handoff'])
        self.assertFalse(self.client.get(f'{source}/versions').get_json()[0]["eligible"])
        self.assertEqual(self.client.get(f'{source}/{version}').status_code, 409)
        self.assertEqual(self.client.get(f'{source}/latest-approved').status_code, 409)

    def test_input_validation(self):
        self.assertEqual(self.client.post('/api/requirements/runs',json={"idea":""}).status_code,409)
        self.assertEqual(self.client.get('/api/requirements/runs/not-a-run').status_code,409)
        self.assertEqual(self.client.get('/tools/planner',follow_redirects=True).status_code,200)

    def test_budget_override_updates_workflow_limits_at_human_gate(self):
        response = self.client.post('/api/requirements/runs', json={
            "idea": "名称：场地预约\n目标：核对时段占用\n用户：社团管理员\n范围：登记预约、确认取消\n验收：分日期核对预约和取消结果",
            "mode": "mock",
        })
        self.assertEqual(response.status_code, 202, response.get_json())
        run_id = response.get_json()["run_id"]
        data = self.wait(run_id)
        self.assertEqual(data["state"]["stage"], "PROPOSAL_APPROVAL", data["state"].get("error"))
        endpoint = f"/api/requirements/runs/{run_id}"

        updated = self.client.post(endpoint + "/budget", json={
            "max_review_revisions": 4,
            "max_human_reopens": 2,
            "actor": "测试操作者",
            "note": "大项目追加返工预算",
        })
        self.assertEqual(updated.status_code, 200, updated.get_json())
        state = platform_a.store().load(run_id)
        stage = platform_a.modules()["state_machine"].Stage
        self.assertEqual(state.stage, stage.PROPOSAL_APPROVAL)
        self.assertEqual(state.configuration["workflow"]["max_review_revisions"], 4)
        self.assertEqual(state.configuration["workflow"]["max_human_reopens"], 2)
        self.assertGreater(state.revision, data["state"]["revision"])

        invalid = self.client.post(endpoint + "/budget", json={"max_review_revisions": 4})
        self.assertEqual(invalid.status_code, 409, invalid.get_json())

    def test_requirements_example_api(self):
        response = self.client.get('/api/requirements/example')
        self.assertEqual(response.status_code, 200)
        self.assertIn('智能课程管理系统', response.get_json()['text'])

    def test_resume_exhausted_stage_uses_configured_or_explicit_limit(self):
        modules = platform_a.modules()
        config, workflow = modules["config"], modules["workflow"]
        stage = modules["state_machine"].Stage
        saved = config.Settings()
        saved.workflow.mode = "core"
        saved.workflow.max_stage_calls = 90
        configured = saved.model_copy(deep=True)
        configured.workflow.max_stage_calls = 100
        configured.model.timeout_seconds = saved.model.timeout_seconds + 10
        records = platform_a.store()
        idea = "名称：场地预约\n目标：核对时段占用\n用户：社团管理员\n范围：登记预约、确认取消\n验收：分日期核对预约和取消结果"
        with patch.object(config, "load_settings", return_value=saved):
            created = self.client.post("/api/requirements/runs", json={"idea": idea, "mode": "mock"})
            self.assertEqual(created.status_code, 202, created.json)
            created_body = created.json
            assert created_body is not None
            run_id = created_body["run_id"]
            approval = self.wait(run_id)
        self.assertEqual(approval["state"]["stage"], stage.PROPOSAL_APPROVAL, approval["state"]["error"])

        def exhaust(state, calls):
            state.stage, state.failed_stage, state.recoverable = stage.FAILED, stage.INDEPENDENT_REVIEW, True
            state.error = "review 达到阶段模型调用预算，可调整 max_stage_calls 后重试"
            state.metrics.stage_usage["review"] = workflow.StageUsage(calls=calls)
            records.save(state, "test_review_budget_exhausted")

        endpoint = f"/api/requirements/runs/{run_id}"
        with patch.object(config, "load_settings", return_value=configured), patch.object(platform_a, "launch") as launch:
            approved = self.client.post(endpoint + "/respond", json=approval["gate"] | {
                "action": "approve-proposal", "actor": "测试者", "note": "确认方案",
            })
            self.assertEqual(approved.status_code, 200, approved.json)
            state = records.load(run_id)
            self.assertEqual(state.stage, stage.INDEPENDENT_REVIEW)
            exhaust(state, 90)
            launch.reset_mock()
            view = self.client.get(endpoint)
            self.assertEqual(view.status_code, 200, view.json)
            view_body = view.json
            assert view_body is not None
            self.assertEqual(view_body["retry_budget"],
                             {"stage": "review", "used": 90, "limit": 90, "configured_limit": 100})
            invalid = self.client.post(endpoint + "/resume", json={"max_stage_calls": 90})
            self.assertEqual(invalid.status_code, 409, invalid.json)
            invalid_body = invalid.json
            assert invalid_body is not None
            self.assertIn("max_stage_calls 须大于 90", invalid_body["error"])
            self.assertEqual(records.load(state.run_id).revision, state.revision)
            launch.assert_not_called()

            reply = self.client.post(endpoint + "/resume", json={})
            self.assertEqual(reply.status_code, 202, reply.json)
            launch.assert_called_once_with(state.run_id)
            resumed = records.load(state.run_id)
            self.assertEqual(resumed.stage, stage.INDEPENDENT_REVIEW)
            self.assertEqual(resumed.metrics.stage_usage["review"].calls, 90)
            self.assertEqual(resumed.configuration["workflow"]["max_stage_calls"], 100)
            self.assertEqual(resumed.configuration["model"]["timeout_seconds"], saved.model.timeout_seconds)

            exhaust(resumed, 100)
            launch.reset_mock()
            refused = self.client.post(endpoint + "/resume", json={})
            self.assertEqual(refused.status_code, 409, refused.json)
            self.assertEqual(records.load(state.run_id).revision, resumed.revision)
            launch.assert_not_called()
            manual = self.client.post(endpoint + "/resume", json={"max_stage_calls": 125, "max_output_tokens": 20000})
            self.assertEqual(manual.status_code, 202, manual.json)
            launch.assert_called_once_with(state.run_id)
            updated = records.load(state.run_id)
            self.assertEqual(updated.stage, stage.INDEPENDENT_REVIEW)
            self.assertEqual(updated.configuration["workflow"]["max_stage_calls"], 125)
            self.assertEqual(updated.configuration["workflow"]["max_output_tokens"], 20000)
            self.assertEqual(updated.metrics.stage_usage["review"].calls, 100)
