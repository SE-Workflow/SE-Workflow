"""标准库 HTTP 服务端到端测试：真实端口 + urllib 请求。"""

from __future__ import annotations

import json
import threading
import unittest
import urllib.error
import urllib.request

from agent_orchestrator.models import (
    DependencyEdge,
    OrchestrationPlan,
    SchedulingPolicy,
    ScoreBreakdown,
    TaskAssignment,
)
from agent_orchestrator.repository import InMemoryPlanRepository
from agent_orchestrator.server import create_server


def make_plan() -> OrchestrationPlan:
    score = ScoreBreakdown(agent_id="A1", total_score=0.9)
    assignment = TaskAssignment(
        task_id="T1", agent_id="A1", start=0.0, finish=2.0, score=score
    )
    return OrchestrationPlan(
        requirement="REQ",
        policy=SchedulingPolicy.HEFT,
        edges=[DependencyEdge(source="T1", target="T2")],
        assignments=[assignment],
        stages=[],
        parallel_groups=[],
        timeline={"A1": []},
        metrics={"makespan": 2.0},
    )


class HttpServerTest(unittest.TestCase):
    def setUp(self):
        self.repo = InMemoryPlanRepository()
        self.server = create_server("127.0.0.1", 0, self.repo)
        self.port = self.server.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(
            target=self.server.serve_forever, daemon=True
        )
        self.thread.start()
        self.addCleanup(self._shutdown)

    def _shutdown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def _request(self, method, path, body=None, headers=None):
        data = None
        if body is not None:
            data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(
            self.base + path, data=data, method=method, headers=headers or {}
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                raw = resp.read()
                return resp.status, json.loads(raw) if raw else None
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            return exc.code, json.loads(raw) if raw else None

    def test_health(self):
        status, body = self._request("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "ok")
        self.assertIn("version", body)

    def test_empty_list(self):
        status, body = self._request("GET", "/plans")
        self.assertEqual(status, 200)
        self.assertEqual(body["plans"], [])

    def test_put_then_get(self):
        plan_dict = make_plan().to_dict()
        status, body = self._request("PUT", "/plans/p1", plan_dict)
        self.assertEqual(status, 200)
        self.assertTrue(body["saved"])

        status, body = self._request("GET", "/plans/p1")
        self.assertEqual(status, 200)
        self.assertEqual(body, plan_dict)

    def test_get_missing_returns_404(self):
        status, _ = self._request("GET", "/plans/nope")
        self.assertEqual(status, 404)

    def test_delete_then_missing(self):
        self._request("PUT", "/plans/p1", make_plan().to_dict())
        status, _ = self._request("DELETE", "/plans/p1")
        self.assertEqual(status, 204)
        status, _ = self._request("GET", "/plans/p1")
        self.assertEqual(status, 404)

    def test_post_envelope(self):
        envelope = {"plan_id": "p2", "plan": make_plan().to_dict()}
        status, body = self._request("POST", "/plans", envelope)
        self.assertEqual(status, 200)
        status, body = self._request("GET", "/plans/p2")
        self.assertEqual(status, 200)
        self.assertEqual(body, envelope["plan"])

    def test_invalid_json_returns_400(self):
        status, body = self._request(
            "PUT", "/plans/p1", b"{not json",
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(status, 400)
        self.assertIn("error", body)

    def test_invalid_plan_id_returns_400(self):
        status, _ = self._request(
            "PUT", "/plans/..%2Fevil", make_plan().to_dict()
        )
        self.assertEqual(status, 400)

    def test_unknown_path_404(self):
        status, _ = self._request("GET", "/nonsense")
        self.assertEqual(status, 404)

    def test_list_reflects_saved_plans(self):
        self._request("PUT", "/plans/b", make_plan().to_dict())
        self._request("PUT", "/plans/a", make_plan().to_dict())
        status, body = self._request("GET", "/plans")
        self.assertEqual(body["plans"], ["a", "b"])


if __name__ == "__main__":
    unittest.main()
