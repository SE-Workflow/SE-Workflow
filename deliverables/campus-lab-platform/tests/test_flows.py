"""End-to-end flow tests for the campus lab platform demo."""
from __future__ import annotations

import io
import os
import sys
import tempfile
from pathlib import Path

import pytest


TEST_DATA_DIR = tempfile.mkdtemp(prefix="campus-lab-platform-tests-")
os.environ["LAB_APP_DATA_DIR"] = TEST_DATA_DIR
PROJECT_DIR = Path(__file__).resolve().parents[1]
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

import app as labapp  # noqa: E402
import database as db  # noqa: E402


app = labapp.app
app.config.update(TESTING=True)


@pytest.fixture(autouse=True)
def reset_demo_data():
    conn = db.connect()
    try:
        db.reset_demo_conn(conn)
        conn.commit()
    finally:
        conn.close()
    yield


def csrf(client):
    with client.session_transaction() as session:
        return session.get("_csrf")


def login(client, username, password="Demo@123"):
    client.get("/login")
    response = client.post(
        "/login",
        data={"_csrf": csrf(client), "username": username, "password": password},
        follow_redirects=True,
    )
    assert response.status_code == 200
    return response


def post(client, path, data=None, **kwargs):
    payload = dict(data or {})
    payload.setdefault("_csrf", csrf(client))
    return client.post(path, data=payload, follow_redirects=True, **kwargs)


def query(sql, args=()):
    conn = db.connect()
    try:
        return conn.execute(sql, args).fetchone()
    finally:
        conn.close()


def test_login_and_role_boundaries():
    student = app.test_client()
    response = login(student, "student1")
    assert "欢迎" in response.get_data(as_text=True)
    assert student.get("/accounts").status_code == 403
    assert student.get("/audit").status_code == 403

    admin = app.test_client()
    login(admin, "admin1")
    assert admin.get("/accounts").status_code == 200
    assert admin.get("/admin/tools").status_code == 200
    assert admin.get("/audit").status_code == 200


def test_csrf_failure_is_audited_and_rejected():
    client = app.test_client()
    response = client.post("/login", data={"username": "student1", "password": "Demo@123"})
    assert response.status_code == 400
    audit = query("SELECT * FROM audit_logs WHERE action='CSRF校验' ORDER BY id DESC LIMIT 1")
    assert audit is not None
    assert audit["result"] == "失败"


def test_reservation_approval_safety_review_and_training_gate():
    lab_admin = app.test_client()
    login(lab_admin, "labadmin1")

    post(lab_admin, "/reservations/1/review", {"decision": "approve", "reason": "同意"})
    assert query("SELECT state FROM reservations WHERE id=1")["state"] == "已通过/待使用"

    post(lab_admin, "/reservations/2/review", {"decision": "approve", "reason": "高风险，送安全复核"})
    assert query("SELECT state FROM reservations WHERE id=2")["state"] == "待安全复核"

    # student2 的电气培训已过期：审批必须失败，且状态保持不变
    post(lab_admin, "/reservations/6/review", {"decision": "approve", "reason": "尝试通过"})
    assert query("SELECT state FROM reservations WHERE id=6")["state"] == "待审批"

    safety = app.test_client()
    login(safety, "safety1")
    post(safety, "/reservations/2/safety", {"decision": "approve", "reason": "复核通过"})
    assert query("SELECT state FROM reservations WHERE id=2")["state"] == "已通过/待使用"


def test_checkin_checkout_and_use_time_window():
    student = app.test_client()
    login(student, "student1")
    post(student, "/reservations/4/checkin")
    assert query("SELECT state FROM reservations WHERE id=4")["state"] == "使用中"
    assert query("SELECT status FROM devices WHERE id=3")["status"] == "使用中"

    post(student, "/reservations/4/checkout", {"return_condition": "normal"})
    assert query("SELECT state FROM reservations WHERE id=4")["state"] == "已完成"
    assert query("SELECT status FROM devices WHERE id=3")["status"] == "正常可用"

    # 非本人不能为他人预约签到
    other = app.test_client()
    login(other, "student2")
    response = other.post("/reservations/4/checkin", data={"_csrf": csrf(other)}, follow_redirects=False)
    assert response.status_code in {302, 403}


def test_work_order_review_restores_device_then_closes():
    lab_admin = app.test_client()
    login(lab_admin, "labadmin1")
    denied = lab_admin.post("/workorders/1/review", data={"_csrf": csrf(lab_admin), "decision": "pass", "note": "越权"}, follow_redirects=False)
    assert denied.status_code == 403

    safety = app.test_client()
    login(safety, "safety1")
    post(safety, "/workorders/1/review", {"decision": "pass", "note": "复核通过"})
    assert query("SELECT status FROM work_orders WHERE id=1")["status"] == "已完成"
    assert query("SELECT status FROM devices WHERE id=5")["status"] == "正常可用"

    post(safety, "/workorders/1/close", {"close_reason": "确认修复"})
    assert query("SELECT status FROM work_orders WHERE id=1")["status"] == "已关闭"


def test_cancel_and_terminate_boundaries():
    student = app.test_client()
    login(student, "student1")
    denied = student.post(
        "/reservations/1/cancel",
        data={"_csrf": csrf(student), "reason": "待审批时尝试撤销"},
        follow_redirects=False,
    )
    assert denied.status_code == 403

    post(student, "/reservations/5/cancel", {"reason": "课程调整"})
    assert query("SELECT state FROM reservations WHERE id=5")["state"] == "已取消"

    # 学生自己签到后，使用中的预约不能普通取消；管理员无原因不能终止
    post(student, "/reservations/4/checkin")
    assert query("SELECT state FROM reservations WHERE id=4")["state"] == "使用中"

    lab_admin = app.test_client()
    login(lab_admin, "labadmin1")
    post(lab_admin, "/reservations/4/terminate", {"reason": "   "})
    assert query("SELECT state FROM reservations WHERE id=4")["state"] == "使用中"
    post(lab_admin, "/reservations/4/terminate", {"reason": "安全原因终止演示"})
    assert query("SELECT state FROM reservations WHERE id=4")["state"] == "安全终止"
    assert query("SELECT status FROM devices WHERE id=3")["status"] == "正常可用"

    post(lab_admin, "/reservations/6/cancel", {"reason": "实验室管理员取消待审批"})
    assert query("SELECT state FROM reservations WHERE id=6")["state"] == "已取消"

    safety = app.test_client()
    login(safety, "safety1")
    denied = safety.post(
        "/reservations/3/cancel",
        data={"_csrf": csrf(safety), "reason": "安全员尝试普通取消"},
        follow_redirects=False,
    )
    assert denied.status_code == 403


def test_incident_report_investigation_rectification_and_closure():
    student = app.test_client()
    login(student, "student1")
    response = post(
        student,
        "/incidents/report",
        {"lab_id": "1", "severity": "中", "description": "测试事件：实验台洒水"},
    )
    assert response.status_code == 200
    incident = query("SELECT * FROM incidents ORDER BY id DESC LIMIT 1")
    assert incident["status"] == "已上报"
    assert query("SELECT affected FROM reservations WHERE id=1")["affected"] == 1

    safety = app.test_client()
    login(safety, "safety1")
    post(safety, f"/incidents/{incident['id']}/start")
    post(
        safety,
        f"/incidents/{incident['id']}/rectify",
        {"investigation": "现场调查", "corrective_action": "清理并通风"},
    )
    post(safety, f"/incidents/{incident['id']}/close", {"close_note": "复核关闭"})
    assert query("SELECT status FROM incidents WHERE id=?", (incident["id"],))["status"] == "已关闭"


def test_import_xlsx_config_export_and_backup():
    admin = app.test_client()
    login(admin, "admin1")

    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["name", "building", "room", "capacity", "required_training", "status", "note"])
    sheet.append(["测试导入实验室", "测试楼", "A1", 30, "lab_safety", "开放", ""])
    sheet.append(["", "测试楼", "A2", 30, "", "开放", "缺少名称"])
    output = io.BytesIO()
    workbook.save(output)
    output.seek(0)
    response = admin.post(
        "/admin/import/labs",
        data={"_csrf": csrf(admin), "file": (output, "labs.xlsx")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert "导入结果" in response.get_data(as_text=True)
    assert query("SELECT COUNT(*) AS n FROM labs WHERE name='测试导入实验室'")["n"] == 1

    safety = app.test_client()
    login(safety, "safety1")
    post(safety, "/admin/config", {"param_risk_low_max": "40"})
    assert query("SELECT value FROM parameters WHERE key='risk_low_max'")["value"] == "40"
    assert db.meta(db.connect(), "risk_version") == "2"

    exported = admin.get("/export/devices.csv")
    assert exported.status_code == 200
    assert exported.data.startswith(b"\xef\xbb\xbf")
    assert b"\r\n" in exported.data
    assert exported.headers["Content-Type"].startswith("text/csv")

    response = post(admin, "/admin/backups/create")
    assert response.status_code == 200
    backups = list((db.BACKUP_DIR).glob("backup-*.zip"))
    assert backups

    assert admin.get("/audit").status_code == 200
    assert admin.get("/audit/export.csv").data.startswith(b"\xef\xbb\xbf")
