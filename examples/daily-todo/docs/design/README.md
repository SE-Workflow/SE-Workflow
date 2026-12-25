# 每日待办 · 设计工作包（T01）

本目录是 T01「设计工作包」的交付物，包含**总体设计**与**接口/状态/数据契约**两个子项，以及评审记录。

## 文档清单

| 文件 | 内容 | 对应子项 |
|---|---|---|
| `01-architecture.md` | 架构基线、组件边界、ADR、需求追溯矩阵、失败路径、目录结构基线、交接说明 | 子项 A：总体设计 |
| `02-api-contract.md` | 通用约定、错误码、Task 资源模型、8 个接口契约、前端提醒流程、19 条测试用例清单 | 子项 B：接口契约 |
| `03-data-and-state.md` | SQLite DDL、字段映射、时间格式、状态机迁移表、不变量、提醒一次性语义、事务与并发、持久化验证方案 | 子项 B：状态与数据契约 |
| `04-review-record.md` | 评审检查项（R-01~R-10）、发现与处置（F-01~F-09）、已知限制、需求覆盖自检、变更记录 | 评审记录 |
| `check_design.py` | 设计交付物自检脚本（文件完整性、需求覆盖、接口清单、关键术语） | 自检工具 |

## 快速索引（下游任务最常用的三处）

1. **接口字段名与状态码** → `02-api-contract.md` §1.3（Task 资源模型）、§3–§4
2. **建表 DDL** → `03-data-and-state.md` §1.2
3. **提醒一次性语义** → `03-data-and-state.md` §3（含时序图与边界情形表）

## 关键契约速查

- 固定地址：`http://127.0.0.1:5050`（默认值锁定，仅测试可覆盖）
- 数据库：`data/todo.db`，可用 `TODO_DB_PATH` 覆盖
- 响应包络：`{"ok": true, "data": ...}` / `{"ok": false, "error": {"code","message"}}`
- 时间格式：`remind_at` = `YYYY-MM-DDTHH:MM`；其余时间戳 = `YYYY-MM-DDTHH:MM:SS`
- 接口清单：
  - `GET /`（中文页面）
  - `GET /api/tasks`
  - `POST /api/tasks`
  - `GET /api/tasks/<id>`
  - `PUT /api/tasks/<id>`
  - `DELETE /api/tasks/<id>`
  - `PATCH /api/tasks/<id>/completion`
  - `GET /api/reminders/due`
  - `POST /api/tasks/<id>/remind-ack`
  - `POST /api/reminders/consume-expired`

## 自检结果

运行 `python docs/design/check_design.py` 输出：
`设计自检通过：5 个交付文件，6 条需求，9 个接口，9 项关键术语。`

- [x] 交付物已写入工作区且内容完整（4 份文档 + 本索引 + 自检脚本）
- [x] 覆盖 FR-001、FR-002、FR-003、FR-004、FR-005、NFR-001 全部 6 条需求
- [x] 边界、接口、状态机、失败路径、需求映射均经评审（见 `04-review-record.md` §1）
- [x] 可被后续任务直接读取使用（DD-01 §7、DD-03 §6 提供交接说明）
