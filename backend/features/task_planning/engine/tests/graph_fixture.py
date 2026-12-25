"""Synthetic data and a loopback Chat Completions endpoint. Never imported by runtime."""

import json
import os
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[5]
DESIGN = "design-v001.md"
FIXTURE_DIR = Path(__file__).parent / "fixtures/sdd"
REVIEW = {
    "passed": True,
    "summary": "覆盖已声明的用户故事和异常场景",
    "warnings": [],
    "blockers": [],
}


def sample():
    return {
        "spec_text": (FIXTURE_DIR / DESIGN).read_text(encoding="utf-8"),
        "source_name": DESIGN,
        "calendar": {"start_date": "2026-12-18", "holidays": ["2026-12-21"]},
    }


def graph():
    def ref():
        return dict(
            source_file=DESIGN,
            quote="GET /orders.csv 先验证会话",
            heading_path=["untrusted"],
            line=888,
            source_type="design",
            section="untrusted",
        )

    rows = [
        ("T01", "定义下载契约", "api-engineer", 1, ["设计规格"], "下载接口契约"),
        ("T02", "实现会话校验", "security-engineer", 2, ["下载接口契约"], "鉴权中间件"),
        ("T03", "实现 CSV 序列化", "core-engineer", 3, ["下载接口契约"], "编码器"),
        ("T04", "验证端到端响应", "test-engineer", 1, ["鉴权中间件", "编码器"], "集成记录"),
    ]
    tasks = []
    for tid, name, role, days, inputs, output in rows:
        tasks.append(
            dict(
                task_id=tid,
                task_name=name,
                task_description=name + "并核对匿名请求与本人订单的响应",
                module_id="orders",
                work_package_id="WP1",
                parent_task_id=None,
                task_type="work",
                task_phase="验收" if tid == "T04" else "交付",
                priority="P1",
                task_inputs=inputs,
                task_outputs=[output],
                deliverables=[output],
                acceptance_criteria=["401 空正文，无缓存"],
                verification_method="用隔离的订单快照验证匿名和登录响应",
                risks=["会话失效"],
                assumptions=[],
                estimated_effort_person_days=days,
                optimistic_effort=days * 0.8,
                most_likely_effort=days,
                pessimistic_effort=days * 1.4,
                estimate_confidence=0.8,
                estimate_basis="依据两个用户及空集样本的工作量",
                owner_role=role,
                required_skills=["HTTP"],
                suggested_agent=role,
                resource_requirements=["测试环境"],
                role_assignment_reason="在目录中负责对应接口的开发和验证",
                requirement_ids=["FR-001", "NFR-001"],
                design_ids=["DES-001"],
                acceptance_ids=[f"AC-{i:03}" for i in range(1, 7)],
                source_refs=[ref()],
            )
        )
    edges = []
    for i, j in [(0, 1), (0, 2), (1, 3), (2, 3)]:
        edges.append(
            dict(
                source_task_id=rows[i][0],
                target_task_id=rows[j][0],
                dependency_type="FS",
                dependency_reason="需要已定义的" + rows[i][-1],
                predecessor_deliverable=rows[i][-1],
                successor_input=rows[i][-1],
                source_refs=[ref()],
            )
        )
    return {
        "modules": [{"module_id": "orders", "name": "订单下载"}],
        "work_packages": [{"module_id": "orders", "work_package_id": "WP1", "name": "下载接口"}],
        "tasks": tasks,
        "dependencies": edges,
    }


def split_csv():
    """Replace T03 with two ordered tasks; external interfaces stay intact."""
    g = graph()
    old = g["tasks"][2]
    a = dict(
        old,
        task_id="T03A",
        task_name="准备订单字段",
        deliverables=["订单字段"],
        task_outputs=["订单字段"],
        requirement_ids=["FR-001"],
        acceptance_ids=["AC-001", "AC-002", "AC-004"],
    )
    b = dict(
        old,
        task_id="T03B",
        task_name="编码并处理异常",
        task_inputs=["订单字段"],
        acceptance_ids=["AC-003", "AC-005", "AC-006"],
    )
    for child in (a, b):
        child.update(
            optimistic_effort=1,
            most_likely_effort=1.5,
            estimated_effort_person_days=1.5,
            pessimistic_effort=2,
        )
    incoming, outgoing = g["dependencies"][1], g["dependencies"][3]
    return dict(
        splits=[
            dict(original_task_id="T03", reason="分开字段准备和编码，总人日不变", tasks=[a, b])
        ],
        dependencies=[
            dict(incoming, target_task_id="T03A"),
            dict(
                incoming,
                source_task_id="T03A",
                target_task_id="T03B",
                predecessor_deliverable="订单字段",
                successor_input="订单字段",
            ),
            dict(outgoing, source_task_id="T03B"),
        ],
    )


def answer(purpose):
    return graph() if purpose in ("task_graph_generation", "task_graph_revision") else REVIEW


@contextmanager
def provider(directory, status=200, *, graph_review=None):
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            purpose = data["messages"][0]["content"].split()[1]
            purpose = purpose.split("。")[0]
            calls.append((self.path, purpose, data))
            payload = json.loads(data["messages"][1]["content"])
            response = split_csv() if "refinement" in payload else answer(purpose)
            if purpose == "task_graph_review" and graph_review is not None:
                response = graph_review(payload["graph"])
            files = payload["originals"]
            design = next((f for f in files if f == DESIGN or f.endswith(".md")), DESIGN)
            if "dependencies" in response:
                for row in (
                    response.get("tasks", [])
                    + [t for split in response.get("splits", []) for t in split["tasks"]]
                    + response["dependencies"]
                ):
                    row["source_refs"][0]["source_file"] = design
            if "refinement" in payload:
                response["splits"][0]["internal_dependencies"] = [response.pop("dependencies")[1]]
            body = json.dumps(
                {
                    "id": "local-" + str(len(calls)),
                    "model": "loopback-model",
                    "choices": [{"message": {"content": json.dumps(response, ensure_ascii=False)}}],
                }
            )
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        env = dict(
            SPEC2PLAN_SETTINGS_DIR=str(directory),
            SPEC2PLAN_LLM_API_KEY="local-test-only",
            SPEC2PLAN_LLM_MODEL="loopback-model",
            LLM_MOCK_MODE="false",
            NO_PROXY="127.0.0.1,localhost",
            SPEC2PLAN_LLM_BASE_URL=f"http://127.0.0.1:{server.server_port}/v1",
        )
        try:
            with patch.dict(os.environ, env):
                yield calls
        finally:
            server.shutdown()
