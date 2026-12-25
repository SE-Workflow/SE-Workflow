# 每日待办（Daily Todo）

一个**本地运行**的中文待办事项网页应用：新增 / 编辑 / 删除任务，勾选完成与恢复未完成，
为任务设置一次性日期时间提醒（页面打开时触发页内提醒 + 浏览器通知），数据用 SQLite 落盘。

- 技术栈：**Flask 3 + SQLite（标准库 `sqlite3`）+ 原生 HTML / CSS / JavaScript**，无前端框架、无构建步骤、无外部服务。
- 固定地址：**http://127.0.0.1:5050**（仅监听回环地址，不对外暴露）。
- 界面语言：中文。

---

## 1. 环境要求

| 项 | 要求 |
|---|---|
| Python | 3.10 及以上（开发与验证环境：Python 3.14） |
| 依赖 | 仅 `Flask>=3.0,<4.0`（见 `requirements.txt`）；SQLite 使用 Python 标准库 `sqlite3` |
| 浏览器 | 任意现代浏览器（Chrome / Edge / Firefox / Safari） |
| 可选 | Node.js（仅用于运行前端提醒行为测试；未安装时该用例自动跳过，不影响其余测试） |

## 2. 安装

```bash
# 在项目根目录（本 README 所在目录）执行
python -m venv .venv

# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
```

> 若本机已安装 Flask 3.x，可跳过虚拟环境，直接进入下一步。

## 3. 启动

```bash
python app.py
```

启动后在浏览器打开：**http://127.0.0.1:5050**

- 首次启动会自动创建数据目录与数据库文件 `data/todo.db`（无需手工建库）。
- 停止服务：在终端按 `Ctrl+C`。
- 端口 5050 被占用时启动会直接失败（不会静默改端口，因为地址是固定契约）；请先释放 5050 端口。

### 3.1 可选环境变量

| 变量 | 默认值 | 说明 |
|---|---|---|
| `TODO_DB_PATH` | `data/todo.db` | SQLite 数据文件路径。可用于把数据放到别处，或让测试/冒烟脚本使用临时库。 |
| `TODO_HOST` | `127.0.0.1` | 仅测试/排障用；取值必须是回环地址（`127.0.0.1` / `localhost` / `::1`），否则启动报错。 |
| `TODO_PORT` | `5050` | 仅测试/排障用；默认锁定 5050。 |

示例（Windows PowerShell）：

```powershell
$env:TODO_DB_PATH = "D:\todo-data\todo.db"; python app.py
```

## 4. 使用说明

1. 在页面顶部表单填写**标题**（必填）、**备注**（可选）、**提醒时间**（可选，`YYYY-MM-DDTHH:MM`），点击「新增任务」。
2. 列表每行可**勾选完成 / 取消勾选**恢复未完成；也可**编辑**（改标题、备注、提醒时间）与**删除**。
3. 提醒为**一次性**：页面保持打开时，到达提醒时间会弹出页内横幅「提醒：<标题>」并高亮该任务行；
   浏览器允许通知时同时发送一条浏览器通知。同一次提醒不会重复触发。
4. 页面关闭期间不触发提醒；重新打开页面后**不会补发**已经过期的提醒（过期提醒被静默消费）。
5. 数据保存在 SQLite 文件里，刷新页面或重启应用后任务与完成状态都还在。

## 5. 运行自动化测试

```bash
python -m pytest -q
```

预期输出：`238 passed, 8 subtests passed`（全部通过）。

> 真实端口用例需要本机 `127.0.0.1:5050` 空闲；如果 `app.py` 正在运行，请先停止，否则该用例会按设计跳过，计数会少于上面的 238。

其他等价/补充方式：

```bash
# 标准库 unittest 方式（与 pytest 同一套用例）
python -m unittest discover -s tests -t .

# 真实进程冒烟：真实启动 python app.py（占用 5050 端口），走一遍增删改查、
# 完成状态切换、提醒接口，并验证「终止进程 → 用同一 db 文件重启 → 数据仍在」
python tests/smoke_server.py
```

> 所有自动化用例都使用 `tempfile` 下的临时数据库文件，不会污染 `data/todo.db`。
> `tests/smoke_server.py` 需要 5050 端口空闲。

### 5.1 测试覆盖对照（FR-005 要求）

| 验收要求 | 测试文件 | 关键用例 |
|---|---|---|
| 任务**新增** | `tests/test_tasks_api.py` | `TaskCreateTests`（创建成功 201、字段回显、校验失败 400） |
| 任务**编辑** | `tests/test_tasks_api.py` | `TaskUpdateTests`（改标题/备注/提醒时间、清空提醒、404、校验失败） |
| 任务**删除** | `tests/test_tasks_api.py` | `TaskDeleteTests`（删除后列表不含、重复删除 404） |
| **完成状态切换** | `tests/test_completion.py` | `CompletionToggleTests`（勾选完成、直读 SQLite 断言 `completed = 1`）、`CompletionRestoreTests`（恢复未完成、来回切换 5 次）、`CompletionIdempotencyTests`、`CompletionValidationTests`、`CompletionPersistenceTests` |
| **SQLite 持久化** | `tests/test_persistence.py`、`tests/test_fr004_persistence.py` | `test_tasks_survive_app_restart`、`test_edit_and_delete_survive_app_restart`、`test_init_db_is_idempotent`、`RealProcessRestartTests.test_tasks_survive_real_process_restart`（真实子进程重启）、`SchemaContractTests`（DDL / 索引 / CHECK / NOT NULL） |
| **页面打开时的提醒触发逻辑** | `tests/test_reminders.py`、`tests/test_reminder_frontend.py`、`tests/js/reminder_harness.js` | 服务端：`list_due_reminders` / `ack_reminder` / `consume_expired_reminders` 的到点判定、一次性、幂等、过期不补发；前端：`ReminderFrontendContractTests`（静态契约）+ `ReminderFrontendBehaviourTests`（用 Node 真实执行 `static/app.js`，断言「到点只弹一次页内横幅 + 尝试浏览器通知 + 只 ack 一次」「过期提醒不弹横幅且被静默消费」） |
| 技术栈约束（NFR-001） | `tests/test_nfr001_stack.py` | 仅 Flask + 标准库、无外部服务、无登录、无重复提醒/优先级/搜索/排序 |
| 页面与前端契约 | `tests/test_page.py` | 中文页面、表单与列表钩子、静态资源本地化、前端调用各接口 |
| 文档交付物（本 README） | `tests/test_readme.py` | 根目录 README 存在、含安装与启动步骤、固定地址、环境变量、测试命令，且引用的仓库路径真实存在 |

## 6. 项目结构

```
.
├── app.py                  # Flask 应用入口：路由、响应包络、错误映射；python app.py 启动
├── requirements.txt        # 仅 Flask
├── todo/
│   ├── db.py               # SQLite 连接与幂等建表（TODO_DB_PATH 解析）
│   ├── schema.sql          # tasks 表 DDL + 部分索引
│   └── service.py          # 校验、CRUD、完成状态、提醒一次性裁决
├── templates/index.html    # 中文单页
├── static/app.js           # 原生 JS：列表渲染、增删改、完成切换、提醒轮询
├── static/app.css          # 原生 CSS
├── tests/                  # 自动化测试（pytest / unittest 均可运行）
│   ├── support.py          # 临时数据库 + test_client 夹具
│   ├── test_tasks_api.py   # FR-001 增删改查
│   ├── test_completion.py  # FR-002 完成状态切换
│   ├── test_reminders.py   # FR-003 提醒服务端语义
│   ├── test_reminder_frontend.py + js/reminder_harness.js  # FR-003 前端提醒行为
│   ├── test_persistence.py / test_fr004_persistence.py    # FR-004 持久化
│   ├── test_nfr001_stack.py# NFR-001 技术栈与范围约束
│   ├── test_page.py        # 页面与前端契约
│   ├── test_readme.py      # 本 README 的交付物断言（启动步骤等）
│   └── smoke_server.py     # 真实进程冒烟脚本
├── docs/
│   ├── design/             # 设计工作包（架构、接口契约、数据与状态、评审记录）
│   └── evidence/           # 各需求的逐条验收证据
└── data/todo.db            # 运行时自动生成（首次启动创建）
```

## 7. 接口速查

统一响应包络：成功 `{"ok": true, "data": ...}`；失败 `{"ok": false, "error": {"code", "message"}}`（`message` 为中文）。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/` | 中文页面 |
| GET | `/api/tasks` | 任务列表 |
| POST | `/api/tasks` | 新增任务（`title` 必填，`note` / `remind_at` 可选） |
| GET | `/api/tasks/<id>` | 单个任务 |
| PUT | `/api/tasks/<id>` | 编辑任务 |
| DELETE | `/api/tasks/<id>` | 删除任务 |
| PATCH | `/api/tasks/<id>/completion` | 设置完成状态（`{"completed": true/false}`） |
| GET | `/api/reminders/due` | 当前到点且未提醒过的任务 |
| POST | `/api/tasks/<id>/remind-ack` | 确认已提醒（一次性，幂等） |
| POST | `/api/reminders/consume-expired` | 静默消费过期提醒（不补发） |

完整字段、状态码与错误码见 `docs/design/02-api-contract.md`。

## 8. 常见问题

| 现象 | 处理 |
|---|---|
| 启动报端口占用 | 5050 被其他程序占用，先释放该端口（地址为固定契约，不会自动换端口）。 |
| 页面能打开但列表为空 | 首次启动数据库为空属正常；新增任务后刷新即可看到。 |
| 到点没有浏览器通知 | 浏览器通知需要授权；未授权时仍会显示页内横幅提醒。 |
| 提醒没触发 | 提醒只在页面打开时触发；页面关闭期间到点的提醒不会在重新打开后补发。 |
| 想清空数据 | 停止服务后删除 `data/todo.db`（或 `TODO_DB_PATH` 指向的文件），再次启动会自动重建空库。 |

## 9. 相关文档

- 设计工作包索引：`docs/design/README.md`
- 架构与 ADR：`docs/design/01-architecture.md`
- 接口契约：`docs/design/02-api-contract.md`
- 数据与状态契约：`docs/design/03-data-and-state.md`
- 逐条验收证据：`docs/evidence/`
