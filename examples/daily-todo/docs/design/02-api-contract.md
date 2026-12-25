# 每日待办 · 接口契约（API Contract）

- 文档编号：DD-02
- 版本：v1.0
- 状态：已评审通过
- 适用任务：T01 设计工作包（子项 B：接口契约）
- 依赖：`docs/design/01-architecture.md`

---

## 1. 通用约定

| 项 | 约定 |
|---|---|
| Base URL | `http://127.0.0.1:5050` |
| 数据格式 | 请求与响应均为 `application/json; charset=utf-8`（页面路由除外） |
| 鉴权 | 无（NFR-001 明确不含登录） |
| 时间格式 | 本地时间字符串 `YYYY-MM-DDTHH:MM`（与 `<input type="datetime-local">` 一致），无时区后缀；`null` 表示未设置 |
| 布尔值 | JSON `true` / `false`（数据库存 0/1） |
| 字段命名 | 一律 `snake_case` |
| 幂等性 | `GET` / `PUT` / `PATCH` / `DELETE` 幂等；`POST /api/tasks` 非幂等 |

### 1.1 统一响应包络

成功（单对象）：
```json
{ "ok": true, "data": { ... } }
```
成功（列表）：
```json
{ "ok": true, "data": [ { ... }, { ... } ] }
```
失败：
```json
{ "ok": false, "error": { "code": "VALIDATION_ERROR", "message": "标题不能为空" } }
```

> `message` 必须是**中文**，可直接展示给用户。

### 1.2 错误码表

| HTTP | code | 触发条件 | 中文 message 示例 |
|---|---|---|---|
| 400 | `VALIDATION_ERROR` | 字段缺失/类型错误/格式非法 | 「标题不能为空」「提醒时间格式应为 YYYY-MM-DDTHH:MM」 |
| 400 | `BAD_REQUEST` | 请求体不是合法 JSON 对象 | 「请求格式不正确」 |
| 404 | `NOT_FOUND` | 任务 id 不存在 | 「任务不存在」 |
| 405 | `METHOD_NOT_ALLOWED` | 方法不支持 | 「不支持的请求方法」 |
| 500 | `STORAGE_ERROR` | 数据库读写失败 | 「保存失败，请重试」 |

### 1.3 Task 资源模型（唯一权威定义）

| 字段 | 类型 | 可空 | 说明 |
|---|---|---|---|
| `id` | integer | 否 | 自增主键，服务端生成 |
| `title` | string | 否 | 1–200 字符，去除首尾空白后不得为空 |
| `note` | string | 是 | 0–2000 字符，默认 `""` |
| `remind_at` | string \| null | 是 | `YYYY-MM-DDTHH:MM`，默认 `null` |
| `completed` | boolean | 否 | 默认 `false` |
| `reminded_at` | string \| null | 是 | 提醒已触发的时间戳（`YYYY-MM-DDTHH:MM:SS`），`null` 表示尚未提醒 |
| `created_at` | string | 否 | `YYYY-MM-DDTHH:MM:SS`，服务端生成 |
| `updated_at` | string | 否 | `YYYY-MM-DDTHH:MM:SS`，服务端生成 |

> 前端**不得**提交 `id` / `created_at` / `updated_at` / `reminded_at`；若提交则被忽略（不报错）。

---

## 2. 页面路由

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/` | 返回 `templates/index.html`，中文界面，`<html lang="zh-CN">` |
| GET | `/static/<path>` | Flask 默认静态资源（`app.js` / `app.css`），全部本地文件 |

---

## 3. 任务接口

### 3.1 列出全部任务
`GET /api/tasks`

- 查询参数：无（NFR-001 明确不含搜索与排序）
- 排序：固定按 `completed ASC, id DESC`（未完成在前，新建在前）——**服务端固定，不接受客户端排序参数**
- 响应 200：
```json
{
  "ok": true,
  "data": [
    {
      "id": 2,
      "title": "写周报",
      "note": "周五前提交",
      "remind_at": "2025-03-01T09:00",
      "completed": false,
      "reminded_at": null,
      "created_at": "2025-02-28T20:11:03",
      "updated_at": "2025-02-28T20:11:03"
    }
  ]
}
```

### 3.2 新增任务
`POST /api/tasks`

请求体：
```json
{ "title": "写周报", "note": "周五前提交", "remind_at": "2025-03-01T09:00" }
```
- `title`：必填，字符串，trim 后 1–200 字符
- `note`：可选，字符串，≤2000 字符，缺省 `""`
- `remind_at`：可选，`null` 或 `YYYY-MM-DDTHH:MM`；**允许为过去时间**（不报错，见 3.6 过期语义）
- `completed`：可选，布尔，缺省 `false`

响应 201：`{ "ok": true, "data": { Task } }`
失败：400 `VALIDATION_ERROR`

### 3.3 读取单个任务
`GET /api/tasks/<int:id>`

- 200：`{ "ok": true, "data": { Task } }`
- 404：`NOT_FOUND`

### 3.4 编辑任务
`PUT /api/tasks/<int:id>`

请求体（**部分更新语义**：仅提交出现的字段）：
```json
{ "title": "写周报（终稿）", "note": "", "remind_at": null }
```
- 允许字段：`title`、`note`、`remind_at`、`completed`
- 未出现的字段保持原值
- `remind_at` 显式传 `null` 表示**清除提醒**；清除提醒时同时把 `reminded_at` 重置为 `null`
- 若 `remind_at` 被修改为与旧值不同的非空值，则 `reminded_at` 重置为 `null`（新提醒可再次触发）
- 若 `remind_at` 未变化，则 `reminded_at` 保持不变（不重复触发）
- 响应 200：`{ "ok": true, "data": { Task } }`
- 失败：400 / 404

### 3.5 删除任务
`DELETE /api/tasks/<int:id>`

- 200：`{ "ok": true, "data": { "id": 3, "deleted": true } }`
- 404：`NOT_FOUND`

### 3.6 完成状态切换
`PATCH /api/tasks/<int:id>/completion`

请求体：
```json
{ "completed": true }
```
- `completed`：必填布尔；`true` = 已完成，`false` = 恢复未完成
- 幂等：重复提交相同值不报错，`updated_at` 更新
- 响应 200：`{ "ok": true, "data": { Task } }`
- 失败：400（`completed` 缺失或非布尔）/ 404

> 说明：完成状态与提醒相互独立。任务被标记完成后，其未触发的提醒**不再触发**（`GET /api/reminders/due` 会跳过 `completed=true` 的任务）。

---

## 4. 提醒接口

### 4.1 查询当前应触发的提醒
`GET /api/reminders/due`

语义（**服务端唯一裁决**）：
返回满足全部条件的任务：
1. `remind_at IS NOT NULL`
2. `reminded_at IS NULL`（尚未提醒过）
3. `completed = 0`
4. `remind_at <= now`（已到点）

响应 200：
```json
{ "ok": true, "data": [ { "id": 2, "title": "写周报", "note": "周五前提交", "remind_at": "2025-03-01T09:00" } ] }
```

> 该接口**不修改**任何数据（纯查询），因此可被前端每 5 秒安全轮询。真正的「已提醒」标记由 4.2 完成。

### 4.2 确认提醒已触发（ack）
`POST /api/tasks/<int:id>/remind-ack`

请求体：`{}`（可为空对象）

行为：
- 若任务存在且 `reminded_at IS NULL` → 写入 `reminded_at = now`，返回 200 `{ "ok": true, "data": { Task } }`
- 若 `reminded_at` 已非空 → **幂等**，不修改，返回 200 `{ "ok": true, "data": { Task } }`（`data.reminded_at` 为首次触发时间）
- 任务不存在 → 404

> 前端在**展示提醒之后**调用本接口。多标签页并发时，先 ack 者生效，后 ack 者拿到相同 `reminded_at`，从而保证「同一次提醒不得重复触发」。

### 4.3 页面打开时的过期提醒静默消费
`POST /api/reminders/consume-expired`

请求体：`{}`

行为：把所有满足「`remind_at IS NOT NULL` 且 `reminded_at IS NULL` 且 `remind_at <= now`」的任务（**含已完成任务**）的 `reminded_at` 置为 `now`，**不返回提醒内容**。

响应 200：
```json
{ "ok": true, "data": { "consumed": 2 } }
```

> 前端在页面加载时**先调用本接口**，再进入轮询。这样「关闭页面期间到点的提醒」在重新打开后不会补发（FR-003）。

---

## 5. 前端提醒流程（契约的一部分，T04 必须实现）

```
页面加载
  ├─ 1. POST /api/reminders/consume-expired   （静默消费过期提醒，不弹窗）
  ├─ 2. GET  /api/tasks                        （渲染列表）
  ├─ 3. 请求通知权限（若 Notification 存在且 permission === 'default'）
  └─ 4. 启动轮询：每 5 秒 GET /api/reminders/due
          └─ 对返回的每个任务：
               a. 页内提醒：顶部横幅 + 任务行高亮（中文文案「提醒：<title>」）
               b. 若 Notification.permission === 'granted' → new Notification(title, { body: note })
               c. POST /api/tasks/<id>/remind-ack   （标记已触发，防止重复）
```

约束：
- 轮询间隔常量 `REMINDER_POLL_MS = 5000`，必须可被测试读取/覆盖（如 `window.__TODO_CONFIG__`）。
- 页面隐藏（`document.hidden`）时**不停止**轮询（页面仍打开即视为「页面保持打开」）。
- 浏览器不支持 `Notification` 时静默降级为仅页内提醒，不得抛错。

---

## 6. 自动化测试用例清单（T07 落地，T08/T09 复核）

| 编号 | 覆盖需求 | 用例 | 断言要点 |
|---|---|---|---|
| TC-01 | FR-001 | 新增任务 | 201；返回 `id`；`GET /api/tasks` 含该任务 |
| TC-02 | FR-001 | 标题为空/超长 | 400 `VALIDATION_ERROR`，中文 message |
| TC-03 | FR-001 | 编辑任务 | 200；`title`/`note`/`remind_at` 更新；`updated_at` 变化 |
| TC-04 | FR-001 | 删除任务 | 200；再 `GET` 返回 404；列表不含 |
| TC-05 | FR-001 | 操作不存在任务 | 404 `NOT_FOUND` |
| TC-06 | FR-002 | 勾选完成 | `completed=true` 持久化 |
| TC-07 | FR-002 | 恢复未完成 | `completed=false` |
| TC-08 | FR-002 | 完成状态幂等 | 重复 PATCH 相同值仍 200 |
| TC-09 | FR-003 | 到点提醒返回一次 | `remind_at` 为过去时间 → `due` 返回该任务 |
| TC-10 | FR-003 | ack 后不再返回 | ack 后 `due` 为空；再次 ack 幂等 |
| TC-11 | FR-003 | 未到点不返回 | `remind_at` 为未来时间 → `due` 为空 |
| TC-12 | FR-003 | 过期不补发 | 页面加载调用 `consume-expired` 后 `due` 为空，`consumed >= 1` |
| TC-13 | FR-003 | 已完成任务不提醒 | `completed=true` 且到点 → `due` 为空 |
| TC-14 | FR-003 | 修改提醒时间可再次触发 | 改 `remind_at` 后 `reminded_at` 重置为 `null` |
| TC-15 | FR-004 | 重启后数据仍在 | 新建 app 实例指向同一 db 文件，任务与完成状态仍在 |
| TC-16 | FR-004 | 固定地址 | 默认 `host=127.0.0.1`、`port=5050` |
| TC-17 | FR-004 | 中文界面 | `GET /` 返回 200 且含 `lang="zh-CN"` 与中文文案 |
| TC-18 | NFR-001 | 无外部资源 | `templates/`、`static/` 中不含 `http://`/`https://` 引用 |
| TC-19 | FR-005 | 测试可运行 | `python -m unittest discover -s tests` 全绿 |

---

## 7. 契约变更规则

- 字段名、状态码、错误码为**冻结契约**，下游任务不得单方面修改。
- 若实现中发现契约缺陷，须在 `docs/design/04-review-record.md` 追加「变更记录」条目并说明影响面，再同步修改本文件。
