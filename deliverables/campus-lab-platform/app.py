"""校园实验室设备预约与安全管理平台 — Flask 演示应用。

本应用覆盖资源台账、安全培训准入、预约审批与安全复核、签到签退、
巡检维修、事件管理、通知、统计、审计、附件、参数配置、导入、备份与演示数据。
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import sqlite3
import tempfile
import time
import unicodedata
import zipfile
from datetime import datetime, timedelta
from functools import wraps
from pathlib import Path
from urllib.parse import quote

from flask import (
    Flask, abort, flash, g, redirect, render_template, request, send_file, session, url_for,
    Response, make_response,
)
from werkzeug.security import check_password_hash, generate_password_hash

import database as db
from database import (
    BACKUP_DIR, DATA_DIR, DB_PATH, DEVICE_STATES, FINAL_STATES, INCIDENT_STATUSES,
    OCCUPYING_STATES, RESERVATION_STATES, ROLES, ROLE_ORDER, WORK_ORDER_STATES,
    best_effort_audit,
)


app = Flask(__name__)
app.secret_key = db.read_secret()
app.config.update(
    SESSION_COOKIE_NAME="lab_session",
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("LAB_COOKIE_SECURE", "0") == "1",
    MAX_CONTENT_LENGTH=24 * 1024 * 1024,
)
db.init_db()

DEMO_ACCOUNTS = [
    ("student1", "学生 · 张同学"),
    ("student2", "学生 · 李同学"),
    ("teacher1", "指导教师 · 王老师"),
    ("labadmin1", "实验室管理员 · 赵管理员"),
    ("safety1", "安全员 · 钱安全员"),
    ("admin1", "系统管理员 · 孙管理员"),
]
DEMO_PASSWORD = "Demo@123"

ADMIN_DEVICE_TRANSITIONS = {
    "正常可用": {"维修中", "故障停用", "安全停用", "已报废"},
    "使用中": {"安全停用", "故障停用", "维修中"},
    "维修中": {"故障停用", "安全停用", "已报废"},
    "故障停用": {"维修中", "安全停用", "已报废"},
    "安全停用": {"正常可用", "维修中", "已报废"},
    "已报废": set(),
}


def current_dt() -> datetime:
    return datetime.now().replace(microsecond=0)


def actor() -> dict | None:
    return db.serialize_actor(g.get("user"))


def rowdict(row) -> dict | None:
    return dict(row) if row is not None else None


def parse_int(value, default=None):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def lab_scope_for(user) -> set[int]:
    if not user or user["role"] != "lab_admin":
        return set()
    same = set()
    for piece in str(user["lab_scope"] or "").split(","):
        n = parse_int(piece)
        if n:
            same.add(n)
    return same


def can_manage_lab(user, lab_id: int) -> bool:
    if not user:
        return False
    if user["role"] in {"safety_officer", "sys_admin"}:
        return True
    if user["role"] == "lab_admin":
        return int(lab_id) in lab_scope_for(user)
    return False


def reservation_scope(user) -> tuple[str, list]:
    role = user["role"]
    if role == "student":
        return "r.user_id = ?", [user["id"]]
    if role == "instructor":
        return (
            "(r.user_id = ? OR r.user_id IN (SELECT student_id FROM mentor_links WHERE instructor_id = ?))",
            [user["id"], user["id"]],
        )
    if role == "lab_admin":
        return "instr(',' || ? || ',', ',' || r.lab_id || ',') > 0", [user["lab_scope"]]
    return "1 = 1", []


def notify_role(conn, role: str, title: str, body: str, kind: str = "info", link: str = "") -> None:
    for user in conn.execute("SELECT id FROM users WHERE role=? AND active=1", (role,)).fetchall():
        db.notify(conn, user["id"], title, body, kind, link)


def notify_lab_admins(conn, lab_id: int, title: str, body: str, kind: str = "info", link: str = "") -> None:
    for user in conn.execute(
        "SELECT id FROM users WHERE role='lab_admin' AND active=1 AND instr(',' || lab_scope || ',', ',' || ? || ',') > 0",
        (str(lab_id),),
    ).fetchall():
        db.notify(conn, user["id"], title, body, kind, link)


def notify_user(conn, user_id: int, title: str, body: str, kind: str = "info", link: str = "") -> None:
    db.notify(conn, user_id, title, body, kind, link)


def overdue_inspection(conn, lab_id: int, device_id: int | None):
    sql = "SELECT * FROM inspection_tasks WHERE due_at < ? AND status = '待执行' AND (lab_id = ?"
    args: list = [db.iso(), lab_id]
    if device_id is not None:
        sql += " OR device_id = ?"
        args.append(device_id)
    sql += ") LIMIT 1"
    return conn.execute(sql, args).fetchone()


def format_csv_cell(value) -> str:
    text = "" if value is None else str(value)
    if text[:1] in {"=", "+", "-", "@", "\t", "\r"}:
        return "'" + text
    return text


def csv_response(headers: list[str], rows: list[list], filename: str) -> Response:
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL)
    writer.writerow(headers)
    for row in rows:
        writer.writerow([format_csv_cell(value) for value in row])
    data = output.getvalue().encode("utf-8-sig")
    response = make_response(data)
    response.headers["Content-Type"] = "text/csv; charset=utf-8"
    response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    response.headers["X-Content-Disposition-Safe"] = "formula-neutralized"
    return response


def save_upload(file_storage, object_type: str, object_id: str, uploader_id: int | None, evidence: bool = True):
    if not file_storage or not file_storage.filename:
        return None
    original = file_storage.filename
    suffix = Path(original).suffix.lower().lstrip(".")
    allowed = {item.strip().lower() for item in db.param(g.db, "attachment_allowed_extensions", "pdf,png,jpg,jpeg,docx,xlsx").split(",") if item.strip()}
    if suffix not in allowed:
        return False, "附件类型不在白名单内"
    data = file_storage.read()
    limit = db.param_int(g.db, "attachment_max_mb", 10) * 1024 * 1024
    if len(data) > limit:
        return False, f"附件超过 {limit // (1024 * 1024)} MB 上限"
    stored_name = secrets.token_hex(16) + "." + suffix
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    (DATA_DIR / "uploads").mkdir(parents=True, exist_ok=True)
    path = DATA_DIR / "uploads" / stored_name
    path.write_bytes(data)
    checksum = hashlib.sha256(data).hexdigest()
    g.db.execute(
        "INSERT INTO attachments(original_name,stored_name,checksum,size,object_type,object_id,uploader_id,evidence,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
        (original, stored_name, checksum, len(data), object_type, str(object_id), uploader_id, 1 if evidence else 0, db.iso()),
    )
    return True, "附件已保存"


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not g.get("user"):
            return redirect(url_for("login", next=request.path))
        return fn(*args, **kwargs)
    return wrapper


def roles_required(*allowed):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not g.get("user"):
                return redirect(url_for("login", next=request.path))
            if g.user["role"] not in allowed:
                best_effort_audit(g.user, "访问拒绝", "route", request.path, reason=f"角色 {ROLES.get(g.user['role'])} 无权访问")
                abort(403, description="当前角色无权执行该操作。")
            return fn(*args, **kwargs)
        return wrapper
    return decorator


@app.before_request
def load_request_context():
    if request.endpoint == "static":
        return
    g.db = db.get_db()
    g.now = current_dt()
    session.setdefault("_csrf", secrets.token_urlsafe(32))
    if request.method == "POST":
        supplied = request.form.get("_csrf", "")
        if not supplied or not secrets.compare_digest(supplied, session.get("_csrf", "")):
            user_id = session.get("user_id")
            failed_user = g.db.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone() if user_id else None
            best_effort_audit(failed_user, "CSRF校验", "route", request.path, reason="CSRF 校验失败")
            abort(400, description="CSRF 校验失败，请刷新页面后重试。")
    g.user = None
    user_id = session.get("user_id")
    if user_id:
        user = g.db.execute("SELECT * FROM users WHERE id=? AND active=1", (user_id,)).fetchone()
        if not user:
            session.clear()
            session["_csrf"] = secrets.token_urlsafe(32)
        else:
            now_ts = time.time()
            idle = db.param_int(g.db, "session_idle_minutes", 30) * 60
            absolute = db.param_int(g.db, "session_absolute_minutes", 480) * 60
            login_at = session.get("login_at") or now_ts
            last_seen = session.get("last_seen") or now_ts
            if now_ts - last_seen > idle or now_ts - login_at > absolute:
                session.clear()
                session["_csrf"] = secrets.token_urlsafe(32)
                flash("会话已超时，请重新登录。", "warning")
            else:
                g.user = user
                session["last_seen"] = now_ts
    if g.user:
        g.scope_labs = lab_scope_for(g.user)
        g.unread_count = g.db.execute(
            "SELECT COUNT(*) AS n FROM notifications WHERE user_id=? AND is_read=0",
            (g.user["id"],),
        ).fetchone()["n"]
    else:
        g.scope_labs = set()
        g.unread_count = 0


@app.teardown_appcontext
def close_request_db(_exc=None):
    db.close_db()


@app.after_request
def add_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault(
        "Content-Security-Policy",
        "frame-ancestors 'self' http://127.0.0.1:5000 http://localhost:5000; default-src 'self'; frame-src 'self' http://127.0.0.1:5000 http://localhost:5000; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'",
    )
    return response


@app.template_filter("dt")
def format_datetime_filter(value, short=False):
    return db.fmt_dt(value, short)


@app.template_filter("pct")
def percent_filter(value, total):
    try:
        return round((float(value) / float(total) * 100) if total else 0, 1)
    except (TypeError, ValueError, ZeroDivisionError):
        return 0


@app.template_filter("badge")
def badge_filter(value):
    text = str(value or "")
    if text in {"已通过/待使用", "使用中", "已完成", "已关闭", "正常可用", "有效", "开放", "成功", "低"}:
        return "ok"
    if text in {"待审批", "待安全复核", "待处理", "处理中", "待复核", "待执行", "已上报", "调查中", "整改中", "中"}:
        return "warn"
    if text in {"已驳回", "已取消", "安全终止", "故障停用", "安全停用", "已报废", "逾期", "发现问题", "失败", "已过期", "已撤销", "停用", "高"}:
        return "danger"
    return "neutral"


@app.context_processor
def inject_template_context():
    def csrf_token():
        token = session.get("_csrf")
        if not token:
            token = secrets.token_urlsafe(32)
            session["_csrf"] = token
        return token

    nav = []
    user = g.get("user")
    if user:
        nav = [
            ("dashboard", "工作台", "⌂"),
            ("resources", "设备资源", "▣"),
            ("training", "培训准入", "◆"),
            ("reservations", "预约中心", "▤"),
            ("maintenance", "巡检维修", "⚙"),
            ("incidents", "事件报修", "⚠"),
            ("attachments", "附件中心", "▧"),
            ("notifications", "通知中心", "●"),
            ("stats", "统计看板", "▥"),
        ]
        if user["role"] in {"safety_officer", "sys_admin"}:
            nav.append(("audit", "审计日志", "☰"))
        if user["role"] == "sys_admin":
            nav.append(("accounts", "账号与指导关系", "♙"))
            nav.append(("admin_tools", "导入·备份·演示数据", "⇄"))
        if user["role"] in {"sys_admin", "safety_officer"}:
            nav.append(("admin_config", "参数与风险规则", "⚑"))
        nav.append(("case_page", "案例过程", "◎"))
    return {
        "csrf_token": csrf_token,
        "role_labels": ROLES,
        "reservation_states": RESERVATION_STATES,
        "device_states": DEVICE_STATES,
        "work_order_states": WORK_ORDER_STATES,
        "incident_statuses": INCIDENT_STATUSES,
        "role_order": ROLE_ORDER,
        "nav_items": nav,
        "demo_password": DEMO_PASSWORD,
    }


@app.errorhandler(400)
def bad_request(error):
    return render_template("error.html", code=400, title="请求校验失败", message=getattr(error, "description", "请求参数有误。")), 400


@app.errorhandler(403)
def forbidden(error):
    return render_template("error.html", code=403, title="无权访问", message=getattr(error, "description", "当前角色无权执行该操作。")), 403


@app.errorhandler(404)
def not_found(_error):
    return render_template("error.html", code=404, title="页面不存在", message="你访问的页面不存在。"), 404


@app.errorhandler(500)
def server_error(_error):
    return render_template("error.html", code=500, title="系统错误", message="系统处理请求时出现异常，请稍后重试。"), 500


@app.route("/login", methods=["GET", "POST"])
def login():
    if g.get("user"):
        return redirect(url_for("dashboard"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = g.db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        if not user:
            best_effort_audit(None, "登录", "user", username, reason="用户名或口令错误")
            flash("用户名或口令错误。", "danger")
            return render_template("login.html", demo_accounts=DEMO_ACCOUNTS)
        if not user["active"]:
            best_effort_audit(user, "登录", "user", user["id"], reason="账号已停用")
            flash("账号已停用，请联系系统管理员。", "danger")
            return render_template("login.html", demo_accounts=DEMO_ACCOUNTS)
        locked_until = db.parse_dt(user["locked_until"])
        if locked_until and locked_until > current_dt():
            flash(f"账号暂时锁定至 {locked_until.strftime('%H:%M:%S')}，请稍后再试。", "warning")
            return render_template("login.html", demo_accounts=DEMO_ACCOUNTS)
        if not check_password_hash(user["password_hash"], password):
            window = db.param_int(g.db, "login_failure_window_minutes", 15)
            threshold = db.param_int(g.db, "login_max_failures", 5)
            lock_minutes = db.param_int(g.db, "login_lock_minutes", 15)
            last_failed = db.parse_dt(user["last_failed_at"])
            failures = 0 if (not last_failed or current_dt() - last_failed > timedelta(minutes=window)) else int(user["failed_attempts"] or 0)
            failures += 1
            lock_until = None
            if failures >= threshold:
                lock_until = db.iso(current_dt() + timedelta(minutes=lock_minutes))
            with g.db:
                g.db.execute(
                    "UPDATE users SET failed_attempts=?, last_failed_at=?, locked_until=? WHERE id=?",
                    (failures, db.iso(), lock_until, user["id"]),
                )
            best_effort_audit(user, "登录", "user", user["id"], reason="口令错误")
            if lock_until:
                flash(f"连续登录失败达到阈值，账号锁定至 {lock_until[11:19]}。", "danger")
            else:
                flash("用户名或口令错误。", "danger")
            return render_template("login.html", demo_accounts=DEMO_ACCOUNTS)
        with g.db:
            g.db.execute(
                "UPDATE users SET failed_attempts=0,last_failed_at=NULL,locked_until=NULL WHERE id=?",
                (user["id"],),
            )
            db.log_action(g.db, user, "登录", "user", str(user["id"]), detail="登录成功", ip=request.remote_addr or "")
        session.clear()
        session["user_id"] = user["id"]
        session["_csrf"] = secrets.token_urlsafe(32)
        session["login_at"] = time.time()
        session["last_seen"] = time.time()
        flash(f"欢迎，{user['name']}（{ROLES.get(user['role'], user['role'])}）。", "success")
        return redirect(url_for("dashboard"))
    return render_template("login.html", demo_accounts=DEMO_ACCOUNTS)


@app.post("/logout")
@login_required
def logout():
    user = g.user
    with g.db:
        db.log_action(g.db, user, "退出登录", "user", str(user["id"]), ip=request.remote_addr or "")
    session.clear()
    flash("你已安全退出。", "info")
    return redirect(url_for("login"))


@app.get("/")
@login_required
def dashboard():
    user = g.user
    role = user["role"]
    scope_clause, scope_args = reservation_scope(user)
    cards: list[dict] = []
    todos: list[dict] = []
    if role in {"student", "instructor"}:
        own_clause = "r.user_id = ?"
        my_all = g.db.execute(
            f"SELECT COUNT(*) AS n FROM reservations r WHERE {own_clause}", (user["id"],)
        ).fetchone()["n"]
        my_approved = g.db.execute(
            f"SELECT COUNT(*) AS n FROM reservations r WHERE {own_clause} AND r.state='已通过/待使用'", (user["id"],)
        ).fetchone()["n"]
        my_pending = g.db.execute(
            f"SELECT COUNT(*) AS n FROM reservations r WHERE {own_clause} AND r.state IN ('待审批','待安全复核')", (user["id"],)
        ).fetchone()["n"]
        valid_types = 0
        for type_row in g.db.execute("SELECT id FROM training_types").fetchall():
            if db.training_valid(g.db, user["id"], type_row["id"]):
                valid_types += 1
        cards = [
            {"label": "我的预约", "value": my_all, "hint": "全部申请记录"},
            {"label": "待使用", "value": my_approved, "hint": "已通过、可签到"},
            {"label": "审批/复核中", "value": my_pending, "hint": "等待管理员处理"},
            {"label": "有效培训", "value": valid_types, "hint": "当前有效资格项"},
        ]
        todos = [
            {"label": "创建预约", "hint": "选择实验室、设备和时段", "endpoint": "reservations"},
            {"label": "查看有效培训", "hint": "培训到期后无法通过准入", "endpoint": "training"},
        ]
        if my_approved:
            todos.insert(0, {"label": "去签到", "hint": f"{my_approved} 条预约待使用", "endpoint": "reservations"})
    elif role == "lab_admin":
        pending = g.db.execute(
            "SELECT COUNT(*) AS n FROM reservations r WHERE r.state='待审批' AND " + scope_clause, scope_args
        ).fetchone()["n"]
        inspections = g.db.execute(
            "SELECT COUNT(*) AS n FROM inspection_tasks WHERE status='待执行' AND instr(',' || ? || ',', ',' || lab_id || ',') > 0",
            (user["lab_scope"],),
        ).fetchone()["n"]
        orders = g.db.execute(
            "SELECT COUNT(*) AS n FROM work_orders w JOIN devices d ON d.id=w.device_id WHERE w.status IN ('待处理','处理中','待复核') AND instr(',' || ? || ',', ',' || d.lab_id || ',') > 0",
            (user["lab_scope"],),
        ).fetchone()["n"]
        devices = g.db.execute(
            "SELECT COUNT(*) AS n FROM devices WHERE instr(',' || ? || ',', ',' || lab_id || ',') > 0",
            (user["lab_scope"],),
        ).fetchone()["n"]
        cards = [
            {"label": "待审批预约", "value": pending, "hint": "所辖范围内"},
            {"label": "待执行巡检", "value": inspections, "hint": "到期待处理"},
            {"label": "未关闭维修", "value": orders, "hint": "含待复核"},
            {"label": "所辖设备", "value": devices, "hint": "台账总量"},
        ]
        todos = [
            {"label": "审批预约", "hint": "通过、驳回或取消", "endpoint": "reservations"},
            {"label": "执行巡检", "hint": "发现问题自动生成维修工单", "endpoint": "maintenance"},
        ]
    elif role == "safety_officer":
        pending_safety = g.db.execute("SELECT COUNT(*) AS n FROM reservations WHERE state='待安全复核'").fetchone()["n"]
        open_incidents = g.db.execute("SELECT COUNT(*) AS n FROM incidents WHERE status != '已关闭'").fetchone()["n"]
        orders = g.db.execute("SELECT COUNT(*) AS n FROM work_orders WHERE status='待复核'").fetchone()["n"]
        training_valid = 0
        for type_row in g.db.execute("SELECT id FROM training_types").fetchall():
            training_valid += g.db.execute(
                "SELECT COUNT(DISTINCT user_id) AS n FROM training_records WHERE training_type_id=? AND status='有效' AND valid_until >= ?",
                (type_row["id"], db.iso()),
            ).fetchone()["n"]
        cards = [
            {"label": "待安全复核", "value": pending_safety, "hint": "高风险/敏感预约"},
            {"label": "未关闭事件", "value": open_incidents, "hint": "需调查、整改或关闭"},
            {"label": "待复核维修", "value": orders, "hint": "复核后方可恢复设备"},
            {"label": "培训记录有效", "value": training_valid, "hint": "按培训类型统计"},
        ]
        todos = [
            {"label": "安全复核", "hint": "核对高风险预约", "endpoint": "reservations"},
            {"label": "处理事件", "hint": "调查、整改与关闭", "endpoint": "incidents"},
            {"label": "复核维修", "hint": "通过后恢复设备", "endpoint": "maintenance"},
        ]
    else:
        user_count = g.db.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]
        lab_count = g.db.execute("SELECT COUNT(*) AS n FROM labs").fetchone()["n"]
        device_count = g.db.execute("SELECT COUNT(*) AS n FROM devices").fetchone()["n"]
        param_count = g.db.execute("SELECT COUNT(*) AS n FROM parameters").fetchone()["n"]
        cards = [
            {"label": "系统用户", "value": user_count, "hint": "五类角色"},
            {"label": "实验室", "value": lab_count, "hint": "全校台账"},
            {"label": "设备", "value": device_count, "hint": "含停用/维修状态"},
            {"label": "参数项", "value": param_count, "hint": "已配置默认值"},
        ]
        todos = [
            {"label": "账号管理", "hint": "角色、范围与指导关系", "endpoint": "accounts"},
            {"label": "系统参数", "hint": "默认值与风险规则", "endpoint": "admin_config"},
            {"label": "导入/备份/演示数据", "hint": "运维工具", "endpoint": "admin_tools"},
        ]
    recent_reservations = g.db.execute(
        "SELECT r.*, u.name AS user_name, l.name AS lab_name, d.name AS device_name "
        "FROM reservations r JOIN users u ON u.id=r.user_id JOIN labs l ON l.id=r.lab_id "
        "LEFT JOIN devices d ON d.id=r.device_id "
        f"WHERE {scope_clause} ORDER BY r.start_at DESC LIMIT 6",
        scope_args,
    ).fetchall()
    recent_notifications = g.db.execute(
        "SELECT * FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 5",
        (user["id"],),
    ).fetchall()
    return render_template(
        "dashboard.html",
        cards=cards,
        todos=todos,
        recent_reservations=recent_reservations,
        recent_notifications=recent_notifications,
        now_text=db.iso(g.now),
    )


def load_resource_rows(conn):
    labs = conn.execute(
        "SELECT l.*, tt.name AS required_training_name FROM labs l "
        "LEFT JOIN training_types tt ON tt.id=l.required_training_id ORDER BY l.id"
    ).fetchall()
    devices = []
    for row in conn.execute(
        "SELECT d.*, l.name AS lab_name, tt.name AS required_training_name FROM devices d "
        "JOIN labs l ON l.id=d.lab_id LEFT JOIN training_types tt ON tt.id=d.required_training_id "
        "ORDER BY d.id"
    ).fetchall():
        item = dict(row)
        item["effective_risk"] = db.effective_risk_level(conn, row)
        devices.append(item)
    return labs, devices


@app.get("/resources")
@login_required
def resources():
    labs, devices = load_resource_rows(g.db)
    types = g.db.execute("SELECT * FROM training_types ORDER BY id").fetchall()
    all_labs = [dict(row) for row in labs]
    if g.user["role"] == "lab_admin":
        manageable_labs = [row for row in all_labs if int(row["id"]) in g.scope_labs]
    elif g.user["role"] in {"safety_officer", "sys_admin"}:
        manageable_labs = all_labs
    else:
        manageable_labs = []
    can_manage_devices = g.user["role"] in {"lab_admin", "safety_officer", "sys_admin"} and bool(manageable_labs)
    can_manage_labs = g.user["role"] in {"safety_officer", "sys_admin"}
    return render_template(
        "resources.html",
        labs=labs,
        devices=devices,
        training_types=types,
        manageable_labs=manageable_labs,
        can_manage_devices=can_manage_devices,
        can_manage_labs=can_manage_labs,
        all_labs=all_labs,
        allowed_transitions=ADMIN_DEVICE_TRANSITIONS,
    )


@app.post("/resources/labs/add")
@roles_required("safety_officer", "sys_admin")
def resources_add_lab():
    name = request.form.get("name", "").strip()
    building = request.form.get("building", "").strip()
    room = request.form.get("room", "").strip()
    capacity = parse_int(request.form.get("capacity"), 0)
    required_training_id = parse_int(request.form.get("required_training_id"))
    status = request.form.get("status", "开放").strip()
    note = request.form.get("note", "").strip()
    if not name or status not in {"开放", "停用"}:
        flash("实验室名称必填，状态只能为开放或停用。", "danger")
        return redirect(url_for("resources"))
    if required_training_id and not g.db.execute("SELECT 1 FROM training_types WHERE id=?", (required_training_id,)).fetchone():
        flash("所选培训类型不存在。", "danger")
        return redirect(url_for("resources"))
    with g.db:
        cur = g.db.execute(
            "INSERT INTO labs(name,building,room,capacity,required_training_id,status,note) VALUES(?,?,?,?,?,?,?)",
            (name, building, room, capacity or 0, required_training_id, status, note),
        )
        db.log_action(g.db, g.user, "新增实验室", "lab", str(cur.lastrowid), detail=name, ip=request.remote_addr or "")
    flash("实验室已新增。", "success")
    return redirect(url_for("resources"))


@app.post("/resources/labs/<int:lab_id>/status")
@roles_required("safety_officer", "sys_admin")
def resources_lab_status(lab_id: int):
    lab = db.lab_row(g.db, lab_id)
    if not lab:
        abort(404)
    target = request.form.get("status", "").strip()
    reason = request.form.get("reason", "").strip()
    if target not in {"开放", "停用"} or not reason:
        flash("请选择状态并填写原因。", "danger")
        return redirect(url_for("resources"))
    with g.db:
        g.db.execute("UPDATE labs SET status=? WHERE id=?", (target, lab_id))
        db.log_action(g.db, g.user, "实验室状态变更", "lab", str(lab_id), reason=reason, detail=f"{lab['status']}→{target}", ip=request.remote_addr or "")
    flash("实验室状态已更新。", "success")
    return redirect(url_for("resources"))


@app.post("/resources/devices/add")
@roles_required("lab_admin", "safety_officer", "sys_admin")
def resources_add_device():
    code = request.form.get("code", "").strip()
    name = request.form.get("name", "").strip()
    lab_id = parse_int(request.form.get("lab_id"))
    category = request.form.get("category", "").strip()
    risk_score = parse_int(request.form.get("risk_score"), 0)
    status = request.form.get("status", "正常可用").strip()
    required_training_id = parse_int(request.form.get("required_training_id"))
    note = request.form.get("note", "").strip()
    if not code or not name or not lab_id:
        flash("设备编号、名称和所属实验室必填。", "danger")
        return redirect(url_for("resources"))
    if status not in DEVICE_STATES:
        flash("设备状态非法。", "danger")
        return redirect(url_for("resources"))
    if risk_score is None or not 0 <= risk_score <= 100:
        flash("风险评分必须在 0–100 之间。", "danger")
        return redirect(url_for("resources"))
    if not db.lab_row(g.db, lab_id):
        flash("所属实验室不存在。", "danger")
        return redirect(url_for("resources"))
    if g.user["role"] == "lab_admin" and lab_id not in g.scope_labs:
        best_effort_audit(g.user, "新增设备", "device", code, reason="超出所辖实验室范围")
        abort(403, description="只能向所辖实验室新增设备。")
    if required_training_id and not g.db.execute("SELECT 1 FROM training_types WHERE id=?", (required_training_id,)).fetchone():
        flash("所选培训类型不存在。", "danger")
        return redirect(url_for("resources"))
    try:
        with g.db:
            g.db.execute(
                "INSERT INTO devices(code,name,lab_id,category,risk_score,risk_level,status,required_training_id,note,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                (code, name, lab_id, category, risk_score, db.risk_level_for_score(g.db, risk_score), status, required_training_id, note, db.iso()),
            )
            db.log_action(g.db, g.user, "新增设备", "device", code, detail=name, ip=request.remote_addr or "")
    except sqlite3.IntegrityError:
        flash("设备编号已存在。", "danger")
        return redirect(url_for("resources"))
    flash("设备已新增。", "success")
    return redirect(url_for("resources"))


@app.post("/resources/devices/<int:device_id>/status")
@roles_required("lab_admin", "safety_officer")
def resources_device_status(device_id: int):
    device = db.device_row(g.db, device_id)
    if not device:
        abort(404)
    if g.user["role"] == "lab_admin" and int(device["lab_id"]) not in g.scope_labs:
        best_effort_audit(g.user, "设备状态迁移", "device", device["code"], reason="超出所辖实验室范围")
        abort(403, description="只能操作所辖实验室的设备。")
    target = request.form.get("status", "").strip()
    reason = request.form.get("reason", "").strip()
    current = device["status"]
    if target not in DEVICE_STATES or target == current:
        flash("目标状态无效或与当前状态相同。", "danger")
        return redirect(url_for("resources"))
    if target not in ADMIN_DEVICE_TRANSITIONS.get(current, set()):
        flash(f"不允许从“{current}”直接迁移到“{target}”。", "danger")
        best_effort_audit(g.user, "设备状态迁移", "device", device["code"], reason=f"非法迁移 {current}→{target}")
        return redirect(url_for("resources"))
    if target == "正常可用" and current in {"维修中", "安全停用"} and g.user["role"] != "safety_officer":
        flash("恢复可用须由安全员完成复核。", "danger")
        return redirect(url_for("resources"))
    if not reason:
        flash("状态变更必须填写原因。", "danger")
        return redirect(url_for("resources"))
    with g.db:
        g.db.execute("UPDATE devices SET status=? WHERE id=?", (target, device_id))
        db.log_action(g.db, g.user, "设备状态迁移", "device", device["code"], reason=reason, detail=f"{current}→{target}", ip=request.remote_addr or "")
    flash("设备状态已更新。", "success")
    return redirect(url_for("resources"))


@app.get("/training")
@login_required
def training():
    role = g.user["role"]
    types = g.db.execute("SELECT * FROM training_types ORDER BY id").fetchall()
    records = g.db.execute(
        "SELECT tr.*, u.name AS user_name, u.username, tt.name AS type_name, tt.code AS type_code "
        "FROM training_records tr JOIN users u ON u.id=tr.user_id JOIN training_types tt ON tt.id=tr.training_type_id "
        "ORDER BY tr.id DESC"
    ).fetchall()
    visible = []
    for row in records:
        item = dict(row)
        item["computed_status"] = db.training_status(row)
        if role in {"safety_officer", "sys_admin"}:
            visible.append(item)
        elif row["user_id"] == g.user["id"]:
            visible.append(item)
        elif role == "instructor" and g.db.execute(
            "SELECT 1 FROM mentor_links WHERE instructor_id=? AND student_id=?",
            (g.user["id"], row["user_id"]),
        ).fetchone():
            visible.append(item)
    can_manage = role in {"safety_officer", "sys_admin"}
    users = g.db.execute("SELECT id,username,name,role FROM users WHERE active=1 ORDER BY id").fetchall() if can_manage else []
    return render_template(
        "training.html",
        types=types,
        records=visible,
        users=users,
        can_manage=can_manage,
    )


@app.post("/training/types")
@roles_required("safety_officer", "sys_admin")
def training_type_add():
    code = request.form.get("code", "").strip()
    name = request.form.get("name", "").strip()
    description = request.form.get("description", "").strip()
    if not code or not name:
        flash("培训类型编码和名称必填。", "danger")
        return redirect(url_for("training"))
    try:
        with g.db:
            g.db.execute(
                "INSERT INTO training_types(code,name,description) VALUES(?,?,?)",
                (code, name, description),
            )
            db.log_action(g.db, g.user, "新增培训类型", "training_type", code, detail=name, ip=request.remote_addr or "")
    except sqlite3.IntegrityError:
        flash("培训类型编码已存在。", "danger")
        return redirect(url_for("training"))
    flash("培训类型已新增。", "success")
    return redirect(url_for("training"))


@app.post("/training/records")
@roles_required("safety_officer", "sys_admin")
def training_record_add():
    user_id = parse_int(request.form.get("user_id"))
    type_id = parse_int(request.form.get("training_type_id"))
    valid_from = request.form.get("valid_from", "").strip()
    valid_until = request.form.get("valid_until", "").strip()
    note = request.form.get("note", "").strip()
    if not user_id or not type_id:
        flash("请选择人员与培训类型。", "danger")
        return redirect(url_for("training"))
    if not g.db.execute("SELECT 1 FROM users WHERE id=?", (user_id,)).fetchone():
        flash("人员不存在。", "danger")
        return redirect(url_for("training"))
    if not g.db.execute("SELECT 1 FROM training_types WHERE id=?", (type_id,)).fetchone():
        flash("培训类型不存在。", "danger")
        return redirect(url_for("training"))
    start_dt = db.parse_dt(valid_from) or g.now
    end_dt = db.parse_dt(valid_until) or (start_dt + timedelta(days=db.param_int(g.db, "training_validity_days", 365)))
    if end_dt <= start_dt:
        flash("有效期结束时间必须晚于开始时间。", "danger")
        return redirect(url_for("training"))
    with g.db:
        g.db.execute(
            "INSERT INTO training_records(user_id,training_type_id,valid_from,valid_until,status,note,created_by,created_at) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (user_id, type_id, db.iso(start_dt), db.iso(end_dt), "有效", note, g.user["id"], db.iso()),
        )
        db.log_action(g.db, g.user, "登记培训记录", "training_record", f"{user_id}:{type_id}", detail=f"有效期至 {db.iso(end_dt)}", ip=request.remote_addr or "")
        notify_user(g.db, user_id, "培训记录已登记", "你的培训记录已更新，请查看有效期。", "success", "/training")
    flash("培训记录已登记。", "success")
    return redirect(url_for("training"))


@app.post("/training/records/<int:record_id>/revoke")
@roles_required("safety_officer", "sys_admin")
def training_record_revoke(record_id: int):
    record = g.db.execute(
        "SELECT tr.*, u.name AS user_name, tt.name AS type_name FROM training_records tr "
        "JOIN users u ON u.id=tr.user_id JOIN training_types tt ON tt.id=tr.training_type_id WHERE tr.id=?",
        (record_id,),
    ).fetchone()
    if not record:
        abort(404)
    reason = request.form.get("reason", "").strip()
    if not reason:
        flash("撤销培训记录必须填写原因。", "danger")
        return redirect(url_for("training"))
    with g.db:
        g.db.execute("UPDATE training_records SET status='已撤销', note=TRIM(note || ' 撤销原因：' || ?) WHERE id=?", (reason, record_id))
        db.log_action(g.db, g.user, "撤销培训记录", "training_record", str(record_id), reason=reason, detail=record["type_name"], ip=request.remote_addr or "")
        notify_user(g.db, record["user_id"], "培训资格已撤销", f"你的{record['type_name']}培训记录已被撤销。", "warning", "/training")
    flash("培训记录已撤销。", "success")
    return redirect(url_for("training"))


def next_code(conn, table: str, prefix: str, width: int = 4) -> str:
    row = conn.execute(f"SELECT COALESCE(MAX(id), 0) + 1 AS n FROM {table}").fetchone()
    return f"{prefix}-{int(row['n']):0{width}d}"


def create_work_order(conn, device_id: int, source_type: str, source_id: int | None, description: str, user):
    code = next_code(conn, "work_orders", "WO")
    cur = conn.execute(
        "INSERT INTO work_orders(code,device_id,source_type,source_id,description,status,created_by,created_at) "
        "VALUES(?,?,?,?,?,?,?,?)",
        (code, device_id, source_type, source_id, description, "待处理", user["id"], db.iso()),
    )
    db.log_action(conn, user, "创建维修工单", "work_order", code, reason=description[:300], ip=request.remote_addr or "")
    return cur.lastrowid, code


def mark_reservations_affected(conn, lab_id: int, device_id: int | None, reason: str) -> int:
    rows = conn.execute(
        "SELECT r.*, u.name AS user_name FROM reservations r JOIN users u ON u.id=r.user_id "
        "WHERE r.state IN ('待审批','待安全复核','已通过/待使用','使用中') "
        "AND (r.lab_id=? OR (? IS NOT NULL AND r.device_id=?))",
        (lab_id, device_id, device_id),
    ).fetchall()
    for row in rows:
        if not row["affected"]:
            conn.execute("UPDATE reservations SET affected=1 WHERE id=?", (row["id"],))
            db.notify(conn, row["user_id"], "预约受事件影响", f"预约 {row['code']} 因“{reason}”被标记受影响，请关注后续处理。", "warning", "/reservations")
    return len(rows)


@app.get("/reservations")
@login_required
def reservations():
    scope_sql, scope_args = reservation_scope(g.user)
    where = [scope_sql]
    args: list = list(scope_args)
    state_filter = request.args.get("state", "").strip()
    if state_filter in RESERVATION_STATES:
        where.append("r.state = ?")
        args.append(state_filter)
    rows = g.db.execute(
        "SELECT r.*, u.name AS user_name, l.name AS lab_name, d.name AS device_name, "
        "d.status AS device_status, d.risk_score AS device_risk_score "
        "FROM reservations r JOIN users u ON u.id=r.user_id JOIN labs l ON l.id=r.lab_id "
        "LEFT JOIN devices d ON d.id=r.device_id "
        f"WHERE {' AND '.join(where)} "
        "ORDER BY CASE r.state WHEN '待审批' THEN 0 WHEN '待安全复核' THEN 1 WHEN '已通过/待使用' THEN 2 WHEN '使用中' THEN 3 ELSE 4 END, r.start_at",
        args,
    ).fetchall()
    labs = g.db.execute(
        "SELECT l.*, tt.name AS required_training_name FROM labs l LEFT JOIN training_types tt ON tt.id=l.required_training_id ORDER BY l.id"
    ).fetchall()
    devices = g.db.execute(
        "SELECT d.*, l.name AS lab_name FROM devices d JOIN labs l ON l.id=d.lab_id "
        "WHERE d.status NOT IN ('已报废') ORDER BY d.lab_id, d.id"
    ).fetchall()
    can_create = g.user["role"] in {"student", "instructor"}
    default_start = (current_dt() + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
    default_end = default_start + timedelta(hours=2)
    return render_template(
        "reservations.html",
        reservations=rows,
        labs=labs,
        devices=devices,
        can_create=can_create,
        state_filter=state_filter,
        scope_labs=g.scope_labs,
        reservation_states=RESERVATION_STATES,
        now_text=db.iso(g.now),
        default_start=default_start.strftime("%Y-%m-%dT%H:%M"),
        default_end=default_end.strftime("%Y-%m-%dT%H:%M"),
    )


@app.post("/reservations/new")
@roles_required("student", "instructor")
def reservation_new():
    lab_id = parse_int(request.form.get("lab_id"))
    device_id = parse_int(request.form.get("device_id"))
    start_raw = request.form.get("start_at", "").strip()
    end_raw = request.form.get("end_at", "").strip()
    purpose = request.form.get("purpose", "").strip()
    participants = parse_int(request.form.get("participants"), 1)
    hazardous = 1 if request.form.get("hazardous") else 0
    start_dt = db.parse_dt(start_raw)
    end_dt = db.parse_dt(end_raw)
    error = ""
    if not lab_id or not start_dt or not end_dt:
        error = "实验室、开始时间和结束时间必填。"
    elif end_dt <= start_dt:
        error = "结束时间必须晚于开始时间。"
    elif start_dt < current_dt() - timedelta(minutes=1):
        error = "预约开始时间不能早于当前时间。"
    elif (start_dt - current_dt()).days > db.param_int(g.db, "reservation_advance_days", 30):
        error = "预约提前天数超过系统配置上限。"
    elif (end_dt - start_dt) > timedelta(hours=db.param_int(g.db, "reservation_max_duration_hours", 8)):
        error = "单次预约时长超过系统配置上限。"
    elif participants is None or participants < 1:
        error = "参与人数必须为正整数。"
    lab = db.lab_row(g.db, lab_id) if lab_id else None
    if not error and not lab:
        error = "实验室不存在。"
    device = None
    if not error and device_id:
        device = db.device_row(g.db, device_id)
        if not device:
            error = "设备不存在。"
        elif int(device["lab_id"]) != int(lab_id):
            error = "设备不属于所选实验室。"
        elif device["status"] != "正常可用":
            error = f"设备当前状态为“{device['status']}”，不能用于新预约。"
    if not error:
        available, reason = db.device_availability(g.db, lab_id, device_id)
        if not available:
            error = reason
    if not error:
        overdue = overdue_inspection(g.db, lab_id, device_id)
        if overdue:
            error = "该实验室或设备存在逾期巡检任务，暂不能发起新预约。"
    if not error:
        ok, missing, snapshot = db.qualification_snapshot(g.db, g.user["id"], lab_id, device_id)
        if not ok:
            error = "准入资格不满足：" + "、".join(missing)
    if not error:
        conflict = db.overlapping_conflict(g.db, db.iso(start_dt), db.iso(end_dt), lab_id, device_id)
        if conflict:
            error = f"与已有占用（{conflict['code']}）时间冲突。"
    if error:
        best_effort_audit(g.user, "提交预约", "reservation", "", reason=error[:400])
        flash(error, "danger")
        return redirect(url_for("reservations"))
    with g.db:
        code = next_code(g.db, "reservations", "R")
        mandatory, risk_reason = db.is_high_risk(g.db, device_id, lab_id, participants, bool(hazardous), db.iso(start_dt))
        risk_version = parse_int(db.meta(g.db, "risk_version", "1"), 1)
        cur = g.db.execute(
            "INSERT INTO reservations(code,user_id,lab_id,device_id,start_at,end_at,purpose,participants,hazardous,state,mandatory_review,risk_version,qualification_snapshot,created_at,source,batch) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                code, g.user["id"], lab_id, device_id, db.iso(start_dt), db.iso(end_dt), purpose, participants, hazardous,
                "待审批", 1 if mandatory else 0, risk_version, snapshot, db.iso(), "generated", "DEMO-001",
            ),
        )
        db.log_action(g.db, g.user, "提交预约", "reservation", code, detail=f"{lab['name']} {db.iso(start_dt)}–{db.iso(end_dt)} {risk_reason}", ip=request.remote_addr or "")
        db.notify(g.db, g.user["id"], "预约已提交", f"{code} 已提交，等待实验室管理员审批。", "info", "/reservations")
        notify_lab_admins(g.db, lab_id, "有新预约待审批", f"{code} 由 {g.user['name']} 提交，请及时审批。", "info", "/reservations")
        flash(f"预约 {code} 已提交，等待审批。" + ("命中高风险/敏感规则，通过后需安全员复核。" if mandatory else ""), "success")
    return redirect(url_for("reservations"))


@app.post("/reservations/<int:reservation_id>/review")
@roles_required("lab_admin")
def reservation_review(reservation_id: int):
    reservation = g.db.execute("SELECT * FROM reservations WHERE id=?", (reservation_id,)).fetchone()
    if not reservation:
        abort(404)
    if int(reservation["lab_id"]) not in g.scope_labs:
        best_effort_audit(g.user, "预约审批", "reservation", reservation["code"], reason="超出所辖实验室范围")
        abort(403, description="只能审批所辖实验室的预约。")
    if reservation["state"] != "待审批":
        flash("只有待审批预约可以审批。", "danger")
        return redirect(url_for("reservations"))
    decision = request.form.get("decision", "")
    reason = request.form.get("reason", "").strip()
    if decision not in {"approve", "reject"}:
        flash("请选择审批结论。", "danger")
        return redirect(url_for("reservations"))
    if decision == "reject" and not reason:
        flash("驳回时必须填写原因。", "danger")
        return redirect(url_for("reservations"))
    if decision == "approve":
        lab = db.lab_row(g.db, reservation["lab_id"])
        device_id = reservation["device_id"]
        available, why = db.device_availability(g.db, reservation["lab_id"], device_id)
        if not available:
            flash("审批不通过：" + why, "danger")
            best_effort_audit(g.user, "预约审批", "reservation", reservation["code"], reason=why)
            return redirect(url_for("reservations"))
        ok, missing, _snapshot = db.qualification_snapshot(g.db, reservation["user_id"], reservation["lab_id"], device_id)
        if not ok:
            flash("审批不通过：申请人准入资格已失效（" + "、".join(missing) + "）。", "danger")
            best_effort_audit(g.user, "预约审批", "reservation", reservation["code"], reason="申请人准入资格失效")
            return redirect(url_for("reservations"))
        conflict = db.overlapping_conflict(g.db, reservation["start_at"], reservation["end_at"], reservation["lab_id"], device_id, exclude_id=reservation_id)
        if conflict:
            flash(f"审批不通过：与 {conflict['code']} 时间冲突。", "danger")
            best_effort_audit(g.user, "预约审批", "reservation", reservation["code"], reason="时间冲突")
            return redirect(url_for("reservations"))
        if overdue_inspection(g.db, reservation["lab_id"], device_id):
            flash("审批不通过：实验室或设备存在逾期巡检。", "danger")
            return redirect(url_for("reservations"))
    with g.db:
        if decision == "approve":
            state = "待安全复核" if reservation["mandatory_review"] else "已通过/待使用"
            g.db.execute(
                "UPDATE reservations SET state=?, reviewed_by=?, reviewed_at=?, review_note=? WHERE id=?",
                (state, g.user["id"], db.iso(), reason or "同意", reservation_id),
            )
            db.log_action(g.db, g.user, "审批预约", "reservation", reservation["code"], reason=reason or "同意", detail=f"待审批→{state}", ip=request.remote_addr or "")
            if reservation["mandatory_review"]:
                notify_role(g.db, "safety_officer", "有新预约待安全复核", f"{reservation['code']} 已通过实验室管理员审批，须安全员复核。", "warning", "/reservations")
                db.notify(g.db, reservation["user_id"], "预约进入安全复核", f"{reservation['code']} 已通过实验室审批，等待安全员复核。", "warning", "/reservations")
            else:
                db.notify(g.db, reservation["user_id"], "预约已通过", f"{reservation['code']} 已通过，请按时签到。", "success", "/reservations")
        else:
            g.db.execute(
                "UPDATE reservations SET state='已驳回', reviewed_by=?, reviewed_at=?, review_note=? WHERE id=?",
                (g.user["id"], db.iso(), reason, reservation_id),
            )
            db.log_action(g.db, g.user, "审批预约", "reservation", reservation["code"], reason=reason, detail="待审批→已驳回", ip=request.remote_addr or "")
            db.notify(g.db, reservation["user_id"], "预约被驳回", f"{reservation['code']} 被驳回：{reason}", "danger", "/reservations")
    flash("审批完成。", "success")
    return redirect(url_for("reservations"))


@app.post("/reservations/<int:reservation_id>/safety")
@roles_required("safety_officer")
def reservation_safety(reservation_id: int):
    reservation = g.db.execute("SELECT * FROM reservations WHERE id=?", (reservation_id,)).fetchone()
    if not reservation:
        abort(404)
    if reservation["state"] != "待安全复核":
        flash("只有待安全复核预约可以复核。", "danger")
        return redirect(url_for("reservations"))
    decision = request.form.get("decision", "")
    reason = request.form.get("reason", "").strip()
    if decision not in {"approve", "reject"}:
        flash("请选择复核结论。", "danger")
        return redirect(url_for("reservations"))
    if decision == "reject" and not reason:
        flash("复核驳回时必须填写原因。", "danger")
        return redirect(url_for("reservations"))
    if decision == "approve":
        available, why = db.device_availability(g.db, reservation["lab_id"], reservation["device_id"])
        if not available:
            flash("复核不通过：" + why, "danger")
            best_effort_audit(g.user, "安全复核", "reservation", reservation["code"], reason=why)
            return redirect(url_for("reservations"))
        ok, missing, _snapshot = db.qualification_snapshot(g.db, reservation["user_id"], reservation["lab_id"], reservation["device_id"])
        if not ok:
            flash("复核不通过：准入资格已失效（" + "、".join(missing) + "）。", "danger")
            best_effort_audit(g.user, "安全复核", "reservation", reservation["code"], reason="准入资格失效")
            return redirect(url_for("reservations"))
        conflict = db.overlapping_conflict(g.db, reservation["start_at"], reservation["end_at"], reservation["lab_id"], reservation["device_id"], exclude_id=reservation_id)
        if conflict:
            flash(f"复核不通过：与 {conflict['code']} 时间冲突。", "danger")
            return redirect(url_for("reservations"))
        if overdue_inspection(g.db, reservation["lab_id"], reservation["device_id"]):
            flash("复核不通过：实验室或设备存在逾期巡检。", "danger")
            return redirect(url_for("reservations"))
    with g.db:
        if decision == "approve":
            g.db.execute(
                "UPDATE reservations SET state='已通过/待使用', safety_by=?, safety_at=?, safety_note=? WHERE id=?",
                (g.user["id"], db.iso(), reason or "同意", reservation_id),
            )
            db.log_action(g.db, g.user, "安全复核", "reservation", reservation["code"], reason=reason or "同意", detail="待安全复核→已通过/待使用", ip=request.remote_addr or "")
            db.notify(g.db, reservation["user_id"], "安全复核已通过", f"{reservation['code']} 已通过安全复核，请按时签到。", "success", "/reservations")
        else:
            g.db.execute(
                "UPDATE reservations SET state='已驳回', safety_by=?, safety_at=?, safety_note=? WHERE id=?",
                (g.user["id"], db.iso(), reason, reservation_id),
            )
            db.log_action(g.db, g.user, "安全复核", "reservation", reservation["code"], reason=reason, detail="待安全复核→已驳回", ip=request.remote_addr or "")
            db.notify(g.db, reservation["user_id"], "安全复核被驳回", f"{reservation['code']} 未通过安全复核：{reason}", "danger", "/reservations")
    flash("安全复核完成。", "success")
    return redirect(url_for("reservations"))


@app.post("/reservations/<int:reservation_id>/cancel")
@login_required
def reservation_cancel(reservation_id: int):
    reservation = g.db.execute("SELECT * FROM reservations WHERE id=?", (reservation_id,)).fetchone()
    if not reservation:
        abort(404)
    role = g.user["role"]
    reason = request.form.get("reason", "").strip()
    owner = reservation["user_id"] == g.user["id"]
    allowed = False
    if owner and reservation["state"] == "已通过/待使用":
        if db.parse_dt(reservation["start_at"]) and db.parse_dt(reservation["start_at"]) <= current_dt():
            flash("预约已开始或已结束，不能普通取消。", "danger")
            return redirect(url_for("reservations"))
        allowed = True
    elif role == "lab_admin" and reservation["state"] == "待审批" and int(reservation["lab_id"]) in g.scope_labs:
        allowed = True
    if not allowed:
        best_effort_audit(g.user, "取消预约", "reservation", reservation["code"], reason="当前角色或状态不允许取消")
        abort(403, description="当前状态或角色不能取消该预约。")
    if (not owner) and not reason:
        flash("管理员取消/驳回必须填写原因。", "danger")
        return redirect(url_for("reservations"))
    with g.db:
        g.db.execute(
            "UPDATE reservations SET state='已取消', cancelled_by=?, cancelled_at=?, cancel_reason=? WHERE id=?",
            (g.user["id"], db.iso(), reason or "申请人撤销", reservation_id),
        )
        db.log_action(g.db, g.user, "取消预约", "reservation", reservation["code"], reason=reason or "申请人撤销", detail=f"{reservation['state']}→已取消", ip=request.remote_addr or "")
        db.notify(g.db, reservation["user_id"], "预约已取消", f"{reservation['code']} 已取消。", "info", "/reservations")
        notify_lab_admins(g.db, reservation["lab_id"], "预约已取消", f"{reservation['code']} 已取消。", "info", "/reservations")
    flash("预约已取消。", "success")
    return redirect(url_for("reservations"))


@app.post("/reservations/<int:reservation_id>/checkin")
@login_required
def reservation_checkin(reservation_id: int):
    reservation = g.db.execute("SELECT * FROM reservations WHERE id=?", (reservation_id,)).fetchone()
    if not reservation:
        abort(404)
    if reservation["user_id"] != g.user["id"]:
        best_effort_audit(g.user, "签到", "reservation", reservation["code"], reason="非本人预约")
        abort(403, description="只能为本人预约签到。")
    if reservation["state"] != "已通过/待使用":
        flash("当前预约状态不能签到。", "danger")
        return redirect(url_for("reservations"))
    start_dt = db.parse_dt(reservation["start_at"])
    end_dt = db.parse_dt(reservation["end_at"])
    if not start_dt or not end_dt:
        flash("预约时间无效。", "danger")
        return redirect(url_for("reservations"))
    early = timedelta(minutes=db.param_int(g.db, "checkin_early_minutes", 15))
    late = timedelta(minutes=db.param_int(g.db, "checkin_late_minutes", 30))
    if current_dt() < start_dt - early:
        flash("尚未到签到时间。", "danger")
        return redirect(url_for("reservations"))
    if current_dt() > end_dt or current_dt() > start_dt + late:
        flash("签到时间窗口已过；如遇特殊情况请联系实验室管理员。", "danger")
        return redirect(url_for("reservations"))
    available, why = db.device_availability(g.db, reservation["lab_id"], reservation["device_id"])
    if not available:
        flash("签到失败：" + why, "danger")
        best_effort_audit(g.user, "签到", "reservation", reservation["code"], reason=why)
        return redirect(url_for("reservations"))
    ok, missing, _snapshot = db.qualification_snapshot(g.db, g.user["id"], reservation["lab_id"], reservation["device_id"])
    if not ok:
        flash("签到失败：准入资格已失效（" + "、".join(missing) + "）。", "danger")
        return redirect(url_for("reservations"))
    with g.db:
        g.db.execute(
            "UPDATE reservations SET state='使用中', checkin_at=? WHERE id=?",
            (db.iso(), reservation_id),
        )
        if reservation["device_id"]:
            g.db.execute("UPDATE devices SET status='使用中' WHERE id=?", (reservation["device_id"],))
        db.log_action(g.db, g.user, "签到", "reservation", reservation["code"], detail=f"开始使用 {db.iso()}", ip=request.remote_addr or "")
        notify_lab_admins(g.db, reservation["lab_id"], "预约已签到", f"{reservation['code']} 已签到并使用中。", "info", "/maintenance")
    flash("签到成功，请规范使用设备。", "success")
    return redirect(url_for("reservations"))


@app.post("/reservations/<int:reservation_id>/checkout")
@login_required
def reservation_checkout(reservation_id: int):
    reservation = g.db.execute("SELECT * FROM reservations WHERE id=?", (reservation_id,)).fetchone()
    if not reservation:
        abort(404)
    if reservation["state"] != "使用中":
        flash("当前预约不在使用中。", "danger")
        return redirect(url_for("reservations"))
    owner = reservation["user_id"] == g.user["id"]
    staff = g.user["role"] in {"lab_admin", "safety_officer"} and (g.user["role"] == "safety_officer" or int(reservation["lab_id"]) in g.scope_labs)
    if not owner and not staff:
        best_effort_audit(g.user, "签退", "reservation", reservation["code"], reason="非本人且非授权管理员")
        abort(403, description="只能签退本人预约，或由所辖实验室管理员/安全员处理。")
    condition = request.form.get("return_condition", "normal")
    reason = request.form.get("reason", "").strip()
    if condition not in {"normal", "damaged", "lost"}:
        condition = "normal"
    if (not owner) and not reason:
        flash("管理员代为签退必须填写原因。", "danger")
        return redirect(url_for("reservations"))
    with g.db:
        g.db.execute(
            "UPDATE reservations SET state='已完成', checkout_at=?, return_condition=? WHERE id=?",
            (db.iso(), condition, reservation_id),
        )
        if reservation["device_id"]:
            new_device_status = "正常可用" if condition == "normal" else "故障停用"
            g.db.execute("UPDATE devices SET status=? WHERE id=?", (new_device_status, reservation["device_id"]))
            if condition != "normal":
                description = f"预约 {reservation['code']} 归还异常（{condition}）：{reason or '未填写说明'}"
                _wo_id, wo_code = create_work_order(g.db, reservation["device_id"], "归还异常", reservation_id, description, g.user)
                notify_lab_admins(g.db, reservation["lab_id"], "设备归还异常", f"{reservation['code']} 归还异常，已生成 {wo_code}。", "warning", "/maintenance")
        db.log_action(g.db, g.user, "签退", "reservation", reservation["code"], reason=reason, detail=f"归还状态 {condition}", ip=request.remote_addr or "")
        db.notify(g.db, reservation["user_id"], "签退完成", f"{reservation['code']} 已完成签退。", "success", "/reservations")
    flash("签退完成。" + ("设备已转故障停用并生成维修工单。" if condition != "normal" else ""), "success" if condition == "normal" else "warning")
    return redirect(url_for("reservations"))


@app.post("/reservations/<int:reservation_id>/terminate")
@roles_required("lab_admin", "safety_officer")
def reservation_terminate(reservation_id: int):
    reservation = g.db.execute("SELECT * FROM reservations WHERE id=?", (reservation_id,)).fetchone()
    if not reservation:
        abort(404)
    if g.user["role"] == "lab_admin" and int(reservation["lab_id"]) not in g.scope_labs:
        best_effort_audit(g.user, "安全终止预约", "reservation", reservation["code"], reason="超出所辖实验室范围")
        abort(403, description="只能处理所辖实验室的预约。")
    if reservation["state"] != "使用中":
        flash("只有使用中的预约可以安全终止。", "danger")
        return redirect(url_for("reservations"))
    reason = request.form.get("reason", "").strip()
    if not reason:
        flash("安全终止必须填写原因。", "danger")
        return redirect(url_for("reservations"))
    with g.db:
        g.db.execute(
            "UPDATE reservations SET state='安全终止', terminated_by=?, terminated_at=?, terminate_reason=?, checkout_at=COALESCE(checkout_at, ?) WHERE id=?",
            (g.user["id"], db.iso(), reason, db.iso(), reservation_id),
        )
        if reservation["device_id"]:
            g.db.execute("UPDATE devices SET status='正常可用' WHERE id=?", (reservation["device_id"],))
        db.log_action(g.db, g.user, "安全终止预约", "reservation", reservation["code"], reason=reason, ip=request.remote_addr or "")
        notify_lab_admins(g.db, reservation["lab_id"], "预约已安全终止", f"{reservation['code']} 已被安全终止：{reason}", "warning", "/reservations")
        db.notify(g.db, reservation["user_id"], "预约已安全终止", f"{reservation['code']} 已被安全终止：{reason}", "warning", "/reservations")
    flash("预约已安全终止，占用已释放。", "success")
    return redirect(url_for("reservations"))


def lab_admin_scope_sql(lab_column: str) -> tuple[str, list]:
    return f"instr(',' || ? || ',', ',' || {lab_column} || ',') > 0", [g.user["lab_scope"]]


@app.get("/maintenance")
@login_required
def maintenance():
    role = g.user["role"]
    inspection_rows = g.db.execute(
        "SELECT i.*, l.name AS lab_name, d.name AS device_name, d.code AS device_code, u.name AS completed_by_name "
        "FROM inspection_tasks i JOIN labs l ON l.id=i.lab_id LEFT JOIN devices d ON d.id=i.device_id "
        "LEFT JOIN users u ON u.id=i.completed_by ORDER BY i.id DESC"
    ).fetchall()
    inspections = []
    for row in inspection_rows:
        if role == "lab_admin" and int(row["lab_id"]) not in g.scope_labs:
            continue
        item = dict(row)
        item["is_overdue"] = row["status"] == "待执行" and row["due_at"] < db.iso()
        inspections.append(item)
    order_rows = g.db.execute(
        "SELECT w.*, d.name AS device_name, d.code AS device_code, d.lab_id, l.name AS lab_name "
        "FROM work_orders w JOIN devices d ON d.id=w.device_id JOIN labs l ON l.id=d.lab_id ORDER BY w.id DESC"
    ).fetchall()
    orders = []
    for row in order_rows:
        if role == "lab_admin" and int(row["lab_id"]) not in g.scope_labs:
            continue
        orders.append(dict(row))
    if role == "lab_admin":
        labs = g.db.execute("SELECT * FROM labs WHERE instr(',' || ? || ',', ',' || id || ',') > 0 ORDER BY id", (g.user["lab_scope"],)).fetchall()
        devices = g.db.execute(
            "SELECT d.*, l.name AS lab_name FROM devices d JOIN labs l ON l.id=d.lab_id "
            "WHERE instr(',' || ? || ',', ',' || d.lab_id || ',') > 0 ORDER BY d.id",
            (g.user["lab_scope"],),
        ).fetchall()
    else:
        labs = g.db.execute("SELECT * FROM labs ORDER BY id").fetchall()
        devices = g.db.execute("SELECT d.*, l.name AS lab_name FROM devices d JOIN labs l ON l.id=d.lab_id ORDER BY d.id").fetchall()
    return render_template(
        "maintenance.html",
        inspections=inspections,
        work_orders=orders,
        labs=labs,
        devices=devices,
        can_manage=role in {"lab_admin", "safety_officer"},
        is_safety=role == "safety_officer",
    )


@app.post("/inspections/add")
@roles_required("lab_admin", "safety_officer")
def inspection_add():
    lab_id = parse_int(request.form.get("lab_id"))
    device_id = parse_int(request.form.get("device_id"))
    due_at = db.parse_dt(request.form.get("due_at", ""))
    note = request.form.get("note", "").strip()
    if not lab_id or not due_at:
        flash("实验室和巡检到期时间必填。", "danger")
        return redirect(url_for("maintenance"))
    if not db.lab_row(g.db, lab_id):
        flash("实验室不存在。", "danger")
        return redirect(url_for("maintenance"))
    if g.user["role"] == "lab_admin" and lab_id not in g.scope_labs:
        abort(403, description="只能为所辖实验室新建巡检任务。")
    if device_id and (not db.device_row(g.db, device_id) or int(db.device_row(g.db, device_id)["lab_id"]) != lab_id):
        flash("设备不属于所选实验室。", "danger")
        return redirect(url_for("maintenance"))
    with g.db:
        cur = g.db.execute(
            "INSERT INTO inspection_tasks(lab_id,device_id,due_at,status,note,created_at) VALUES(?,?,?,?,?,?)",
            (lab_id, device_id, db.iso(due_at), "待执行", note, db.iso()),
        )
        db.log_action(g.db, g.user, "新建巡检任务", "inspection", str(cur.lastrowid), detail=note, ip=request.remote_addr or "")
    flash("巡检任务已创建。", "success")
    return redirect(url_for("maintenance"))


@app.post("/inspections/<int:inspection_id>/complete")
@roles_required("lab_admin", "safety_officer")
def inspection_complete(inspection_id: int):
    task = g.db.execute("SELECT * FROM inspection_tasks WHERE id=?", (inspection_id,)).fetchone()
    if not task:
        abort(404)
    if g.user["role"] == "lab_admin" and int(task["lab_id"]) not in g.scope_labs:
        abort(403, description="只能执行所辖实验室的巡检任务。")
    if task["status"] != "待执行":
        flash("该巡检任务已完成。", "danger")
        return redirect(url_for("maintenance"))
    result = request.form.get("result", "")
    note = request.form.get("note", "").strip()
    if result not in {"pass", "problem"}:
        flash("请选择巡检结论。", "danger")
        return redirect(url_for("maintenance"))
    if result == "problem" and not note:
        flash("发现问题时必须填写问题描述。", "danger")
        return redirect(url_for("maintenance"))
    new_status = "已完成" if result == "pass" else "发现问题"
    with g.db:
        g.db.execute(
            "UPDATE inspection_tasks SET status=?, note=?, completed_by=?, completed_at=? WHERE id=?",
            (new_status, note, g.user["id"], db.iso(), inspection_id),
        )
        db.log_action(g.db, g.user, "执行巡检", "inspection", str(inspection_id), detail=note, ip=request.remote_addr or "")
        if result == "problem":
            device = db.device_row(g.db, task["device_id"])
            if device:
                g.db.execute("UPDATE devices SET status='故障停用' WHERE id=?", (device["id"],))
                _wo_id, wo_code = create_work_order(g.db, device["id"], "巡检异常", inspection_id, note, g.user)
                notify_lab_admins(g.db, task["lab_id"], "巡检发现问题", f"{device['name']} 巡检发现问题，已生成 {wo_code}。", "warning", "/maintenance")
                notify_role(g.db, "safety_officer", "巡检发现问题", f"{device['name']} 巡检发现问题，已生成 {wo_code}。", "warning", "/maintenance")
            else:
                notify_role(g.db, "safety_officer", "实验室巡检发现问题", note, "warning", "/maintenance")
        upload = request.files.get("attachment")
        if upload and upload.filename:
            ok, msg = save_upload(upload, "inspection", str(inspection_id), g.user["id"], True)
            if not ok:
                flash(msg, "warning")
    flash("巡检结果已提交。", "success")
    return redirect(url_for("maintenance"))


@app.post("/workorders/<int:order_id>/start")
@roles_required("lab_admin", "safety_officer")
def work_order_start(order_id: int):
    order = g.db.execute(
        "SELECT w.*, d.lab_id FROM work_orders w JOIN devices d ON d.id=w.device_id WHERE w.id=?",
        (order_id,),
    ).fetchone()
    if not order:
        abort(404)
    if g.user["role"] == "lab_admin" and int(order["lab_id"]) not in g.scope_labs:
        abort(403, description="只能处理所辖实验室的维修工单。")
    if order["status"] != "待处理":
        flash("只有待处理工单可以开始处理。", "danger")
        return redirect(url_for("maintenance"))
    with g.db:
        g.db.execute(
            "UPDATE work_orders SET status='处理中', assigned_to=?, started_at=? WHERE id=?",
            (g.user["id"], db.iso(), order_id),
        )
        db.log_action(g.db, g.user, "开始维修", "work_order", order["code"], ip=request.remote_addr or "")
    flash("维修工单已进入处理中。", "success")
    return redirect(url_for("maintenance"))


@app.post("/workorders/<int:order_id>/submit")
@roles_required("lab_admin", "safety_officer")
def work_order_submit(order_id: int):
    order = g.db.execute(
        "SELECT w.*, d.lab_id FROM work_orders w JOIN devices d ON d.id=w.device_id WHERE w.id=?",
        (order_id,),
    ).fetchone()
    if not order:
        abort(404)
    if g.user["role"] == "lab_admin" and int(order["lab_id"]) not in g.scope_labs:
        abort(403, description="只能处理所辖实验室的维修工单。")
    if order["status"] not in {"处理中", "待复核"}:
        flash("只有处理中或待复核工单可以提交维修结果。", "danger")
        return redirect(url_for("maintenance"))
    repair_result = request.form.get("repair_result", "").strip()
    if not repair_result:
        flash("请填写维修结果。", "danger")
        return redirect(url_for("maintenance"))
    with g.db:
        g.db.execute(
            "UPDATE work_orders SET status='待复核', repair_result=?, submitted_by=?, submitted_at=?, reviewed_by=NULL, reviewed_at=NULL, review_note='' WHERE id=?",
            (repair_result, g.user["id"], db.iso(), order_id),
        )
        db.log_action(g.db, g.user, "提交维修结果", "work_order", order["code"], detail=repair_result, ip=request.remote_addr or "")
        notify_role(g.db, "safety_officer", "维修工单待复核", f"{order['code']} 已提交维修结果，等待复核。", "info", "/maintenance")
        upload = request.files.get("attachment")
        if upload and upload.filename:
            ok, msg = save_upload(upload, "work_order", str(order_id), g.user["id"], True)
            if not ok:
                flash(msg, "warning")
    flash("维修结果已提交待复核。", "success")
    return redirect(url_for("maintenance"))


@app.post("/workorders/<int:order_id>/review")
@roles_required("safety_officer")
def work_order_review(order_id: int):
    order = g.db.execute(
        "SELECT w.*, d.lab_id, d.name AS device_name FROM work_orders w JOIN devices d ON d.id=w.device_id WHERE w.id=?",
        (order_id,),
    ).fetchone()
    if not order:
        abort(404)
    if order["status"] != "待复核":
        flash("只有待复核工单可以复核。", "danger")
        return redirect(url_for("maintenance"))
    decision = request.form.get("decision", "")
    note = request.form.get("note", "").strip()
    if decision not in {"pass", "fail"}:
        flash("请选择复核结论。", "danger")
        return redirect(url_for("maintenance"))
    if decision == "fail" and not note:
        flash("复核不通过必须填写原因。", "danger")
        return redirect(url_for("maintenance"))
    with g.db:
        if decision == "pass":
            g.db.execute(
                "UPDATE work_orders SET status='已完成', reviewed_by=?, reviewed_at=?, review_note=? WHERE id=?",
                (g.user["id"], db.iso(), note or "复核通过", order_id),
            )
            device = db.device_row(g.db, order["device_id"])
            if device and device["status"] in {"维修中", "故障停用"}:
                g.db.execute("UPDATE devices SET status='正常可用' WHERE id=?", (device["id"],))
            db.log_action(g.db, g.user, "复核维修", "work_order", order["code"], reason=note or "复核通过", detail="待复核→已完成并恢复设备", ip=request.remote_addr or "")
            notify_lab_admins(g.db, order["lab_id"], "维修复核通过", f"{order['code']} 复核通过，设备 {order['device_name']} 已恢复可用。", "success", "/maintenance")
        else:
            g.db.execute(
                "UPDATE work_orders SET reviewed_by=?, reviewed_at=?, review_note=? WHERE id=?",
                (g.user["id"], db.iso(), note, order_id),
            )
            db.log_action(g.db, g.user, "复核维修", "work_order", order["code"], reason=note, detail="复核不通过，保持待复核", ip=request.remote_addr or "")
            notify_lab_admins(g.db, order["lab_id"], "维修复核不通过", f"{order['code']} 复核不通过：{note}，请补充维修结果后重新提交。", "warning", "/maintenance")
    flash("工单复核完成。", "success")
    return redirect(url_for("maintenance"))


@app.post("/workorders/<int:order_id>/close")
@roles_required("safety_officer")
def work_order_close(order_id: int):
    order = g.db.execute(
        "SELECT w.*, d.lab_id FROM work_orders w JOIN devices d ON d.id=w.device_id WHERE w.id=?",
        (order_id,),
    ).fetchone()
    if not order:
        abort(404)
    if order["status"] != "已完成":
        flash("只有已完成工单可以关闭。", "danger")
        return redirect(url_for("maintenance"))
    reason = request.form.get("close_reason", "").strip()
    if not reason:
        flash("关闭工单必须填写原因/确认说明。", "danger")
        return redirect(url_for("maintenance"))
    with g.db:
        g.db.execute(
            "UPDATE work_orders SET status='已关闭', closed_by=?, closed_at=?, close_reason=? WHERE id=?",
            (g.user["id"], db.iso(), reason, order_id),
        )
        db.log_action(g.db, g.user, "关闭维修工单", "work_order", order["code"], reason=reason, ip=request.remote_addr or "")
        notify_lab_admins(g.db, order["lab_id"], "维修工单已关闭", f"{order['code']} 已关闭。", "info", "/maintenance")
    flash("维修工单已关闭。", "success")
    return redirect(url_for("maintenance"))


@app.get("/incidents")
@login_required
def incidents():
    rows = g.db.execute(
        "SELECT i.*, l.name AS lab_name, d.name AS device_name, u.name AS reporter_name, a.name AS assignee_name "
        "FROM incidents i JOIN labs l ON l.id=i.lab_id LEFT JOIN devices d ON d.id=i.device_id "
        "JOIN users u ON u.id=i.reporter_id LEFT JOIN users a ON a.id=i.assignee_id ORDER BY i.id DESC"
    ).fetchall()
    lab_rows = g.db.execute("SELECT id,name FROM labs ORDER BY id").fetchall()
    device_rows = g.db.execute("SELECT id,code,name,lab_id FROM devices ORDER BY id").fetchall()
    attachments_map: dict[str, list] = {}
    for att in g.db.execute("SELECT * FROM attachments WHERE object_type='incident' ORDER BY id").fetchall():
        attachments_map.setdefault(str(att["object_id"]), []).append(dict(att))
    return render_template(
        "incidents.html",
        incidents=rows,
        labs=lab_rows,
        devices=device_rows,
        attachments_map=attachments_map,
        is_safety=g.user["role"] == "safety_officer",
        now_text=db.iso(g.now),
    )


@app.post("/incidents/report")
@login_required
def incident_report():
    lab_id = parse_int(request.form.get("lab_id"))
    device_id = parse_int(request.form.get("device_id"))
    severity = request.form.get("severity", "中").strip()
    description = request.form.get("description", "").strip()
    if not lab_id or not description or severity not in {"低", "中", "高"}:
        flash("实验室、严重程度和事件描述必填。", "danger")
        return redirect(url_for("incidents"))
    if not db.lab_row(g.db, lab_id):
        flash("实验室不存在。", "danger")
        return redirect(url_for("incidents"))
    if device_id and (not db.device_row(g.db, device_id) or int(db.device_row(g.db, device_id)["lab_id"]) != lab_id):
        flash("设备不存在或不属于该实验室。", "danger")
        return redirect(url_for("incidents"))
    with g.db:
        code = next_code(g.db, "incidents", "INC")
        cur = g.db.execute(
            "INSERT INTO incidents(code,lab_id,device_id,reporter_id,severity,description,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (code, lab_id, device_id, g.user["id"], severity, description, "已上报", db.iso(), db.iso()),
        )
        affected = mark_reservations_affected(g.db, lab_id, device_id, "安全事件")
        db.log_action(g.db, g.user, "上报安全事件", "incident", code, detail=f"受影响预约 {affected} 条", ip=request.remote_addr or "")
        notify_role(g.db, "safety_officer", "有新的安全事件", f"{code} 已上报：{description[:120]}", "warning", "/incidents")
        upload = request.files.get("attachment")
        if upload and upload.filename:
            ok, msg = save_upload(upload, "incident", str(cur.lastrowid), g.user["id"], True)
            if not ok:
                flash(msg, "warning")
    flash(f"事件 {code} 已上报，安全员将处理。", "success")
    return redirect(url_for("incidents"))


@app.post("/faults/report")
@login_required
def fault_report():
    device_id = parse_int(request.form.get("device_id"))
    description = request.form.get("description", "").strip()
    device = db.device_row(g.db, device_id) if device_id else None
    if not device or not description:
        flash("请选择设备并填写故障描述。", "danger")
        return redirect(url_for("incidents"))
    if device["status"] == "已报废":
        flash("已报废设备不能报修。", "danger")
        return redirect(url_for("incidents"))
    with g.db:
        g.db.execute("UPDATE devices SET status='故障停用' WHERE id=?", (device_id,))
        _wo_id, code = create_work_order(g.db, device_id, "故障报修", None, description, g.user)
        lab_id = int(device["lab_id"])
        notify_lab_admins(g.db, lab_id, "设备故障报修", f"{device['name']} 已报修，工单 {code}。", "warning", "/maintenance")
        notify_role(g.db, "safety_officer", "设备故障报修", f"{device['name']} 已报修，工单 {code}。", "warning", "/maintenance")
        upload = request.files.get("attachment")
        if upload and upload.filename:
            ok, msg = save_upload(upload, "work_order", str(_wo_id), g.user["id"], True)
            if not ok:
                flash(msg, "warning")
    flash(f"故障报修已提交，工单 {code}。", "success")
    return redirect(url_for("incidents"))


@app.post("/incidents/<int:incident_id>/start")
@roles_required("safety_officer")
def incident_start(incident_id: int):
    incident = g.db.execute("SELECT * FROM incidents WHERE id=?", (incident_id,)).fetchone()
    if not incident:
        abort(404)
    if incident["status"] != "已上报":
        flash("只有已上报事件可以开始调查。", "danger")
        return redirect(url_for("incidents"))
    with g.db:
        g.db.execute(
            "UPDATE incidents SET status='调查中', assignee_id=?, updated_at=? WHERE id=?",
            (g.user["id"], db.iso(), incident_id),
        )
        db.log_action(g.db, g.user, "开始事件调查", "incident", incident["code"], ip=request.remote_addr or "")
        db.notify(g.db, incident["reporter_id"], "事件已进入调查", f"{incident['code']} 已由安全员开始调查。", "info", "/incidents")
    flash("事件已进入调查中。", "success")
    return redirect(url_for("incidents"))


@app.post("/incidents/<int:incident_id>/rectify")
@roles_required("safety_officer")
def incident_rectify(incident_id: int):
    incident = g.db.execute("SELECT * FROM incidents WHERE id=?", (incident_id,)).fetchone()
    if not incident:
        abort(404)
    if incident["status"] != "调查中":
        flash("只有调查中事件可以进入整改。", "danger")
        return redirect(url_for("incidents"))
    investigation = request.form.get("investigation", "").strip()
    corrective = request.form.get("corrective_action", "").strip()
    if not corrective:
        flash("请填写整改措施。", "danger")
        return redirect(url_for("incidents"))
    with g.db:
        g.db.execute(
            "UPDATE incidents SET status='整改中', assignee_id=COALESCE(assignee_id, ?), investigation=?, corrective_action=?, updated_at=? WHERE id=?",
            (g.user["id"], investigation, corrective, db.iso(), incident_id),
        )
        db.log_action(g.db, g.user, "事件转整改", "incident", incident["code"], detail=corrective[:300], ip=request.remote_addr or "")
        upload = request.files.get("attachment")
        if upload and upload.filename:
            ok, msg = save_upload(upload, "incident", str(incident_id), g.user["id"], True)
            if not ok:
                flash(msg, "warning")
    flash("整改措施已登记，事件进入整改中。", "success")
    return redirect(url_for("incidents"))


@app.post("/incidents/<int:incident_id>/close")
@roles_required("safety_officer")
def incident_close(incident_id: int):
    incident = g.db.execute("SELECT * FROM incidents WHERE id=?", (incident_id,)).fetchone()
    if not incident:
        abort(404)
    if incident["status"] != "整改中":
        flash("只有整改中事件可以关闭。", "danger")
        return redirect(url_for("incidents"))
    close_note = request.form.get("close_note", "").strip()
    if not close_note:
        flash("关闭事件必须填写复核/关闭说明。", "danger")
        return redirect(url_for("incidents"))
    with g.db:
        g.db.execute(
            "UPDATE incidents SET status='已关闭', assignee_id=COALESCE(assignee_id, ?), close_note=?, closed_at=?, updated_at=? WHERE id=?",
            (g.user["id"], close_note, db.iso(), db.iso(), incident_id),
        )
        db.log_action(g.db, g.user, "关闭安全事件", "incident", incident["code"], reason=close_note, ip=request.remote_addr or "")
        notify_role(g.db, "safety_officer", "事件已关闭", f"{incident['code']} 已关闭。", "info", "/incidents")
        db.notify(g.db, incident["reporter_id"], "事件已关闭", f"{incident['code']} 已完成整改并关闭。", "success", "/incidents")
        upload = request.files.get("attachment")
        if upload and upload.filename:
            ok, msg = save_upload(upload, "incident", str(incident_id), g.user["id"], True)
            if not ok:
                flash(msg, "warning")
    flash("事件已关闭。", "success")
    return redirect(url_for("incidents"))


@app.get("/notifications")
@login_required
def notifications():
    rows = g.db.execute(
        "SELECT * FROM notifications WHERE user_id=? ORDER BY is_read ASC, id DESC",
        (g.user["id"],),
    ).fetchall()
    return render_template("notifications.html", notifications=rows)


@app.post("/notifications/<int:notification_id>/read")
@login_required
def notification_read(notification_id: int):
    row = g.db.execute("SELECT * FROM notifications WHERE id=? AND user_id=?", (notification_id, g.user["id"])).fetchone()
    if not row:
        abort(404)
    if not row["is_read"]:
        with g.db:
            g.db.execute("UPDATE notifications SET is_read=1 WHERE id=?", (notification_id,))
    target = row["link"] or url_for("notifications")
    if not str(target).startswith("/") or str(target).startswith("//"):
        target = url_for("notifications")
    return redirect(target)


@app.post("/notifications/read-all")
@login_required
def notifications_read_all():
    with g.db:
        g.db.execute("UPDATE notifications SET is_read=1 WHERE user_id=? AND is_read=0", (g.user["id"],))
    flash("全部通知已标记为已读。", "success")
    return redirect(url_for("notifications"))


@app.get("/attachments")
@login_required
def attachments():
    rows = g.db.execute(
        "SELECT a.*, u.name AS uploader_name FROM attachments a LEFT JOIN users u ON u.id=a.uploader_id ORDER BY a.id DESC"
    ).fetchall()
    return render_template("attachments.html", attachments=rows)


def safe_header_filename(name: str) -> str:
    value = unicodedata.normalize("NFKC", str(name or "download"))
    chars = []
    for ch in value:
        if ch in "\r\n;" or unicodedata.category(ch) == "Cc":
            chars.append("_")
        else:
            chars.append(ch)
    return "".join(chars) or "download"


@app.get("/attachments/<int:attachment_id>/download")
@login_required
def attachment_download(attachment_id: int):
    att = g.db.execute("SELECT * FROM attachments WHERE id=?", (attachment_id,)).fetchone()
    if not att:
        abort(404)
    path = DATA_DIR / "uploads" / att["stored_name"]
    if not path.exists():
        flash("附件文件不存在或已被清理。", "danger")
        return redirect(url_for("attachments"))
    safe_name = safe_header_filename(att["original_name"])
    fallback = "download" + (Path(safe_name).suffix if Path(safe_name).suffix.isascii() else "")
    header = f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(safe_name)}"
    response = Response(path.read_bytes(), mimetype="application/octet-stream")
    response.headers["Content-Disposition"] = header
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.get("/stats")
@login_required
def stats():
    role = g.user["role"]
    scope_sql, scope_args = reservation_scope(g.user)
    cards: list[dict] = []
    open_count = g.db.execute("SELECT COUNT(*) AS n FROM labs WHERE status='开放'").fetchone()["n"]
    audit_count = g.db.execute("SELECT COUNT(*) AS n FROM audit_logs").fetchone()["n"]
    if role in {"student", "instructor"}:
        total = g.db.execute(f"SELECT COUNT(*) AS n FROM reservations r WHERE {scope_sql}", scope_args).fetchone()["n"]
        approved = g.db.execute(f"SELECT COUNT(*) AS n FROM reservations r WHERE {scope_sql} AND r.state='已通过/待使用'", scope_args).fetchone()["n"]
        completed = g.db.execute(f"SELECT COUNT(*) AS n FROM reservations r WHERE {scope_sql} AND r.state='已完成'", scope_args).fetchone()["n"]
        valid_types = sum(1 for tr in g.db.execute("SELECT id FROM training_types").fetchall() if db.training_valid(g.db, g.user["id"], tr["id"]))
        cards = [
            {"label": "可见预约", "value": total, "hint": "本人/所指导学生"},
            {"label": "待使用", "value": approved, "hint": "可签到"},
            {"label": "已完成", "value": completed, "hint": "历史使用记录"},
            {"label": "本人有效培训", "value": valid_types, "hint": "培训类型项"},
        ]
    elif role == "lab_admin":
        pending = g.db.execute("SELECT COUNT(*) AS n FROM reservations r WHERE r.state='待审批' AND " + scope_sql, scope_args).fetchone()["n"]
        available = g.db.execute("SELECT COUNT(*) AS n FROM devices WHERE status='正常可用' AND instr(',' || ? || ',', ',' || lab_id || ',') > 0", (g.user["lab_scope"],)).fetchone()["n"]
        orders = g.db.execute("SELECT COUNT(*) AS n FROM work_orders w JOIN devices d ON d.id=w.device_id WHERE w.status IN ('待处理','处理中','待复核') AND instr(',' || ? || ',', ',' || d.lab_id || ',') > 0", (g.user["lab_scope"],)).fetchone()["n"]
        tasks = g.db.execute("SELECT COUNT(*) AS n FROM inspection_tasks WHERE status='待执行' AND instr(',' || ? || ',', ',' || lab_id || ',') > 0", (g.user["lab_scope"],)).fetchone()["n"]
        cards = [
            {"label": "所辖待审批", "value": pending, "hint": "预约审批"},
            {"label": "可用设备", "value": available, "hint": "所辖范围"},
            {"label": "未关闭维修", "value": orders, "hint": "待处理/待复核"},
            {"label": "待执行巡检", "value": tasks, "hint": "所辖范围"},
        ]
    elif role == "safety_officer":
        pending = g.db.execute("SELECT COUNT(*) AS n FROM reservations WHERE state='待安全复核'").fetchone()["n"]
        incidents_open = g.db.execute("SELECT COUNT(*) AS n FROM incidents WHERE status!='已关闭'").fetchone()["n"]
        orders = g.db.execute("SELECT COUNT(*) AS n FROM work_orders WHERE status='待复核'").fetchone()["n"]
        valid_records = g.db.execute("SELECT COUNT(*) AS n FROM training_records WHERE status='有效' AND valid_until >= ?", (db.iso(),)).fetchone()["n"]
        cards = [
            {"label": "待安全复核", "value": pending, "hint": "高风险/敏感预约"},
            {"label": "未关闭事件", "value": incidents_open, "hint": "调查/整改/复核"},
            {"label": "待复核维修", "value": orders, "hint": "维修结果复核"},
            {"label": "有效培训记录", "value": valid_records, "hint": "当前有效记录"},
        ]
    else:
        user_count = g.db.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]
        device_count = g.db.execute("SELECT COUNT(*) AS n FROM devices").fetchone()["n"]
        backup_count = len(list(BACKUP_DIR.glob("backup-*.zip"))) if BACKUP_DIR.exists() else 0
        cards = [
            {"label": "系统用户", "value": user_count, "hint": "五类角色"},
            {"label": "设备总数", "value": device_count, "hint": "含停用/维修/报废"},
            {"label": "审计记录", "value": audit_count, "hint": "只追加"},
            {"label": "本地备份", "value": backup_count, "hint": "可用备份"},
        ]
    state_rows = g.db.execute(
        f"SELECT state, COUNT(*) AS n FROM reservations r WHERE {scope_sql} GROUP BY state", scope_args
    ).fetchall()
    state_counts = {row["state"]: row["n"] for row in state_rows}
    total_states = sum(state_counts.values()) or 1
    reservation_bars = [
        {"label": state, "count": state_counts.get(state, 0), "pct": round(state_counts.get(state, 0) / total_states * 100, 1)}
        for state in RESERVATION_STATES
    ]
    device_sql = "SELECT status, COUNT(*) AS n FROM devices"
    device_args: list = []
    if role == "lab_admin":
        device_sql += " WHERE instr(',' || ? || ',', ',' || lab_id || ',') > 0"
        device_args.append(g.user["lab_scope"])
    device_sql += " GROUP BY status"
    device_counts = {row["status"]: row["n"] for row in g.db.execute(device_sql, device_args).fetchall()}
    total_devices = sum(device_counts.values()) or 1
    device_bars = [
        {"label": state, "count": device_counts.get(state, 0), "pct": round(device_counts.get(state, 0) / total_devices * 100, 1)}
        for state in DEVICE_STATES
    ]
    training_bars = []
    for tr in g.db.execute(
        "SELECT tt.name, COUNT(DISTINCT CASE WHEN tr.status='有效' AND tr.valid_until >= ? THEN tr.user_id END) AS valid_count, "
        "COUNT(DISTINCT CASE WHEN tr.status='有效' AND tr.valid_until < ? THEN tr.user_id END) AS expired_count "
        "FROM training_types tt LEFT JOIN training_records tr ON tr.training_type_id=tt.id GROUP BY tt.id ORDER BY tt.id",
        (db.iso(), db.iso()),
    ).fetchall():
        training_bars.append({"label": tr["name"], "valid": tr["valid_count"], "expired": tr["expired_count"]})
    open_work_orders = g.db.execute("SELECT COUNT(*) AS n FROM work_orders WHERE status NOT IN ('已关闭')").fetchone()["n"]
    open_incidents = g.db.execute("SELECT COUNT(*) AS n FROM incidents WHERE status != '已关闭'").fetchone()["n"]
    utilization = None
    if role in {"lab_admin", "safety_officer", "sys_admin"}:
        completed = g.db.execute("SELECT start_at,end_at FROM reservations WHERE state IN ('已完成','使用中')").fetchall()
        hours = 0.0
        for row in completed:
            s_dt, e_dt = db.parse_dt(row["start_at"]), db.parse_dt(row["end_at"])
            if s_dt and e_dt:
                hours += max(0.0, (e_dt - s_dt).total_seconds() / 3600)
        capacity = max(1, open_count) * 30 * 8
        utilization = round(min(100.0, hours / capacity * 100), 1)
    return render_template(
        "stats.html",
        cards=cards,
        reservation_bars=reservation_bars,
        device_bars=device_bars,
        training_bars=training_bars,
        utilization=utilization,
        is_staff=role in {"lab_admin", "safety_officer", "sys_admin"},
        open_work_orders=open_work_orders,
        open_incidents=open_incidents,
        scope_sql=scope_sql,
        scope_args=scope_args,
    )


def audit_filter_clause():
    where = []
    args = []
    action = request.args.get("action", "").strip()
    actor = request.args.get("actor", "").strip()
    result = request.args.get("result", "").strip()
    if action:
        where.append("action = ?")
        args.append(action)
    if actor:
        where.append("actor_name LIKE ?")
        args.append(f"%{actor}%")
    if result in {"成功", "失败"}:
        where.append("result = ?")
        args.append(result)
    return where, args, action, actor, result


@app.get("/audit")
@roles_required("safety_officer", "sys_admin")
def audit():
    where, args, action, actor, result = audit_filter_clause()
    clause = " AND ".join(where) if where else "1=1"
    rows = g.db.execute(
        f"SELECT * FROM audit_logs WHERE {clause} ORDER BY id DESC LIMIT 300", args
    ).fetchall()
    actions = [row["action"] for row in g.db.execute("SELECT DISTINCT action FROM audit_logs ORDER BY action").fetchall()]
    return render_template("audit.html", rows=rows, actions=actions, action=action, actor=actor, result=result)


@app.get("/export/reservations.csv")
@login_required
def export_reservations():
    scope_sql, scope_args = reservation_scope(g.user)
    rows = g.db.execute(
        "SELECT r.code, u.name AS user_name, l.name AS lab_name, COALESCE(d.name,'仅实验室') AS device_name, "
        "r.start_at, r.end_at, r.state, r.mandatory_review "
        "FROM reservations r JOIN users u ON u.id=r.user_id JOIN labs l ON l.id=r.lab_id "
        "LEFT JOIN devices d ON d.id=r.device_id "
        f"WHERE {scope_sql} ORDER BY r.start_at",
        scope_args,
    ).fetchall()
    data = [[row["code"], row["user_name"], row["lab_name"], row["device_name"], row["start_at"], row["end_at"], row["state"], "是" if row["mandatory_review"] else "否"] for row in rows]
    headers = ["预约编号", "申请人", "实验室", "设备", "开始时间", "结束时间", "状态", "强制复核"]
    with g.db:
        db.log_action(g.db, g.user, "导出预约", "export", "reservations", detail=f"共 {len(rows)} 条", ip=request.remote_addr or "")
    return csv_response(headers, data, "reservations.csv")


@app.get("/export/devices.csv")
@login_required
def export_devices():
    rows = g.db.execute(
        "SELECT d.code, d.name, l.name AS lab, d.category, d.risk_score, d.status, COALESCE(tt.name,'') AS training "
        "FROM devices d JOIN labs l ON l.id=d.lab_id LEFT JOIN training_types tt ON tt.id=d.required_training_id ORDER BY d.id"
    ).fetchall()
    headers = ["设备编号", "设备名称", "实验室", "分类", "风险评分", "状态", "要求培训"]
    data = [[row["code"], row["name"], row["lab"], row["category"], row["risk_score"], row["status"], row["training"]] for row in rows]
    with g.db:
        db.log_action(g.db, g.user, "导出设备", "export", "devices", detail=f"共 {len(rows)} 条", ip=request.remote_addr or "")
    return csv_response(headers, data, "devices.csv")


@app.get("/audit/export.csv")
@roles_required("safety_officer", "sys_admin")
def audit_export():
    where, args, _action, _actor, _result = audit_filter_clause()
    clause = " AND ".join(where) if where else "1=1"
    rows = g.db.execute(
        f"SELECT created_at,actor_name,actor_role,action,object_type,object_id,result,reason,detail,ip FROM audit_logs WHERE {clause} ORDER BY id DESC LIMIT 5000",
        args,
    ).fetchall()
    headers = ["时间", "操作人", "角色", "动作", "对象类型", "对象编号", "结果", "原因", "详情", "IP"]
    data = [[row["created_at"], row["actor_name"], ROLES.get(row["actor_role"], row["actor_role"]), row["action"], row["object_type"], row["object_id"], row["result"], row["reason"], row["detail"], row["ip"]] for row in rows]
    with g.db:
        db.log_action(g.db, g.user, "导出审计", "export", "audit", detail=f"共 {len(rows)} 条", ip=request.remote_addr or "")
    return csv_response(headers, data, "audit.csv")


@app.get("/accounts")
@roles_required("sys_admin")
def accounts():
    users = g.db.execute(
        "SELECT * FROM users ORDER BY id"
    ).fetchall()
    labs = g.db.execute("SELECT id,name FROM labs ORDER BY id").fetchall()
    links = g.db.execute(
        "SELECT ml.*, i.name AS instructor_name, s.name AS student_name FROM mentor_links ml "
        "JOIN users i ON i.id=ml.instructor_id JOIN users s ON s.id=ml.student_id ORDER BY ml.instructor_id, ml.student_id"
    ).fetchall()
    instructors = g.db.execute("SELECT id,name FROM users WHERE role='instructor' AND active=1 ORDER BY id").fetchall()
    students = g.db.execute("SELECT id,name FROM users WHERE role='student' AND active=1 ORDER BY id").fetchall()
    return render_template(
        "accounts.html",
        users=users,
        labs=labs,
        links=links,
        instructors=instructors,
        students=students,
    )


@app.post("/accounts/create")
@roles_required("sys_admin")
def account_create():
    username = request.form.get("username", "").strip()
    name = request.form.get("name", "").strip()
    role = request.form.get("role", "").strip()
    password = request.form.get("password", "")
    lab_scope = request.form.get("lab_scope", "").strip()
    if not username or not name or role not in ROLES or len(password) < 6:
        flash("用户名、姓名、合法角色和至少 6 位口令必填。", "danger")
        return redirect(url_for("accounts"))
    if role != "lab_admin":
        lab_scope = ""
    try:
        with g.db:
            g.db.execute(
                "INSERT INTO users(username,name,role,password_hash,active,lab_scope,created_at) VALUES(?,?,?,?,?,?,?)",
                (username, name, role, generate_password_hash(password), 1, lab_scope, db.iso()),
            )
            db.log_action(g.db, g.user, "创建账号", "user", username, detail=f"{name} · {ROLES[role]}", ip=request.remote_addr or "")
    except sqlite3.IntegrityError:
        flash("用户名已存在。", "danger")
        return redirect(url_for("accounts"))
    flash("账号已创建。", "success")
    return redirect(url_for("accounts"))


@app.post("/accounts/<int:user_id>/update")
@roles_required("sys_admin")
def account_update(user_id: int):
    user = db.user_row(g.db, user_id)
    if not user:
        abort(404)
    name = request.form.get("name", "").strip()
    role = request.form.get("role", "").strip()
    lab_scope = request.form.get("lab_scope", "").strip()
    active = 1 if request.form.get("active") else 0
    reason = request.form.get("reason", "").strip()
    if not name or role not in ROLES:
        flash("姓名和角色非法。", "danger")
        return redirect(url_for("accounts"))
    if user_id == g.user["id"] and (role != "sys_admin" or not active):
        flash("不能停用自己或移除自己的系统管理员角色。", "danger")
        return redirect(url_for("accounts"))
    if role != "lab_admin":
        lab_scope = ""
    changed = (
        name != user["name"] or role != user["role"] or active != user["active"] or lab_scope != user["lab_scope"]
    )
    if changed and not reason:
        flash("修改角色、范围或状态必须填写原因。", "danger")
        return redirect(url_for("accounts"))
    with g.db:
        g.db.execute(
            "UPDATE users SET name=?, role=?, active=?, lab_scope=? WHERE id=?",
            (name, role, active, lab_scope, user_id),
        )
        if changed:
            db.log_action(g.db, g.user, "修改账号权限", "user", str(user_id), reason=reason, detail=f"{user['name']}→{name}，{user['role']}→{role}，活跃 {user['active']}→{active}，范围 {user['lab_scope']}→{lab_scope}", ip=request.remote_addr or "")
    flash("账号信息已保存。", "success")
    return redirect(url_for("accounts"))


@app.post("/accounts/mentor-links")
@roles_required("sys_admin")
def mentor_link_add():
    instructor_id = parse_int(request.form.get("instructor_id"))
    student_id = parse_int(request.form.get("student_id"))
    if not instructor_id or not student_id:
        flash("请选择指导教师和学生。", "danger")
        return redirect(url_for("accounts"))
    if not g.db.execute("SELECT 1 FROM users WHERE id=? AND role='instructor'", (instructor_id,)).fetchone():
        flash("指导教师不存在。", "danger")
        return redirect(url_for("accounts"))
    if not g.db.execute("SELECT 1 FROM users WHERE id=? AND role='student'", (student_id,)).fetchone():
        flash("学生不存在。", "danger")
        return redirect(url_for("accounts"))
    try:
        with g.db:
            g.db.execute("INSERT INTO mentor_links(instructor_id,student_id) VALUES(?,?)", (instructor_id, student_id))
            db.log_action(g.db, g.user, "维护指导关系", "mentor_link", f"{instructor_id}:{student_id}", ip=request.remote_addr or "")
    except sqlite3.IntegrityError:
        flash("该指导关系已存在。", "warning")
        return redirect(url_for("accounts"))
    flash("指导关系已添加。", "success")
    return redirect(url_for("accounts"))


@app.post("/accounts/mentor-links/remove")
@roles_required("sys_admin")
def mentor_link_remove():
    instructor_id = parse_int(request.form.get("instructor_id"))
    student_id = parse_int(request.form.get("student_id"))
    with g.db:
        g.db.execute("DELETE FROM mentor_links WHERE instructor_id=? AND student_id=?", (instructor_id, student_id))
        db.log_action(g.db, g.user, "删除指导关系", "mentor_link", f"{instructor_id}:{student_id}", ip=request.remote_addr or "")
    flash("指导关系已移除。", "success")
    return redirect(url_for("accounts"))


@app.get("/admin/config")
@roles_required("sys_admin", "safety_officer")
def admin_config():
    rows = g.db.execute(
        "SELECT * FROM parameters ORDER BY CASE layer WHEN '专门判定层' THEN 0 ELSE 1 END, owner, key"
    ).fetchall()
    editable_owner = "safety_officer" if g.user["role"] == "safety_officer" else "sys_admin"
    return render_template(
        "config.html",
        params=rows,
        risk_version=db.meta(g.db, "risk_version", "1"),
        editable_owner=editable_owner,
    )


@app.post("/admin/config")
@roles_required("sys_admin", "safety_officer")
def admin_config_save():
    owner = "safety_officer" if g.user["role"] == "safety_officer" else "sys_admin"
    rows = g.db.execute("SELECT * FROM parameters").fetchall()
    current = {row["key"]: row for row in rows}
    updates: dict[str, str] = {}
    errors: list[str] = []
    for row in rows:
        if row["owner"] != owner:
            continue
        field = f"param_{row['key']}"
        if field not in request.form:
            continue
        value = request.form.get(field, "").strip()
        if not value:
            errors.append(f"{row['label']} 不能为空")
            continue
        if re.fullmatch(r"-?\d+", row["value"]) and not re.fullmatch(r"-?\d+", value):
            errors.append(f"{row['label']} 必须为整数")
            continue
        if row["key"] in {"risk_low_max", "risk_medium_max", "risk_high_min"} and not 0 <= int(value) <= 100:
            errors.append("风险阈值必须在 0–100 之间")
            continue
        if row["key"] == "risk_dimensions":
            allowed_dims = {"participant_count", "hazardous_materials", "night_time", "high_risk_equipment", "cross_lab"}
            dims = {item.strip() for item in value.split(",") if item.strip()}
            if not dims or not dims <= allowed_dims:
                errors.append("敏感预约维度只能从枚举中选择")
                continue
        if row["key"] == "non_loopback_secure_policy" and value not in {"refuse_start", "warn"}:
            errors.append("非环回安全策略只能是 refuse_start 或 warn")
            continue
        if value != row["value"]:
            updates[row["key"]] = value
    if not errors:
        risk_low = updates.get("risk_low_max", current["risk_low_max"]["value"])
        risk_medium = updates.get("risk_medium_max", current["risk_medium_max"]["value"])
        risk_high = updates.get("risk_high_min", current["risk_high_min"]["value"])
        if not (int(risk_low) < int(risk_medium) < int(risk_high)):
            errors.append("风险阈值必须单调递增：低风险上限 < 中风险上限 < 高风险下限")
    if errors:
        flash("参数未保存：" + "；".join(errors), "danger")
        return redirect(url_for("admin_config"))
    if updates:
        with g.db:
            for key, value in updates.items():
                g.db.execute("UPDATE parameters SET value=? WHERE key=?", (value, key))
            risk_changed = any(key.startswith("risk_") or key.startswith("sensitive_") for key in updates)
            if risk_changed:
                version = parse_int(db.meta(g.db, "risk_version", "1"), 1) + 1
                db.meta_set(g.db, "risk_version", str(version))
            db.log_action(g.db, g.user, "修改参数", "parameters", ",".join(updates.keys()), detail="；".join(f"{key}={value}" for key, value in updates.items()), ip=request.remote_addr or "")
        flash(f"已保存 {len(updates)} 项参数。" + ("风险规则版本已递增。" if risk_changed else ""), "success")
    else:
        flash("没有参数发生变化。", "info")
    return redirect(url_for("admin_config"))


def backup_list():
    if not BACKUP_DIR.exists():
        return []
    files = sorted(BACKUP_DIR.glob("backup-*.zip"), key=lambda p: p.name, reverse=True)
    return [{"name": p.name, "size": p.stat().st_size, "mtime": datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")} for p in files]


@app.get("/admin/tools")
@roles_required("sys_admin")
def admin_tools():
    import_result = session.pop("import_result", None)
    return render_template(
        "admin_tools.html",
        backups=backup_list(),
        import_result=import_result,
    )


@app.get("/admin/tools/template/<kind>.csv")
@roles_required("sys_admin")
def admin_import_template(kind: str):
    if kind == "labs":
        headers = ["name", "building", "room", "capacity", "required_training", "status", "note"]
        sample = [["物理实验室 D", "理科楼", "305", "35", "lab_safety", "开放", "示例行，可删除"]]
        return csv_response(headers, sample, "labs-import-template.csv")
    if kind == "devices":
        headers = ["code", "name", "lab", "category", "risk_score", "required_training", "status", "note"]
        sample = [["EQ-101", "数字频率计", "物理实验室 A", "电子仪器", "20", "electrical", "正常可用", "示例行，可删除"]]
        return csv_response(headers, sample, "devices-import-template.csv")
    abort(404)


@app.get("/admin/tools/template/<kind>.xlsx")
@roles_required("sys_admin")
def admin_import_template_xlsx(kind: str):
    try:
        from openpyxl import Workbook
    except ImportError:
        flash("未安装 openpyxl，无法生成 XLSX 模板。", "danger")
        return redirect(url_for("admin_tools"))
    if kind == "labs":
        headers = ["name", "building", "room", "capacity", "required_training", "status", "note"]
        sample = ["物理实验室 D", "理科楼", "305", 35, "lab_safety", "开放", "示例行，可删除"]
        filename = "labs-import-template.xlsx"
    elif kind == "devices":
        headers = ["code", "name", "lab", "category", "risk_score", "required_training", "status", "note"]
        sample = ["EQ-101", "数字频率计", "物理实验室 A", "电子仪器", 20, "electrical", "正常可用", "示例行，可删除"]
        filename = "devices-import-template.xlsx"
    else:
        abort(404)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "import"
    sheet.append(headers)
    sheet.append(sample)
    output = io.BytesIO()
    workbook.save(output)
    response = Response(output.getvalue(), mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def import_cell_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else str(value)
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    return str(value).strip()


def read_csv_rows():
    file = request.files.get("file")
    if not file or not file.filename:
        return None, "请选择 CSV 或 XLSX 文件"
    suffix = Path(file.filename).suffix.lower()
    if suffix not in {".csv", ".xlsx"}:
        return None, "只支持 CSV 或 XLSX 文件"
    data = file.read()
    limit = db.param_int(g.db, "import_max_mb", 10) * 1024 * 1024
    if len(data) > limit:
        return None, f"文件超过 {limit // (1024 * 1024)} MB 限制"
    if suffix == ".xlsx":
        try:
            from openpyxl import load_workbook
        except ImportError:
            return None, "未安装 openpyxl，无法导入 XLSX；请改用 CSV 或安装 requirements.txt"
        try:
            workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
            sheet = workbook.active
            iterator = sheet.iter_rows(values_only=True)
            headers_row = next(iterator, None)
            if not headers_row:
                workbook.close()
                return None, "文件没有表头"
            headers = [import_cell_text(value).strip() for value in headers_row]
            rows = []
            for values in iterator:
                if values is None or all(value is None for value in values):
                    continue
                row = {}
                for index, header in enumerate(headers):
                    if not header:
                        continue
                    row[header] = import_cell_text(values[index] if index < len(values) else None)
                rows.append(row)
            workbook.close()
        except Exception as exc:
            return None, f"XLSX 解析失败：{exc}"
        if not rows:
            return None, "文件没有数据行"
        if len(rows) > db.param_int(g.db, "import_max_rows", 5000):
            return None, "数据行数超过上限"
        return rows, ""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = data.decode("gb18030")
        except UnicodeDecodeError:
            return None, "文件编码无法识别，请使用 UTF-8 CSV"
    try:
        reader = csv.DictReader(io.StringIO(text))
        rows = list(reader)
    except csv.Error as exc:
        return None, f"CSV 解析失败：{exc}"
    if not rows:
        return None, "文件没有数据行"
    if len(rows) > db.param_int(g.db, "import_max_rows", 5000):
        return None, "数据行数超过上限"
    return rows, ""


@app.post("/admin/import/labs")
@roles_required("sys_admin")
def admin_import_labs():
    rows, error = read_csv_rows()
    if error:
        flash(error, "danger")
        return redirect(url_for("admin_tools"))
    existing = {row["name"] for row in g.db.execute("SELECT name FROM labs").fetchall()}
    training = {row["code"]: row["id"] for row in g.db.execute("SELECT code,id FROM training_types").fetchall()}
    seen: set[str] = set()
    errors: list[str] = []
    valid: list[tuple] = []
    for index, row in enumerate(rows, start=2):
        name = (row.get("name") or "").strip()
        required_training = (row.get("required_training") or "").strip()
        status = (row.get("status") or "开放").strip()
        capacity = parse_int(row.get("capacity"), 0)
        if not name:
            errors.append(f"第 {index} 行：实验室名称必填")
            continue
        if name in existing or name in seen:
            errors.append(f"第 {index} 行：实验室名称重复 {name}")
            continue
        if required_training and required_training not in training:
            errors.append(f"第 {index} 行：未知培训类型编码 {required_training}")
            continue
        if status not in {"开放", "停用"}:
            errors.append(f"第 {index} 行：状态只能为开放或停用")
            continue
        seen.add(name)
        valid.append((name, (row.get("building") or "").strip(), (row.get("room") or "").strip(), capacity or 0, training.get(required_training), status, (row.get("note") or "").strip()))
    task_code = f"IMP-{current_dt().strftime('%Y%m%d%H%M%S')}-{secrets.token_hex(2).upper()}"
    with g.db:
        for item in valid:
            g.db.execute("INSERT INTO labs(name,building,room,capacity,required_training_id,status,note) VALUES(?,?,?,?,?,?,?)", item)
        db.log_action(g.db, g.user, "导入实验室", "import", task_code, detail=f"成功 {len(valid)} 行，错误 {len(errors)} 行", ip=request.remote_addr or "")
    session["import_result"] = {"kind": "labs", "task_code": task_code, "total": len(rows), "success": len(valid), "errors": errors[:100]}
    return redirect(url_for("admin_tools"))


@app.post("/admin/import/devices")
@roles_required("sys_admin")
def admin_import_devices():
    rows, error = read_csv_rows()
    if error:
        flash(error, "danger")
        return redirect(url_for("admin_tools"))
    existing = {row["code"] for row in g.db.execute("SELECT code FROM devices").fetchall()}
    labs = {row["name"]: row["id"] for row in g.db.execute("SELECT id,name FROM labs").fetchall()}
    training = {row["code"]: row["id"] for row in g.db.execute("SELECT code,id FROM training_types").fetchall()}
    seen: set[str] = set()
    errors: list[str] = []
    valid: list[tuple] = []
    for index, row in enumerate(rows, start=2):
        code = (row.get("code") or "").strip()
        name = (row.get("name") or "").strip()
        lab_name = (row.get("lab") or "").strip()
        required_training = (row.get("required_training") or "").strip()
        status = (row.get("status") or "正常可用").strip()
        risk_score = parse_int(row.get("risk_score"), 0)
        if not code or not name or not lab_name:
            errors.append(f"第 {index} 行：设备编号、名称和实验室必填")
            continue
        if code in existing or code in seen:
            errors.append(f"第 {index} 行：设备编号重复 {code}")
            continue
        if lab_name not in labs:
            errors.append(f"第 {index} 行：实验室不存在 {lab_name}")
            continue
        if required_training and required_training not in training:
            errors.append(f"第 {index} 行：未知培训类型编码 {required_training}")
            continue
        if status not in DEVICE_STATES:
            errors.append(f"第 {index} 行：设备状态非法 {status}")
            continue
        if risk_score is None or not 0 <= risk_score <= 100:
            errors.append(f"第 {index} 行：风险评分必须在 0–100 之间")
            continue
        seen.add(code)
        valid.append((code, name, labs[lab_name], (row.get("category") or "").strip(), risk_score, db.risk_level_for_score(g.db, risk_score), status, training.get(required_training), (row.get("note") or "").strip(), db.iso()))
    task_code = f"IMP-{current_dt().strftime('%Y%m%d%H%M%S')}-{secrets.token_hex(2).upper()}"
    with g.db:
        for item in valid:
            g.db.execute("INSERT INTO devices(code,name,lab_id,category,risk_score,risk_level,status,required_training_id,note,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)", item)
        db.log_action(g.db, g.user, "导入设备", "import", task_code, detail=f"成功 {len(valid)} 行，错误 {len(errors)} 行", ip=request.remote_addr or "")
    session["import_result"] = {"kind": "devices", "task_code": task_code, "total": len(rows), "success": len(valid), "errors": errors[:100]}
    return redirect(url_for("admin_tools"))


@app.post("/admin/demo/reset")
@roles_required("sys_admin")
def admin_demo_reset():
    db.reset_demo_conn(g.db)
    g.db.commit()
    session.clear()
    flash("演示数据已重置，请使用演示账号登录。", "success")
    return redirect(url_for("login"))


@app.post("/admin/backups/create")
@roles_required("sys_admin")
def backup_create():
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = current_dt().strftime("%Y%m%d-%H%M%S")
    target = BACKUP_DIR / f"backup-{stamp}.zip"
    n = 1
    while target.exists():
        target = BACKUP_DIR / f"backup-{stamp}-{n}.zip"
        n += 1
    temp_db = BACKUP_DIR / f".backup-{stamp}.db"
    source_conn = sqlite3.connect(DB_PATH, timeout=10)
    dest_conn = sqlite3.connect(temp_db)
    try:
        source_conn.backup(dest_conn)
        dest_conn.commit()
    finally:
        dest_conn.close()
        source_conn.close()
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.write(temp_db, "app.db")
        if (DATA_DIR / "uploads").exists():
            for file in sorted((DATA_DIR / "uploads").glob("*")):
                if file.is_file():
                    archive.write(file, f"uploads/{file.name}")
    temp_db.unlink(missing_ok=True)
    retention = db.param_int(g.db, "backup_retention_count", 7)
    backups = sorted(BACKUP_DIR.glob("backup-*.zip"), key=lambda p: p.name, reverse=True)
    for old in backups[retention:]:
        old.unlink(missing_ok=True)
    with g.db:
        db.log_action(g.db, g.user, "创建本地备份", "backup", target.name, ip=request.remote_addr or "")
    flash(f"备份 {target.name} 已创建。", "success")
    return redirect(url_for("admin_tools"))


@app.get("/admin/backups/download/<path:name>")
@roles_required("sys_admin")
def backup_download(name: str):
    safe = Path(name).name
    if safe != name or not re.fullmatch(r"backup-[0-9]{8}-[0-9]{6}(?:-[0-9]+)?\.zip", safe):
        abort(404)
    path = BACKUP_DIR / safe
    if not path.exists():
        abort(404)
    return send_file(path, as_attachment=True, download_name=safe)


@app.post("/admin/backups/restore/<path:name>")
@roles_required("sys_admin")
def backup_restore(name: str):
    safe = Path(name).name
    if safe != name or not re.fullmatch(r"backup-[0-9]{8}-[0-9]{6}(?:-[0-9]+)?\.zip", safe):
        abort(404)
    path = BACKUP_DIR / safe
    if not path.exists():
        abort(404)
    if not request.form.get("confirm"):
        flash("恢复备份必须勾选确认。", "danger")
        return redirect(url_for("admin_tools"))
    workdir = Path(tempfile.mkdtemp(prefix="lab-restore-"))
    try:
        with zipfile.ZipFile(path, "r") as archive:
            members = set(archive.namelist())
            if "app.db" not in members:
                flash("备份包缺少 app.db，无法恢复。", "danger")
                return redirect(url_for("admin_tools"))
            db_bytes = archive.read("app.db")
            restored_db = workdir / "app.db"
            restored_db.write_bytes(db_bytes)
            uploads_target = workdir / "uploads"
            uploads_target.mkdir(parents=True, exist_ok=True)
            for member in members:
                if not re.fullmatch(r"uploads/[0-9a-f]{32}\.[A-Za-z0-9]+", member):
                    continue
                target = workdir / member
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive.read(member))
        check_conn = sqlite3.connect(restored_db)
        try:
            result = check_conn.execute("PRAGMA integrity_check").fetchone()
        finally:
            check_conn.close()
        if not result or result[0] != "ok":
            flash("备份数据库完整性校验失败，未执行恢复。", "danger")
            return redirect(url_for("admin_tools"))
        old_conn = g.pop("db", None)
        if old_conn is not None:
            old_conn.close()
        for suffix in ("", "-journal", "-wal", "-shm"):
            Path(str(DB_PATH) + suffix).unlink(missing_ok=True)
        shutil.copy2(restored_db, DB_PATH)
        live_uploads = DATA_DIR / "uploads"
        if live_uploads.exists():
            shutil.rmtree(live_uploads)
        shutil.move(str(uploads_target), str(live_uploads))
        try:
            audit_conn = sqlite3.connect(DB_PATH)
            audit_conn.row_factory = sqlite3.Row
            actor_row = audit_conn.execute("SELECT * FROM users WHERE username=?", (g.user["username"],)).fetchone() if g.get("user") else None
            if actor_row:
                db.log_action(audit_conn, actor_row, "恢复本地备份", "backup", safe, ip=request.remote_addr or "")
                audit_conn.commit()
            audit_conn.close()
        except Exception:
            pass
        session.clear()
        flash("本地备份已恢复，请重新登录。", "success")
        return redirect(url_for("login"))
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


@app.get("/case")
def case_page():
    studio_url = os.environ.get("STUDIO_URL", "http://127.0.0.1:5000").rstrip("/")
    plan_id = os.environ.get("CASE_PLAN_ID", "pe4cbe1b5104e4aa4b5d7f2961e72c74e")
    run_id = os.environ.get("CASE_RUN_ID", "f89a2cc104aa5845bd1483f930527036")
    counts = {
        "users": g.db.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"],
        "labs": g.db.execute("SELECT COUNT(*) AS n FROM labs").fetchone()["n"],
        "devices": g.db.execute("SELECT COUNT(*) AS n FROM devices").fetchone()["n"],
        "reservations": g.db.execute("SELECT COUNT(*) AS n FROM reservations").fetchone()["n"],
        "audit": g.db.execute("SELECT COUNT(*) AS n FROM audit_logs").fetchone()["n"],
    }
    case = {
        "plan_id": plan_id,
        "run_id": run_id,
        "studio_url": studio_url,
        "result_url": f"{studio_url}/result/{plan_id}",
        "requirements_url": f"{studio_url}/requirements",
        "decisions": [
            ("R1", "设备状态迁移表", "冻结六态迁移守卫与复核前置；安全停用、故障停用、已报废不得直接投入使用；已报废为终态。"),
            ("R2", "导入策略", "唯一选定“有效行写入 + 错误行报告”，取消整文件拒绝备选。"),
            ("R3", "provided 数据冲突", "唯一选定整体拒绝 refuse_all，不保留部分重置分支。"),
            ("R4", "取消与终止", "统一按 FR-084：已通过未开始仅申请人可普通取消；使用中仅实验室管理员/安全员可带原因终止；指导教师不得普通取消或终止。"),
            ("R5", "CSRF 失败留痕", "CSRF 校验失败计入失败尝试 best-effort 留痕。"),
            ("R6", "维修复核触发", "维修执行人提交维修结果后进入待复核，安全员/授权管理员复核，复核通过才恢复设备。"),
            ("R7", "风险规则骨架", "评分 0–100，低 0–39、中 40–69、高 70–100；敏感维度与默认骨架初值固化。"),
            ("R8", "会话与部署安全默认值", "空闲 30 分钟、绝对 480 分钟；非环回且 Secure 未启用时拒绝启动。"),
            ("R9", "完整默认参数表", "附件、CSV、巡检、清理、提醒、预约、培训、备份等默认参数一次冻结。"),
        ],
    }
    return render_template("case.html", case=case, counts=counts, demo_accounts=DEMO_ACCOUNTS)


def enforce_startup_cookie_policy(host: str) -> None:
    if host in {"127.0.0.1", "localhost", "::1"} or app.config.get("SESSION_COOKIE_SECURE"):
        return
    conn = db.connect()
    try:
        policy = db.param(conn, "non_loopback_secure_policy", "refuse_start")
    finally:
        conn.close()
    message = "非环回监听且会话 Cookie 未启用 Secure：按配置拒绝启动（non_loopback_secure_policy=refuse_start）。"
    if policy == "refuse_start":
        raise SystemExit(message)
    app.logger.warning("%s（配置为仅告警）", message)


if __name__ == "__main__":
    host = os.environ.get("LAB_HOST", "127.0.0.1")
    enforce_startup_cookie_policy(host)
    app.run(
        host=host,
        port=int(os.environ.get("LAB_PORT", "5001")),
        debug=False,
    )
