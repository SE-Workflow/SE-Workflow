"""只安装 M5 包即可运行的独立回归；不得导入仓库根 taskplan_m5/engine/app。"""

from __future__ import annotations

import tempfile
from pathlib import Path

from taskplan_service import service
from taskplan_service.api import create_app
from taskplan_service.taskplan import approve_taskplan, verify_delivery_manifest
from taskplan_service.taskplan_schema import validate_taskplan
from spec2plan.pipeline import GenerationOptions

SPEC = """# 登录设计

## 需求

- FR-001 系统必须支持邮箱登录，并在成功后返回会话 Cookie。
验收：登录成功返回 200 且包含会话 Cookie。
"""

CONTRACT = {
    "requirements": {
        "FR-001": [
            {
                "text": "登录成功返回 200 且包含会话 Cookie",
                "method": "Test",
                "commands": ["pytest tests/test_auth.py -q"],
                "probes": ["harness/login.ok"],
            }
        ]
    }
}


def test_generate_and_validate_are_standalone() -> None:
    bundle = service.generate_from_spec(
        SPEC,
        project_name="独立登录规格",
        source_name="login.md",
    )
    plan = bundle.task_plan
    validate_taskplan(plan)
    assert plan["tasks"]
    assert plan["documents"]["tasks_md"]
    assert plan["validation_result"]["acceptance_total"] >= 1
    assert plan["validation_result"]["passed"] is True
    assert verify_delivery_manifest(plan)["valid"] is True


def test_manual_approval_preserves_audit_and_execution_gate() -> None:
    bundle = service.generate_from_spec(
        SPEC,
        project_name="独立契约",
        source_name="contract.md",
        options=GenerationOptions(acceptance_contract=CONTRACT),
    )
    plan = bundle.task_plan
    assert plan["validation_result"]["execution_ready"] is False
    approved = approve_taskplan(
        plan,
        reviewer="reviewer",
        scope="预发单批次",
    )
    assert approved["validation_result"]["execution_ready"] is True
    assert approved["validation_result"]["approval"]["reviewer"] == "reviewer"
    assert verify_delivery_manifest(approved)["valid"] is True


def test_api_runs_without_studio_and_approves_plan() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        app = create_app(
            testing=True,
            data_dir=Path(tmp) / "data",
            settings_dir=Path(tmp) / "settings",
        )
        client = app.test_client()
        response = client.post(
            "/api/v1/task-plans/from-spec",
            json={"spec_text": SPEC, "acceptance_contract": CONTRACT},
        )
        assert response.status_code == 200, response.get_json()
        plan = response.get_json()["data"]["task_plan"]
        assert plan["validation_result"]["passed"] is True
        approved = client.post(
            f"/api/v1/task-plans/{plan['plan_id']}/approve",
            json={"reviewer": "qa", "scope": "预发"},
        )
        assert approved.status_code == 200, approved.get_json()
        assert approved.get_json()["data"]["execution_ready"] is True
