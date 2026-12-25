# 每日待办 · 数据契约与状态机

- 文档编号：DD-03
- 版本：v1.0
- 状态：已评审通过
- 适用任务：T01 设计工作包（子项 B：状态与数据契约）
- 依赖：`docs/design/01-architecture.md`、`docs/design/02-api-contract.md`

---

## 1. 数据库契约

### 1.1 位置与配置
| 项 | 值 |
|---|---|
| 默认路径 | `data/todo.db`（相对项目根） |
| 覆盖方式 | 环境变量 `TODO_DB_PATH`（测试用临时文件） |
| 目录创建 | 启动时若 `data/` 不存在则自动创建 |
| 连接方式 | 每请求一个连接，`sqlite3.connect(path)`，`row_factory = sqlite3.Row` |
| 外键 | 首版无关联表，`PRAGMA foreign_keys` 无需开启 |
| 并发 | `PRAGMA journal_mode=WAL`（可选，推荐）；写操作使用事务 |

### 1.2 表结构 DDL（`todo/schema.sql`，T05 必须逐字落地）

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

CREATE INDEX IF NOT EXISTS idx_tasks_remind
    ON tasks (remind_at)
    WHERE remind_at IS NOT NULL;
```

### 1.3 字段契约（数据库 ↔ JSON 映射）

| 列 | SQLite 类型 | 约束 | JSON 字段 | JSON 类型 | 转换规则 |
|---|---|---|---|---|---|
| `id` | INTEGER | PK AUTOINCREMENT | `id` | number | 直传 |
| `title` | TEXT | NOT NULL | `title` | string | 直传（写入前 trim） |
| `note` | TEXT | NOT NULL DEFAULT '' | `note` | string | `NULL` 归一化为 `""` |
| `remind_at` | TEXT | NULL | `remind_at` | string \| null | 直传 |
| `completed` | INTEGER | NOT NULL, CHECK 0/1 | `completed` | boolean | `bool(row["completed"])` |
| `reminded_at` | TEXT | NULL | `reminded_at` | string \| null | 直传 |
| `created_at` | TEXT | NOT NULL | `created_at` | string | 直传 |
| `updated_at` | TEXT | NOT NULL | `updated_at` | string | 直传 |

### 1.4 时间格式契约

| 用途 | 格式 | 示例 | 生成方 |
|---|---|---|---|
| `remind_at`（用户输入） | `YYYY-MM-DDTHH:MM` | `2025-03-01T09:00` | 前端 `<input type="datetime-local">` |
| `created_at` / `updated_at` / `reminded_at` | `YYYY-MM-DDTHH:MM:SS` | `2025-02-28T20:11:03` | 服务端 `datetime.now().strftime(...)` |

校验规则（服务端，`todo/service.py`）：
- `remind_at` 非空时必须匹配正则 `^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$`，且能被 `datetime.strptime(v, "%Y-%m-%dT%H:%M")` 解析成功（拒绝 `2025-02-30T09:00` 这类非法日期）。
- 不合法 → 400 `VALIDATION_ERROR`，message「提醒时间格式应为 YYYY-MM-DDTHH:MM」。
- 允许过去时间（不报错），过期语义见第 3 节。

### 1.5 比较规则（提醒到点判定）
- 统一在服务端用 `datetime.now()` 生成 `now_str = now.strftime("%Y-%m-%dT%H:%M:%S")`。
- 判定「已到点」：`remind_at <= now_str[:16]`（字符串比较，因格式定长且字典序等价于时间序）。
  - 等价写法：`remind_at <= now.strftime("%Y-%m-%dT%H:%M")`。
- 判定「已提醒」：`reminded_at IS NOT NULL`。

---

## 2. 任务状态机

### 2.1 状态定义

任务有两个**正交**维度：

**维度 A：完成状态**
- `OPEN`（`completed = 0`）
- `DONE`（`completed = 1`）

**维度 B：提醒状态**（仅当 `remind_at IS NOT NULL` 时存在）
- `NO_REMIND`（`remind_at IS NULL`）
- `PENDING`（`remind_at IS NOT NULL` 且 `reminded_at IS NULL`）
- `FIRED`（`remind_at IS NOT NULL` 且 `reminded_at IS NOT NULL`）

### 2.2 完成状态迁移表

| 当前 | 事件 | 目标 | 副作用 |
|---|---|---|---|
| `OPEN` | `PATCH completion {completed:true}` | `DONE` | `updated_at = now` |
| `DONE` | `PATCH completion {completed:false}` | `OPEN` | `updated_at = now` |
| `OPEN` | `PATCH completion {completed:false}` | `OPEN` | 幂等，`updated_at = now` |
| `DONE` | `PATCH completion {completed:true}` | `DONE` | 幂等，`updated_at = now` |
| 任意 | `DELETE` | 终态（记录消失） | — |

> 完成状态**不影响** `reminded_at`：把任务标记完成不会清除已提醒记录；恢复未完成也不会让已提醒的提醒重新触发。

### 2.3 提醒状态迁移表

| 当前 | 事件 | 目标 | 副作用 |
|---|---|---|---|
| `NO_REMIND` | `PUT {remind_at: "..."}` | `PENDING` | `reminded_at = NULL` |
| `PENDING` | 到点 + `POST remind-ack` | `FIRED` | `reminded_at = now` |
| `PENDING` | 到点 + 页面加载 `consume-expired` | `FIRED` | `reminded_at = now`（**不弹窗**） |
| `PENDING` | `PUT {remind_at: 新值}`（值不同） | `PENDING` | `reminded_at = NULL`（可再次触发） |
| `PENDING` | `PUT {remind_at: 相同值}` | `PENDING` | 无变化 |
| `FIRED` | `PUT {remind_at: 新值}`（值不同） | `PENDING` | `reminded_at = NULL` |
| `FIRED` | `PUT {remind_at: 相同值}` | `FIRED` | 无变化 |
| `FIRED` | `POST remind-ack` | `FIRED` | 幂等，不改 `reminded_at` |
| 任意 | `PUT {remind_at: null}` | `NO_REMIND` | `reminded_at = NULL` |
| `PENDING` | `PATCH completion {completed:true}` | `PENDING`（保留） | 到点后 `due` 查询会跳过（见 2.4） |

### 2.4 `GET /api/reminders/due` 的判定式（唯一权威）

```
due = tasks WHERE remind_at IS NOT NULL
                AND reminded_at IS NULL
                AND completed = 0
                AND remind_at <= now_minute
ORDER BY remind_at ASC, id ASC
```

### 2.5 不变量（Invariants，测试可断言）

| 编号 | 不变量 |
|---|---|
| INV-1 | `remind_at IS NULL` ⇒ `reminded_at IS NULL` |
| INV-2 | `reminded_at IS NOT NULL` ⇒ `remind_at IS NOT NULL` |
| INV-3 | 同一任务在 `reminded_at` 非空后，`due` 查询永不返回它（除非 `remind_at` 被改成新值） |
| INV-4 | `completed` 只能是 0 或 1（DB CHECK 约束保证） |
| INV-5 | `created_at <= updated_at`（字符串比较） |
| INV-6 | 删除任务后，其 `id` 不再出现在任何接口响应中 |

---

## 3. 提醒「一次性」语义（FR-003 核心）

### 3.1 三条规则
1. **到点触发一次**：`due` 返回 → 前端展示 → 前端 ack → `reminded_at` 写入 → 后续 `due` 不再返回。
2. **关闭页面不触发**：提醒判定完全依赖前端轮询；页面关闭时无轮询，故不触发。
3. **重新打开不补发**：页面加载时先调用 `consume-expired`，把所有已过期且未提醒的任务静默标记为已提醒，因此不会补发。

### 3.2 时序图（页面打开时）

```
浏览器                          服务端
  │  POST /api/reminders/consume-expired
  ├──────────────────────────────▶│  UPDATE tasks SET reminded_at=now
  │◀──────────────────────────────┤  WHERE remind_at IS NOT NULL
  │  {consumed: N}                │    AND reminded_at IS NULL
  │                               │    AND remind_at <= now
  │  GET /api/tasks               │
  ├──────────────────────────────▶│
  │◀──────────────────────────────┤
  │  每 5s: GET /api/reminders/due│
  ├──────────────────────────────▶│
  │◀──────────────────────────────┤  [任务A]（新到点）
  │  展示页内提醒 + 浏览器通知     │
  │  POST /api/tasks/A/remind-ack │
  ├──────────────────────────────▶│  reminded_at = now
  │◀──────────────────────────────┤
  │  下一轮 due → 空              │
```

### 3.3 边界情形

| 情形 | 期望行为 |
|---|---|
| 提醒时间恰好等于当前分钟 | 视为已到点，触发 |
| 提醒时间在未来 1 分钟 | 不触发，下一分钟轮询时触发 |
| 页面打开时提醒已过期 3 天 | 静默消费，不弹窗 |
| 两个标签页同时打开 | 服务端 `reminded_at` 保证只弹一次（先 ack 者生效） |
| 提醒触发后用户刷新页面 | `reminded_at` 已写入，不再触发 |
| 用户把提醒时间改到未来 | `reminded_at` 重置为 `null`，到点后可再次触发 |
| 任务已完成但提醒到点 | 不触发（`completed=0` 条件不满足） |
| 任务完成后恢复未完成，且提醒已过期 | 不补发（`reminded_at` 已非空，或页面加载时被消费） |

---

## 4. 事务与并发

- 写操作（新增/编辑/删除/完成切换/ack/consume）各自在**单个事务**内完成：`with conn:` 提交，异常回滚。
- `consume-expired` 使用单条 `UPDATE ... WHERE ...` 语句，天然原子。
- `remind-ack` 使用 `UPDATE tasks SET reminded_at = ? WHERE id = ? AND reminded_at IS NULL`，随后 `SELECT` 返回当前行；若 `rowcount == 0` 说明已被其他标签页 ack，直接返回现有行（幂等）。
- 不使用 `SELECT ... FOR UPDATE`（SQLite 不支持），依赖上述条件更新实现幂等。

---

## 5. 持久化验证方案（FR-004 / TC-15）

测试步骤（T07 落地）：
1. 用临时目录 `tmp/todo_test.db` 创建 app 实例 A（`create_app({"db_path": tmp})`）。
2. 通过 `test_client()` 新增 2 个任务，其中一个标记完成，一个设置提醒并 ack。
3. 丢弃实例 A（不删除 db 文件）。
4. 用**同一 db 路径**创建 app 实例 B。
5. 断言：`GET /api/tasks` 返回 2 条；完成状态、`remind_at`、`reminded_at` 与步骤 2 一致。
6. 断言 `os.path.exists(tmp)` 为真，且文件大小 > 0。

> 该方案等价于「应用重启后数据仍然存在」，且不依赖真实进程重启，可在 CI 中稳定运行。

---

## 6. 交接说明

- **T05（Data Agent）**：按 1.2 的 DDL 建 `todo/schema.sql`，按 1.1 实现 `todo/db.py`（`get_conn()` / `init_db()`），字段名与类型不得改动。
- **T02/T03/T04**：按 2.2 / 2.3 的迁移表实现 `todo/service.py`，按 2.4 实现 `due` 查询，按第 4 节实现幂等 ack。
- **T07**：按第 5 节实现持久化测试；按 2.5 的不变量补充断言。
- **T09（QA）**：以 2.5 不变量 + 第 3.3 边界情形表作为验收清单。
