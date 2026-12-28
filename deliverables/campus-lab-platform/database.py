"""SQLite schema, demo data, and small shared data-access helpers."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import secrets
import shutil
import sqlite3
import zipfile
from contextlib import contextmanager
from datetime import datetime, time, timedelta
from pathlib import Path

from flask import g
from werkzeug.security import generate_password_hash


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("LAB_APP_DATA_DIR", str(BASE_DIR / "data")))
UPLOAD_DIR = DATA_DIR / "uploads"
BACKUP_DIR = DATA_DIR / "backups"
DB_PATH = DATA_DIR / "app.db"
SECRET_PATH = DATA_DIR / "secret.key"

ROLES = {
    "student": "学生",
    "instructor": "指导教师",
    "lab_admin": "实验室管理员",
    "safety_officer": "安全员",
    "sys_admin": "系统管理员",
}
ROLE_ORDER = ["student", "instructor", "lab_admin", "safety_officer", "sys_admin"]

RESERVATION_STATES = [
    "待审批",
    "待安全复核",
    "已通过/待使用",
    "已驳回",
    "已取消",
    "使用中",
    "已完成",
    "爽约/过期",
    "安全终止",
]
OCCUPYING_STATES = ("待安全复核", "已通过/待使用", "使用中")
FINAL_STATES = ("已驳回", "已取消", "已完成", "爽约/过期", "安全终止")
DEVICE_STATES = ["正常可用", "使用中", "维修中", "故障停用", "安全停用", "已报废"]
WORK_ORDER_STATES = ["待处理", "处理中", "待复核", "已完成", "已关闭"]
INCIDENT_STATUSES = ["已上报", "调查中", "整改中", "已关闭"]

RISK_ORDER = {"低": 1, "中": 2, "高": 3}

# key, 展示名, 默认值, 判定层, owner role, 说明
PARAM_DEFS = [
    ("session_idle_minutes", "会话空闲超时（分钟）", "30", "专门判定层", "sys_admin", "超过该时长无操作会话失效"),
    ("session_absolute_minutes", "会话绝对超时（分钟）", "480", "专门判定层", "sys_admin", "登录后的最长会话时长"),
    ("session_invalid_code", "会话失效错误码", "AUTH_SESSION_EXPIRED", "专门判定层", "sys_admin", "会话到期返回的应用错误码"),
    ("cookie_secure_required_non_loopback", "非环回绑定强制 Secure", "true", "专门判定层", "sys_admin", "非环回监听时 Cookie 必须启用 Secure"),
    ("non_loopback_secure_policy", "非环回且 Secure 未启用处置", "refuse_start", "专门判定层", "sys_admin", "拒绝启动或告警，本案例选拒绝启动"),
    ("login_max_failures", "连续登录失败阈值", "5", "专门判定层", "sys_admin", "窗内失败次数达到阈值后锁定"),
    ("login_failure_window_minutes", "登录失败统计窗口（分钟）", "15", "专门判定层", "sys_admin", "统计连续失败的滑动窗口"),
    ("login_lock_minutes", "账号锁定时间（分钟）", "15", "专门判定层", "sys_admin", "锁定期间禁止登录"),
    ("attachment_allowed_extensions", "附件白名单扩展名", "pdf,png,jpg,jpeg,docx,xlsx", "专门判定层", "sys_admin", "逗号分隔的允许扩展名"),
    ("attachment_max_mb", "单个附件大小上限（MB）", "10", "专门判定层", "sys_admin", "上传文件大小上限"),
    ("csv_encoding", "CSV 导出编码", "utf-8-sig", "专门判定层", "sys_admin", "默认带 BOM 的 UTF-8"),
    ("csv_line_separator", "CSV 行分隔符", "CRLF", "专门判定层", "sys_admin", "RFC 4180 行结束符"),
    ("csv_quote_rules", "CSV 引号规则", "RFC4180", "专门判定层", "sys_admin", "引号与内嵌换行的转义规则"),
    ("csv_formula_prefix", "CSV 公式中和前缀", "'", "专门判定层", "sys_admin", "危险首字符前加固定单引号"),
    ("cleanup_retry_state", "清理重试计数状态", "per_object_max_3", "专门判定层", "sys_admin", "按对象记录尝试次数与结果"),
    ("risk_low_max", "低风险评分上限", "39", "专门判定层", "safety_officer", "风险评分不超过此值为低风险"),
    ("risk_medium_max", "中风险评分上限", "69", "专门判定层", "safety_officer", "风险评分不超过此值为中风险"),
    ("risk_high_min", "高风险评分下限", "70", "专门判定层", "safety_officer", "风险评分不低于此值为高风险"),
    ("risk_dimensions", "敏感预约维度", "participant_count,hazardous_materials,night_time,high_risk_equipment,cross_lab", "专门判定层", "safety_officer", "安全员可配置的敏感预约判定维度"),
    ("sensitive_participant_threshold", "敏感预约人数阈值", "20", "专门判定层", "safety_officer", "参与人数达到该值进入强制复核"),
    ("sensitive_night_start", "夜间时段开始", "22:00", "专门判定层", "safety_officer", "夜间敏感时段起点"),
    ("sensitive_night_end", "夜间时段结束", "06:00", "专门判定层", "safety_officer", "夜间敏感时段终点"),
    ("notification_idempotency_key", "通知幂等键构成", "rule_or_reminder_point+object_type+object_id+event_type+rule_version", "专门判定层", "sys_admin", "首次通知的唯一键构成"),
    ("audit_write_failure", "审计写入失败降级", "process_log_keep_original_code", "专门判定层", "sys_admin", "降级写进程日志且保留原始错误码"),
    ("evidence_attachment_priority", "证据类附件优先级", "always_retain", "专门判定层", "sys_admin", "证据类附件永久保留"),
    ("reminder_resend_count", "提醒重发次数", "2", "通用层", "sys_admin", "同一提醒可重发的次数"),
    ("reminder_resend_interval_hours", "提醒重发间隔（小时）", "24", "通用层", "sys_admin", "两次重发之间的最小间隔"),
    ("reminder_lead_hours", "提醒提前时间（小时）", "24,1", "通用层", "sys_admin", "到期前提醒时点"),
    ("audit_retention_days", "审计保留天数", "730", "通用层", "sys_admin", "审计记录保留期限"),
    ("audit_archive_after_days", "审计归档阈值（天）", "180", "通用层", "sys_admin", "超过该时间可进入归档表"),
    ("backup_retention_count", "备份保留份数", "7", "通用层", "sys_admin", "本地备份最多保留份数"),
    ("import_formats", "导入文件格式", "csv,xlsx", "通用层", "sys_admin", "允许导入的文件格式"),
    ("import_max_mb", "导入文件大小上限（MB）", "10", "通用层", "sys_admin", "导入文件大小上限"),
    ("import_max_rows", "导入最大行数", "5000", "通用层", "sys_admin", "一次导入的最大数据行数"),
    ("failure_trace_rate_limit_per_minute", "失败留痕限流阈值（每分钟）", "100", "通用层", "sys_admin", "超过时按计数聚合"),
    ("failure_trace_aggregation_window_minutes", "失败留痕聚合窗口（分钟）", "1", "通用层", "sys_admin", "聚合证据的时间窗口"),
    ("default_display_timezone", "默认展示时区", "Asia/Shanghai", "通用层", "sys_admin", "界面展示使用的时间区"),
    ("evidence_archive_retention_days", "证据附件归档保留天数", "3650", "通用层", "sys_admin", "证据类附件归档保留期限"),
    ("evidence_storage_quota_gb", "证据存储配额（GB）", "10", "通用层", "sys_admin", "证据附件存储配额"),
    ("orphan_upload_age_hours", "孤儿上传判定小时数", "24", "通用层", "sys_admin", "上传超过该时长且无引用才可清理"),
    ("orphan_cleanup_at", "孤儿清理时点", "03:00", "通用层", "sys_admin", "每日清理的开始时间"),
    ("orphan_cleanup_interval_hours", "孤儿清理间隔（小时）", "24", "通用层", "sys_admin", "清理任务执行间隔"),
    ("cleanup_retry_interval_minutes", "清理重试间隔（分钟）", "10", "通用层", "sys_admin", "失败清理再次尝试的间隔"),
    ("cleanup_max_attempts", "清理最大尝试次数", "3", "通用层", "sys_admin", "超过后不再自动重试"),
    ("cleanup_task_retry_minutes", "清理任务失败重试间隔（分钟）", "30", "通用层", "sys_admin", "整个清理任务失败后的重试间隔"),
    ("reservation_advance_days", "预约提前天数", "30", "通用层", "sys_admin", "最多可提前多少天预约"),
    ("reservation_max_duration_hours", "单次预约最长时长（小时）", "8", "通用层", "sys_admin", "单次预约不得超过该时长"),
    ("cancellation_before_start", "开始前取消规则", "applicant_only", "通用层", "sys_admin", "开始前仅申请人可普通取消"),
    ("checkin_early_minutes", "签到提前分钟数", "15", "通用层", "sys_admin", "开始前可提前签到的时间"),
    ("checkin_late_minutes", "签到迟到分钟数", "30", "通用层", "sys_admin", "开始后可签到的宽限时间"),
    ("late_threshold_minutes", "迟到阈值（分钟）", "30", "通用层", "sys_admin", "超过后判定迟到"),
    ("no_show_after_minutes", "爽约判定分钟数", "30", "通用层", "sys_admin", "开始后超过该时间未签到视为爽约"),
    ("inspection_cycle_days", "巡检周期（天）", "7", "通用层", "sys_admin", "巡检计划默认周期"),
    ("training_validity_days", "培训资格默认有效期（天）", "365", "通用层", "sys_admin", "登记培训时默认有效期"),
]


SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY,
  username TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  role TEXT NOT NULL,
  password_hash TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 1,
  lab_scope TEXT NOT NULL DEFAULT '',
  failed_attempts INTEGER NOT NULL DEFAULT 0,
  last_failed_at TEXT,
  locked_until TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS labs(
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  building TEXT NOT NULL DEFAULT '',
  room TEXT NOT NULL DEFAULT '',
  capacity INTEGER NOT NULL DEFAULT 0,
  required_training_id INTEGER,
  status TEXT NOT NULL DEFAULT '开放',
  note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS devices(
  id INTEGER PRIMARY KEY,
  code TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  lab_id INTEGER NOT NULL,
  category TEXT NOT NULL DEFAULT '',
  risk_score INTEGER NOT NULL DEFAULT 0,
  risk_level TEXT NOT NULL DEFAULT '低',
  status TEXT NOT NULL DEFAULT '正常可用',
  required_training_id INTEGER,
  note TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS training_types(
  id INTEGER PRIMARY KEY,
  code TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS training_records(
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL,
  training_type_id INTEGER NOT NULL,
  valid_from TEXT NOT NULL,
  valid_until TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT '有效',
  note TEXT NOT NULL DEFAULT '',
  created_by INTEGER,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reservations(
  id INTEGER PRIMARY KEY,
  code TEXT NOT NULL UNIQUE,
  user_id INTEGER NOT NULL,
  lab_id INTEGER NOT NULL,
  device_id INTEGER,
  start_at TEXT NOT NULL,
  end_at TEXT NOT NULL,
  purpose TEXT NOT NULL DEFAULT '',
  participants INTEGER NOT NULL DEFAULT 1,
  hazardous INTEGER NOT NULL DEFAULT 0,
  state TEXT NOT NULL DEFAULT '待审批',
  mandatory_review INTEGER NOT NULL DEFAULT 0,
  risk_version INTEGER NOT NULL DEFAULT 1,
  qualification_snapshot TEXT NOT NULL DEFAULT '',
  affected INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  reviewed_by INTEGER,
  reviewed_at TEXT,
  review_note TEXT NOT NULL DEFAULT '',
  safety_by INTEGER,
  safety_at TEXT,
  safety_note TEXT NOT NULL DEFAULT '',
  checkin_at TEXT,
  checkout_at TEXT,
  return_condition TEXT NOT NULL DEFAULT '',
  cancelled_by INTEGER,
  cancelled_at TEXT,
  cancel_reason TEXT NOT NULL DEFAULT '',
  terminated_by INTEGER,
  terminated_at TEXT,
  terminate_reason TEXT NOT NULL DEFAULT '',
  source TEXT NOT NULL DEFAULT 'generated',
  batch TEXT NOT NULL DEFAULT 'DEMO-001'
);
CREATE TABLE IF NOT EXISTS inspection_tasks(
  id INTEGER PRIMARY KEY,
  lab_id INTEGER NOT NULL,
  device_id INTEGER,
  due_at TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT '待执行',
  note TEXT NOT NULL DEFAULT '',
  completed_by INTEGER,
  completed_at TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS work_orders(
  id INTEGER PRIMARY KEY,
  code TEXT NOT NULL UNIQUE,
  device_id INTEGER NOT NULL,
  source_type TEXT NOT NULL DEFAULT '故障报修',
  source_id INTEGER,
  description TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT '待处理',
  created_by INTEGER,
  created_at TEXT NOT NULL,
  assigned_to INTEGER,
  started_at TEXT,
  repair_result TEXT NOT NULL DEFAULT '',
  submitted_by INTEGER,
  submitted_at TEXT,
  reviewed_by INTEGER,
  reviewed_at TEXT,
  review_note TEXT NOT NULL DEFAULT '',
  closed_by INTEGER,
  closed_at TEXT,
  close_reason TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS incidents(
  id INTEGER PRIMARY KEY,
  code TEXT NOT NULL UNIQUE,
  lab_id INTEGER NOT NULL,
  device_id INTEGER,
  reporter_id INTEGER NOT NULL,
  severity TEXT NOT NULL DEFAULT '中',
  description TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT '已上报',
  assignee_id INTEGER,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  investigation TEXT NOT NULL DEFAULT '',
  corrective_action TEXT NOT NULL DEFAULT '',
  close_note TEXT NOT NULL DEFAULT '',
  closed_at TEXT
);
CREATE TABLE IF NOT EXISTS notifications(
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL,
  title TEXT NOT NULL,
  body TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL DEFAULT 'info',
  link TEXT NOT NULL DEFAULT '',
  is_read INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_logs(
  id INTEGER PRIMARY KEY,
  created_at TEXT NOT NULL,
  actor_id INTEGER,
  actor_name TEXT NOT NULL DEFAULT '系统',
  actor_role TEXT NOT NULL DEFAULT '',
  action TEXT NOT NULL,
  object_type TEXT NOT NULL DEFAULT '',
  object_id TEXT NOT NULL DEFAULT '',
  result TEXT NOT NULL DEFAULT '成功',
  reason TEXT NOT NULL DEFAULT '',
  detail TEXT NOT NULL DEFAULT '',
  ip TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS attachments(
  id INTEGER PRIMARY KEY,
  original_name TEXT NOT NULL,
  stored_name TEXT NOT NULL,
  checksum TEXT NOT NULL,
  size INTEGER NOT NULL DEFAULT 0,
  object_type TEXT NOT NULL DEFAULT '',
  object_id TEXT NOT NULL DEFAULT '',
  uploader_id INTEGER,
  evidence INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS mentor_links(
  instructor_id INTEGER NOT NULL,
  student_id INTEGER NOT NULL,
  PRIMARY KEY (instructor_id, student_id)
);
CREATE TABLE IF NOT EXISTS parameters(
  key TEXT PRIMARY KEY,
  label TEXT NOT NULL,
  value TEXT NOT NULL,
  layer TEXT NOT NULL,
  owner TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS meta(
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
"""


def now() -> datetime:
    return datetime.now().replace(microsecond=0)


def iso(value: datetime | None = None) -> str:
    return (value or now()).strftime("%Y-%m-%d %H:%M:%S")


def parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    text = str(value).strip().replace("T", " ")
    if len(text) == 10:
        text += " 00:00:00"
    if len(text) == 16:
        text += ":00"
    try:
        return datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def fmt_dt(value: str | None, short: bool = False) -> str:
    dt = parse_dt(value)
    if not dt:
        return "—"
    return dt.strftime("%m-%d %H:%M" if short else "%Y-%m-%d %H:%M")


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = connect()
    return g.db


def close_db(_exc=None) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()


@contextmanager
def transaction(conn: sqlite3.Connection):
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def read_secret() -> str:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not SECRET_PATH.exists():
        SECRET_PATH.write_text(secrets.token_urlsafe(48), encoding="utf-8")
    return SECRET_PATH.read_text(encoding="utf-8").strip()


def _seed_parameters(conn: sqlite3.Connection) -> None:
    for key, label, value, layer, owner, description in PARAM_DEFS:
        conn.execute(
            "INSERT OR IGNORE INTO parameters(key,label,value,layer,owner,description) VALUES(?,?,?,?,?,?)",
            (key, label, value, layer, owner, description),
        )


def ensure_runtime_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)


def init_db() -> None:
    ensure_runtime_dirs()
    conn = connect()
    try:
        conn.executescript(SCHEMA)
        _seed_parameters(conn)
        if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
            seed_demo(conn)
        conn.commit()
    finally:
        conn.close()


def _drop_tables(conn: sqlite3.Connection) -> None:
    tables = [
        "mentor_links", "notifications", "attachments", "audit_logs", "incidents",
        "work_orders", "inspection_tasks", "reservations", "training_records",
        "training_types", "devices", "labs", "users", "parameters", "meta",
    ]
    for table in tables:
        conn.execute(f"DROP TABLE IF EXISTS {table}")


def reset_demo_conn(conn: sqlite3.Connection) -> None:
    _drop_tables(conn)
    conn.executescript(SCHEMA)
    _seed_parameters(conn)
    seed_demo(conn)


def seed_demo(conn: sqlite3.Connection) -> None:
    """Create the curated defense demo dataset. IDs are fixed for readability."""
    t = now()
    password_hash = generate_password_hash("Demo@123")
    base_time = iso(t)
    users = [
        (1, "student1", "张同学", "student", "", ""),
        (2, "student2", "李同学", "student", "", ""),
        (3, "teacher1", "王老师", "instructor", "", ""),
        (4, "labadmin1", "赵管理员", "lab_admin", "1,2,3", ""),
        (5, "safety1", "钱安全员", "safety_officer", "", ""),
        (6, "admin1", "孙管理员", "sys_admin", "", ""),
    ]
    for uid, username, name, role, scope, _ in users:
        conn.execute(
            "INSERT INTO users(id,username,name,role,password_hash,active,lab_scope,created_at) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (uid, username, name, role, password_hash, 1, scope, base_time),
        )
    conn.executemany(
        "INSERT INTO mentor_links(instructor_id,student_id) VALUES(?,?)",
        [(3, 1), (3, 2)],
    )
    conn.executemany(
        "INSERT INTO training_types(id,code,name,description) VALUES(?,?,?,?)",
        [
            (1, "lab_safety", "实验室通用安全", "实验室基础安全、应急与管理制度"),
            (2, "electrical", "电气与设备操作安全", "用电、仪器设备与机械加工安全"),
            (3, "high_risk", "高温高压与危化品安全", "高温、高压、危化品和高风险设备专项"),
        ],
    )
    conn.executemany(
        "INSERT INTO labs(id,name,building,room,capacity,required_training_id,status,note) "
        "VALUES(?,?,?,?,?,?,?,?)",
        [
            (1, "物理实验室 A", "理科楼", "101", 40, 1, "开放", "基础物理、电子实验"),
            (2, "化学实验室 B", "理科楼", "203", 30, 1, "开放", "化学、高温与危化品实验"),
            (3, "工程训练中心 C", "实训楼", "105", 50, 2, "开放", "机械加工与工程实训"),
        ],
    )
    conn.executemany(
        "INSERT INTO devices(id,code,name,lab_id,category,risk_score,risk_level,status,required_training_id,note,created_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        [
            (1, "EQ-001", "数字示波器", 1, "电子仪器", 15, "低", "正常可用", 2, "200MHz 双通道示波器", base_time),
            (2, "EQ-002", "高温电阻炉", 2, "高温设备", 90, "高", "正常可用", 3, "实验前必须完成高温安全培训", base_time),
            (3, "EQ-003", "数字万用表", 1, "电子仪器", 35, "低", "正常可用", 2, "常规电学测量", base_time),
            (4, "EQ-004", "化学通风柜", 2, "化学设备", 80, "高", "正常可用", 3, "危化品操作使用", base_time),
            (5, "EQ-005", "激光切割机", 3, "机械加工", 85, "高", "维修中", 2, "维修工单 WO-0001 处理中", base_time),
            (6, "EQ-006", "高速离心机", 2, "通用设备", 60, "中", "故障停用", 3, "故障维修中", base_time),
            (7, "EQ-007", "旧示波器", 1, "电子仪器", 20, "低", "已报废", 2, "进入报废台账留存", base_time),
            (8, "EQ-008", "恒温培养箱", 3, "通用设备", 50, "中", "正常可用", 1, "常规培养", base_time),
        ],
    )
    training_rows = [
        (1, 1, 1, iso(t - timedelta(days=120)), iso(t + timedelta(days=245)), "有效", "", 5, base_time),
        (2, 1, 2, iso(t - timedelta(days=120)), iso(t + timedelta(days=245)), "有效", "", 5, base_time),
        (3, 1, 3, iso(t - timedelta(days=45)), iso(t + timedelta(days=320)), "有效", "", 5, base_time),
        (4, 2, 1, iso(t - timedelta(days=200)), iso(t + timedelta(days=165)), "有效", "", 5, base_time),
        (5, 2, 2, iso(t - timedelta(days=420)), iso(t - timedelta(days=35)), "有效", "", 5, base_time),
        (6, 3, 1, iso(t - timedelta(days=90)), iso(t + timedelta(days=275)), "有效", "", 5, base_time),
        (7, 3, 2, iso(t - timedelta(days=90)), iso(t + timedelta(days=275)), "有效", "", 5, base_time),
        (8, 3, 3, iso(t - timedelta(days=90)), iso(t + timedelta(days=275)), "有效", "", 5, base_time),
        (9, 4, 1, iso(t - timedelta(days=100)), iso(t + timedelta(days=265)), "有效", "", 5, base_time),
        (10, 4, 2, iso(t - timedelta(days=100)), iso(t + timedelta(days=265)), "有效", "", 5, base_time),
        (11, 5, 1, iso(t - timedelta(days=100)), iso(t + timedelta(days=365)), "有效", "", 5, base_time),
        (12, 5, 2, iso(t - timedelta(days=100)), iso(t + timedelta(days=365)), "有效", "", 5, base_time),
        (13, 5, 3, iso(t - timedelta(days=100)), iso(t + timedelta(days=365)), "有效", "", 5, base_time),
    ]
    conn.executemany(
        "INSERT INTO training_records(id,user_id,training_type_id,valid_from,valid_until,status,note,created_by,created_at) "
        "VALUES(?,?,?,?,?,?,?,?,?)",
        training_rows,
    )
    day = (t + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
    tomorrow_14 = day.replace(hour=14)
    after = day + timedelta(days=1)
    after_14 = after.replace(hour=14)
    yesterday_9 = (t - timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
    immediate_start = t - timedelta(minutes=10)
    immediate_end = t + timedelta(minutes=80)
    reservations = [
        (1, "R-0001", 1, 1, 3, iso(tomorrow_14), iso(tomorrow_14 + timedelta(hours=2)), "电学测量实验", 2, 0, "待审批", 0, 1, "", 0, base_time, None, None, "", None, None, "", None, None, "", None, None, "", None, None, "", "generated", "DEMO-001"),
        (2, "R-0002", 1, 2, 2, iso(tomorrow_14), iso(tomorrow_14 + timedelta(hours=2)), "高温烧结实验", 3, 0, "待审批", 1, 1, "", 0, base_time, None, None, "", None, None, "", None, None, "", None, None, "", None, None, "", "generated", "DEMO-001"),
        (3, "R-0003", 3, 2, 4, iso(after_14), iso(after_14 + timedelta(hours=2)), "化学通风实验", 4, 1, "待安全复核", 1, 1, "", 0, base_time, 4, base_time, "危险品实验，已同意送安全员复核", None, None, "", None, None, "", None, None, "", None, None, "", "generated", "DEMO-001"),
        (4, "R-0004", 1, 1, 3, iso(immediate_start), iso(immediate_end), "电学测量演示", 2, 0, "已通过/待使用", 0, 1, "", 0, base_time, 4, base_time, "所辖范围内，同意", None, None, "", None, None, "", None, None, "", None, None, "", "generated", "DEMO-001"),
        (5, "R-0005", 1, 1, 1, iso(day), iso(day + timedelta(hours=2)), "预约演示二", 2, 0, "已通过/待使用", 0, 1, "", 0, base_time, 4, base_time, "待使用", None, None, "", None, None, "", None, None, "", None, None, "", "generated", "DEMO-001"),
        (6, "R-0006", 2, 1, 3, iso(day + timedelta(days=1)), iso(day + timedelta(days=1, hours=2)), "培训到期演示", 1, 0, "待审批", 0, 1, "", 0, base_time, None, None, "", None, None, "", None, None, "", None, None, "", None, None, "", "generated", "DEMO-001"),
        (7, "R-0007", 1, 1, 1, iso(yesterday_9), iso(yesterday_9 + timedelta(hours=2)), "历史使用", 2, 0, "已完成", 0, 1, "", 0, base_time, 4, base_time, "已完成", None, None, "", iso(yesterday_9), iso(yesterday_9 + timedelta(hours=2)), "正常归还", None, None, "", None, None, "", "generated", "DEMO-001"),
    ]
    for row in reservations:
        conn.execute(
            "INSERT INTO reservations(id,code,user_id,lab_id,device_id,start_at,end_at,purpose,participants,hazardous,state,mandatory_review,risk_version,qualification_snapshot,affected,created_at,reviewed_by,reviewed_at,review_note,safety_by,safety_at,safety_note,checkin_at,checkout_at,return_condition,cancelled_by,cancelled_at,cancel_reason,terminated_by,terminated_at,terminate_reason,source,batch) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            row,
        )
    inspections = [
        (1, 1, 1, iso(day.replace(hour=18)), "待执行", "", None, None, base_time),
        (2, 2, 2, iso(t - timedelta(days=2)), "已完成", "检查正常，高温炉门封良好", 4, iso(t - timedelta(days=2)), base_time),
        (3, 3, None, iso(t + timedelta(days=3)), "待执行", "", None, None, base_time),
    ]
    conn.executemany(
        "INSERT INTO inspection_tasks(id,lab_id,device_id,due_at,status,note,completed_by,completed_at,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
        inspections,
    )
    work_orders = [
        (1, "WO-0001", 5, "巡检异常", 1, "激光切割机聚焦镜异常，已更换并校准", "待复核", 4, base_time, 4, iso(t - timedelta(hours=3)), "已更换聚焦镜并完成光路校准", 4, iso(t - timedelta(hours=1)), None, None, "", None, None, ""),
        (2, "WO-0002", 6, "故障报修", None, "高速离心机运行异响并冒烟", "待处理", 2, base_time, None, None, "", None, None, None, None, "", None, None, ""),
    ]
    conn.executemany(
        "INSERT INTO work_orders(id,code,device_id,source_type,source_id,description,status,created_by,created_at,assigned_to,started_at,repair_result,submitted_by,submitted_at,reviewed_by,reviewed_at,review_note,closed_by,closed_at,close_reason) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        work_orders,
    )
    incidents = [
        (1, "INC-0001", 2, 6, 2, "中", "高速离心机运行中发出异响并冒烟，已停用设备。", "整改中", 5, base_time, iso(t - timedelta(hours=2)), "已确认设备存在故障，正在更换轴承并排查线路。", "更换轴承并完成绝缘测试", None),
        (2, "INC-0002", 1, None, 2, "低", "实验台面遗留少量液体，已清理。", "已关闭", 5, iso(t - timedelta(days=3)), iso(t - timedelta(days=3)), "现场确认无安全风险。", "已完成清理并消毒，复核通过。", iso(t - timedelta(days=2))),
    ]
    conn.executemany(
        "INSERT INTO incidents(id,code,lab_id,device_id,reporter_id,severity,description,status,assignee_id,created_at,updated_at,investigation,corrective_action,closed_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        incidents,
    )
    notifications = [
        (1, 1, "预约已通过", "R-0004 已通过，请在开始前完成签到。", "success", "/reservations", 0, base_time),
        (2, 1, "高风险评估提醒", "R-0002 命中高风险设备，已进入安全员复核流程。", "warning", "/reservations", 0, base_time),
        (3, 4, "待审批提醒", "当前有新的预约申请等待审批。", "info", "/reservations", 0, base_time),
        (4, 5, "待安全复核提醒", "R-0003 等待安全复核。", "warning", "/reservations", 0, base_time),
        (5, 5, "待复核维修工单", "WO-0001 已提交维修结果，等待复核。", "info", "/maintenance", 0, base_time),
        (6, 2, "培训到期提醒", "你的电气与设备操作安全培训已过期，请及时重新培训。", "warning", "/training", 0, base_time),
        (7, 1, "案例过程已就绪", "可在“案例过程”页查看平台形成过程。", "info", "/case", 0, base_time),
    ]
    conn.executemany(
        "INSERT INTO notifications(id,user_id,title,body,kind,link,is_read,created_at) VALUES(?,?,?,?,?,?,?,?)",
        notifications,
    )
    # Evidence attachment for the seeded incident.
    stored_name = "demo-evidence-" + secrets.token_hex(4) + ".txt"
    evidence_path = UPLOAD_DIR / stored_name
    evidence_path.write_text("演示用证据附件：离心机故障巡检记录（generated 示例数据）\n", encoding="utf-8")
    evidence_bytes = evidence_path.read_bytes()
    conn.execute(
        "INSERT INTO attachments(id,original_name,stored_name,checksum,size,object_type,object_id,uploader_id,evidence,created_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?)",
        (1, "离心机巡检证据.txt", stored_name, hashlib.sha256(evidence_bytes).hexdigest(), len(evidence_bytes), "incident", "1", 5, 1, base_time),
    )
    audit_rows = [
        (1, base_time, 6, "孙管理员", "sys_admin", "演示数据加载", "system", "demo", "成功", "初始化演示数据", "生成 6 个演示账号与 7 条预约", "127.0.0.1"),
        (2, base_time, 4, "赵管理员", "lab_admin", "预约审批", "reservation", "R-0003", "成功", "高风险送安全员复核", "R-0003 进入待安全复核", "127.0.0.1"),
        (3, base_time, 5, "钱安全员", "safety_officer", "维修工单登记", "work_order", "WO-0001", "成功", "巡检异常转维修", "已登记维修结果，等待复核", "127.0.0.1"),
    ]
    conn.executemany(
        "INSERT INTO audit_logs(id,created_at,actor_id,actor_name,actor_role,action,object_type,object_id,result,reason,detail,ip) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        audit_rows,
    )
    conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('risk_version','1')")
    conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('demo_seeded_at',?)", (base_time,))


def param(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM parameters WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def param_int(conn: sqlite3.Connection, key: str, default: int = 0) -> int:
    try:
        return int(param(conn, key, str(default)))
    except (TypeError, ValueError):
        return default


def param_bool(conn: sqlite3.Connection, key: str, default: bool = False) -> bool:
    value = str(param(conn, key, "true" if default else "false")).strip().lower()
    return value in {"1", "true", "yes", "on"}


def meta(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def meta_set(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (key, value))


def user_row(conn: sqlite3.Connection, user_id: int):
    return conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()


def lab_row(conn: sqlite3.Connection, lab_id: int):
    return conn.execute("SELECT * FROM labs WHERE id=?", (lab_id,)).fetchone()


def device_row(conn: sqlite3.Connection, device_id: int | None):
    if device_id is None:
        return None
    return conn.execute("SELECT * FROM devices WHERE id=?", (device_id,)).fetchone()


def risk_level_for_score(conn: sqlite3.Connection, score: int) -> str:
    low = param_int(conn, "risk_low_max", 39)
    medium = param_int(conn, "risk_medium_max", 69)
    if score <= low:
        return "低"
    if score <= medium:
        return "中"
    return "高"


def effective_risk_level(conn: sqlite3.Connection, device) -> str:
    if not device:
        return "低"
    if device["risk_score"] is not None:
        return risk_level_for_score(conn, int(device["risk_score"]))
    return device["risk_level"] or "低"


def training_status(record, at: datetime | None = None) -> str:
    if record["status"] == "已撤销":
        return "已撤销"
    at = at or now()
    start = parse_dt(record["valid_from"])
    end = parse_dt(record["valid_until"])
    if start and at < start:
        return "未生效"
    if end and at > end:
        return "已过期"
    return "有效"


def training_valid(conn: sqlite3.Connection, user_id: int, training_type_id: int, at: datetime | None = None) -> bool:
    rows = conn.execute(
        "SELECT status, valid_from, valid_until FROM training_records WHERE user_id=? AND training_type_id=?",
        (user_id, training_type_id),
    ).fetchall()
    return any(training_status(row, at) == "有效" for row in rows)


def required_training_ids(conn: sqlite3.Connection, lab_id: int, device_id: int | None) -> set[int]:
    required: set[int] = set()
    lab = lab_row(conn, lab_id)
    if lab and lab["required_training_id"]:
        required.add(int(lab["required_training_id"]))
    device = device_row(conn, device_id)
    if device and device["required_training_id"]:
        required.add(int(device["required_training_id"]))
    return required


def qualification_snapshot(conn: sqlite3.Connection, user_id: int, lab_id: int, device_id: int | None) -> tuple[bool, list[str], str]:
    missing: list[str] = []
    snapshot: list[dict] = []
    for type_id in required_training_ids(conn, lab_id, device_id):
        row = conn.execute(
            "SELECT tt.name, tr.status, tr.valid_from, tr.valid_until FROM training_records tr "
            "JOIN training_types tt ON tt.id=tr.training_type_id "
            "WHERE tr.user_id=? AND tr.training_type_id=? ORDER BY tr.valid_until DESC LIMIT 1",
            (user_id, type_id),
        ).fetchone()
        if row:
            status = training_status(row)
            snapshot.append({"type": row["name"], "status": status, "valid_until": row["valid_until"]})
            if status == "有效":
                continue
            missing.append(f"{row['name']}（{status}）")
        else:
            type_row = conn.execute("SELECT name FROM training_types WHERE id=?", (type_id,)).fetchone()
            name = type_row["name"] if type_row else f"培训类型 {type_id}"
            snapshot.append({"type": name, "status": "未登记", "valid_until": ""})
            missing.append(f"{name}（未登记）")
    return not missing, sorted(missing), json.dumps(snapshot, ensure_ascii=False)


def device_availability(conn: sqlite3.Connection, lab_id: int, device_id: int | None) -> tuple[bool, str]:
    lab = lab_row(conn, lab_id)
    if not lab:
        return False, "实验室不存在"
    if lab["status"] != "开放":
        return False, "实验室当前未开放"
    if device_id is not None:
        device = device_row(conn, device_id)
        if not device:
            return False, "设备不存在"
        if device["status"] != "正常可用":
            return False, f"设备状态为“{device['status']}”，不能用于新预约"
    return True, ""


def overlapping_conflict(conn: sqlite3.Connection, start_at: str, end_at: str, lab_id: int, device_id: int | None, exclude_id: int | None = None):
    marks = ",".join("?" for _ in OCCUPYING_STATES)
    sql = (
        "SELECT r.*, l.name AS lab_name, d.name AS device_name FROM reservations r "
        "LEFT JOIN labs l ON l.id=r.lab_id LEFT JOIN devices d ON d.id=r.device_id "
        f"WHERE r.state IN ({marks}) AND r.start_at < ? AND r.end_at > ? "
        "AND (r.lab_id=? OR (? IS NOT NULL AND r.device_id=?))"
    )
    args: list = [*OCCUPYING_STATES, end_at, start_at, lab_id, device_id, device_id]
    if exclude_id is not None:
        sql += " AND r.id != ?"
        args.append(exclude_id)
    return conn.execute(sql, args).fetchone()


def is_high_risk(conn: sqlite3.Connection, device_id: int | None, lab_id: int, participants: int, hazardous: bool, start_at: str, cross_lab: bool = False) -> tuple[bool, str]:
    device = device_row(conn, device_id)
    reasons: list[str] = []
    if device and effective_risk_level(conn, device) == "高":
        reasons.append("高风险设备")
    threshold = param_int(conn, "sensitive_participant_threshold", 20)
    if participants >= threshold:
        reasons.append(f"参与人数≥{threshold}")
    if hazardous and "hazardous_materials" in param(conn, "risk_dimensions", ""):
        reasons.append("涉及危险品")
    dt = parse_dt(start_at)
    if dt and "night_time" in param(conn, "risk_dimensions", ""):
        hour = dt.hour + dt.minute / 60
        start = param(conn, "sensitive_night_start", "22:00")
        end = param(conn, "sensitive_night_end", "06:00")
        try:
            sh, sm = map(int, start.split(":"))
            eh, em = map(int, end.split(":"))
            idle = (sh * 60 + sm) / 60
            endh = (eh * 60 + em) / 60
            if idle > endh:
                nighttime = hour >= idle or hour < endh
            else:
                nighttime = idle <= hour < endh
        except ValueError:
            nighttime = False
        if nighttime:
            reasons.append("夜间时段")
    if cross_lab and "cross_lab" in param(conn, "risk_dimensions", ""):
        reasons.append("跨实验室")
    return bool(reasons), "、".join(reasons)


def log_action(conn: sqlite3.Connection, actor, action: str, object_type: str = "", object_id: str = "", *, result: str = "成功", reason: str = "", detail: str = "", ip: str = "") -> None:
    actor_id = actor["id"] if actor is not None and "id" in actor else (actor.get("id") if isinstance(actor, dict) else None)
    actor_name = (actor["name"] if actor is not None and "name" in actor else (actor.get("name") if isinstance(actor, dict) else "") or "系统")
    actor_role = (actor["role"] if actor is not None and "role" in actor else (actor.get("role") if isinstance(actor, dict) else "") or "")
    conn.execute(
        "INSERT INTO audit_logs(created_at,actor_id,actor_name,actor_role,action,object_type,object_id,result,reason,detail,ip) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (iso(), actor_id, actor_name, actor_role, action, object_type, object_id, result, reason, detail, ip),
    )


def best_effort_audit(actor, action: str, object_type: str = "", object_id: str = "", *, reason: str = "", result: str = "失败", detail: str = "") -> None:
    try:
        conn = connect()
        log_action(conn, actor, action, object_type, object_id, result=result, reason=reason, detail=detail)
        conn.commit()
        conn.close()
    except Exception:
        pass


def notify(conn: sqlite3.Connection, user_id: int, title: str, body: str, kind: str = "info", link: str = "") -> None:
    conn.execute(
        "INSERT INTO notifications(user_id,title,body,kind,link,created_at) VALUES(?,?,?,?,?,?)",
        (user_id, title, body, kind, link, iso()),
    )


def serialize_actor(user) -> dict | None:
    if user is None:
        return None
    return {"id": user["id"], "name": user["name"], "role": user["role"]}


def display_error(message: str) -> str:
    return str(message or "")[:800]
