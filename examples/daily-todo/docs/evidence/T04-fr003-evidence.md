# T04 · FR-003 实现与逐条验收证据

- 任务：T04 实现 FR-003（一次性日期时间提醒）
- 需求原文：系统必须允许为每个任务保存一个一次性日期时间提醒。页面保持打开时，到达提醒时间应触发一次页内提醒，并在浏览器允许时发送浏览器通知；关闭页面期间不触发，重新打开页面后不补发已经过期的提醒；同一次提醒不得重复触发。
- 契约来源：`docs/design/02-api-contract.md` §4（提醒接口）、§5（前端提醒流程）；`docs/design/03-data-and-state.md` §2.3（提醒状态迁移表）、§2.4（`due` 判定式）、§2.5（不变量）、§3（一次性语义）、§4（事务与并发）
- 验证命令：
  - `python -m unittest discover -s tests -t .` → **126 个用例全绿**（FR-003 新增 51 个：接口 42 + 前端契约 8 + 前端行为 1）
  - `python -m unittest tests.test_reminders -v` → 42 个用例全绿
  - `python -m unittest tests.test_reminder_frontend -v` → 9 个用例全绿
  - `node tests/js/reminder_harness.js` → 23 项断言全通过（真实执行 `static/app.js`）
  - `python tests/smoke_server.py` → 真实进程冒烟通过（含 `due` / `remind-ack` / `consume-expired`）

---

## 1. 验收标准 → 实现 → 测试证据

| # | 验收标准 | 实现位置 | 自动化测试证据 | 结果 |
|---|---|---|---|---|
| 1 | 任务可保存一个提醒时间 | 数据层：`todo/schema.sql` 的 `tasks.remind_at`（`TEXT NULL`，格式 `YYYY-MM-DDTHH:MM`）；服务层：`service.validate_remind_at()`（正则 + `strptime` 双重校验，非法 → 400 `VALIDATION_ERROR`「提醒时间格式应为 YYYY-MM-DDTHH:MM」）、`create_task()` / `update_task()` 写入；路由：`POST /api/tasks`、`PUT /api/tasks/<id>`；界面：`templates/index.html` 的 `<input id="remind_at" type="datetime-local">` + `static/app.js` `readForm()` / `startEdit()` / `renderTask()`（「提醒时间：…」/「未设置提醒」） | `tests/test_reminders.py::ReminderSaveTests`：`test_create_task_with_remind_at_persists`（含直读 SQLite 断言）、`test_create_task_without_remind_at`、`test_update_task_sets_remind_at`、`test_update_task_clears_remind_at_and_resets_reminded_at`、`test_invalid_remind_at_rejected`（8 种非法取值子用例）、`test_remind_at_survives_restart` | 通过 |
| 2 | 页面打开时到点只触发一次页内提醒并尝试浏览器通知 | 服务端裁决：`service.list_due_reminders()`（判定式见 §2）、`service.ack_reminder()`（条件 UPDATE 幂等）；路由：`GET /api/reminders/due`、`POST /api/tasks/<id>/remind-ack`；前端：`static/app.js` `pollReminders()`（`setInterval`，间隔 `REMINDER_POLL_MS`，默认 5000，可被 `window.__TODO_CONFIG__.reminderPollMs` 覆盖）→ `fireReminder()`：`showBanner('提醒：' + title)`（`#reminder-banner` 横幅）+ `highlightTask()`（`.task-item.reminding` 高亮）+ `notifyBrowser()`（`Notification.permission === 'granted'` 时 `new Notification('提醒：' + title, { body: note })`）→ `POST /api/tasks/<id>/remind-ack` | 服务端：`ReminderDueTests.test_tc09_due_returns_task_when_time_reached`、`test_tc09_due_at_exact_current_minute`、`test_tc11_future_reminder_not_due`、`test_due_is_pure_query`、`test_due_ordering`、`test_due_skips_reminded_tasks`；`ReminderAckTests.test_tc10_ack_marks_reminded_and_removes_from_due`、`test_tc10_ack_is_idempotent`（重复 ack 3 次不改首次时间）、`test_ack_does_not_change_updated_at`。前端行为（真实执行 app.js）：`node tests/js/reminder_harness.js` 场景 S1「页内横幅显示中文提醒文案 / 浏览器通知被调用一次 / 通知标题与正文正确 / remind-ack 只调用一次 / 多轮轮询后通知仍只触发一次 / 多轮轮询后 ack 仍只调用一次 / 轮询间隔取自 `__TODO_CONFIG__`」、S2「未到点不触发」、S4「无 Notification 时静默降级为仅页内提醒」、S5「权限被拒时不发通知但仍有页内提醒」、S6「已完成任务不提醒」、S7「到点任务行被高亮」 | 通过 |
| 3 | 关闭页面不触发，重新打开不补发过期提醒 | 关闭页面：提醒判定完全依赖前端轮询（`setInterval`），页面关闭即无轮询 → 不触发（DD-03 §3.1 规则 2）；重新打开：`static/app.js` `init()` 先 `POST /api/reminders/consume-expired`（静默消费，不弹窗、不返回提醒内容），再 `loadTasks()`，再请求通知权限，最后才启动轮询；服务端 `service.consume_expired_reminders()` 单条 `UPDATE ... WHERE remind_at IS NOT NULL AND reminded_at IS NULL AND remind_at <= now`（含已完成任务，天然原子） | 服务端：`ReminderConsumeExpiredTests.test_tc12_consume_expired_marks_and_returns_count`（消费后 `due` 为空）、`test_consume_expired_ignores_future_reminders`、`test_consume_expired_includes_completed_tasks`（恢复未完成后也不补发）、`test_consume_expired_is_idempotent`、`test_consume_expired_does_not_return_reminder_content`、`test_consume_expired_skips_already_reminded`、`test_consume_expired_ignores_tasks_without_remind_at`。前端行为：夹具场景 S3「页面加载先调用 consume-expired / 过期提醒不弹横幅 / 过期提醒不发通知 / 过期提醒被静默消费 / 未对过期提醒 ack」；静态契约 `tests/test_reminder_frontend.py::test_js_consumes_expired_before_polling`（断言 `CONSUME_EXPIRED` 出现在 `startReminderPolling()` 之前） | 通过 |

> 界面层静态契约（`tests/test_reminder_frontend.py::ReminderFrontendContractTests`，8 个用例）：`test_js_calls_reminder_endpoints`、`test_poll_interval_constant_is_configurable`、`test_js_shows_in_page_reminder_banner`、`test_js_attempts_browser_notification`、`test_js_consumes_expired_before_polling`、`test_js_acks_after_showing_reminder`（断言先 `showBanner(` 再 `remind-ack`）、`test_html_has_reminder_banner_hook`、`test_css_styles_reminding_row`。

## 2. `due` 判定式与状态机一致性证据

`service.list_due_reminders()` 的 SQL 与 DD-03 §2.4 逐字一致：

```sql
SELECT id, title, note, remind_at FROM tasks
 WHERE remind_at IS NOT NULL
   AND reminded_at IS NULL
   AND completed = 0
   AND remind_at <= ?          -- now_minute = 服务端当前分钟 YYYY-MM-DDTHH:MM
 ORDER BY remind_at ASC, id ASC
```

| DD-03 §2.3 迁移 | 触发 | 期望 | 测试 |
|---|---|---|---|
| `NO_REMIND → PENDING` | `PUT {remind_at: "..."}` | `reminded_at = NULL` | `test_update_task_sets_remind_at` |
| `PENDING → FIRED` | 到点 + `POST remind-ack` | `reminded_at = now` | `test_tc10_ack_marks_reminded_and_removes_from_due` |
| `PENDING → FIRED` | 到点 + 页面加载 `consume-expired` | `reminded_at = now`（不弹窗） | `test_tc12_consume_expired_marks_and_returns_count` |
| `PENDING → PENDING` | `PUT {remind_at: 新值}` | `reminded_at = NULL`（可再次触发） | `test_tc14_changing_remind_at_resets_reminded_at` |
| `PENDING → PENDING` | `PUT {remind_at: 相同值}` | 无变化 | `test_tc14_same_remind_at_keeps_reminded_at` |
| `FIRED → PENDING` | `PUT {remind_at: 新值}` | `reminded_at = NULL` | `test_tc14_changing_remind_at_resets_reminded_at` |
| `FIRED → FIRED` | `PUT {remind_at: 相同值}` | 无变化 | `test_tc14_same_remind_at_keeps_reminded_at` |
| `FIRED → FIRED` | `POST remind-ack` | 幂等，不改 `reminded_at` | `test_tc10_ack_is_idempotent` |
| 任意 `→ NO_REMIND` | `PUT {remind_at: null}` | `reminded_at = NULL` | `test_update_task_clears_remind_at_and_resets_reminded_at` |
| `PENDING` 保留 | `PATCH completion {completed:true}` | 到点后 `due` 跳过 | `test_tc13_completed_task_not_due`、`test_tc13_restored_task_becomes_due_again` |

不变量（DD-03 §2.5）：`ReminderInvariantTests` 覆盖 INV-1 / INV-2 / INV-3 / INV-6；INV-4 由 `todo/schema.sql` 的 `CHECK (completed IN (0,1))` 保证（T02/T03 已覆盖）。

边界情形（DD-03 §3.3）：恰好等于当前分钟 → `test_tc09_due_at_exact_current_minute`；未来 1 分钟 → `test_tc11_future_reminder_not_due`；过期 3 天 → `test_tc12_consume_expired_marks_and_returns_count`；已完成到点 → `test_tc13_completed_task_not_due`；完成后恢复未完成且已过期 → `test_consume_expired_includes_completed_tasks`；改期到未来 → `test_tc14_changing_remind_at_resets_reminded_at`；提醒触发后刷新页面 → `test_reminded_at_survives_restart`（`reminded_at` 已写入，`due` 为空）。

## 3. 异常路径证据（质量门：异常路径有证据）

| 场景 | 期望 | 测试 |
|---|---|---|
| `remind_at` 格式非法（`2025-03-01 09:00` / 带秒 / 13 月 / 2 月 30 日 / 中文 / 空串 / 数字 / 布尔） | 400 `VALIDATION_ERROR`，message 含「提醒时间」 | `test_invalid_remind_at_rejected`（8 个子用例） |
| ack 不存在的任务 | 404 `NOT_FOUND`「任务不存在」 | `test_ack_unknown_task_returns_404` |
| ack 已删除的任务 | 404 `NOT_FOUND` | `test_ack_after_delete_returns_404` |
| ack 请求体为空（无 body） | 200，正常写入 | `test_ack_accepts_empty_body` |
| ack 无提醒时间的任务 | 200 且不写入 `reminded_at`（保持 INV-1） | `test_ack_on_task_without_remind_at` |
| `GET /api/tasks/<id>/remind-ack`（方法不支持） | 405 `METHOD_NOT_ALLOWED` | `test_ack_method_not_allowed` |
| `GET /api/reminders/consume-expired`（方法不支持） | 405 `METHOD_NOT_ALLOWED` | `test_consume_expired_method_not_allowed` |
| 浏览器不支持 `Notification` | 静默降级为仅页内提醒，不抛错 | 夹具 S4 |
| 通知权限为 `denied` | 不调用 `Notification`，仍有页内提醒 | 夹具 S5 |
| `consume-expired` / `due` 请求失败 | 前端 `catch` 静默忽略，不阻塞页面，下一轮重试 | `static/app.js` `init()` / `pollReminders()` 的 `catch` 分支 |
| ack 失败 | 清除本页去重标记，下一轮轮询重试（服务端仍为唯一权威） | `static/app.js` `fireReminder()` 的 `catch` 分支 |
| 存储异常 | `sqlite3.Error` → `StorageError`（500「保存失败，请重试」） | `service.list_due_reminders` / `ack_reminder` / `consume_expired_reminders` 的 `except sqlite3.Error` |

## 4. 可观测性证据

- 统一响应包络：`GET /api/reminders/due` → `{"ok": true, "data": [{id, title, note, remind_at}]}`；`POST /api/tasks/<id>/remind-ack` → `{"ok": true, "data": {Task}}`；`POST /api/reminders/consume-expired` → `{"ok": true, "data": {"consumed": N}}`（**不返回提醒内容**，`test_consume_expired_does_not_return_reminder_content` 断言响应体不含任务标题）。
- 错误码 ↔ HTTP 状态码：`VALIDATION_ERROR` 400、`NOT_FOUND` 404、`METHOD_NOT_ALLOWED` 405、`STORAGE_ERROR` 500。
- 真实进程冒烟输出（`python tests/smoke_server.py`，节选）：
  - `GET /api/reminders/due -> 200 []`
  - `GET /api/reminders/due (过期) -> 200 ['过期提醒']`
  - `POST remind-ack -> 200 2026-12-15T20:46:44`
  - `GET /api/reminders/due (ack 后) -> 200 []`
  - `POST /api/reminders/consume-expired -> 200 {'consumed': 0}`
- 前端行为夹具输出（`node tests/js/reminder_harness.js`，节选）：
  - `PASS | S1 页内横幅显示中文提醒文案 | hidden=false text=提醒：写周报`
  - `PASS | S1 浏览器通知被调用一次 | count=1`
  - `PASS | S1 remind-ack 只调用一次 | count=1`
  - `PASS | S1 多轮轮询后通知仍只触发一次 | count=1`
  - `PASS | S3 过期提醒不弹横幅`
  - `PASS | S3 过期提醒被静默消费 | 2026-12-15T20:46:10`
  - `共 23 项断言，失败 0 项`

## 5. 本次改动文件清单

| 文件 | 改动 |
|---|---|
| `todo/service.py` | **新增** `list_due_reminders()`（DD-03 §2.4 判定式，纯查询）、`ack_reminder()`（条件 UPDATE 幂等，`remind_at IS NOT NULL` 守卫保持 INV-1）、`consume_expired_reminders()`（单条 UPDATE 静默消费，返回 `{"consumed": N}`）；新增别名 `now_minute_str` |
| `app.py` | **新增** 3 条路由：`GET /api/reminders/due`、`POST /api/tasks/<int:task_id>/remind-ack`、`POST /api/reminders/consume-expired` |
| `static/app.js` | **新增** 提醒流程：`REMINDER_POLL_MS`（可被 `window.__TODO_CONFIG__.reminderPollMs` 覆盖）、`requestNotificationPermission()`、`showBanner()`、`highlightTask()`、`notifyBrowser()`、`fireReminder()`、`pollReminders()`、`startReminderPolling()`；`init()` 改为「consume-expired → loadTasks → 请求权限 → 启动轮询」；文件头注释更新为已实现 FR-001 + FR-002 + FR-003 |
| `tests/test_reminders.py` | **新增**：FR-003 接口测试 42 个（保存 6、due 9、ack 8、consume-expired 8、改期 4、不变量 4、持久化 3） |
| `tests/test_reminder_frontend.py` | **新增**：前端静态契约 8 个 + 行为测试 1 个（调用 Node 夹具，Node 不可用时自动跳过） |
| `tests/js/reminder_harness.js` | **新增**：Node.js 行为夹具（最小 DOM 桩 + 内存版服务端，真实执行 `static/app.js`，23 项断言） |
| `tests/smoke_server.py` | 冒烟脚本增加 `due` / `remind-ack` / `consume-expired` 三步 |
| `docs/evidence/T04-fr003-evidence.md` | **新增**：本证据文档 |

> `templates/index.html` 的 `#reminder-banner` 与 `static/app.css` 的 `.banner` / `.task-item.reminding` 在 T02 已按契约预留，本次未改动。

## 6. 交接说明（给下游任务）

1. **T05（FR-004）**：提醒状态落在 `tasks.remind_at` / `tasks.reminded_at` 两列，`reminded_at` 非空即「已提醒」，重启后不重复触发（`ReminderPersistenceTests.test_reminded_at_survives_restart`）。
2. **T07（FR-005）**：`README.md` 尚未创建；测试一键运行 `python -m unittest discover -s tests -t .`（126 用例全绿）。前端行为测试需要 Node.js，缺失时自动跳过（`@unittest.skipUnless(shutil.which("node"), ...)`），不会伪造通过。
3. **T08/T09（QA）**：TC-09 ~ TC-14 的落点见 §1 表格；DD-03 §3.3 的 8 种边界情形与 §2.5 的 6 条不变量均有对应用例。
4. **已知取舍**：`ack_reminder()` 在 `remind_at IS NULL` 时不写入 `reminded_at`（契约 §4.2 未显式规定该情形，此处按 DD-03 §2.5 的 INV-1 处理，避免产生「无提醒却有提醒时间戳」的非法状态）。
