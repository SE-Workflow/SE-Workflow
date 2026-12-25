# 每日待办 · 交付文档（T10）

- 文档编号：DD-10
- 版本：v1.0（首版交付基线）
- 状态：已交付（自检通过，见 §9）
- 适用任务：T10 交付文档：安装、配置、接口与需求追溯说明
- 上游输入：T01（设计工作包）、T02（FR-001）、T03（FR-002）、T04（FR-003）、T05（FR-004）、T06（NFR-001）、T07（FR-005）、T08/T09（验证）
- 下游消费者：T11（发布准备与验收基线）、以及**任何未参与开发的人**

> 本文档的目标：**一个没参与开发的人，只读本文档 + 仓库，就能在当前环境把「每日待办」装起来、跑起来、验一遍、并知道出问题怎么办。**
> 所有命令都在本仓库根目录（`README.md` 所在目录）执行，且都在当前环境**实际运行过**（结果见 §8）。

---

## 0. 文档地图（先看哪一份）

| 我想知道… | 看这里 |
|---|---|
| 怎么装、怎么启动、怎么跑测试 | `README.md`（项目根，面向使用者）+ 本文 §1 / §2 / §8 |
| 有哪些配置项、默认值、能不能改 | 本文 §3 |
| 有哪些接口、字段、状态码、错误码 | 本文 §4（速查）+ `docs/design/02-api-contract.md`（权威契约） |
| 系统有什么限制、什么不做 | 本文 §5 + `docs/design/01-architecture.md` §1.3 |
| 出错了怎么排查、怎么恢复 | 本文 §6 |
| 某条需求由谁实现、被哪个测试证明 | 本文 §7（需求追溯索引） |
| 怎么一键复核全部结论 | 本文 §8（验证入口） |
| 怎么升级 / 回滚 / 备份 / 清库 | 本文 §9 |
| 设计决策与理由（ADR） | `docs/design/01-architecture.md` §2.4 |
| 数据表结构、状态机、不变量 | `docs/design/03-data-and-state.md` |
| 逐条验收证据（实现方 + QA） | `docs/evidence/` |

**文档清单（本目录）**

| 文件 | 内容 |
|---|---|
| `docs/delivery/README.md` | 本文件：交付总览、安装/构建、配置、接口速查、运行限制、错误处理、验证入口、升级回滚 |
| `docs/delivery/requirements-traceability.md` | 需求追溯索引（FR-001~FR-005、NFR-001 → 实现 → 测试 → 证据 → 复核命令） |
| `docs/delivery/check_delivery.py` | 交付文档自检脚本（文档完整性 + 引用路径存在性 + 追溯覆盖） |

---

## 1. 交付物清单（这个仓库里有什么）

| 类别 | 路径 | 说明 |
|---|---|---|
| 应用入口 | `app.py` | Flask 应用工厂 `create_app(config)` + 路由 + 统一响应包络 + 错误映射；`python app.py` 启动 |
| 领域/服务层 | `todo/service.py` | 校验、任务 CRUD、完成状态切换、提醒一次性裁决（`list_due_reminders` / `ack_reminder` / `consume_expired_reminders`） |
| 数据访问层 | `todo/db.py`、`todo/schema.sql` | 连接管理、`TODO_DB_PATH` 解析、幂等建表；`tasks` 表 DDL + 部分索引 |
| 前端 | `templates/index.html`、`static/app.js`、`static/app.css` | 中文单页；原生 JS（列表渲染、增删改、完成切换、提醒轮询）；原生 CSS |
| 依赖声明 | `requirements.txt` | 仅 `Flask>=3.0,<4.0`（SQLite 走标准库 `sqlite3`） |
| 使用说明 | `README.md` | 面向使用者的安装 / 启动 / 使用 / 测试说明 |
| 设计契约 | `docs/design/` | 架构（DD-01）、接口契约（DD-02）、数据与状态（DD-03）、评审记录（DD-04） |
| 验收证据 | `docs/evidence/` | T02~T09 逐条验收证据与验证报告 |
| 交付文档 | `docs/delivery/` | 本文件 + 需求追溯索引 + 自检脚本 |
| 自动化测试 | `tests/` | 10 个测试模块共 **238 个用例**（pytest / unittest 同一套）+ 2 个可执行脚本 + 1 个 Node 夹具 |
| 运行时数据 | `data/todo.db` | **首次启动自动创建**（当前仓库内已存在一个空库，0 条任务，16384 字节） |

**没有的东西（有意为之，见 §5）**：无 `package.json` / 无构建产物 / 无 Dockerfile / 无 CI 配置 / 无数据库迁移工具 / 无 `.env` 文件。

---

## 2. 安装与构建

### 2.1 环境要求（当前验证环境实测值）

| 项 | 要求 | 当前环境实测 |
|---|---|---|
| 操作系统 | Windows / macOS / Linux 均可 | Windows 11（`Windows-11-10.0.26100-SP0`） |
| Python | 3.10 及以上 | 3.14.5（MSC v.1944, 64-bit） |
| Flask | `>=3.0,<4.0` | 3.1.3 |
| SQLite | Python 标准库 `sqlite3`（无需安装） | 3.50.4 |
| 测试框架 | pytest（可选，环境已有）；标准库 `unittest` 亦可 | pytest 9.2.0 |
| Node.js | **可选**，仅用于真实执行 `static/app.js` 的提醒行为夹具 | v26.14.0 |
| 浏览器 | 任意现代浏览器 | — |

### 2.2 安装步骤（3 条命令）

```bash
python -m venv .venv

# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
```

> 代码块里的 `# Windows` / `# macOS / Linux` 是注释行，不是文档标题。

- 若本机已装 Flask 3.x，可跳过虚拟环境，直接 `pip install -r requirements.txt`（幂等）。
- **不需要联网安装任何前端依赖**：前端是原生 HTML/CSS/JS，无 npm、无 CDN、无构建步骤。
- 当前环境实测：`python -c "import flask"` 可用（Flask 3.1.3），仓库内**没有** `.venv` 目录（未创建虚拟环境，直接使用系统 Python）。

### 2.3 构建步骤

**没有构建步骤。** 本项目是「源码即产物」：

| 常见构建环节 | 本项目 |
|---|---|
| 前端打包（webpack/vite） | 无。`static/app.js`、`static/app.css` 由 Flask 直接作为静态文件提供 |
| 依赖锁定文件 | 无 `package-lock.json`；Python 侧仅 `requirements.txt` 一行 |
| 数据库迁移 | 无迁移工具。启动时执行 `todo/schema.sql`（全部 `IF NOT EXISTS`，幂等） |
| 编译 | 无。Python 解释执行 |

> 因此「安装完成」= 「可以启动」。安装后直接进入 §2.4。

### 2.4 启动与停止

```bash
python app.py
```

- 启动后浏览器打开：**http://127.0.0.1:5050**
- 首次启动自动创建 `data/` 目录与 `data/todo.db`（无需手工建库）。
- 停止：终端按 `Ctrl+C`。
- 端口 5050 被占用时**启动直接失败**（不会静默换端口，因为地址是固定契约，见 §5.1）。

**启动成功的判据（可复制的自检）**

```bash
python -c "import urllib.request;print(urllib.request.urlopen('http://127.0.0.1:5050/').status)"
```

预期输出 `200`。服务端控制台会打印 `* Running on http://127.0.0.1:5050`。

### 2.5 冒烟验证（真实进程，30 秒内跑完）

```bash
python tests/smoke_server.py
```

该脚本会真实启动 `python app.py`（占用 5050 端口，使用临时数据库），走一遍增删改查、完成状态切换、提醒接口，并验证「终止进程 → 用同一 db 文件重启 → 数据仍在」。**运行前请确保 5050 端口空闲。**

---

## 3. 配置项

### 3.1 配置来源与优先级

| 优先级 | 来源 | 说明 |
|---|---|---|
| 1（最高） | `create_app({"db_path": ...})` 显式参数 | 仅测试/嵌入使用 |
| 2 | 环境变量 `TODO_DB_PATH` | 见下表 |
| 3（最低） | 内置默认值 | `data/todo.db`、`127.0.0.1`、`5050` |

### 3.2 配置项全表

| 配置项 | 类型 | 默认值 | 允许取值 | 生效方式 | 说明 |
|---|---|---|---|---|---|
| `TODO_DB_PATH` | 路径字符串 | `data/todo.db`（相对项目根） | 任意可写路径 | 启动时读取 | SQLite 数据文件。父目录不存在会自动创建。测试与冒烟脚本用它指向临时库，避免污染真实数据 |
| `TODO_HOST` | 字符串 | `127.0.0.1` | **仅** `127.0.0.1` / `localhost` / `::1` | 启动时读取 | 仅测试/排障用。**非回环取值会直接抛 `ValueError` 拒绝启动**（ADR-07 / NFR-001：不得绑定 `0.0.0.0`） |
| `TODO_PORT` | 整数 | `5050` | 任意合法端口 | 启动时读取 | 仅测试/排障用。默认锁定 5050（FR-004 固定地址） |
| `app.config["DB_PATH"]` | 字符串 | 由 `TODO_DB_PATH` 解析 | — | `create_app()` 内 | 应用内部实际使用的库路径（只读观察点） |
| `app.config["HOST"]` / `["PORT"]` | 字符串 / 整数 | `127.0.0.1` / `5050` | — | `create_app()` 内 | 默认地址常量，供测试断言（TC-16） |
| `window.__TODO_CONFIG__.reminderPollMs` | 整数（毫秒） | `5000` | 正整数 | 页面加载时读取 | **前端**提醒轮询间隔，仅测试/排障用（契约 §5 要求可读取/覆盖） |

**没有的配置项**：无账号/密码、无 API Key、无数据库连接串、无日志级别开关、无 CORS 配置、无代理配置。**仓库内不存在 `.env` 文件，也不需要创建。**

### 3.3 配置示例

Windows PowerShell：

```powershell
$env:TODO_DB_PATH = "D:\todo-data\todo.db"; python app.py
```

macOS / Linux：

```bash
TODO_DB_PATH=/tmp/todo-data/todo.db python app.py
```

测试用（临时端口，避免与正在运行的服务冲突）：

```bash
TODO_PORT=5051 python app.py
```

> 注意：`TODO_PORT` 改了之后，浏览器要访问对应端口；**交付验收必须用默认的 5050**。

### 3.4 配置校验与失败行为

| 情况 | 行为 |
|---|---|
| `TODO_HOST` 非回环（如 `0.0.0.0`） | 启动时抛 `ValueError: TODO_HOST 只允许回环地址 ...`，进程退出，不监听任何端口 |
| `TODO_PORT` 非整数 | `int()` 抛 `ValueError`，进程退出 |
| `TODO_PORT` 被占用 | Flask 启动报 `OSError: [WinError 10048]` / `Address already in use`，进程退出（不自动换端口） |
| `TODO_DB_PATH` 指向不可写目录 | 首次建库时抛 `sqlite3.OperationalError`，进程退出 |
| `TODO_DB_PATH` 指向不存在的父目录 | 自动创建父目录后建库（正常路径） |

---

## 4. 外部接口

### 4.1 接口总览（10 条路由，与 `docs/design/02-api-contract.md` 一致）

| # | 方法 | 路径 | 用途 | 成功状态码 | 需求 |
|---|---|---|---|---|---|
| 1 | GET | `/` | 中文单页（`templates/index.html`） | 200 | FR-004 |
| 2 | GET | `/api/tasks` | 任务列表（固定排序 `completed ASC, id DESC`） | 200 | FR-001 |
| 3 | POST | `/api/tasks` | 新增任务 | 201 | FR-001 |
| 4 | GET | `/api/tasks/<id>` | 读取单个任务 | 200 | FR-001 |
| 5 | PUT | `/api/tasks/<id>` | 编辑任务（部分更新） | 200 | FR-001 |
| 6 | DELETE | `/api/tasks/<id>` | 删除任务 | 200 | FR-001 |
| 7 | PATCH | `/api/tasks/<id>/completion` | 设置完成状态（`{"completed": true/false}`） | 200 | FR-002 |
| 8 | GET | `/api/reminders/due` | 当前到点且未提醒过的任务（纯查询） | 200 | FR-003 |
| 9 | POST | `/api/tasks/<id>/remind-ack` | 确认提醒已触发（一次性、幂等） | 200 | FR-003 |
| 10 | POST | `/api/reminders/consume-expired` | 静默消费过期提醒（不补发） | 200 | FR-003 |

另有 Flask 默认静态资源路由 `GET /static/<path>`（`app.js` / `app.css`，全部本地文件）。

### 4.2 通用约定

| 项 | 约定 |
|---|---|
| Base URL | `http://127.0.0.1:5050` |
| 数据格式 | `application/json; charset=utf-8`（页面路由除外）；中文不转义（`ensure_ascii=False`） |
| 鉴权 | **无**（NFR-001 明确不含登录） |
| 成功包络 | `{"ok": true, "data": ...}` |
| 失败包络 | `{"ok": false, "error": {"code": "...", "message": "中文提示"}}` |
| 时间格式 | `remind_at` = `YYYY-MM-DDTHH:MM`；其余时间戳 = `YYYY-MM-DDTHH:MM:SS`；均为**本地时间字符串，无时区后缀** |
| 布尔值 | JSON `true` / `false`（数据库存 0/1） |
| 字段命名 | 一律 `snake_case` |
| 幂等性 | `GET` / `PUT` / `PATCH` / `DELETE` 幂等；`POST /api/tasks` 非幂等 |

### 4.3 Task 资源模型（8 个字段，唯一权威定义）

| 字段 | 类型 | 可空 | 说明 |
|---|---|---|---|
| `id` | integer | 否 | 自增主键，服务端生成 |
| `title` | string | 否 | 1–200 字符，去除首尾空白后不得为空 |
| `note` | string | 是 | 0–2000 字符，默认 `""` |
| `remind_at` | string \| null | 是 | `YYYY-MM-DDTHH:MM`，默认 `null` |
| `completed` | boolean | 否 | 默认 `false` |
| `reminded_at` | string \| null | 是 | 提醒已触发的时间戳，`null` = 尚未提醒 |
| `created_at` | string | 否 | `YYYY-MM-DDTHH:MM:SS`，服务端生成 |
| `updated_at` | string | 否 | `YYYY-MM-DDTHH:MM:SS`，服务端生成 |

> 客户端**不得**提交 `id` / `created_at` / `updated_at` / `reminded_at`；若提交则被忽略（不报错）。

### 4.4 错误码表（5 类）

| HTTP | `code` | 触发条件 | 中文 `message` 示例 |
|---|---|---|---|
| 400 | `VALIDATION_ERROR` | 字段缺失 / 类型错误 / 格式非法 | 「标题不能为空」「提醒时间格式应为 YYYY-MM-DDTHH:MM」「完成状态必须是布尔值」 |
| 400 | `BAD_REQUEST` | 请求体不是合法 JSON 对象 | 「请求格式不正确」 |
| 404 | `NOT_FOUND` | 任务 id 不存在 / 路由不存在 | 「任务不存在」「接口不存在」 |
| 405 | `METHOD_NOT_ALLOWED` | 方法不支持 | 「不支持的请求方法」 |
| 500 | `STORAGE_ERROR` | 数据库读写失败 / 未预期异常 | 「保存失败，请重试」「服务器内部错误」 |

### 4.5 关键语义（调用方必须知道的 5 条）

1. **列表排序固定**：`completed ASC, id DESC`（未完成在前，新建在前）。**不接受客户端排序参数**（NFR-001 不含排序）。
2. **`PUT` 是部分更新**：只提交出现的字段，未出现的保持原值。`remind_at` 显式传 `null` = 清除提醒，同时把 `reminded_at` 重置为 `null`；`remind_at` 改成**不同的非空值** → `reminded_at` 重置为 `null`（新提醒可再次触发）；`remind_at` 未变化 → `reminded_at` 保持不变（不重复触发）。
3. **提醒到点判定（服务端唯一裁决）**：`remind_at IS NOT NULL AND reminded_at IS NULL AND completed = 0 AND remind_at <= now_minute`，按 `remind_at ASC, id ASC` 排序。`GET /api/reminders/due` **不修改任何数据**，可安全轮询。
4. **一次性由 `reminded_at` 裁决**：前端展示提醒后调 `POST /api/tasks/<id>/remind-ack`；重复 ack 幂等（返回首次触发时间）；多标签页并发时先 ack 者生效。
5. **过期不补发**：页面加载时**先**调 `POST /api/reminders/consume-expired`（把所有已过期未提醒任务静默标记为已提醒，**含已完成任务**，不返回提醒内容），**再**进入 5 秒轮询。

### 4.6 前端提醒流程（契约的一部分）

```
页面加载
  ├─ 1. POST /api/reminders/consume-expired   （静默消费过期提醒，不弹窗）
  ├─ 2. GET  /api/tasks                        （渲染列表）
  ├─ 3. 请求通知权限（若 Notification 存在且 permission === 'default'）
  └─ 4. 启动轮询：每 5 秒 GET /api/reminders/due
          └─ 对返回的每个任务：
               a. 页内提醒：顶部横幅「提醒：<title>」+ 任务行高亮
               b. 若 Notification.permission === 'granted' → new Notification(...)
               c. POST /api/tasks/<id>/remind-ack   （标记已触发，防止重复）
```

约束：轮询间隔常量 `REMINDER_POLL_MS = 5000`，可被 `window.__TODO_CONFIG__.reminderPollMs` 覆盖；页面隐藏（`document.hidden`）时**不停止**轮询；浏览器不支持 `Notification` 时静默降级为仅页内提醒，不抛错。

### 4.7 手工调用示例（curl / PowerShell 均可）

```bash
# 新增任务
curl -s -X POST http://127.0.0.1:5050/api/tasks \
  -H "Content-Type: application/json" \
  -d "{\"title\":\"写周报\",\"note\":\"周五前提交\",\"remind_at\":\"2030-03-01T09:00\"}"

# 列表
curl -s http://127.0.0.1:5050/api/tasks

# 勾选完成 / 恢复未完成
curl -s -X PATCH http://127.0.0.1:5050/api/tasks/1/completion \
  -H "Content-Type: application/json" -d "{\"completed\":true}"

# 当前到点提醒 → 确认已提醒
curl -s http://127.0.0.1:5050/api/reminders/due
curl -s -X POST http://127.0.0.1:5050/api/tasks/1/remind-ack

# 删除
curl -s -X DELETE http://127.0.0.1:5050/api/tasks/1
```

> 完整字段、状态码、请求/响应示例见 `docs/design/02-api-contract.md` §3–§5（权威契约，本文只做速查）。

---

## 5. 运行限制

### 5.1 硬限制（不可绕过）

| 限制 | 说明 | 依据 |
|---|---|---|
| 固定地址 `http://127.0.0.1:5050` | 默认 host/port 锁定；端口被占用时启动失败，**不自动换端口** | FR-004、ADR-06 |
| 仅监听回环地址 | `TODO_HOST` 只接受 `127.0.0.1` / `localhost` / `::1`，非回环取值直接拒绝启动；**不得绑定 `0.0.0.0`** | NFR-001、ADR-07 |
| 单机单用户 | 无账号、无登录、无鉴权、无多人协作；任何能访问本机 5050 的进程都能读写数据 | NFR-001 |
| 无外部服务 | 不依赖 CDN、邮件、推送网关、云数据库；`templates/` 与 `static/` 中不含 `http://` / `https://` 资源引用 | NFR-001 |
| 技术栈锁定 | Flask 3 + SQLite（标准库 `sqlite3`）+ 原生 HTML/CSS/JS；不引入 ORM、前端框架、构建工具 | NFR-001 |
| 提醒只在页面打开时触发 | 后端**没有**后台线程 / 定时器 / 调度器；页面关闭期间到点的提醒不会触发，重新打开后**不补发** | FR-003、ADR-03 |
| 提醒精度约 ±5 秒 | 前端每 5 秒轮询一次；到点判定为**分钟粒度**（`remind_at <= now_minute`，字符串比较），提醒时间不精确到秒 | ADR-02、DD-03 §2.4 |
| 时间无时区 | 全部为本地时间字符串，服务端不做时区换算；跨时区使用需自行换算 | ADR-04 |
| 单进程 | 使用 Flask 开发服务器（`debug=False`），非生产级 WSGI 部署；不支持多 worker | 首版范围 |

### 5.2 明确不做（Out of Scope，来自 NFR-001）

账号登录 / 鉴权、多人协作、**重复提醒（周期提醒）**、**优先级**、**搜索**、**排序**、标签、附件、导入导出、外部服务集成。

> 边界判定规则：任何需求若需要「用户身份」「网络服务」「周期调度」三者之一，即判定为范围外。

### 5.3 数据与容量限制

| 项 | 限制 |
|---|---|
| 标题长度 | 1–200 字符（trim 后不得为空） |
| 备注长度 | 0–2000 字符 |
| 提醒时间 | 必须是合法 `YYYY-MM-DDTHH:MM`；**允许为过去时间**（不报错，按过期语义处理） |
| 任务数量 | 无硬限制；首版按「个人每日待办」量级设计（列表一次性全量返回，无分页） |
| 并发 | 单进程 + SQLite 文件锁；多标签页并发 ack 由条件 UPDATE 保证只生效一次 |
| 数据文件 | 单个 `data/todo.db`；无自动备份、无归档 |

### 5.4 已知限制与观察项（来自 T08/T09）

| 编号 | 观察 | 影响 | 处置 |
|---|---|---|---|
| O-01 | 到点判定为分钟粒度 | 提醒时间不精确到秒 | 与 DD-03 §2.4 冻结判定式一致，属设计选择 |
| O-02 | 真实端口用例（`tests/test_qa_acceptance.py::AC-23`、`tests/smoke_server.py`、`tests/qa_startup_check.py`）需要 5050 空闲 | 端口被占用时相关用例会 `skipTest` 或脚本失败 | 复现前确保 5050 空闲；跳过会在 `-v` 输出中显式标记，不会伪造通过 |
| O-03 | 前端提醒行为验证依赖 Node.js（`tests/js/reminder_harness.js`） | 无 Node 时该层证据缺失（用例走 `skipUnless`） | 当前环境 Node v26.14.0 可用，相关用例真实执行 |
| O-04 | 使用 Flask 开发服务器 | 不适合公网/生产部署 | 首版定位为本地单机应用（§5.1） |

---

## 6. 错误处理

### 6.1 错误处理分层

| 层 | 职责 | 失败时做什么 |
|---|---|---|
| 前端 `static/app.js` | 展示错误、回读服务端真实状态 | 把 `error.message`（中文）显示在页面错误区；失败后重新 `GET /api/tasks` 回读，避免界面与服务端不一致 |
| 路由层 `app.py` | 协议转换、状态码映射 | `TodoError` → 对应状态码；`404`/`405` → JSON 包络；未预期异常 → `logger.exception` + 500 `STORAGE_ERROR` |
| 服务层 `todo/service.py` | 业务校验、状态机、事务 | 抛 `ValidationError`(400) / `NotFoundError`(404) / `StorageError`(500)，均带中文 message |
| 数据层 `todo/db.py` | 连接与建表 | 父目录不存在则创建；`sqlite3.Error` 由服务层包装为 `StorageError` |

**统一原则**：任何失败都返回 `{"ok": false, "error": {"code", "message"}}`，`message` 为**中文**、可直接展示给用户；不返回 HTML 错误页、不泄露堆栈。

### 6.2 错误场景 → 用户可见结果 → 恢复方式

| 场景 | HTTP / 表现 | 用户可见结果 | 恢复方式 |
|---|---|---|---|
| 标题为空 / 全空白 | 400 `VALIDATION_ERROR` | 页面提示「标题不能为空」 | 填写标题后重试 |
| 标题超 200 字符 | 400 `VALIDATION_ERROR` | 「标题不能超过 200 个字符」 | 缩短标题 |
| 备注超 2000 字符 | 400 `VALIDATION_ERROR` | 「备注不能超过 2000 个字符」 | 缩短备注 |
| 提醒时间格式非法 | 400 `VALIDATION_ERROR` | 「提醒时间格式应为 YYYY-MM-DDTHH:MM」 | 用日期时间控件重选 |
| `completed` 缺失或非布尔 | 400 `VALIDATION_ERROR` | 「完成状态必须是布尔值」 | 传 `true` / `false` |
| 请求体不是 JSON 对象 | 400 `BAD_REQUEST` | 「请求格式不正确」 | 修正请求体 |
| 任务 id 不存在（读/改/删/ack） | 404 `NOT_FOUND` | 「任务不存在」 | 刷新列表（任务可能已被删除） |
| 路由不存在 | 404 `NOT_FOUND` | 「接口不存在」 | 检查路径 |
| 方法不支持 | 405 `METHOD_NOT_ALLOWED` | 「不支持的请求方法」 | 检查 HTTP 方法 |
| 数据库写入失败 | 500 `STORAGE_ERROR` | 「保存失败，请重试」 | 检查磁盘空间/文件权限后重试；服务端日志有堆栈 |
| 未预期异常 | 500 `STORAGE_ERROR` | 「服务器内部错误」 | 查看服务端控制台堆栈 |
| 浏览器不支持/拒绝通知 | 无错误 | 仅页内横幅提醒（顶部「提醒：<标题>」+ 任务行高亮） | 无需处理；如需浏览器通知请在浏览器地址栏允许通知 |
| 页面关闭期间到点 | 无错误 | 不触发；重新打开后该提醒被静默消费，**不补发** | 设计行为（FR-003） |
| 多标签页同时打开 | 无错误 | 仅一个标签页弹提醒（先 ack 者生效） | 设计行为（ADR-01） |
| 端口 5050 被占用 | 启动失败 | 控制台 `Address already in use` | 释放 5050 端口后重启（§6.3） |
| `TODO_HOST` 非回环 | 启动失败 | `ValueError: TODO_HOST 只允许回环地址 ...` | 改回 `127.0.0.1` 或删除该变量 |
| 数据库文件损坏 | 接口 500 | 「保存失败，请重试」 | 停止服务 → 备份/移走 `data/todo.db` → 重启自动重建空库（§9.3） |

### 6.3 常见故障排查（按现象查）

| 现象 | 排查步骤 |
|---|---|
| 启动报端口占用 | ① 确认是否有另一个 `python app.py` 在跑；② 换端口临时验证：`TODO_PORT=5051 python app.py`；③ 释放 5050 后按默认方式重启（**交付验收必须用 5050**） |
| 浏览器打不开页面 | ① 确认控制台打印了 `* Running on http://127.0.0.1:5050`；② 确认访问的是 `http://`（不是 `https://`）；③ 确认没有代理拦截回环地址 |
| 页面能打开但列表为空 | 首次启动数据库为空属正常；新增任务后刷新即可看到。若刚重启过，确认 `TODO_DB_PATH` 没有指向别的文件 |
| 到点没有浏览器通知 | 浏览器通知需要授权；未授权时仍会显示页内横幅。检查地址栏通知权限 |
| 提醒没触发 | 提醒只在**页面打开时**触发；页面关闭期间到点的提醒不会在重新打开后补发。另外：已完成任务的提醒不触发；`reminded_at` 非空的任务不再触发 |
| 提醒重复弹 | 不应发生（服务端 `reminded_at` 裁决）。若发生，检查是否手动清过 `reminded_at`，或 `remind_at` 被改成了新值（改新值会重置 `reminded_at`，属预期） |
| 数据不见了 | 确认启动时用的 `TODO_DB_PATH` 与之前一致；确认没有删除 `data/todo.db` |
| 测试失败 | ① 先跑 `python -m pytest -q` 看是否全绿（预期 `238 passed, 8 subtests passed`）；② 若只有真实端口用例失败/跳过，检查 5050 是否空闲；③ 若前端行为用例跳过，检查 `node --version` |

### 6.4 日志与可观测性

| 项 | 说明 |
|---|---|
| 服务端日志 | Flask 默认输出到控制台（stdout/stderr）：启动信息、每条请求的访问日志、未预期异常的完整堆栈（`app.logger.exception`） |
| 无日志文件 | 首版不写日志文件、不做日志轮转；需要留存请自行重定向：`python app.py > server.log 2>&1` |
| 数据观察点 | 直接读 SQLite：`python -c "import sqlite3;print(sqlite3.connect('data/todo.db').execute('select * from tasks').fetchall())"` |
| 健康检查 | 无独立 `/health` 路由；用 `GET /` 返回 200 作为存活判据（§2.4） |
| 无指标/追踪 | 首版不含 metrics、tracing、告警（NFR-001 范围外） |

---

## 7. 需求追溯索引

> 完整版（含每条验收标准 → 实现 → 测试 → 证据 → 复核命令）见 **`docs/delivery/requirements-traceability.md`**。此处为速查摘要。

| 需求 | 一句话 | 实现位置 | 主要自动化证据 | 复核命令 |
|---|---|---|---|---|
| **FR-001** | 本地网页任务列表，支持新增/编辑/删除；任务含标题、备注、可选提醒时间、完成状态 | `app.py`（`/api/tasks*`）、`todo/service.py`（`create_task`/`update_task`/`delete_task`/`list_tasks`）、`static/app.js` | `tests/test_tasks_api.py`（35）、`tests/test_page.py`（12）、`tests/test_qa_acceptance.py::Fr001TaskCrudAcceptanceTests`（7） | `python -m pytest tests/test_tasks_api.py -q` |
| **FR-002** | 勾选完成 / 恢复未完成；刷新与重启后状态保持 | `todo/service.py::set_completed`、`PATCH /api/tasks/<id>/completion`、`static/app.js::toggleCompleted` | `tests/test_completion.py`（25）、`tests/test_qa_acceptance.py::Fr002CompletionAcceptanceTests`（5） | `python -m pytest tests/test_completion.py -q` |
| **FR-003** | 一次性日期时间提醒；页面打开时触发一次页内提醒 + 浏览器通知；关闭期间不触发、重开不补发、不重复触发 | `todo/service.py`（`list_due_reminders`/`ack_reminder`/`consume_expired_reminders`）、`static/app.js`（轮询 + `fireReminder`） | `tests/test_reminders.py`（42）、`tests/test_reminder_frontend.py`（9）+ `tests/js/reminder_harness.js`、`tests/test_qa_acceptance.py::Fr003ReminderAcceptanceTests`（8） | `python -m pytest tests/test_reminders.py tests/test_reminder_frontend.py -q` |
| **FR-004** | SQLite 持久化，重启后数据仍在；固定 `http://127.0.0.1:5050`；中文界面 | `todo/db.py`、`todo/schema.sql`、`app.py`（`DEFAULT_HOST`/`DEFAULT_PORT`）、`templates/index.html` | `tests/test_persistence.py`（3）、`tests/test_fr004_persistence.py`（16，含真实子进程重启）、`tests/test_qa_acceptance.py::Fr004RuntimeAcceptanceTests`（4） | `python -m pytest tests/test_persistence.py tests/test_fr004_persistence.py -q` |
| **FR-005** | README、自动化测试、清晰启动方式；测试覆盖增删改、完成切换、SQLite 持久化、页面打开时的提醒逻辑 | `README.md`、`tests/`（10 个模块 238 用例）、`tests/smoke_server.py`、`tests/qa_startup_check.py` | `tests/test_readme.py`（14）、全量套件、`tests/test_qa_acceptance.py::Fr005ReadmeAndSuiteAcceptanceTests`（4） | `python -m pytest -q` + `python tests/qa_startup_check.py` |
| **NFR-001** | 仅 Flask + SQLite + 原生前端；无外部服务；不含登录、多人协作、重复提醒、优先级、搜索、排序 | 全部（`requirements.txt` 仅 Flask；`templates/`、`static/` 无外部 URL） | `tests/test_nfr001_stack.py`（47）、`tests/test_qa_acceptance.py::Nfr001ScopeAcceptanceTests`（7） | `python -m pytest tests/test_nfr001_stack.py -q` |

**测试模块 → 用例数（`python -m pytest --collect-only -q` 实测）**

| 测试模块 | 用例数 | 覆盖 |
|---|---|---|
| `tests/test_tasks_api.py` | 35 | FR-001 增删改查 + 异常路径 |
| `tests/test_completion.py` | 25 | FR-002 完成状态切换 |
| `tests/test_reminders.py` | 42 | FR-003 服务端提醒语义 |
| `tests/test_reminder_frontend.py` | 9 | FR-003 前端提醒行为（含 Node 夹具） |
| `tests/test_persistence.py` | 3 | FR-004 持久化基础 |
| `tests/test_fr004_persistence.py` | 16 | FR-004 真实进程重启 + DDL 契约 + 固定地址 + 中文界面 |
| `tests/test_nfr001_stack.py` | 47 | NFR-001 技术栈与范围约束 |
| `tests/test_page.py` | 12 | 页面与前端契约 |
| `tests/test_readme.py` | 14 | FR-005 README 交付物 |
| `tests/test_qa_acceptance.py` | 35 | T09 独立验收（AC-01~AC-34） |
| **合计** | **238** | 另有 8 个 subtest |

**可执行脚本（非 pytest 用例）**

| 脚本 | 用途 | 需要 5050 空闲 |
|---|---|---|
| `tests/smoke_server.py` | 真实进程冒烟：增删改查 + 完成切换 + 提醒接口 + 重启持久化 | 是 |
| `tests/qa_startup_check.py` | 按 README 步骤真实启动并访问（`GET /`、`POST /api/tasks`、`GET /api/tasks`、SQLite 落盘） | 是 |
| `tests/js/reminder_harness.js` | Node 夹具：真实执行 `static/app.js`，23 项断言 | 否 |
| `docs/design/check_design.py` | 设计交付物自检 | 否 |
| `docs/delivery/check_delivery.py` | 交付文档自检（本文件 + 追溯索引） | 否 |

---

## 8. 验证入口（未参与开发的人按此复现）

### 8.1 一键复核（4 条命令，按顺序执行）

```bash
# 1) 全量自动化测试（不需要 5050 空闲；约 25 秒）
python -m pytest -q
# 预期：238 passed, 8 subtests passed

# 2) 按 README 步骤真实启动并访问（需要 5050 空闲）
python tests/qa_startup_check.py
# 预期：全部 PASS，末行「QA 启动方式实测：全部通过」

# 3) 真实进程冒烟：增删改查 + 完成切换 + 提醒 + 重启持久化（需要 5050 空闲）
python tests/smoke_server.py
# 预期：末行「FR-004 重启持久化 -> OK」

# 4) 前端提醒行为夹具（真实执行 static/app.js，需要 Node）
node tests/js/reminder_harness.js
# 预期：共 23 项断言，失败 0 项
```

> 若 5050 被占用，第 2、3 条会失败或跳过；先释放端口再跑。第 1、4 条不受影响。

### 8.2 分需求复核（想单独看某条需求）

```bash
python -m pytest tests/test_tasks_api.py -q            # FR-001 增删改（35）
python -m pytest tests/test_completion.py -q           # FR-002 完成切换（25）
python -m pytest tests/test_reminders.py tests/test_reminder_frontend.py -q   # FR-003 提醒（51）
python -m pytest tests/test_persistence.py tests/test_fr004_persistence.py -q # FR-004 持久化（19）
python -m pytest tests/test_readme.py -q               # FR-005 README（14）
python -m pytest tests/test_nfr001_stack.py -q         # NFR-001 技术栈（47）
python -m pytest tests/test_qa_acceptance.py -q        # T09 独立验收（35）
python -m pytest tests/test_page.py -q                 # 页面/前端契约（12）
```

### 8.3 手工验收脚本（5 分钟，不依赖任何测试代码）

```bash
# ① 启动（终端 A）
python app.py
# 看到：* Running on http://127.0.0.1:5050

# ② 打开页面（浏览器）
#    http://127.0.0.1:5050  → 中文界面「每日待办」

# ③ 新增任务：标题「买牛奶」、备注「两盒」、提醒时间设为 1 分钟后 → 点「新增任务」
#    → 列表出现该任务（未完成）

# ④ 勾选完成 → 状态徽标变「已完成」；刷新页面（F5）→ 仍是已完成
#    → 取消勾选 → 恢复「未完成」

# ⑤ 编辑：改标题为「买牛奶（低脂）」→ 列表标题更新
#    → 删除：点删除 → 任务从列表消失

# ⑥ 提醒：新增一个提醒时间为「当前时间 + 1 分钟」的任务，保持页面打开
#    → 到点后页面顶部出现横幅「提醒：<标题>」，该任务行高亮
#    → 若浏览器已允许通知，同时收到一条浏览器通知
#    → 等待 30 秒以上：不会重复弹第二次

# ⑦ 过期不补发：关闭页面 → 等提醒时间过去 → 重新打开页面
#    → 不会弹出该提醒（被静默消费）

# ⑧ 重启持久化：Ctrl+C 停止服务 → 再次 python app.py → 刷新页面
#    → 之前新增的任务与完成状态仍在

# ⑨ 停止服务（终端 A 按 Ctrl+C）
```

### 8.4 文档自检

```bash
python docs/delivery/check_delivery.py
# 预期：交付文档自检通过：...
python docs/design/check_design.py
# 预期：设计自检通过：5 个交付文件，6 条需求，9 个接口，9 项关键术语。
```

### 8.5 本轮实际运行的验证结果（T10 自检，2026-12-15）

| # | 命令 | 实际结果 |
|---|---|---|
| 1 | `python -m pytest -q` | `238 passed, 8 subtests passed in 23.60s`（退出码 0） |
| 2 | `python -m pytest --collect-only -q` | 10 个模块共 238 个用例（分布见 §7 表） |
| 3 | `python -c "import sys, flask, sqlite3; ..."` | Python 3.14.5 / Flask 3.1.3 / SQLite 3.50.4 |
| 4 | `python -m pytest --version` / `node --version` | pytest 9.2.0 / Node v26.14.0 |
| 5 | `python -c "... sqlite3.connect('data/todo.db') ..."` | `tasks` 表存在、0 条任务、索引 `idx_tasks_remind` 存在、文件 16384 字节 |
| 6 | `python tests/qa_startup_check.py` | 全部 PASS：`GET / -> 200`（1675 字节，`lang="zh-CN"`）、`POST /api/tasks -> 201`、`GET /api/tasks -> 200`、SQLite 落盘 16384 字节；服务输出 `* Running on http://127.0.0.1:5050`；末行「QA 启动方式实测：全部通过」 |
| 7 | `python tests/smoke_server.py` | 全部通过：`GET / -> 200`、`POST /api/tasks -> 201`、`PUT -> 200`、`PATCH completion true/false -> 200`、`GET /api/reminders/due`（到点/过期/ack 后）、`POST remind-ack -> 200`、`POST consume-expired -> 200`、`DELETE -> 200`；末行「FR-004 重启持久化 -> OK；db 文件: ...smoke.db 16384 bytes」 |
| 8 | `node tests/js/reminder_harness.js` | `共 23 项断言，失败 0 项`（退出码 0） |
| 9 | `python docs/delivery/check_delivery.py` | `交付文档自检通过：2 份文档，6 条需求，6 个必备章节，35 条验收用例，19 条 TC 编号。`（校验仓库路径 66 个、测试方法名 57 个） |
| 10 | `python -m pytest tests/test_readme.py tests/test_nfr001_stack.py tests/test_page.py -q` | `73 passed in 2.56s`（确认新增文档未破坏既有文档/范围/页面断言） |

> 说明：本轮 T10 只新增文档与自检脚本，**未改动任何产品代码与测试代码**；上表第 1 条为改动后重跑的全量结果。

---

## 9. 升级、回滚与数据维护

### 9.1 升级步骤（从旧版本到新版本）

1. **备份数据**（见 §9.2）。
2. 停止服务（`Ctrl+C`）。
3. 用新版本代码覆盖工作区（保留 `data/todo.db` 与你的 `TODO_DB_PATH` 指向的文件）。
4. 若 `requirements.txt` 有变化：`pip install -r requirements.txt`。
5. 启动：`python app.py`。启动时 `todo/schema.sql` 会以 `IF NOT EXISTS` 幂等执行，**不会清空数据**。
6. 回归：`python -m pytest -q`（预期全绿）+ §8.3 手工验收。

> 首版没有数据库迁移工具。若未来版本需要改表结构，必须新增幂等 `ALTER TABLE` 语句并在此处补充升级说明。

### 9.2 备份与恢复

```bash
# 备份（停止服务后执行，保证一致性）
copy data\todo.db data\todo.db.bak          # Windows
cp data/todo.db data/todo.db.bak            # macOS / Linux

# 恢复
copy data\todo.db.bak data\todo.db          # Windows
cp data/todo.db.bak data/todo.db            # macOS / Linux
```

> 备份文件是单个 SQLite 文件，可直接用 `sqlite3` 或任意 SQLite 客户端打开查看。

### 9.3 回滚步骤

| 场景 | 回滚方式 |
|---|---|
| 新版本启动失败 / 行为异常 | ① 停止服务；② 用上一版代码覆盖工作区；③ 若新版本改过表结构，用 §9.2 的备份文件覆盖 `data/todo.db`；④ 启动并跑 `python -m pytest -q` |
| 数据被误改（误删任务、误改完成状态） | 停止服务 → 用备份文件覆盖 `data/todo.db` → 启动 |
| 想彻底清空重来 | 停止服务 → 删除 `data/todo.db`（或 `TODO_DB_PATH` 指向的文件）→ 启动，自动重建空库 |
| 只想撤销某条任务的提醒状态 | 无接口；直接改库：`python -c "import sqlite3;c=sqlite3.connect('data/todo.db');c.execute('update tasks set reminded_at=NULL where id=?',(1,));c.commit()"`（改完该提醒会再次触发） |

### 9.4 数据维护速查（只读观察）

```bash
# 看全部任务
python -c "import sqlite3;[print(r) for r in sqlite3.connect('data/todo.db').execute('select * from tasks')]"

# 看表结构与索引
python -c "import sqlite3;c=sqlite3.connect('data/todo.db');print([r[0] for r in c.execute('select sql from sqlite_master')])"
```

### 9.5 交付自检结论

| 验收标准（T10） | 证据 | 判定 |
|---|---|---|
| 交付文档已写入工作区，包含安装/构建、配置项、外部接口、运行限制、错误处理和验证入口 | 本文件 §2（安装/构建）、§3（配置项）、§4（外部接口）、§5（运行限制）、§6（错误处理）、§8（验证入口）；`docs/delivery/check_delivery.py` 逐项断言（6 个必备章节 + 7 条可执行命令 + 5 个配置项 + 6 条接口 + 5 类错误码） | **通过** |
| 需求追溯索引与验证入口可用于复核 | `docs/delivery/requirements-traceability.md`（6 条需求 × 15 条验收标准 × 35 条 AC 用例 × 19 条 TC 编号 × 实现 × 测试方法 × 证据 × 复核命令）；本文件 §8 给出 4 条一键命令 + 分需求命令 + 手工验收脚本 | **通过** |
| 未参与开发的人可按文档在当前环境复现 | §2.2 安装 3 条命令、§2.4 启动 1 条命令、§8.1 一键复核 4 条命令，全部在当前环境实际运行（§8.5 第 1、6、7、8 条）；§8.3 提供不依赖测试代码的手工验收脚本 | **通过** |
| 质量门：命令、配置、限制和升级/回滚步骤可复现 | §2/§3/§5/§9 的命令与配置项均给出默认值、允许取值与失败行为；§9.1–§9.3 给出升级/备份/回滚/清库步骤 | **通过** |

**自检脚本输出（实际运行）**

```
$ python docs/delivery/check_delivery.py
INFO | 交付文档 25501 字符，追溯索引 15115 字符
INFO | 校验仓库路径 66 个，校验测试方法名 57 个
INFO | 覆盖需求 6 条，验收用例 35 条，TC 编号 19 条
交付文档自检通过：2 份文档，6 条需求，6 个必备章节，35 条验收用例，19 条 TC 编号。
```

**本轮改动文件（T10，仅文档与自检脚本，未改产品代码与测试代码）**

| 文件 | 说明 |
|---|---|
| `docs/delivery/README.md` | 新增：交付文档（安装/构建、配置项、外部接口、运行限制、错误处理、验证入口、升级回滚、交接） |
| `docs/delivery/requirements-traceability.md` | 新增：需求追溯索引（6 条需求 / 15 条验收标准 / 35 条 AC / 19 条 TC / 契约→实现→测试） |
| `docs/delivery/check_delivery.py` | 新增：交付文档自检脚本（可重复运行，退出码 0 = 通过） |

---

## 10. 交接说明（给 T11 发布准备与验收基线）

1. **发布前必跑门禁**：`python -m pytest -q`（预期 `238 passed, 8 subtests passed`）+ `python tests/qa_startup_check.py`（预期全部 PASS）。两者退出码均为 0 才可发布。
2. **端口要求**：`tests/qa_startup_check.py`、`tests/smoke_server.py`、`tests/test_qa_acceptance.py::AC-23` 需要 `127.0.0.1:5050` 空闲；并发跑测试时请串行执行。
3. **不要提交运行时数据**：`data/todo.db` 是运行时自动生成的空库（当前 0 条任务）；发布基线可保留空库，也可在 `.gitignore` 中排除（首版未提供 `.gitignore`）。
4. **不要改冻结契约**：字段名、状态码、错误码、固定地址、端口为冻结契约（`docs/design/02-api-contract.md` §7）；如需变更须先在 `docs/design/04-review-record.md` 追加变更记录。
5. **文档一致性**：`tests/test_readme.py` 会断言 README 引用的仓库路径真实存在；`docs/delivery/check_delivery.py` 会断言本文件与追溯索引引用的路径真实存在。改动文件结构后请同步更新文档并重跑这两个检查。
6. **已知限制需在发布说明中告知用户**：提醒只在页面打开时触发、过期不补发、精度约 ±5 秒、单机单用户无鉴权、使用 Flask 开发服务器（§5）。
