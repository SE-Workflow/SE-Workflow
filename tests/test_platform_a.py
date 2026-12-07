"""Integration checks for A's real Mock engine behind the platform API."""
import tempfile
import io
import json
import zipfile
import time
import unittest
from unittest.mock import patch
from pathlib import Path

import platform_a
from app import app


class RequirementsPlatformTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1] / "data")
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
        self.assertEqual(self.client.get('/requirements').status_code, 200)
        home=self.client.get('/').get_data(as_text=True)
        self.assertIn('/static/css/workspace.css',home)
        self.assertNotIn('platform.css',home)
        workspace=self.client.get('/requirements').get_data(as_text=True)
        self.assertIn('id="create-form"',workspace)
        self.assertIn('next-step-help',workspace)
        self.assertIn('id="a-focus"',workspace)
        self.assertIn('id="download-version"',workspace)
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
        self.assertEqual(demo_handoff['kind'],'demo')
        self.assertIn('/tools/taskplan/course-demo/import',demo_handoff['url'])
        self.assertIn('course-demo',demo_handoff['url'])
        demo_page = self.client.get(demo_handoff['url'],follow_redirects=True)
        self.assertIn('课程任务编排演示',demo_page.get_data(as_text=True))
        self.assertNotIn('继续体验编排与模拟执行',demo_page.get_data(as_text=True))

        # Isolated fixture only: emulate model-origin approval without paying for a model.
        state = platform_a.store().load(run_id)
        state.mode = 'model'
        state.specs[-1].run_mode = 'model'
        platform_a.store().save(state, 'test_model_origin')
        handoff = self.client.get(endpoint).get_json()['handoff']
        self.assertEqual(handoff['version'], version)
        destination = self.client.get(handoff['url'], follow_redirects=True)
        self.assertEqual(destination.status_code, 200)
        self.assertIn('task_generation.js',destination.get_data(as_text=True))
        self.assertIn(f'value="{run_id}:{version}"', destination.get_data(as_text=True))

        fixture = Path(__file__).resolve().parents[1] / 'integrations/se_workflow_studio/fixtures/course-demo/TaskPlan.json'
        taskplan = json.loads(fixture.read_text(encoding='utf-8'))
        with patch('integrations.se_workflow_studio.ensure_backend'), patch('integrations.se_workflow_studio.studio_connection',return_value='connection'), patch('integrations.se_workflow_studio.call', side_effect=[{'id':'snapshot'},taskplan]) as call:
            generated = self.client.post('/tools/planner/decomposition', data={'source':f'{run_id}:{version}', 'request_id':'a'*32})
            self.assertEqual(generated.status_code,303)
            self.assertEqual(call.call_args_list[0].kwargs['body']['project_id'],run_id)
            self.assertEqual(call.call_args_list[0].kwargs['body']['version'],str(version))
        with patch('app.ensure_task_decomposition_backend'), patch('app.task_decomposition_call',return_value=taskplan):
            result_page = self.client.get(generated.headers['Location'],follow_redirects=True)
            self.assertEqual(result_page.status_code,200)
            self.assertIn('btn-execute',result_page.get_data(as_text=True))

        state = platform_a.store().load(run_id)
        state.specs[-1].status = 'draft'
        platform_a.store().save(state,'test_draft_guard')
        self.assertIsNone(self.client.get(endpoint).get_json()['handoff'])

    def test_input_validation(self):
        self.assertEqual(self.client.post('/api/requirements/runs',json={"idea":""}).status_code,409)
        self.assertEqual(self.client.get('/api/requirements/runs/not-a-run').status_code,409)
        self.assertEqual(self.client.get('/tools/planner',follow_redirects=True).status_code,200)
