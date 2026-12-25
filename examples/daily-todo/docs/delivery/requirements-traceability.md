# 每日待办 · 需求追溯索引（T10）

- 文档编号：DD-10-A
- 版本：v1.0
- 状态：已交付
- 适用任务：T10 交付文档（需求追溯索引）
- 配套文档：`docs/delivery/README.md`（安装/配置/接口/限制/错误处理/验证入口）
- 权威契约：`docs/design/01-architecture.md`（DD-01）、`docs/design/02-api-contract.md`（DD-02）、`docs/design/03-data-and-state.md`（DD-03）

> 用法：**从需求出发**，一行看到「谁实现 → 哪个测试证明 → 证据在哪 → 我怎么自己复核」。
> 所有「复核命令」都在仓库根目录执行，且都在当前环境实际运行过（结果见 `docs/delivery/README.md` §8.5）。

---

## 1. 追溯总表（6 条需求）

| 需求 | 需求原文（摘要） | 实现任务 | 实现位置 | 自动化证据（用例数） | 证据文档 | 复核命令 |
|---|---|---|---|---|---|---|
| **FR-001** | 本地网页任务列表，支持新增、编辑、删除；任务含标题、备注、可选提醒时间、完成状态 | T02 | `app.py`（`/api/tasks*` 5 条路由）、`todo/service.py`（`list_tasks`/`get_task`/`create_task`/`update_task`/`delete_task`）、`templates/index.html`、`static/app.js` | `tests/test_tasks_api.py`（35）、`tests/test_page.py`（12）、`tests/test_qa_acceptance.py::Fr001TaskCrudAcceptanceTests`（7） | `docs/evidence/T02-fr001-evidence.md`、`docs/evidence/T09-acceptance-cases.md` §3.1 | `python -m pytest tests/test_tasks_api.py -q` |
| **FR-002** | 勾选完成并可再次操作恢复未完成；完成状态在刷新页面和重启应用后保持 | T03 | `todo/service.py::set_completed`、`PATCH /api/tasks/<id>/completion`、`static/app.js::toggleCompleted`、`static/app.css`（`.task-status`/`.task-checkbox`） | `tests/test_completion.py`（25）、`tests/test_qa_acceptance.py::Fr002CompletionAcceptanceTests`（5） | `docs/evidence/T03-fr002-evidence.md`、`docs/evidence/T09-acceptance-cases.md` §3.2 | `python -m pytest tests/test_completion.py -q` |
| **FR-003** | 每个任务可保存一个一次性日期时间提醒；页面打开时到点触发一次页内提醒 + 浏览器通知；关闭期间不触发、重开不补发、不重复触发 | T04 | `todo/service.py`（`list_due_reminders`/`ack_reminder`/`consume_expired_reminders`）、`app.py`（3 条提醒路由）、`static/app.js`（`REMINDER_POLL_MS`/`pollReminders`/`fireReminder`） | `tests/test_reminders.py`（42）、`tests/test_reminder_frontend.py`（9）+ `tests/js/reminder_harness.js`（23 项断言）、`tests/test_qa_acceptance.py::Fr003ReminderAcceptanceTests`（8） | `docs/evidence/T04-fr003-evidence.md`、`docs/evidence/T09-acceptance-cases.md` §3.3 | `python -m pytest tests/test_reminders.py tests/test_reminder_frontend.py -q` |
| **FR-004** | 使用 SQLite 持久化任务，重启后数据仍在；固定运行在 `http://127.0.0.1:5050`；界面中文 | T05 | `todo/db.py`（`resolve_db_path`/`get_conn`/`init_db`）、`todo/schema.sql`、`app.py`（`DEFAULT_HOST`/`DEFAULT_PORT`/`resolve_host`/`resolve_port`）、`templates/index.html`（`lang="zh-CN"`） | `tests/test_persistence.py`（3）、`tests/test_fr004_persistence.py`（16，含真实子进程重启）、`tests/test_qa_acceptance.py::Fr004RuntimeAcceptanceTests`（4） | `docs/evidence/T05-fr004-evidence.md`、`docs/evidence/T09-acceptance-cases.md` §3.4 | `python -m pytest tests/test_persistence.py tests/test_fr004_persistence.py -q` |
| **FR-005** | 提供 README、自动化测试和清晰启动方式；测试覆盖增删改、完成状态切换、SQLite 持久化、页面打开时的提醒触发逻辑 | T07（实现）/ T08、T09（验证） | `README.md`、`tests/`（10 个模块 238 用例）、`tests/smoke_server.py`、`tests/qa_startup_check.py`、`tests/js/reminder_harness.js` | `tests/test_readme.py`（14）、全量套件（238）、`tests/test_qa_acceptance.py::Fr005ReadmeAndSuiteAcceptanceTests`（4） | `docs/evidence/T07-fr005-evidence.md`、`docs/evidence/T08-fr005-test-report.md`、`docs/evidence/T09-verification-report.md` | `python -m pytest -q` + `python tests/qa_startup_check.py` |
| **NFR-001** | 使用 Flask、SQLite 和原生 HTML/CSS/JS，不依赖外部服务；不含账号登录、多人协作、重复提醒、优先级、搜索、排序 | T06 | 全部（`requirements.txt` 仅 Flask；`templates/`、`static/` 无外部 URL；无登录/搜索/排序/优先级/重复提醒代码与字段） | `tests/test_nfr001_stack.py`（47）、`tests/test_qa_acceptance.py::Nfr001ScopeAcceptanceTests`（7） | `docs/evidence/T09-acceptance-cases.md` §3.6、`docs/design/01-architecture.md` §1.3 | `python -m pytest tests/test_nfr001_stack.py -q` |

---

## 2. 验收标准级追溯（15 条验收标准 → 用例 → 证据）

> 验收标准编号沿用 `docs/evidence/T09-verification-report.md` §2 的 15 条；「用例」列为 `tests/test_qa_acceptance.py` 的 AC 编号（可单独复现：`python -m pytest tests/test_qa_acceptance.py::<类>::<方法> -v`）。

### 2.1 FR-001（4 条）

| # | 验收标准 | 用例 | 实现位置 | 复核命令 |
|---|---|---|---|---|
| 1 | 任务列表能显示任务 | AC-01 | `GET /api/tasks` → `service.list_tasks` | `python -m pytest tests/test_qa_acceptance.py -q -k ac_01` |
| 2 | 创建后任务出现在列表中 | AC-02 | `POST /api/tasks` → `service.create_task` | `... -k ac_02` |
| 3 | 编辑后标题、备注和提醒时间更新 | AC-03、AC-03b | `PUT /api/tasks/<id>` → `service.update_task` | `... -k ac_03` |
| 4 | 删除后任务不再显示 | AC-04 | `DELETE /api/tasks/<id>` → `service.delete_task` | `... -k ac_04` |

补充（界面层与异常路径）：AC-05（页面增删改入口钩子）、AC-06（非法输入 400 + 中文 message）。

### 2.2 FR-002（3 条）

| # | 验收标准 | 用例 | 实现位置 | 复核命令 |
|---|---|---|---|---|
| 5 | 勾选完成后显示已完成并持久化 | AC-07 | `PATCH /api/tasks/<id>/completion` → `service.set_completed` | `... -k ac_07` |
| 6 | 再次操作可恢复未完成 | AC-08 | 同上（`completed: false`） | `... -k ac_08` |
| 7 | 刷新与重启后状态保持 | AC-09、AC-10 | `todo/db.py` 持久化 + `todo/schema.sql` | `... -k "ac_09 or ac_10"` |

补充（界面层）：AC-11（复选框、状态徽标「已完成/未完成」、`done` 行样式）。

### 2.3 FR-003（3 条）

| # | 验收标准 | 用例 | 实现位置 | 复核命令 |
|---|---|---|---|---|
| 8 | 任务可保存一个提醒时间 | AC-12 | `POST/PUT /api/tasks` 的 `remind_at` 字段 | `... -k ac_12` |
| 9 | 页面打开时到点只触发一次页内提醒并尝试浏览器通知 | AC-13、AC-14、AC-18 | `service.list_due_reminders`/`ack_reminder` + `static/app.js::fireReminder` | `... -k "ac_13 or ac_14 or ac_18"`；`node tests/js/reminder_harness.js` |
| 10 | 关闭页面不触发，重新打开不补发过期提醒 | AC-16、AC-19、AC-18 | `service.consume_expired_reminders` + `static/app.js::init`（先消费后轮询） | `... -k "ac_16 or ac_19"` |

补充：AC-15（未到点不触发）、AC-17（已完成任务不提醒）。

### 2.4 FR-004（2 条）

| # | 验收标准 | 用例 | 实现位置 | 复核命令 |
|---|---|---|---|---|
| 11 | 应用可在 `127.0.0.1:5050` 打开中文页面 | AC-20、AC-21、AC-23 | `app.py` 默认 host/port + `templates/index.html` | `... -k "ac_20 or ac_21 or ac_23"` |
| 12 | 任务保存在 SQLite 文件，重启 Flask 进程后任务和完成状态仍在 | AC-22、AC-23 | `todo/db.py` + `todo/schema.sql` | `... -k "ac_22 or ac_23"`；`python tests/smoke_server.py` |

### 2.5 FR-005（2 条）

| # | 验收标准 | 用例 | 实现位置 | 复核命令 |
|---|---|---|---|---|
| 13 | README 提供启动步骤 | AC-24、AC-25 | `README.md` §2/§3/§3.1 | `python -m pytest tests/test_readme.py -q`；`python tests/qa_startup_check.py` |
| 14 | `python -m pytest -q` 通过，覆盖增删改、完成切换、持久化、页面打开时的提醒逻辑 | AC-26、AC-27 | `tests/`（10 模块 238 用例） | `python -m pytest -q` |

### 2.6 NFR-001（1 条）

| # | 验收标准 | 用例 | 实现位置 | 复核命令 |
|---|---|---|---|---|
| 15 | 仅 Flask + SQLite + 原生前端；无外部服务；不含登录、多人协作、重复提醒、优先级、搜索、排序 | AC-28、AC-29、AC-30、AC-31、AC-32、AC-33、AC-34 | `requirements.txt`、`templates/`、`static/`、`todo/schema.sql`、`app.url_map` | `python -m pytest tests/test_nfr001_stack.py -q`；`... -k "ac_28 or ac_29 or ac_30 or ac_31 or ac_32 or ac_33 or ac_34"` |

**NFR-001 七条验收用例逐条对照**

| 用例 | 验收语句 | 断言要点 | 复核命令 |
|---|---|---|---|
| AC-28 | 仅使用 Flask（依赖面） | `requirements.txt` 非注释行仅 1 行且以 `flask` 开头 | `... -k ac_28` |
| AC-29 | 原生 HTML/CSS/JS | 页面无 react/vue/angular/jquery/bootstrap/cdn；`app.js` 无 `import`/`require`/`XMLHttpRequest`/`WebSocket`；无 `package.json`/`node_modules`/构建配置 | `... -k ac_29` |
| AC-30 | 不要求登录 | 无凭据 `GET /api/tasks` 200、`POST /api/tasks` 201；响应无 `Set-Cookie`；页面无「登录/注册/密码/账号」 | `... -k ac_30` |
| AC-31 | 不依赖外部服务 | 6 个源码文件除回环地址外无 `http(s)://`；后端无 `requests`/`httpx`/`urlopen`/`smtplib`/`boto3` | `... -k ac_31` |
| AC-32 | 不含重复提醒/优先级/搜索/排序 | schema 无 `repeat/recur/cron/priority/urgent/sort_order`；页面无「搜索/排序/优先级」与 `type="search"`；`app.js` 无 `.sort(` | `... -k ac_32` |
| AC-33 | 路由表无多余功能接口 | `app.url_map` 严格等于契约 11 条（含 `/static/<path:filename>`） | `... -k ac_33` |
| AC-34 | 任务字段严格等于契约 | 附带 `priority/repeat/owner` 额外字段仍 201，返回字段集合严格等于 8 个契约字段 | `... -k ac_34` |

---

## 3. 设计契约 → 实现 → 测试 追溯

| 契约条目 | 契约文档 | 实现 | 测试 |
|---|---|---|---|
| 统一响应包络 `{ok,data}` / `{ok,error}` | DD-02 §1.1 | `app.py::ok` / `app.py::fail` | `tests/test_tasks_api.py::ErrorEnvelopeTests`（`test_unknown_route_returns_json_404`、`test_method_not_allowed_returns_json_405`、`test_error_message_is_chinese`） |
| 5 类错误码 + 中文 message | DD-02 §1.2 | `todo/service.py` 的 `TodoError` 体系 + `app.py` 错误映射 | `tests/test_tasks_api.py`、`tests/test_completion.py::CompletionValidationTests`、`tests/test_fr004_persistence.py::ChineseUiTests` |
| Task 资源模型 8 字段 | DD-02 §1.3 | `todo/service.py::row_to_task` | `tests/test_qa_acceptance.py::AC-34`（字段集合严格相等） |
| 列表固定排序 `completed ASC, id DESC` | DD-02 §3.1 | `todo/service.py::list_tasks` | `tests/test_tasks_api.py::TaskListTests`（`test_list_order_is_completed_asc_then_id_desc`） |
| `PUT` 部分更新 + `remind_at` 重置语义 | DD-02 §3.4 | `todo/service.py::update_task` | `tests/test_tasks_api.py::TaskUpdateTests`（`test_update_is_partial`、`test_update_can_clear_remind_at`）、`tests/test_reminders.py`（TC-14） |
| 完成状态幂等 | DD-02 §3.6 | `todo/service.py::set_completed` | `tests/test_completion.py::CompletionIdempotencyTests`（TC-08） |
| 完成状态不影响 `reminded_at` | DD-03 §2.2 | `todo/service.py::set_completed` | `tests/test_reminders.py::test_completion_toggle_keeps_reminded_at` |
| 到点判定式（唯一权威） | DD-03 §2.4 | `todo/service.py::list_due_reminders` | `tests/test_reminders.py::ReminderDueTests`（TC-09/11/13；`test_due_is_pure_query`、`test_due_ordering`） |
| ack 幂等 + 多标签页并发安全 | DD-03 §4 | `todo/service.py::ack_reminder`（条件 UPDATE + 回读） | `tests/test_reminders.py::ReminderAckTests`（TC-10；`test_ack_does_not_change_updated_at`） |
| 过期静默消费（含已完成任务） | DD-02 §4.3 | `todo/service.py::consume_expired_reminders` | `tests/test_reminders.py`（TC-12；`test_consume_expired_includes_completed_tasks`、`test_consume_expired_does_not_return_reminder_content`） |
| 前端提醒流程（先消费 → 列表 → 权限 → 轮询） | DD-02 §5 | `static/app.js::init` / `pollReminders` / `fireReminder` | `tests/test_reminder_frontend.py`（`test_js_consumes_expired_before_polling`、`test_js_acks_after_showing_reminder`、`test_reminder_harness_passes`）+ `tests/js/reminder_harness.js` |
| `tasks` 表 DDL + 部分索引 + CHECK | DD-03 §1.2 | `todo/schema.sql` | `tests/test_fr004_persistence.py::SchemaContractTests`（`test_tasks_table_columns_match_ddl`、`test_remind_index_exists`、`test_completed_check_constraint_rejects_other_values`） |
| 不变量 INV-1~INV-6 | DD-03 §2.5 | `todo/service.py`（`remind_at IS NULL ⇒ reminded_at IS NULL` 等） | `tests/test_reminders.py::ReminderInvariantTests`（`test_inv1_remind_at_null_implies_reminded_at_null`、`test_inv2_reminded_at_not_null_implies_remind_at_not_null`、`test_inv3_reminded_task_never_due_again`、`test_inv6_deleted_task_not_in_any_response`） |
| 固定地址 `127.0.0.1:5050` | DD-01 ADR-06 | `app.py::DEFAULT_HOST`/`DEFAULT_PORT` | `tests/test_fr004_persistence.py::FixedAddressTests`（TC-16；`test_module_defaults_are_loopback_5050`、`test_app_config_defaults_are_loopback_5050`） |
| 仅回环、无鉴权 | DD-01 ADR-07 | `app.py::resolve_host`（非回环拒绝） | `tests/test_fr004_persistence.py::FixedAddressTests`（`test_main_uses_loopback_5050_by_default`）、`tests/test_qa_acceptance.py::AC-30` |
| `TODO_DB_PATH` 注入 | DD-01 ADR-05 | `todo/db.py::resolve_db_path` | `tests/test_fr004_persistence.py::DefaultDbPathTests`（`test_default_db_path_is_data_todo_db`、`test_env_var_overrides_db_path`、`test_resolve_db_path_priority`） |

---

## 4. 测试用例编号（TC-01~TC-19）→ 落地位置

> TC 编号来自 `docs/design/02-api-contract.md` §6（T07 落地，T08/T09 复核）。

| TC | 覆盖需求 | 落地测试文件 | 关键用例 |
|---|---|---|---|
| TC-01 | FR-001 | `tests/test_tasks_api.py` | `TaskCreateTests`（`test_create_task_appears_in_list`、`test_create_with_only_title_uses_defaults`） |
| TC-02 | FR-001 | `tests/test_tasks_api.py` | `TaskCreateTests`（`test_create_rejects_empty_title`、`test_create_rejects_too_long_title`） |
| TC-03 | FR-001 | `tests/test_tasks_api.py` | `TaskUpdateTests`（`test_update_title_note_and_remind_at`、`test_update_is_partial`） |
| TC-04 | FR-001 | `tests/test_tasks_api.py` | `TaskDeleteTests`（`test_delete_removes_task_from_list`、`test_deleted_task_returns_404_on_get`） |
| TC-05 | FR-001 | `tests/test_tasks_api.py` | `TaskReadTests`（`test_get_missing_task_returns_404`）、`TaskUpdateTests`（`test_update_missing_task_returns_404`）、`TaskDeleteTests`（`test_delete_missing_task_returns_404`） |
| TC-06 | FR-002 | `tests/test_completion.py` | `CompletionToggleTests`（`test_completed_state_is_written_to_sqlite_file` 直读 SQLite `completed = 1`） |
| TC-07 | FR-002 | `tests/test_completion.py` | `CompletionRestoreTests`（`test_restore_to_open`、`test_toggle_back_and_forth_multiple_times`） |
| TC-08 | FR-002 | `tests/test_completion.py` | `CompletionIdempotencyTests`（`test_repeat_completed_true_is_idempotent`、`test_completion_updates_updated_at`） |
| TC-09 | FR-003 | `tests/test_reminders.py` | `test_tc09_due_returns_task_when_time_reached`、`test_tc09_due_at_exact_current_minute` |
| TC-10 | FR-003 | `tests/test_reminders.py` | `test_tc10_ack_marks_reminded_and_removes_from_due`、`test_tc10_ack_is_idempotent` |
| TC-11 | FR-003 | `tests/test_reminders.py` | `test_tc11_future_reminder_not_due`、`test_tc11_task_without_remind_at_never_due` |
| TC-12 | FR-003 | `tests/test_reminders.py` | `test_tc12_consume_expired_marks_and_returns_count`（`consumed >= 1` 后 `due` 为空） |
| TC-13 | FR-003 | `tests/test_reminders.py` | `test_tc13_completed_task_not_due`、`test_tc13_restored_task_becomes_due_again` |
| TC-14 | FR-003 | `tests/test_reminders.py` | `test_tc14_changing_remind_at_resets_reminded_at`、`test_tc14_same_remind_at_keeps_reminded_at` |
| TC-15 | FR-004 | `tests/test_persistence.py` | `test_tasks_survive_app_restart`、`test_edit_and_delete_survive_app_restart` |
| TC-16 | FR-004 | `tests/test_fr004_persistence.py` | `FixedAddressTests`（`test_module_defaults_are_loopback_5050`、`test_app_config_defaults_are_loopback_5050`） |
| TC-17 | FR-004 | `tests/test_page.py`、`tests/test_fr004_persistence.py` | `PageTests.test_index_page_is_chinese`、`ChineseUiTests`（`test_index_page_is_chinese`、`test_api_error_messages_are_chinese`） |
| TC-18 | NFR-001 | `tests/test_nfr001_stack.py` | 无外部资源引用断言（47 个用例） |
| TC-19 | FR-005 | 全量套件 | `python -m unittest discover -s tests -t .` 全绿（等价于 `python -m pytest -q`） |

---

## 5. 证据文档索引

| 文档 | 内容 | 对应任务 |
|---|---|---|
| `docs/design/01-architecture.md` | 架构基线、组件边界、7 条 ADR、需求追溯矩阵、失败路径 | T01 |
| `docs/design/02-api-contract.md` | 接口契约（10 条路由、错误码、Task 模型、提醒流程、TC-01~TC-19） | T01 |
| `docs/design/03-data-and-state.md` | DDL、字段映射、时间格式、状态机、不变量、提醒一次性语义、事务 | T01 |
| `docs/design/04-review-record.md` | 评审检查项 R-01~R-10、发现 F-01~F-09 | T01 |
| `docs/evidence/T02-fr001-evidence.md` | FR-001 逐条验收证据 | T02 |
| `docs/evidence/T03-fr002-evidence.md` | FR-002 逐条验收证据 | T03 |
| `docs/evidence/T04-fr003-evidence.md` | FR-003 逐条验收证据 | T04 |
| `docs/evidence/T05-fr004-evidence.md` | FR-004 逐条验收证据 | T05 |
| `docs/evidence/T07-fr005-evidence.md` | FR-005 逐条验收证据 | T07 |
| `docs/evidence/T08-fr005-test-report.md` | FR-005 验证测试报告（含缺陷 D-01） | T08 |
| `docs/evidence/T09-acceptance-cases.md` | 35 条独立验收用例（输入/预期/实际/证据） | T09 |
| `docs/evidence/T09-verification-report.md` | 验证报告（15 条验收标准逐条结论、质量门） | T09 |
| `docs/delivery/README.md` | 交付文档（安装/配置/接口/限制/错误处理/验证入口/升级回滚） | T10 |
| `docs/delivery/requirements-traceability.md` | 本文件：需求追溯索引 | T10 |

---

## 6. 复核清单（逐条打勾即可完成一次独立复核）

- [ ] `python -m pytest -q` → `238 passed, 8 subtests passed`（退出码 0）
- [ ] `python tests/qa_startup_check.py` → 全部 PASS（需 5050 空闲）
- [ ] `python tests/smoke_server.py` → 末行「FR-004 重启持久化 -> OK」（需 5050 空闲）
- [ ] `node tests/js/reminder_harness.js` → 「共 23 项断言，失败 0 项」
- [ ] `python docs/delivery/check_delivery.py` → 交付文档自检通过
- [ ] `python docs/design/check_design.py` → 设计自检通过
- [ ] 按 `docs/delivery/README.md` §8.3 手工验收脚本走一遍（9 步）
- [ ] 6 条需求在 §1 总表中均有「实现位置 + 自动化证据 + 复核命令」
- [ ] 15 条验收标准在 §2 中均有对应用例编号
