# 每日待办 · 版本与兼容性说明（T11）

- 文档编号：DD-11-B
- 版本：**v1.0.0（首版）**
- 状态：已发布基线
- 适用任务：T11 发布准备与验收基线
- 配套文档：`docs/release/release-checklist.md`（发布检查清单）、`docs/release/acceptance-and-rollback-record.md`（验收与回滚记录）

---

## 1. 版本标识

| 项 | 值 |
|---|---|
| 产品名 | 每日待办（本地网页任务列表） |
| 版本号 | **v1.0.0** |
| 版本语义 | 首版发布基线。`MAJOR.MINOR.PATCH`：MAJOR = 冻结契约（接口/字段/错误码/固定地址）破坏性变更；MINOR = 向后兼容的功能新增；PATCH = 缺陷修复与文档修正 |
| 发布日期 | 2026-12-15 |
| 发布类型 | 首版（无历史版本可回退，回滚 = 回退到发布前状态，见 `acceptance-and-rollback-record.md` §4） |
| 需求基线 | FR-001、FR-002、FR-003、FR-004、FR-005、NFR-001（6 条需求 / 15 条验收标准） |
| 契约基线 | `docs/design/01-architecture.md`（DD-01）、`02-api-contract.md`（DD-02）、`03-data-and-state.md`（DD-03）、`04-review-record.md`（DD-04） |
| 交付文档基线 | `docs/delivery/README.md`（DD-10）、`docs/delivery/requirements-traceability.md`（DD-10-A） |
| 发布基线文档 | 本文件（DD-11-B）、`release-checklist.md`（DD-11-A）、`acceptance-and-rollback-record.md`（DD-11-C） |

> 首版**没有** `__version__` 常量、没有 `/version` 接口、没有 CHANGELOG 文件（NFR-001 范围外，不引入额外功能）。版本标识以本文件为准。

---

## 2. 运行环境兼容性

### 2.1 支持矩阵

| 组件 | 要求 | 本轮实测 | 兼容性说明 |
|---|---|---|---|
| 操作系统 | Windows / macOS / Linux | Windows 11（`Windows-11-10.0.26100-SP0`） | 纯 Python + 标准库 `sqlite3`，无平台专属 API；路径用 `os.path` 拼接 |
| Python | **3.10 及以上** | 3.14.5（MSC v.1944, 64-bit） | 代码使用 `from __future__ import annotations` 与 `X \| None` 类型标注，3.10+ 可用；3.9 及以下**不支持** |
| Flask | `>=3.0,<4.0`（`requirements.txt` 唯一依赖） | 3.1.3 | Flask 4.x 未验证，`requirements.txt` 已排除；Flask 2.x 未验证 |
| Werkzeug / Jinja2 | 由 Flask 自动带入 | 3.1.8 / 1.6 | 不直接依赖，不单独约束 |
| SQLite | Python 标准库 `sqlite3` | 3.50.4 | 仅使用 `CREATE TABLE IF NOT EXISTS`、`CREATE INDEX IF NOT EXISTS`、`CHECK`、部分索引（SQLite 3.8+ 支持），无版本敏感特性 |
| 浏览器 | 任意现代浏览器（支持 `fetch`、`Notification` 可选） | — | 不支持 `Notification` 时静默降级为仅页内提醒，不抛错 |
| Node.js | **可选**，仅用于 `tests/js/reminder_harness.js` | v26.14.0 | 无 Node 时该层前端行为证据缺失（用例走 `skipUnless`），不影响产品运行 |
| pytest | **可选**，环境已有 | 9.2.0 | 标准库 `unittest` 亦可运行同一套用例：`python -m unittest discover -s tests -t .` |

### 2.2 不支持的组合（明确排除）

| 组合 | 结论 | 原因 |
|---|---|---|
| Python 3.9 及以下 | **不支持** | 类型标注语法（`X \| None`）与 `from __future__ import annotations` 组合在 3.9 上不可用 |
| Flask 4.x | **未验证** | `requirements.txt` 约束 `<4.0`；升级需重跑全部门禁 |
| 绑定非回环地址（如 `0.0.0.0`） | **拒绝启动** | `TODO_HOST` 非回环取值抛 `ValueError`（NFR-001 / ADR-07） |
| 多 worker / 生产级 WSGI 部署 | **不在首版范围** | 使用 Flask 开发服务器（`debug=False`）；SQLite 文件锁 + 单进程假设 |
| 多用户 / 远程访问 | **不在首版范围** | 无鉴权（NFR-001 明确不含登录） |
| 跨时区使用 | **需自行换算** | 全部时间为本地时间字符串，无时区后缀（ADR-04） |

---

## 3. 数据格式与契约兼容性

### 3.1 数据库 schema（v1.0.0 冻结）

```sql
CREATE TABLE IF NOT EXISTS tasks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT    NOT NULL,
    note        TEXT    NOT NULL DEFAULT '',
    remind_at   TEXT    NULL,
    completed   INTEGER NOT NULL DEFAULT 0 CHECK (completed IN (0, 1)),
    reminded_at TEXT    NULL,
    created_at  TEXT    NOT NULL,
    updated_at  TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tasks_remind ON tasks (remind_at) WHERE remind_at IS NOT NULL;
```

| 兼容性承诺 | 说明 |
|---|---|
| 表名 `tasks`、8 个列名与类型 | **冻结**。变更属 MAJOR 破坏性变更 |
| `completed` 取值 `0/1` + `CHECK` 约束 | **冻结** |
| 索引 `idx_tasks_remind`（部分索引） | **冻结**（`tests/test_fr004_persistence.py::SchemaContractTests` 断言） |
| 建表语句幂等 | `IF NOT EXISTS`，重复启动不清空数据 |
| 无迁移工具 | 首版无 `ALTER TABLE` 迁移；未来若需改表结构，必须新增幂等 `ALTER TABLE` 并在 `docs/delivery/README.md` §9.1 补充升级说明 |
| 数据文件位置 | 默认 `data/todo.db`（可用 `TODO_DB_PATH` 覆盖）；单文件，可直接用任意 SQLite 客户端打开 |

### 3.2 接口契约（v1.0.0 冻结）

| 契约项 | 冻结内容 | 兼容性影响 |
|---|---|---|
| 路由表 | 10 条业务路由（`GET /`、`GET/POST /api/tasks`、`GET/PUT/DELETE /api/tasks/<id>`、`PATCH /api/tasks/<id>/completion`、`GET /api/reminders/due`、`POST /api/tasks/<id>/remind-ack`、`POST /api/reminders/consume-expired`）+ Flask 默认静态路由 | 新增路由属 MINOR；删除/改名属 MAJOR |
| 响应包络 | `{"ok": true, "data": ...}` / `{"ok": false, "error": {"code", "message"}}` | **冻结** |
| 错误码 | `VALIDATION_ERROR`(400)、`BAD_REQUEST`(400)、`NOT_FOUND`(404)、`METHOD_NOT_ALLOWED`(405)、`STORAGE_ERROR`(500) | 新增错误码属 MINOR；改名/改状态码属 MAJOR |
| Task 字段 | 严格 8 个：`id`/`title`/`note`/`remind_at`/`completed`/`reminded_at`/`created_at`/`updated_at` | 新增字段属 MINOR（客户端需容忍未知字段）；删除/改名属 MAJOR |
| 时间格式 | `remind_at` = `YYYY-MM-DDTHH:MM`；其余时间戳 = `YYYY-MM-DDTHH:MM:SS`；本地时间字符串，无时区后缀 | **冻结** |
| 列表排序 | 固定 `completed ASC, id DESC`，不接受客户端排序参数 | **冻结**（NFR-001 不含排序） |
| 固定地址 | `http://127.0.0.1:5050` | **冻结**（FR-004） |
| 提醒一次性语义 | 由服务端 `reminded_at` 裁决；`GET /api/reminders/due` 纯查询；`remind-ack` 幂等；`consume-expired` 静默消费 | **冻结**（FR-003） |

### 3.3 配置项兼容性

| 配置项 | 默认值 | 兼容性承诺 |
|---|---|---|
| `TODO_DB_PATH` | `data/todo.db` | 名称与语义冻结；未设置时使用默认值 |
| `TODO_HOST` | `127.0.0.1` | 仅接受回环地址；非回环取值拒绝启动（行为冻结） |
| `TODO_PORT` | `5050` | 默认值冻结；仅测试/排障可覆盖 |
| `window.__TODO_CONFIG__.reminderPollMs` | `5000` | 前端轮询间隔，可覆盖；未设置时用 5000 |

> 首版**没有** `.env` 文件、没有配置文件、没有命令行参数。新增配置项属 MINOR（必须保持默认值行为不变）。

---

## 4. 已知限制（发布说明必须告知用户）

| 编号 | 限制 | 影响 | 依据 |
|---|---|---|---|
| L-01 | 提醒只在**页面打开时**触发；页面关闭期间到点的提醒不触发，重新打开后**不补发**（被静默消费） | 关闭页面期间的提醒会丢失 | FR-003、ADR-03 |
| L-02 | 提醒精度约 ±5 秒（前端 5 秒轮询 + 分钟粒度到点判定 `remind_at <= now_minute`） | 提醒时间不精确到秒 | ADR-02、DD-03 §2.4 |
| L-03 | 时间全部为本地时间字符串，无时区换算 | 跨时区使用需自行换算 | ADR-04 |
| L-04 | 单机单用户、无账号无鉴权；任何能访问本机 5050 的进程都能读写数据 | 不可暴露到公网 | NFR-001、ADR-07 |
| L-05 | 使用 Flask 开发服务器（`debug=False`），非生产级 WSGI 部署，不支持多 worker | 不适合公网/生产部署 | 首版范围 |
| L-06 | 无分页（列表一次性全量返回）、无自动备份、无日志文件、无 metrics/告警 | 数据量大时列表变慢；故障排查依赖控制台输出 | 首版范围 |
| L-07 | 端口 5050 被占用时启动直接失败，不自动换端口 | 需先释放端口 | FR-004、ADR-06 |
| L-08 | 已完成任务的提醒不触发；`reminded_at` 非空的任务不再触发；把 `remind_at` 改成**新值**会重置 `reminded_at`（该提醒可再次触发，属预期） | 行为需知悉 | DD-03 §2.5 |

---

## 5. 升级与降级路径

### 5.1 从 v1.0.0 升级到未来版本（MINOR / PATCH）

1. 备份数据：停止服务 → 复制 `data/todo.db` → `data/todo.db.bak`。
2. 用新版本代码覆盖工作区（**保留** `data/todo.db` 与 `TODO_DB_PATH` 指向的文件）。
3. 若 `requirements.txt` 有变化：`pip install -r requirements.txt`。
4. 启动：`python app.py`（`todo/schema.sql` 以 `IF NOT EXISTS` 幂等执行，不清空数据）。
5. 回归：`python -m pytest -q`（预期全绿）+ `docs/delivery/README.md` §8.3 手工验收。

### 5.2 降级（从未来版本回到 v1.0.0）

| 情况 | 降级方式 |
|---|---|
| 未来版本**未改**表结构 | 停止服务 → 用 v1.0.0 代码覆盖 → 启动 → 跑 `python -m pytest -q` |
| 未来版本**改过**表结构（新增列/表） | 停止服务 → 用 v1.0.0 代码覆盖 → 用升级前的 `data/todo.db.bak` 覆盖 `data/todo.db` → 启动 → 跑 `python -m pytest -q` |
| 未来版本改了接口契约（MAJOR） | 属破坏性变更，降级前需确认前端与调用方同步回退；数据按上一行处理 |

> 首版 v1.0.0 本身**没有**更早版本可回退；「回滚」在本版本指**回退到发布前状态**（撤销本次发布），触发条件与步骤见 `docs/release/acceptance-and-rollback-record.md` §4。

---

## 6. 兼容性验证证据

| 兼容性断言 | 自动化证据 | 本轮结果 |
|---|---|---|
| 仅 Flask 一个第三方依赖 | `tests/test_nfr001_stack.py::BackendStackTests::test_requirements_txt_only_lists_flask` | 通过 |
| 无 ORM / 迁移工具 / 前端框架 / 构建产物 | `tests/test_nfr001_stack.py::BackendStackTests::test_no_orm_or_migration_tooling_files`、`FrontendStackTests::test_no_frontend_build_tooling_in_repo` | 通过 |
| 无外部服务依赖、无外部 URL | `tests/test_nfr001_stack.py::NoExternalServiceTests`（6 个用例） | 通过 |
| 仅监听回环地址 | `tests/test_nfr001_stack.py::NoExternalServiceTests::test_only_loopback_host_is_used` | 通过 |
| 默认地址 `127.0.0.1:5050` | `tests/test_fr004_persistence.py::FixedAddressTests`（3 个用例） | 通过 |
| 默认库 `data/todo.db` + `TODO_DB_PATH` 覆盖 | `tests/test_fr004_persistence.py::DefaultDbPathTests`（5 个用例） | 通过 |
| DDL 列名/类型、部分索引、CHECK、NOT NULL | `tests/test_fr004_persistence.py::SchemaContractTests`（4 个用例） | 通过 |
| 路由表严格等于冻结契约 | `tests/test_nfr001_stack.py::NoCollaborationTests::test_route_table_matches_frozen_contract` | 通过 |
| Task 字段严格 8 个 | `tests/test_qa_acceptance.py::Nfr001ScopeAcceptanceTests::test_ac_34_task_payload_has_exactly_contract_fields` | 通过 |
| 中文界面与中文错误 message | `tests/test_fr004_persistence.py::ChineseUiTests`（3 个用例） | 通过 |
| 真实进程重启后数据仍在 | `tests/test_fr004_persistence.py::RealProcessRestartTests`、`tests/smoke_server.py` | 通过 |

**全量回归**：`python -m pytest -q` → `238 passed, 8 subtests passed in 18.23s`（退出码 0）。

---

## 7. 版本变更记录（CHANGELOG 摘要）

| 版本 | 日期 | 变更 | 兼容性 |
|---|---|---|---|
| **v1.0.0** | 2026-12-15 | 首版发布：FR-001 任务增删改、FR-002 完成状态切换与持久化、FR-003 一次性提醒（页内 + 浏览器通知，过期不补发）、FR-004 SQLite 持久化 + 固定 `http://127.0.0.1:5050` + 中文界面、FR-005 README + 自动化测试 + 启动方式、NFR-001 技术栈与范围约束 | 首版，无历史版本 |

> 后续版本请在本表追加一行，并同步更新 §1 的版本号与 §3 的契约冻结项（如有变更）。
