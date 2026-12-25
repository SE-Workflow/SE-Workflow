# T05 · FR-004 实现与逐条验收证据

- 任务：T05 实现 FR-004（SQLite 持久化任务，应用重启后数据仍然存在；固定运行在 `http://127.0.0.1:5050`，界面为中文）
- 需求原文：系统必须使用 SQLite 持久化任务，应用重启后数据仍然存在；应用固定运行在 http://127.0.0.1:5050，界面为中文。
- 契约来源：`docs/design/03-data-and-state.md` §1.1（位置与配置）、§1.2（DDL 逐字落地）、§5（持久化验证方案）；`docs/design/01-architecture.md` §2.4 ADR-05/06/07、§3 追溯矩阵 FR-004 行；`docs/design/02-api-contract.md` §6 TC-15 / TC-16 / TC-17
- 验证命令（实际运行，全部通过）：
  - `python -m unittest discover -s tests -t .` → **142 个用例全绿**（本次新增 16 个 FR-004 专项用例）
  - `python -m unittest tests.test_fr004_persistence -v` → 16 个用例全绿
  - `python tests/smoke_server.py` → 真实进程冒烟通过，含「终止进程 → 用同一 db 文件重启 → 任务与完成状态仍在」断言

---

## 1. 验收标准 → 实现 → 测试证据

| # | 验收标准 | 实现位置 | 自动化测试证据 | 结果 |
|---|---|---|---|---|
| 1 | 应用可在 `127.0.0.1:5050` 打开中文页面 | `app.py`：`DEFAULT_HOST = "127.0.0.1"`、`DEFAULT_PORT = 5050`，`create_app()` 写入 `app.config["HOST"]/["PORT"]`，`main()` 用 `create_app().run(host=..., port=...)` 启动（`TODO_HOST`/`TODO_PORT` 仅测试可覆盖，ADR-06）；`GET /` → `render_template("index.html")`；`templates/index.html` 为 `lang="zh-CN"` 中文单页；`app.json.ensure_ascii = False` 保证中文原样返回 | `tests/test_fr004_persistence.py::FixedAddressTests`：`test_module_defaults_are_loopback_5050`、`test_app_config_defaults_are_loopback_5050`、`test_main_uses_loopback_5050_by_default`（并断言源码不含 `0.0.0.0`，对应 ADR-07）；`ChineseUiTests`：`test_index_page_is_chinese`（`lang="zh-CN"` + 「每日待办 / 任务列表 / 标题 / 备注 / 提醒时间」）、`test_api_error_messages_are_chinese`、`test_api_success_payload_keeps_chinese_unencoded`；`tests/test_page.py::PageTests.test_index_page_is_chinese`（TC-17）；真实进程证据：`python tests/smoke_server.py` 输出 `GET / -> 200`（服务监听 `http://127.0.0.1:5050`） | 通过 |
| 2 | 任务保存在 SQLite 文件，重启 Flask 进程后任务和完成状态仍在 | `todo/db.py`：`resolve_db_path()`（显式参数 > `TODO_DB_PATH` > 默认 `data/todo.db`）、`get_conn()`（每请求一个连接，`row_factory = sqlite3.Row`，父目录不存在时自动创建）、`init_db()`（执行 `todo/schema.sql`，全部 `IF NOT EXISTS`，幂等）；`todo/schema.sql`：`tasks` 表 8 列 + `idx_tasks_remind` 部分索引，逐字落地 DD-03 §1.2；`app.py`：`create_app()` 启动时 `db.init_db(app.config["DB_PATH"])`，所有写操作经 `todo/service.py` 在 `with conn:` 事务内提交 | `tests/test_fr004_persistence.py::RealProcessRestartTests.test_tasks_survive_real_process_restart`（**真实子进程**：进程 A 写入 2 个任务并勾选完成 → 进程退出 → 进程 B 用同一 db 文件读取，断言 `已完成任务|True|备注A`、`未完成任务|False|2030-05-01T09:00`，且 db 文件存在且大小 > 0）；`tests/test_persistence.py`（TC-15 基础版）：`test_tasks_survive_app_restart`、`test_edit_and_delete_survive_app_restart`、`test_init_db_is_idempotent`；`tests/test_completion.py` 的持久化 5 例（重建实例、连续 3 次重启、编辑其他字段不回退完成状态）；`tests/test_reminders.py::ReminderPersistenceTests`（`remind_at` / `reminded_at` 重启后仍在）；真实进程证据：`python tests/smoke_server.py` 输出 `重启后 GET /api/tasks -> 200 [(3, '重启后仍在', True)]` 与 `FR-004 重启持久化 -> OK；db 文件: ...smoke.db 16384 bytes` | 通过 |

> 两条验收标准均为「可运行证据」：第 1 条由 `smoke_server.py` 真实监听 5050 端口 + 页面断言覆盖；第 2 条由真实进程重启（`subprocess` 两次启动 `python app.py`）覆盖，不依赖 mock。

## 2. 数据层契约一致性证据（DD-03 §1.1 / §1.2）

| 契约项 | 契约要求 | 实现 | 测试 |
|---|---|---|---|
| 默认路径 | `data/todo.db`（相对项目根） | `todo/db.py` `DEFAULT_DB_PATH = BASE_DIR / "data" / "todo.db"` | `DefaultDbPathTests.test_default_db_path_is_data_todo_db` |
| 覆盖方式 | 环境变量 `TODO_DB_PATH` | `resolve_db_path()` 优先级：显式参数 > 环境变量 > 默认 | `test_resolve_db_path_priority`、`test_env_var_overrides_db_path` |
| 目录创建 | 启动时若目录不存在则自动创建 | `get_conn()` 中 `os.makedirs(parent, exist_ok=True)` | `test_missing_parent_directory_is_created`（嵌套 `a/b/todo.db`） |
| 连接方式 | 每请求一个连接，`row_factory = sqlite3.Row` | `get_conn()`；`service.py` 每个函数 `try/finally: conn.close()` | 全部接口用例（142 例）间接覆盖 |
| 表结构 | 8 列 + 类型 + NOT NULL + 默认值 + PK | `todo/schema.sql` 逐字落地 | `SchemaContractTests.test_tasks_table_columns_match_ddl`（`PRAGMA table_info` 逐列比对） |
| 索引 | `idx_tasks_remind ... WHERE remind_at IS NOT NULL` | `todo/schema.sql` | `test_remind_index_exists`（断言 `sqlite_master` 中索引 SQL 含 `WHERE remind_at IS NOT NULL`） |
| CHECK 约束 | `completed IN (0, 1)`（INV-4） | `todo/schema.sql` | `test_completed_check_constraint_rejects_other_values`（直插 `completed=2` → `IntegrityError`） |
| NOT NULL | `title` 非空 | `todo/schema.sql` | `test_title_not_null_constraint`（直插 `title=NULL` → `IntegrityError`） |
| 幂等建表 | 重复启动不清空数据 | `init_db()` 全部 `IF NOT EXISTS` | `tests/test_persistence.py::test_init_db_is_idempotent` |

## 3. 异常路径证据（质量门：异常路径有证据）

| 场景 | 期望 | 证据 |
|---|---|---|
| 数据库文件不存在（首次启动） | 自动建目录 + 建表，接口返回空列表 | `test_missing_parent_directory_is_created`；`tests/test_tasks_api.py::test_empty_list_initially` |
| 数据库目录层级不存在 | 递归创建 | `test_missing_parent_directory_is_created` |
| 重复启动（表已存在） | 幂等，不丢数据 | `test_init_db_is_idempotent` |
| 写入违反 CHECK / NOT NULL | 数据库层拒绝（`IntegrityError`），不会产生非法行 | `test_completed_check_constraint_rejects_other_values`、`test_title_not_null_constraint` |
| 磁盘/写入失败（`sqlite3.Error`） | 服务层转 `StorageError` → 500 `STORAGE_ERROR`「保存失败，请重试」 | `todo/service.py` 每个数据访问函数均有 `except sqlite3.Error: raise StorageError()`（`list_tasks` / `get_task` / `create_task` / `update_task` / `set_completed` / `list_due_reminders` / `ack_reminder` / `consume_expired_reminders` / `delete_task`）；`app.py` 另有 `Exception` 兜底 handler 并 `logger.exception` |
| 未处理异常 | 500 JSON 包络 + 服务端日志 | `app.py::handle_unexpected`（`app.logger.exception("未处理的异常: %s", exc)`） |
| 端口被占用 | 启动失败并抛出 OSError（不静默改端口，保持 FR-004 固定地址） | `app.py::main()` 直接 `create_app().run(host, port)`，无端口回退逻辑 |
| 绑定地址 | 仅回环，不绑定 `0.0.0.0`（ADR-07） | `test_main_uses_loopback_5050_by_default` 断言源码不含 `0.0.0.0` |

## 4. 可观测性证据

- 启动即建库：`create_app()` → `db.init_db(app.config["DB_PATH"])`，`app.config["DB_PATH"]` 可在测试/排障时直接读取（`test_app_config_defaults_are_loopback_5050` 同法断言 `HOST`/`PORT`）。
- 数据落盘可验证：`data/todo.db`（或 `TODO_DB_PATH` 指定文件）为普通 SQLite 文件，可用任意 SQLite 客户端直接查看；测试中通过 `os.path.exists` + `os.path.getsize > 0` 断言（`test_tasks_survive_real_process_restart`、`tests/test_persistence.py::test_tasks_survive_app_restart`）。
- 真实进程冒烟输出（`python tests/smoke_server.py`，节选）：
  - `GET / -> 200`
  - `POST /api/tasks -> 201 {... 'id': 1 ...}`
  - `PATCH completion true -> 200 True` / `PATCH completion false -> 200 False`
  - `重启前任务 -> 3 completed=True`
  - `重启后 GET /api/tasks -> 200 [(3, '重启后仍在', True)]`
  - `FR-004 重启持久化 -> OK；db 文件: ...\smoke.db 16384 bytes`
- 测试隔离：所有自动化用例使用 `tempfile.mkdtemp()` 下的临时 db 文件（`tests/support.py::AppTestCase`），不污染工作区 `data/todo.db`；`smoke_server.py` 同样使用临时 db（`TODO_DB_PATH`）。

## 5. 本次改动文件清单

| 文件 | 改动 |
|---|---|
| `tests/test_fr004_persistence.py` | **新增**：FR-004 专项 16 个用例 —— `SchemaContractTests`（4：DDL 逐列比对、部分索引、CHECK 约束、NOT NULL）、`DefaultDbPathTests`（5：默认路径、解析优先级、环境变量覆盖、目录自动创建）、`FixedAddressTests`（3：模块默认值、`app.config` 默认值、`main()` 默认监听且不绑 `0.0.0.0`）、`ChineseUiTests`（3：中文页面、中文错误 message、中文不转义）、`RealProcessRestartTests`（1：真实子进程重启后任务与完成状态仍在） |
| `tests/smoke_server.py` | 抽出 `start_server()` / `stop_server()`；新增 FR-004 段：写入任务并勾选完成 → **终止进程** → 用同一 db 文件重启 → 断言任务与 `completed=True` 仍在，并打印 db 文件大小 |
| `docs/evidence/T05-fr004-evidence.md` | **新增**：本证据文档（逐条验收证据、数据层契约一致性表、异常路径表、可观测性证据、改动清单、交接说明） |

> 数据层实现文件（`todo/db.py`、`todo/schema.sql`）与 `app.py` 的固定地址/中文界面配置在 T02 已按 DD-03 §1.1/§1.2 与 ADR-06/07 落地，本次**未改动其行为**，改为用新增测试逐条验证并补齐「真实进程重启」证据。

## 6. 交接说明（给下游任务）

1. **T07（FR-005）**：`README.md` 尚未创建。启动方式：`python app.py` → 浏览器打开 `http://127.0.0.1:5050`；数据文件默认 `data/todo.db`（首次启动自动创建），可用 `TODO_DB_PATH` 覆盖（测试用）；`TODO_HOST` / `TODO_PORT` 仅测试可覆盖，默认值锁定 `127.0.0.1:5050`。测试一键运行：`python -m unittest discover -s tests -t .`（142 用例全绿）；真实进程冒烟：`python tests/smoke_server.py`（需 5050 端口空闲）。
2. **T08/T09（QA）**：TC-15 落点 `tests/test_persistence.py` + `tests/test_fr004_persistence.py::RealProcessRestartTests`；TC-16 落点 `FixedAddressTests`；TC-17 落点 `ChineseUiTests` + `tests/test_page.py::PageTests.test_index_page_is_chinese`。DD-03 §1.2 的 DDL 逐字一致性由 `SchemaContractTests.test_tasks_table_columns_match_ddl` 断言，任何列名/类型/约束改动都会使其失败。
3. **T10（文档）**：安装/配置说明需覆盖 `TODO_DB_PATH`（数据文件位置）、`TODO_HOST`/`TODO_PORT`（仅测试覆盖，默认锁定 5050）、`data/todo.db` 首次启动自动创建。
4. **已知取舍**：`PRAGMA journal_mode=WAL` 在 DD-03 §1.1 标注为「可选，推荐」，本次未启用（单进程本地应用，默认 `DELETE` 日志模式已满足持久化与事务要求，且避免产生 `-wal`/`-shm` 附属文件影响「db 文件大小 > 0」类断言）。若后续需要并发读写优化，可在 `get_conn()` 中开启，不影响本需求的验收结论。
