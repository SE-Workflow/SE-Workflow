# T03 · FR-002 实现与逐条验收证据

- 任务：T03 实现 FR-002（勾选完成 / 恢复未完成 / 状态持久化）
- 需求原文：系统必须支持把任务勾选为已完成，并可以再次操作恢复未完成；完成状态在刷新页面和重启应用后保持。
- 契约来源：`docs/design/02-api-contract.md` §3.6（`PATCH /api/tasks/<id>/completion`）、`docs/design/03-data-and-state.md` §2.2（完成状态迁移表）、§5（持久化验证方案）
- 验证命令：
  - `python -m unittest discover -s tests` → **75 个用例全绿**（其中 FR-002 新增 25 个 + 前端契约 5 个）
  - `python -m unittest tests.test_completion -v` → 25 个用例全绿
  - `python tests/smoke_server.py` → 真实进程冒烟通过（含 `PATCH completion true/false`）

---

## 1. 验收标准 → 实现 → 测试证据

| # | 验收标准 | 实现位置 | 自动化测试证据（`tests/test_completion.py`） | 结果 |
|---|---|---|---|---|
| 1 | 勾选完成后任务显示已完成状态并持久化 | 后端：`app.py` `PATCH /api/tasks/<int:task_id>/completion` → `service.set_completed()`（`UPDATE tasks SET completed = ?, updated_at = ?`，事务提交）；前端：`static/app.js` `renderTask()` 复选框 `checkbox.checked = !!task.completed` + 状态徽标「已完成 / 未完成」+ `li.className = 'task-item done'`；`static/app.css` `.task-item.done .task-title { text-decoration: line-through }` | `CompletionToggleTests.test_mark_completed_returns_task_with_completed_true`、`test_completed_state_is_visible_in_list_and_single_get`、`test_completed_state_is_written_to_sqlite_file`（直读 SQLite 文件断言 `completed = 1`）、`test_completed_task_sorts_after_open_tasks`、`test_completion_does_not_touch_remind_fields`、`test_completion_does_not_touch_title_and_note` | 通过 |
| 2 | 再次操作可恢复未完成 | `service.set_completed(task_id, False)`（同一接口，`completed=false`）；前端同一复选框再次 `change` → `toggleCompleted(task, false)` | `CompletionRestoreTests.test_restore_to_open`、`test_toggle_back_and_forth_multiple_times`（True/False 交替 5 次）、`test_restored_task_sorts_back_to_front`、`test_restore_does_not_affect_other_tasks` | 通过 |
| 3 | 刷新与重启后状态保持 | 刷新：前端每次切换后 `loadTasks()` 回读 `GET /api/tasks`，服务端为唯一权威；重启：状态落在 SQLite `tasks.completed` 列（`todo/schema.sql`，`CHECK (completed IN (0,1))`），`create_app()` 重新打开同一 db 文件即可读回 | `CompletionPersistenceTests.test_completed_state_survives_app_restart`、`test_restored_state_survives_app_restart`、`test_completion_survives_repeated_restarts`（连续 3 次重建实例）、`test_completion_persists_after_edit_of_other_fields`、`test_db_file_exists_after_completion`；另有 `test_persistence.PersistenceTests.test_tasks_survive_app_restart`（TC-15）交叉覆盖 | 通过 |

> 界面层证据（静态契约，`tests/test_page.py::CompletionFrontendContractTests`）：`test_js_renders_checkbox_bound_to_completed`、`test_js_calls_completion_endpoint`、`test_js_shows_completed_status_text`、`test_js_marks_done_row_and_reloads_after_toggle`、`test_css_styles_done_state`。

## 2. 状态机与契约一致性证据

对应 `docs/design/03-data-and-state.md` §2.2 的四条迁移，全部有用例：

| 迁移 | 触发 | 期望 | 测试 |
|---|---|---|---|
| `OPEN → DONE` | `PATCH completion {completed:true}` | `completed=true`，`updated_at = now` | `test_mark_completed_returns_task_with_completed_true`、`test_completion_updates_updated_at` |
| `DONE → OPEN` | `PATCH completion {completed:false}` | `completed=false`，`updated_at = now` | `test_restore_to_open` |
| `OPEN → OPEN` | `PATCH completion {completed:false}` | 幂等，仍 200 | `test_repeat_completed_false_on_open_task_is_idempotent` |
| `DONE → DONE` | `PATCH completion {completed:true}` | 幂等，仍 200 | `test_repeat_completed_true_is_idempotent`（TC-08） |

- 完成状态**不影响** `reminded_at` / `remind_at`（DD-03 §2.2 注）：`test_completion_does_not_touch_remind_fields`。
- 列表排序契约 `completed ASC, id DESC`（DD-02 §3.1）：`test_completed_task_sorts_after_open_tasks`、`test_restored_task_sorts_back_to_front`。
- 编辑其他字段不回退完成状态：`test_completion_persists_after_edit_of_other_fields`。

## 3. 异常路径证据（质量门：异常路径有证据）

| 场景 | 期望 | 测试 |
|---|---|---|
| 请求体缺少 `completed` | 400 `VALIDATION_ERROR`，message「完成状态必须是布尔值」，状态不变 | `test_missing_completed_field_returns_400` |
| `completed` 非布尔（`"true"` / `1` / `0` / `null` / `[]` / `{}`） | 400 `VALIDATION_ERROR`，状态不变 | `test_non_boolean_completed_returns_400` |
| 请求体非 JSON | 400 `VALIDATION_ERROR`，message「请求格式不正确」 | `test_non_json_body_returns_400` |
| 请求体是 JSON 但非对象（`[true]`） | 400 `VALIDATION_ERROR` | `test_non_object_json_body_returns_400` |
| 任务不存在 | 404 `NOT_FOUND`，message「任务不存在」 | `test_missing_task_returns_404` |
| 任务已删除后切换 | 404 `NOT_FOUND` | `test_deleted_task_cannot_be_completed` |
| 方法不支持（`POST .../completion`） | 405 `METHOD_NOT_ALLOWED`，message「不支持的请求方法」 | `test_wrong_method_returns_405` |
| 前端请求失败 | 回读列表把复选框还原为服务端真实状态，并显示中文错误提示 | `static/app.js` `toggleCompleted()` 的 `catch` 分支（`showError(err.message)` + `loadTasks()`） |

## 4. 可观测性证据

- 统一响应包络：成功 `{"ok": true, "data": {Task}}`，失败 `{"ok": false, "error": {"code", "message"}}`（`app.py` `ok()` / `fail()`，由全部用例断言）。
- 错误码 ↔ HTTP 状态码：`VALIDATION_ERROR` 400、`NOT_FOUND` 404、`METHOD_NOT_ALLOWED` 405、`STORAGE_ERROR` 500。
- 存储异常：`service.set_completed` 捕获 `sqlite3.Error` → `StorageError`（500，中文 message「保存失败，请重试」）；未预期异常由 `app.py` `handle_unexpected` 记录 `app.logger.exception` 并返回 500。
- 真实进程冒烟输出（`python tests/smoke_server.py`，节选）：
  - `GET / -> 200`
  - `POST /api/tasks -> 201 {... 'completed': False ...}`
  - `PATCH completion true -> 200 True`
  - `PATCH completion false -> 200 False`
  - `DELETE /api/tasks/1 -> 200 {'ok': True, 'data': {'id': 1, 'deleted': True}}`

## 5. 本次改动文件清单

| 文件 | 改动 |
|---|---|
| `static/app.js` | 完成状态界面层完善：复选框加 `task-checkbox` 类；新增状态徽标 `task-status`（「已完成」/「未完成」）；`toggleCompleted(task, completed, checkbox)` 请求期间禁用复选框、成功后清空错误并 `loadTasks()` 回读、失败时显示中文错误并回读还原；文件头注释更新为已实现 FR-001 + FR-002 |
| `static/app.css` | 新增 `.task-status` 徽标样式（未完成灰底 / 已完成绿底）、`.task-checkbox` 指针与禁用态样式 |
| `tests/test_completion.py` | **新增**：FR-002 专项测试 25 个（勾选完成 6、恢复未完成 4、幂等 3、异常路径 7、持久化 5） |
| `tests/test_page.py` | 新增 `CompletionFrontendContractTests`（5 个前端契约用例） |
| `tests/smoke_server.py` | 冒烟脚本增加 `PATCH completion true/false` 两步 |
| `docs/evidence/T03-fr002-evidence.md` | **新增**：本证据文档 |

> 后端 `app.py` / `todo/service.py` 的 `PATCH /api/tasks/<id>/completion` 与 `set_completed()` 在 T02 已按契约落地，本次未改动其行为，仅由新增测试逐条验证。

## 6. 交接说明（给下游任务）

1. **T04（FR-003）**：`GET /api/reminders/due` 的判定式含 `completed = 0`（DD-03 §2.4），即已完成任务不触发提醒；`set_completed` 不改 `reminded_at`，恢复未完成也不会让已提醒的提醒重新触发（DD-03 §2.2 注）。三个提醒接口尚未实现，需按 DD-02 §4 补齐。
2. **T05（FR-004）**：`completed` 列由 `todo/schema.sql` 的 `CHECK (completed IN (0,1))` 约束（INV-4），持久化路径已由 `test_completion.CompletionPersistenceTests` 与 `test_persistence.PersistenceTests` 双向覆盖。
3. **T07（FR-005）**：`README.md` 尚未创建；测试一键运行 `python -m unittest discover -s tests`（75 用例全绿）。
4. **T08/T09**：FR-002 验收口径见本文件 §1 表格；TC-06 / TC-07 / TC-08 分别对应 `CompletionToggleTests`、`CompletionRestoreTests`、`CompletionIdempotencyTests`。
