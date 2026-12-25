# T09 · 验证用例与证据包（需求：Test，6 条需求）

- 任务：T09 验证 需求：Test（6 条需求）
- 验证方法：**Test**（黑盒功能验证 + 真实进程/真实文件/真实前端执行的行为验证）
- 验证对象：T02（FR-001）、T03（FR-002）、T04（FR-003）、T05（FR-004）、T06（NFR-001）、T07（FR-005）
- 覆盖需求：FR-001、FR-002、FR-003、FR-004、FR-005、NFR-001
- 用例总数：**35 条**（`tests/test_qa_acceptance.py`，AC-01 ~ AC-34，其中 AC-03b 为补充用例）
- 结论：**35/35 通过，0 失败，0 跳过**（详见 `docs/evidence/T09-verification-report.md`）

---

## 1. 验证环境与版本（可复现基线）

| 项 | 值 |
|---|---|
| 操作系统 | Windows 11（`Windows-11-10.0.26100-SP0`） |
| Python | 3.14.5（MSC v.1944, 64-bit） |
| Flask | 3.1.3 |
| SQLite | 3.50.4（Python 标准库 `sqlite3`，无 ORM） |
| Node.js | v26.14.0（仅用于真实执行 `static/app.js` 的提醒行为夹具） |
| 测试框架 | pytest 9.2.0（`python -m pytest -q`）+ 标准库 unittest（同一套用例） |
| 应用地址 | `http://127.0.0.1:5050`（固定，回环） |
| 数据隔离 | 每个用例使用 `tempfile` 下独立 SQLite 文件（`tests/support.py::AppTestCase`）；真实进程用例用 `TODO_DB_PATH` 指向临时库，**不触碰 `data/todo.db`** |
| 复现命令 | `python -m pytest tests/test_qa_acceptance.py -q`（35 passed） |

## 2. 验证方法说明（四类证据手段）

| 手段 | 说明 | 用于 |
|---|---|---|
| **M1 接口黑盒** | Flask `test_client` 走真实路由 → 服务层 → SQLite 文件，断言状态码、统一包络 `{ok,data}`/`{ok,error}`、中文 message | FR-001、FR-002、FR-003、NFR-001 |
| **M2 直读 SQLite 文件** | 用 `sqlite3.connect(db_path)` 直接查表，确认数据真的落库（不是仅内存回显） | FR-001、FR-002、FR-003 |
| **M3 真实进程** | `subprocess` 启动 `python app.py`（`TODO_DB_PATH` 指向临时库），用标准库 `urllib` 走真实 HTTP；终止进程后重启再读 | FR-002（AC-10）、FR-004（AC-23） |
| **M4 真实前端执行** | `node tests/js/reminder_harness.js` 在最小 DOM 桩 + 内存版服务端下**真实执行 `static/app.js`**，断言横幅文案、`Notification` 调用次数、`remind-ack` 调用次数 | FR-003（AC-18、AC-19） |

> 设计原则：**不复用实现方（T02–T07）的断言口径**。每条验收语句都重新设计输入数据与预期结果，
> 并优先选择「实现方未使用过的输入」（例如 FR-001 用「买牛奶/写周报」、FR-002 用 4 次交替切换、
> FR-003 用 `2020-01-01T09:00` 过期提醒 + `+2 分钟` 未来提醒）。

## 3. 用例清单（输入 / 预期 / 实际 / 证据）

> 证据列 = `tests/test_qa_acceptance.py` 中的用例方法名（可用 `python -m pytest tests/test_qa_acceptance.py::<类>::<方法> -v` 单独复现）。

### 3.1 FR-001 · 任务列表 / 新增 / 编辑 / 删除

| 用例 | 验收语句 | 输入数据 | 预期结果 | 实际结果 | 证据 |
|---|---|---|---|---|---|
| AC-01 | 任务列表能显示任务 | 新增「买牛奶/两盒」与「写周报/周五前提交/2030-05-01T09:00」后 `GET /api/tasks` | 200；`ok=true`；两条标题都在；每项含 `id/title/note/remind_at/completed` | 通过：标题集合 `['买牛奶','写周报']`，字段齐全 | `Fr001TaskCrudAcceptanceTests::test_ac_01_list_shows_existing_tasks` |
| AC-02 | 创建后任务出现在列表中 | `POST /api/tasks {"title":"QA 新增任务","note":"来自 T09","remind_at":"2030-06-01T08:30"}` | 201；返回体字段与入参一致；`completed=false`；随后列表含该 id | 通过：201，列表 `[id]` 与创建 id 一致 | `...::test_ac_02_created_task_appears_in_list` |
| AC-03 | 编辑后标题、备注和提醒时间更新 | `PUT /api/tasks/<id> {"title":"新标题","note":"新备注","remind_at":"2030-12-31T23:59"}`（原值：旧标题/旧备注/2030-01-01T07:00） | 200；三字段全部更新；`id` 不变；列表回读一致；**直读 SQLite** 行值为 `('新标题','新备注','2030-12-31T23:59')` | 通过：接口回显、列表回读、SQLite 直读三处一致 | `...::test_ac_03_edit_updates_title_note_and_remind_at` |
| AC-03b | 编辑可清除提醒时间（补充） | `PUT {"remind_at": null}` | 200；`remind_at=null`；列表回读为 `null` | 通过 | `...::test_ac_03b_edit_can_clear_remind_at` |
| AC-04 | 删除后任务不再显示 | 新增「保留任务」「待删除任务」→ `DELETE /api/tasks/<待删除 id>` | 200 `ok=true`；列表只剩保留任务；`GET /api/tasks/<id>` → 404 `NOT_FOUND`；SQLite `COUNT(*)=1` | 通过：列表、详情、SQLite 三处均确认已删除 | `...::test_ac_04_deleted_task_no_longer_listed` |
| AC-05 | 界面提供增删改入口（界面层） | `GET /` + 读 `static/app.js` | 页面含 `task-form/task-list/title/note/remind_at/cancel-edit/list-empty` 钩子与中文文案；`app.js` 含 POST/PUT/DELETE 调用与「编辑/删除/保存修改」文案 | 通过 | `...::test_ac_05_page_exposes_crud_ui_hooks` |
| AC-06 | 非法输入被拒绝且提示中文（异常路径） | `{"title":"   "}`；`{"title":"格式错误","remind_at":"2030/01/01 09:00"}` | 均 400；`error.code=VALIDATION_ERROR`；message 分别为「标题不能为空」「提醒时间格式应为 YYYY-MM-DDTHH:MM」；列表仍为空 | 通过：两条均 400 且未写入任何任务 | `...::test_ac_06_validation_rejects_bad_input_with_chinese_message` |

### 3.2 FR-002 · 完成状态切换与持久化

| 用例 | 验收语句 | 输入数据 | 预期结果 | 实际结果 | 证据 |
|---|---|---|---|---|---|
| AC-07 | 勾选完成后显示已完成并持久化 | `PATCH /api/tasks/<id>/completion {"completed": true}` | 200；返回 `completed=true`；列表回读 `true`；**直读 SQLite** `completed = 1` | 通过：接口与 SQLite 均为已完成 | `Fr002CompletionAcceptanceTests::test_ac_07_check_completed_persists` |
| AC-08 | 再次操作可恢复未完成 | 同一任务依次 `true → false → true → false` | 每次 200 且回显与请求一致；列表回读一致；最终 SQLite `completed = 0` | 通过：4 次切换全部一致，落库为 0 | `...::test_ac_08_uncheck_restores_not_completed` |
| AC-09 | 刷新后状态保持 | 一条已完成 + 一条未完成；连续两次 `GET /api/tasks`；再用同一 `db_path` **重建 `create_app`** 读取 | 两次读取映射均为 `{已完成任务: True, 未完成任务: False}`；重建实例后一致 | 通过：刷新与实例重建后状态不变 | `...::test_ac_09_state_survives_refresh` |
| AC-10 | 重启后状态保持（真实子进程） | 子进程 A：新增两条 + 勾选完成一条后退出；子进程 B：同一 `TODO_DB_PATH` 重新启动读取 | B 输出 `QA已完成\|True`、`QA未完成\|False`、`QA_READ_OK 2`；SQLite 文件存在且非空 | 通过：真实进程重启后完成状态保持 | `...::test_ac_10_state_survives_real_process_restart` |
| AC-11 | 界面显示完成状态（界面层） | 读 `static/app.js` / `static/app.css` | 存在 `checkbox.type='checkbox'`、`checkbox.checked = !!task.completed`、`'/completion'`、`'已完成' : '未完成'`、`' done'` 行样式；CSS 含 `.task-status`、`.task-checkbox` | 通过 | `...::test_ac_11_completion_ui_shows_status` |

### 3.3 FR-003 · 一次性提醒

| 用例 | 验收语句 | 输入数据 | 预期结果 | 实际结果 | 证据 |
|---|---|---|---|---|---|
| AC-12 | 任务可保存一个提醒时间 | `POST {"title":"提醒任务","remind_at":"2030-07-07T07:07"}` | 201；`remind_at` 原样保存；`reminded_at=null`；详情回读一致；SQLite 行 `('2030-07-07T07:07', None)` | 通过 | `Fr003ReminderAcceptanceTests::test_ac_12_task_can_store_one_remind_at` |
| AC-13 | 到点只触发一次（服务端裁决） | 任务 `remind_at=2020-01-01T09:00`（已过期）→ 连续两次 `GET /api/reminders/due` → `POST /remind-ack` → 再 `due` | 前两次 `due` 均返回该任务且 `reminded_at` 仍为 `null`（纯查询）；ack 后 `reminded_at` 非空；再 `due` 返回 `[]` | 通过：ack 前可轮询、ack 后不再返回（一次性） | `...::test_ac_13_due_reminder_returned_once_then_acked` |
| AC-14 | 重复 ack 幂等 | 同一任务连续两次 `POST /remind-ack` | 两次返回的 `reminded_at` 完全相同（首次触发时间不被覆盖） | 通过 | `...::test_ac_14_ack_is_idempotent` |
| AC-15 | 未到点不触发 | `remind_at = 当前时间 + 2 分钟` | `GET /api/reminders/due` 返回 `[]` | 通过（用 +2 分钟规避分钟粒度边界抖动） | `...::test_ac_15_future_reminder_not_due` |
| AC-16 | 关闭页面期间到点 → 重新打开不补发 | 过期任务 `2020-01-01T09:00` → `POST /api/reminders/consume-expired` → `due` → 再消费一次 | 首次 `consumed=1`；`due` 返回 `[]`；`reminded_at` 非空且 `remind_at` 未被清除；再次消费 `consumed=0` | 通过：过期提醒被静默消费，重开页面不会补发 | `...::test_ac_16_expired_reminder_consumed_silently_on_reopen` |
| AC-17 | 已完成任务不提醒 | 过期提醒任务先 `PATCH completion true` | `due` 返回 `[]` | 通过 | `...::test_ac_17_completed_task_does_not_remind` |
| AC-18 | 页面打开时到点只触发一次页内提醒并尝试浏览器通知 | `node tests/js/reminder_harness.js`（真实执行 `static/app.js`） | 夹具退出码 0、输出「失败 0 项」；含 `S1 页内横幅显示中文提醒文案`、`S1 浏览器通知被调用一次`、`S1 remind-ack 只调用一次`、`S1 多轮轮询后通知仍只触发一次`、`S3 过期提醒不弹横幅`、`S3 过期提醒被静默消费` 等 PASS 行 | 通过：23 项断言，失败 0 项 | `...::test_ac_18_frontend_fires_once_and_attempts_notification` |
| AC-19 | 关闭页面不触发（无后台调度） | 读 `static/app.js` 与后端源码 | 前端仅由 `setInterval(pollReminders, REMINDER_POLL_MS)`（默认 5000ms）驱动；后端无 `threading/Timer/apscheduler/asyncio` 等后台调度；`init()` 中 `CONSUME_EXPIRED` 早于 `startReminderPolling()` | 通过：提醒完全由页面内轮询驱动，页面关闭即无触发源 | `...::test_ac_19_frontend_has_no_trigger_when_page_closed` |

### 3.4 FR-004 · 固定地址 + 中文界面 + SQLite 持久化

| 用例 | 验收语句 | 输入数据 | 预期结果 | 实际结果 | 证据 |
|---|---|---|---|---|---|
| AC-20 | 固定运行在 127.0.0.1:5050 | 读 `app.DEFAULT_HOST/DEFAULT_PORT` 与 `resolve_host()/resolve_port()`（无环境变量） | `127.0.0.1` / `5050` | 通过 | `Fr004RuntimeAcceptanceTests::test_ac_20_default_address_is_loopback_5050` |
| AC-21 | 界面为中文 | `GET /` | 200；含 `lang="zh-CN"`、「每日待办」、「任务列表」 | 通过 | `...::test_ac_21_chinese_page_served` |
| AC-22 | 默认 SQLite 文件为 `data/todo.db` | `todo.db.DEFAULT_DB_PATH` / `resolve_db_path()`（无 `TODO_DB_PATH`） | 路径以 `data/todo.db` 结尾 | 通过 | `...::test_ac_22_default_sqlite_file_is_data_todo_db` |
| AC-23 | 重启 Flask 进程后任务与完成状态仍在（真实端口） | 真实启动 `python app.py`（`TODO_DB_PATH` 临时库）→ `GET /` → `POST /api/tasks` → `PATCH completion true` → 终止进程 → 再次启动 → `GET /api/tasks` | 首页 200 且 `lang="zh-CN"`；创建 201；勾选 200；SQLite 文件落盘非空；重启后列表仍有 1 条、`completed=true`、`remind_at` 保持 | 通过：真实 HTTP + 真实进程重启，数据与完成状态保持 | `...::test_ac_23_real_server_restart_keeps_tasks_and_completion` |

### 3.5 FR-005 · README + 自动化测试

| 用例 | 验收语句 | 输入数据 | 预期结果 | 实际结果 | 证据 |
|---|---|---|---|---|---|
| AC-24 | README 提供启动步骤 | 读 `README.md` | 含 `python app.py`、`http://127.0.0.1:5050`、`pip install -r requirements.txt`、`python -m pytest -q`、`TODO_DB_PATH`、`data/todo.db` 与「启动」章节 | 通过 | `Fr005ReadmeAndSuiteAcceptanceTests::test_ac_24_readme_has_startup_steps` |
| AC-25 | README 说明测试覆盖 | 读 `README.md` | 列出 `tests/test_tasks_api.py`、`tests/test_completion.py`、`tests/test_persistence.py`、`tests/test_reminders.py`；提及 FR-001~FR-005 与 NFR-001 | 通过 | `...::test_ac_25_readme_documents_test_coverage` |
| AC-26 | 四类逻辑各有测试文件 | 检查 4 个测试文件存在且含 `def test_`；前端夹具存在并被引用 | 全部存在且非空；`tests/test_reminder_frontend.py` 引用 `reminder_harness.js` | 通过 | `...::test_ac_26_test_suite_covers_four_required_areas` |
| AC-27 | `python -m pytest -q` 可收集全量用例 | `python -m pytest --collect-only -q` | 退出码 0；输出含 4 个关键测试文件与本验收文件 | 通过 | `...::test_ac_27_pytest_collects_whole_suite` |

### 3.6 NFR-001 · 技术栈与范围约束

| 用例 | 验收语句 | 输入数据 | 预期结果 | 实际结果 | 证据 |
|---|---|---|---|---|---|
| AC-28 | 仅使用 Flask（依赖面） | 读 `requirements.txt` | 非注释行仅 1 行且以 `flask` 开头 | 通过 | `Nfr001ScopeAcceptanceTests::test_ac_28_only_flask_dependency` |
| AC-29 | 原生 HTML/CSS/JS | 读 `templates/index.html`、`static/app.js`；检查仓库根 | 页面含 `<!DOCTYPE html>`、无 react/vue/angular/jquery/bootstrap/cdn；`app.js` 无 `import `/`require(`/`XMLHttpRequest`/`WebSocket`；无 `package.json`/`node_modules`/构建配置 | 通过 | `...::test_ac_29_frontend_is_native` |
| AC-30 | 不要求登录 | 无凭据 `GET /api/tasks`、`POST /api/tasks`；`GET /` | 200 / 201；响应无 `Set-Cookie`；页面无「登录/注册/密码/账号」 | 通过 | `...::test_ac_30_no_login_required` |
| AC-31 | 不依赖外部服务 | 正则扫描 6 个源码文件的外部 URL；扫描后端出网调用 | 除回环地址外无 `http(s)://`；无 `requests./httpx./urlopen/smtplib/boto3` | 通过 | `...::test_ac_31_no_external_service_dependency` |
| AC-32 | 不含重复提醒/优先级/搜索/排序 | 读 `todo/schema.sql`、`templates/index.html`、`static/app.js` | schema 无 `repeat/recur/cron/priority/urgent/sort_order`；页面无「搜索/排序/优先级」与 `type="search"`；`app.js` 无「搜索/排序/优先级」与 `.sort(` | 通过 | `...::test_ac_32_no_repeat_priority_search_sort` |
| AC-33 | 路由表无多余功能接口 | `app.url_map` 全量枚举 | 严格等于契约 11 条（含 `/static/<path:filename>`），无登录/协作/搜索/排序路由 | 通过 | `...::test_ac_33_route_table_has_no_extra_features` |
| AC-34 | 任务字段严格等于契约 | `POST /api/tasks` 附带 `priority/repeat/owner` 额外字段 | 201；返回对象字段集合严格等于 `{id,title,note,remind_at,completed,reminded_at,created_at,updated_at}`（额外字段被忽略） | 通过 | `...::test_ac_34_task_payload_has_exactly_contract_fields` |

## 4. 证据归档位置

| 证据 | 位置 |
|---|---|
| 本用例/证据包 | `docs/evidence/T09-acceptance-cases.md` |
| 验证报告（结论、偏差、门禁） | `docs/evidence/T09-verification-report.md` |
| 独立验收测试代码（35 条） | `tests/test_qa_acceptance.py` |
| 前端提醒行为夹具（23 项断言） | `tests/js/reminder_harness.js` |
| 启动方式实测脚本 | `tests/qa_startup_check.py` |
| 实现方逐条证据（T02–T07） | `docs/evidence/T02-fr001-evidence.md`、`T03-fr002-evidence.md`、`T04-fr003-evidence.md`、`T05-fr004-evidence.md`、`T07-fr005-evidence.md` |
| 设计契约（判定式/状态机/DDL） | `docs/design/02-api-contract.md`、`docs/design/03-data-and-state.md` |
