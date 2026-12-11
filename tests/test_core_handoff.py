"""Six-stage Flask and TaskPlan integration with offline model transports."""
import json
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

import platform_a
from app import app
from backend.app.main import create_app as taskplan_app
from backend.app.settings import Settings as TaskPlanSettings
from engine.store import PlanStore

IDEA = "名称：场地预约\n目标：核对时段占用\n用户：社团管理员\n范围：登记预约、确认取消\n验收：分日期核对预约和取消结果"
CORE_ACTIONS = ("approve-proposal", "approve-review", "approve", "approve-design")
PLANS = "/api/task-plans"
SOURCE = "/api/integrations/requirements"


class HandoffTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.plans = PlanStore(self.path / "plans")
        self.enterContext(patch.object(platform_a, "DATA_ROOT", self.path / "runs"))
        self.enterContext(patch("app.store", self.plans))
        self.client = app.test_client()

    def create(self, mode="mock"):
        response = self.client.post("/api/requirements/runs", json={"idea": IDEA, "mode": mode, "request_id": "c" * 32})
        self.assertEqual(response.status_code, 202, response.json)
        self.run_id = response.json["run_id"]
        self.path_run = f"/api/requirements/runs/{self.run_id}"

    def wait(self):
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            response = self.client.get(self.path_run)
            self.assertEqual(response.status_code, 200, response.json)
            if not response.json["busy"]:
                return response.json
            time.sleep(.04)
        self.fail("后台未在时限内结束当前阶段")

    def act(self, action, *, view=None, feedback="验收已完成"):
        view = view or self.wait()
        return self.client.post(self.path_run + "/respond",
                                json=(view["gate"] or {}) | {"action": action, "actor": "测试者", "note": feedback})

    def approve_all(self):
        for action in CORE_ACTIONS:
            data = self.wait()
            self.assertIn(action, data["actions"], data["state"]["error"])
            self.assertIsNone(data["handoff"])
            result = self.act(action, view=data)
            self.assertEqual(result.status_code, 200, result.json)
        return self.wait()

    def test_mock_plan_from_design_and_stale_result_keeps_plan(self):
        self.create()
        first = self.wait()
        self.assertEqual(len(first["stages"]), 6)
        self.assertEqual(self.client.post("/api/requirements/runs",
            json={"idea": IDEA, "request_id": "c" * 32}).json["run_id"], self.run_id)
        self.assertEqual(len(self.client.get("/api/requirements/runs").json["runs"]), 1)
        self.assertEqual(self.client.get(f"/tools/planner?run={self.run_id}&version=1", follow_redirects=True).status_code, 409)
        completed = self.approve_all()
        link = completed["handoff"]["url"]
        page = self.client.get(link, follow_redirects=True)
        self.assertIn("SDD-001", page.get_data(as_text=True))
        self.assertEqual(self.plans.recent(), [])
        params = {"source": self.run_id + ":1", "request_id": "d" * 32, "design_version": 1}
        generated = self.client.post("/tools/planner/decomposition", data=params)
        self.assertEqual(generated.status_code, 303)
        plan_id = self.plans.recent()[0]["id"]
        self.assertTrue(all(node["design_ids"] for node in self.plans.get(plan_id)["nodes"]))
        replay = self.client.post("/tools/planner/decomposition", data=params)
        self.assertEqual(replay.location, generated.location)
        self.assertEqual(self.act("revise-design", feedback="明确取消后的错误返回").status_code, 200)
        self.assertIn("来源需求或设计已修订", self.client.get(generated.location).get_data(as_text=True))
        self.assertEqual(self.client.post("/tools/planner/decomposition", data=params).status_code, 409)
        self.assertEqual(self.plans.recent()[0]["id"], plan_id)
        self.assertEqual(self.client.get(self.path_run + "/artifacts/design/1?format=json").status_code, 200)
        self.wait()

    def test_stale_and_duplicate_approval_are_rejected(self):
        self.create()
        first = self.wait()
        wrong = first | {"gate": first["gate"] | {"revision": first["gate"]["revision"] - 1}}
        self.assertEqual(self.act("approve-proposal", view=wrong).status_code, 409)
        self.assertEqual(self.act("approve-proposal", view=first).status_code, 200)
        self.wait()
        self.assertEqual(self.act("approve-proposal", view=first).status_code, 409)

    def test_cold_start_initializes_sqlite_once_under_polling(self):
        records = platform_a.modules()["store"]
        initialize = records.StateStore

        def delayed(path):
            time.sleep(.03)
            return initialize(path)

        with patch.object(records, "StateStore", side_effect=delayed) as opened, ThreadPoolExecutor(max_workers=4) as pool:
            calls = [pool.submit(lambda: app.test_client().get("/api/requirements/runs")) for _ in range(3)]
            calls.append(pool.submit(lambda: app.test_client().post("/api/requirements/runs", json={"idea": IDEA})))
            self.assertEqual([call.result().status_code for call in calls], [200, 200, 200, 202])
            opened.assert_called_once()
            self.run_id = calls[-1].result().json["run_id"]
            self.path_run = f"/api/requirements/runs/{self.run_id}"
            self.wait()

    def fake_llm_gateway(self):
        mock = platform_a.modules()["mock"]

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                answer = mock.reply(json.loads(request["messages"][-1]["content"]))
                content = json.dumps({"id": "test-request", "object": "chat.completion", "created": 0,
                    "model": "local-test", "choices": [{"index": 0, "finish_reason": "stop",
                    "message": {"role": "assistant", "content": json.dumps(answer, ensure_ascii=False)}}],
                    "usage": {"prompt_tokens": 12, "completion_tokens": 10, "total_tokens": 22}}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)

            def log_message(self, *_):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.shutdown)
        settings = platform_a.modules()["config"].Settings()
        settings.workflow.mode = "core"
        settings.model.name = "local-test"
        settings.model.base_url = f"http://127.0.0.1:{server.server_port}/v1"
        settings.model.retry_delay_seconds = 0
        self.enterContext(patch.object(platform_a.modules()["config"], "load_settings", return_value=settings))
        self.enterContext(patch.object(platform_a.modules()["config"], "api_key", return_value="fake-local-key"))
        self.enterContext(patch.object(platform_a.modules()["model"], "api_key", return_value="fake-local-key"))

    def test_http_model_and_formal_taskplan_source(self):
        self.fake_llm_gateway()
        self.create("model")
        completed = self.approve_all()
        self.assertEqual(completed["handoff"]["design_version"], 1)
        cfg = TaskPlanSettings()
        cfg.storage, cfg.database_url = self.path, "sqlite:///" + str(self.path / "taskplan.db")
        cfg.source_url, cfg.production, cfg.origins = "", False, set()
        cfg.model_url, cfg.model, cfg.model_key = "http://fake-model.test/v1", "test", "fixture"

        def source_request(request):
            reply = app.test_client().get(request.url.path)
            return httpx.Response(reply.status_code, content=reply.data, headers=reply.headers)

        def plan_model(request):
            data = json.loads(json.loads(request.content)["messages"][-1]["content"])
            if "assigned_tasks" in data:
                answer = {"tasks": [dict(item, description="交付设计内容", objective="通过验收", steps=["核对设计"],
                    inputs=["已批准设计"], outputs=["结果"], deliverables=["报告"], owner_role="开发", priority="P1",
                    estimated_effort=2, completion_criteria=["验收通过"], acceptance_criteria=["按源规格验收"], risks=[],
                    status="todo") for item in data["assigned_tasks"]]}
                self.assertTrue(data["context"]["design_handoff"]["design_modules"])
            elif "decomposition" in data:
                source = data["source"]
                self.assertEqual(source["context"]["design_handoff"]["design_version"], 1)
                answer = {"summary": "测试计划", "risks": [], "assumptions": [],
                          "modules": [dict(module_id="M1", title="实现", objective="交付功能",
                                           responsibilities=["按设计交付"], deliverables=["报告"])],
                          "work_packages": [dict(work_package_id="W1", module_id="M1", title="规格实现",
                                                 objective="可验收", scope=["软件交付"], deliverables=["验收记录"])],
                          "tasks": [dict(task_id=task["id"], module_id="M1", work_package_id="W1", title=task["name"],
                                         requirement_ids=[req["id"]], acceptance_ids=[case["id"] for case in req["acceptance"]],
                                         dependencies=[]) for task, req in zip(data["decomposition"]["tasks"], source["requirements"], strict=True)]}
            else:
                self.assertTrue(data["context"]["design_handoff"]["design_content"])
                answer = {"summary": "测试分解", "domain": "项目", "scale": "小型", "platforms": ["Web"],
                          "tasks": [dict(id=f"T{i:02}", name="交付" + req["id"], module="实现", description=req["description"],
                                         priority="P1", effort=1, agent="backend", acceptance="按冻结版本验收")
                                    for i, req in enumerate(data["requirements"], 1)]}
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(answer)}}]})

        with TestClient(taskplan_app(cfg, httpx.MockTransport(source_request), httpx.MockTransport(plan_model))) as backend:
            connection = backend.post(SOURCE + "/connect", json={"base_url": "http://studio.test"}).json()["id"]
            source = backend.post(SOURCE + "/sync", json={"connection_id": connection, "project_id": self.run_id,
                                                          "version": "1", "design_version": 1})
            self.assertEqual(source.status_code, 200, source.text)
            body = {"snapshot_id": source.json()["id"], "request_id": "test-plan"}
            plan = backend.post(PLANS + "/generate", json=body)
            self.assertEqual(plan.status_code, 201, plan.text)
            self.assertTrue(plan.json()["validation_result"]["passed"])
            self.assertTrue(all(plan.json()["design_traceability"].values()))
            self.assertEqual(self.act("revise-design").status_code, 200)
            stale = backend.post(PLANS + "/generate", json=body | {"request_id": "stale"})
            self.assertEqual(stale.status_code, 409, stale.text)
            self.wait()
