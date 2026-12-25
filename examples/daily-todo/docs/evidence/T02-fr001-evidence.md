# T02 · FR-001 实现与逐条验收证据

- 任务：T02 实现 FR-001（本地网页任务列表，支持新增、编辑、删除）
- 需求原文：系统必须提供一个本地网页任务列表，支持新增、编辑和删除任务；任务包含标题、备注、可选提醒时间和完成状态。
- 契约来源：`docs/design/02-api-contract.md` §1.3 / §3、`docs/design/03-data-and-state.md` §1.2 / §1.4
- 验证命令：`python -m unittest discover -s tests`（45 个用例全绿）、`python tests/smoke_server.py`（真实启动冒烟）

---

## 1. 验收标准 → 实现 → 测试证据

| # | 验收标准 | 实现位置 | 自动化测试证据（`tests/`） | 结果 |
|---|---|---|---|---|
| 1 | 任务列表能显示任务 | `app.py` `GET /api/tasks` → `service.list_tasks`；`static/app.js` `loadTasks()` / `render()` / `renderTask()`；`templates/index.html` `#task-list` | `test_tasks_api.TaskListTests.test_empty_list_initially`、`test_list_returns_all_tasks_with_full_fields`、`test_list_order_is_completed_asc_then_id_desc`；`test_page.PageTests.test_index_page_has_form_and_list_hooks`、`FrontendContractTests.test_js_renders_list_and_edit_delete_buttons` | 通过 |
| 2 | 创建后任务出现在列表中 | `app.py` `POST /api/tasks` → `service.create_task`；`static/app.js` `submitForm()`（POST 后 `loadTasks()` 回读） | `test_tasks_api.TaskCreateTests.test_create_task_appears_in_list`、`test_create_with_only_title_uses_defaults`、`test_create_trims_title_whitespace`、`test_create_ignores_server_managed_fields`、`test_create_accepts_max_length_title`、`test_create_allows_past_remind_at` | 通过 |
| 3 | 编辑后标题、备注和提醒时间更新 | `app.py` `PUT /api/tasks/<id>` → `service.update_task`（部分更新语义）；`static/app.js` `startEdit()` / `submitForm()`（PUT 分支） | `test_tasks_api.TaskUpdateTests.test_update_title_note_and_remind_at`、`test_update_is_partial`、`test_update_can_clear_remind_at`、`test_update_can_clear_note` | 通过 |
| 4 | 删除后任务不再显示 | `app.py` `DELETE /api/tasks/<id>` → `service.delete_task`；`static/app.js` `removeTask()` | `test_tasks_api.TaskDeleteTests.test_delete_removes_task_from_list`、`test_deleted_task_returns_404_on_get`、`test_delete_does_not_affect_other_tasks` | 通过 |

> 任务字段完整性（标题 / 备注 / 可选提醒时间 / 完成状态）由 `test_list_returns_all_tasks_with_full_fields` 断言 8 个字段齐全，并由 `test_create_task_appears_in_list` 断言 `title` / `note` / `remind_at` / `completed` 的取值。

## 2. 异常路径证据（质量门：异常路径有证据）

| 场景 | 期望 | 测试 |
|---|---|---|
| 标题为空 / 全空白 | 400 `VALIDATION_ERROR`，message「标题不能为空」 | `test_create_rejects_empty_title` |
| 缺少 `title` | 400 `VALIDATION_ERROR` | `test_create_rejects_missing_title` |
| 标题超 200 字符 | 400 `VALIDATION_ERROR` | `test_create_rejects_too_long_title` |
| 备注超 2000 字符 | 400 `VALIDATION_ERROR` | `test_create_rejects_too_long_note` |
| `remind_at` 格式非法 | 400，message「提醒时间格式应为 YYYY-MM-DDTHH:MM」 | `test_create_rejects_bad_remind_at_format` |
| `remind_at` 为不存在的日期（2030-02-30） | 400 `VALIDATION_ERROR` | `test_create_rejects_impossible_date` |
| 请求体非 JSON / 非对象 | 400 `VALIDATION_ERROR`，message「请求格式不正确」 | `test_create_rejects_non_json_body`、`test_create_rejects_non_object_json_body`、`test_update_rejects_non_json_body` |
| 编辑不存在的任务 | 404 `NOT_FOUND`，message「任务不存在」 | `test_update_missing_task_returns_404` |
| 删除不存在的任务 / 重复删除 | 404 `NOT_FOUND` | `test_delete_missing_task_returns_404`、`test_delete_twice_returns_404_second_time` |
| 读取不存在的任务 | 404 `NOT_FOUND` | `test_get_missing_task_returns_404` |
| 未知路由 | 404 JSON 包络 | `test_unknown_route_returns_json_404` |
| 方法不支持 | 405 `METHOD_NOT_ALLOWED`，message「不支持的请求方法」 | `test_method_not_allowed_returns_json_405` |
| 错误 message 为中文 | 含中文字符 | `test_error_message_is_chinese` |
| 编辑校验失败不产生副作用 | 原值保持不变 | `test_update_rejects_empty_title`、`test_update_rejects_bad_remind_at` |

## 3. 可观测性与一致性证据

- 统一响应包络：成功 `{"ok": true, "data": ...}`，失败 `{"ok": false, "error": {"code", "message"}}`（`app.py` `ok()` / `fail()`，由全部用例断言）。
- 错误码与 HTTP 状态码一一对应：`VALIDATION_ERROR` 400、`NOT_FOUND` 404、`METHOD_NOT_ALLOWED` 405、`STORAGE_ERROR` 500（`todo/service.py` 异常类 `status` 属性 + `app.py` `handle_todo_error`）。
- 未预期异常兜底：`app.py` `handle_unexpected` 记录 `app.logger.exception` 并返回 500 `STORAGE_ERROR`（中文 message「服务器内部错误」）。
- 数据落盘：`test_persistence.PersistenceTests.test_tasks_survive_app_restart` 断言重建应用实例后任务与字段仍在，且 db 文件存在且非空。
- 真实进程冒烟：`python tests/smoke_server.py` 输出（节选）
  - `GET / -> 200`
  - `POST /api/tasks -> 201 {'ok': True, 'data': {... 'title': '冒烟任务', 'note': '备注', 'remind_at': '2030-01-01T09:00', 'completed': False ...}}`
  - `GET /api/tasks -> 200 ['冒烟任务']`
  - `PUT /api/tasks/1 -> 200 {... 'title': '冒烟任务-改', 'note': '新备注', 'remind_at': '2030-02-02T10:30' ...}`
  - `DELETE /api/tasks/1 -> 200 {'ok': True, 'data': {'id': 1, 'deleted': True}}`
  - `GET /api/tasks -> 200 []`

## 4. 前端交互证据（界面层）

- `templates/index.html`：`<html lang="zh-CN">`，含新增表单（`#task-form` / `#title` / `#note` / `#remind_at`）、列表容器 `#task-list`、空态 `#list-empty`、错误提示 `#form-error`。
- `static/app.js`：
  - 列表渲染 `render()` / `renderTask()`，每行含复选框、标题、备注、提醒时间、`编辑` / `删除` 按钮；
  - 新增：`submitForm()` → `POST /api/tasks` → `loadTasks()` 回读刷新；
  - 编辑：`startEdit(task)` 回填表单，提交走 `PUT /api/tasks/<id>`，按钮文案切换为「保存修改」，可「取消编辑」；
  - 删除：`removeTask(task)` → `DELETE /api/tasks/<id>` → 回读刷新；
  - 用户输入一律用 `textContent` 渲染（`test_js_uses_text_content_for_user_data` 断言脚本中不出现 `innerHTML`），避免 HTML 注入。
- 静态契约测试：`test_page.FrontendContractTests.test_js_calls_task_endpoints` 断言四个接口调用均存在。

## 5. 本次改动文件清单

| 文件 | 说明 |
|---|---|
| `app.py` | 新增：Flask 应用工厂 `create_app()`、页面路由、任务 CRUD 路由、完成状态路由、统一响应包络与错误映射 |
| `todo/__init__.py` | 新增：领域包说明 |
| `todo/db.py` | 新增：连接管理（`get_conn`）、幂等建表（`init_db`）、`TODO_DB_PATH` 解析 |
| `todo/schema.sql` | 新增：`tasks` 表 DDL（逐字落地 DD-03 §1.2） |
| `todo/service.py` | 新增：校验、CRUD、`set_completed`、行↔JSON 映射、`TodoError` 体系 |
| `templates/index.html` | 新增：中文单页（表单 + 列表 + 提醒横幅占位） |
| `static/app.js` | 新增：列表渲染、新增/编辑/删除交互、完成状态勾选 |
| `static/app.css` | 新增：本地样式（无外部资源） |
| `requirements.txt` | 新增：仅 Flask |
| `tests/__init__.py`、`tests/support.py` | 新增：测试包与临时数据库夹具 |
| `tests/test_tasks_api.py` | 新增：FR-001 接口测试（TC-01~TC-05 + 错误包络） |
| `tests/test_page.py` | 新增：页面/静态资源/前端契约测试 |
| `tests/test_persistence.py` | 新增：FR-004 持久化测试（TC-15） |
| `tests/smoke_server.py` | 新增：真实启动冒烟脚本 |
| `docs/evidence/T02-fr001-evidence.md` | 新增：本证据文档 |

## 6. 交接说明（给下游任务）

1. **T03（FR-002）**：`PATCH /api/tasks/<id>/completion` 已按契约实现（`service.set_completed`，幂等、`updated_at` 更新、不影响 `reminded_at`），前端复选框已接线；T03 只需补充 `tests/test_completion.py` 与前端细节打磨。
2. **T04（FR-003）**：`remind_at` 的校验与「改值即重置 `reminded_at`」语义已在 `service.update_task` 落地；`GET /api/reminders/due`、`POST /api/tasks/<id>/remind-ack`、`POST /api/reminders/consume-expired` 三个接口**尚未实现**，需按 DD-02 §4 与 DD-03 §2.4 / §4 补齐，并在 `static/app.js` 增加轮询（`REMINDER_POLL_MS = 5000`，可被 `window.__TODO_CONFIG__` 覆盖）与 `#reminder-banner` 展示。
3. **T05（FR-004）**：`todo/db.py` 与 `todo/schema.sql` 已按 DD-03 §1.1 / §1.2 落地（`get_conn` / `init_db` / `TODO_DB_PATH`），T05 可直接复用或在其上补充。
4. **T07（FR-005）**：`README.md` 尚未创建；测试已可一键运行 `python -m unittest discover -s tests`（45 用例全绿）。
5. **T08/T09**：验收口径见本文件 §1 表格与 `docs/design/01-architecture.md` §3 追溯矩阵。
