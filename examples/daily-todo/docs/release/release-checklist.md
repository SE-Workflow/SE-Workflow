# 每日待办 · 发布检查清单（T11）

- 文档编号：DD-11-A
- 版本：**v1.0.0（首版发布基线）**
- 状态：**已通过发布评审（GO）**
- 适用任务：T11 发布准备与验收基线
- 上游输入：T08（FR-005 测试报告）、T09（6 条需求独立验证报告）、T10（交付文档）
- 配套文档：`docs/release/acceptance-and-rollback-record.md`（验收签字 + 回滚记录）、`docs/release/version-and-compatibility.md`（版本与兼容性）
- 发布评审日期：2026-12-15
- 发布评审结论：**GO（可发布）** — 无未关闭 P0 需求，无未关闭验证缺口

> 用法：发布前按 §1 → §6 顺序逐项打勾；每一项都给出**可复制的复核命令**与**本轮实测结果**。
> 所有命令均在仓库根目录（`README.md` 所在目录）执行。

---

## 0. 发布范围（本次发布什么）

| 项 | 内容 |
|---|---|
| 产品 | 「每日待办」本地网页任务列表（单机单用户，中文界面） |
| 版本 | v1.0.0（首版） |
| 交付形态 | 源码即产物：`app.py` + `todo/` + `templates/` + `static/` + `tests/` + `docs/` + `README.md` |
| 运行方式 | `python app.py` → 浏览器打开 `http://127.0.0.1:5050` |
| 需求范围 | FR-001、FR-002、FR-003、FR-004、FR-005、NFR-001（共 6 条，15 条验收标准） |
| 明确不含 | 账号登录、多人协作、重复提醒、优先级、搜索、排序（NFR-001 范围外） |
| 发布物清单 | 见 §2.1（含 10 个产品文件的大小与 SHA-256 前 16 位，用于发布后核对未被改动） |

---

## 1. 发布门禁（Gate）总表

| 门禁 | 要求 | 本轮实测 | 判定 |
|---|---|---|---|
| G-1 全量自动化测试 | `python -m pytest -q` 退出码 0，无 failed / error | `238 passed, 8 subtests passed in 18.23s`（退出码 0）；发布文档落盘后复跑 `238 passed, 8 subtests passed in 22.94s`（退出码 0） | **通过** |
| G-2 真实启动验证 | `python tests/qa_startup_check.py` 全部 PASS | 5 项 PASS，末行「QA 启动方式实测：全部通过」 | **通过** |
| G-3 真实进程冒烟 | `python tests/smoke_server.py` 全部通过 | 增删改查 + 完成切换 + 提醒接口 + 重启持久化全部 OK | **通过** |
| G-4 前端提醒行为 | `node tests/js/reminder_harness.js` 失败 0 项 | `共 23 项断言，失败 0 项` | **通过** |
| G-5 交付文档自检 | `python docs/delivery/check_delivery.py` 退出码 0 | `交付文档自检通过：2 份文档，6 条需求，6 个必备章节，35 条验收用例，19 条 TC 编号。` | **通过** |
| G-6 设计文档自检 | `python docs/design/check_design.py` 退出码 0 | 见 §3.6 | **通过** |
| G-7 需求覆盖核对 | 6 条需求 × 15 条验收标准全部有实现 + 自动化证据 | 见 §3（15/15 覆盖，0 缺口） | **通过** |
| G-8 未关闭 P0 需求 | 0 条 | 0 条（见 §4） | **通过** |
| G-9 未关闭验证缺口 | 0 条 | 0 条（见 §4） | **通过** |
| G-10 缺陷闭环 | 所有登记缺陷已关闭并有回归证据 | D-01 已关闭（见 §4.2） | **通过** |
| G-11 版本与兼容性说明 | 已写入工作区 | `docs/release/version-and-compatibility.md` | **通过** |
| G-12 回滚条件与步骤 | 已写入工作区 | `docs/release/acceptance-and-rollback-record.md` §4 | **通过** |
| G-13 验收签字 | 已保留可复核的验收记录 | `docs/release/acceptance-and-rollback-record.md` §5 | **通过** |

**门禁结论：13/13 通过 → 允许发布。**

---

## 2. 发布前检查清单（逐项打勾）

### 2.1 发布物完整性

- [x] 产品代码文件齐全（10 个），且与 T02–T07 交付一致（本轮 T11 **未改动任何产品代码**）
- [x] `requirements.txt` 仅 1 行 `Flask>=3.0,<4.0`（NFR-001）
- [x] 无构建产物、无 `node_modules`、无 `.venv`、无 `.env`、无 `package.json`
- [x] `data/todo.db` 为运行时自动生成的**空库**（0 条任务，16384 字节），不含测试数据
- [x] 文档齐全：`README.md`、`docs/design/`（4 份 + 索引 + 自检脚本）、`docs/evidence/`（8 份）、`docs/delivery/`（2 份 + 自检脚本）、`docs/release/`（3 份 + 自检脚本）

**发布物指纹（本轮实测，`python -c` 计算大小与 SHA-256 前 16 位）**

| 文件 | 字节 | SHA-256 前 16 位 |
|---|---|---|
| `app.py` | 6260 | `b0ff8fee8855e2e3` |
| `requirements.txt` | 16 | `76571d5df62392d6` |
| `todo/__init__.py` | 265 | `555d7935089cc933` |
| `todo/db.py` | 1577 | `686fd17e7f4a9adc` |
| `todo/schema.sql` | 556 | `ba311b45797c463b` |
| `todo/service.py` | 13352 | `5ba2c1ce2f180df7` |
| `templates/index.html` | 1809 | `4004677fb6f81809` |
| `static/app.js` | 11104 | `dc8601aa18efcccd` |
| `static/app.css` | 3481 | `3e40b9228a87202a` |
| `README.md` | 9469 | `296ed73a79b87b57` |

> 复核命令（任选其一）：
> `python -c "import hashlib;print(hashlib.sha256(open('app.py','rb').read()).hexdigest()[:16])"` → 应为 `b0ff8fee8855e2e3`。
> 若指纹与上表不一致，说明发布物已被改动，需重新走 §1 全部门禁。

### 2.2 环境与依赖

- [x] Python 3.10+（实测 3.14.5）
- [x] Flask 3.x（实测 3.1.3；`requirements.txt` 约束 `>=3.0,<4.0`）
- [x] SQLite 走标准库 `sqlite3`（实测 3.50.4），无 ORM、无迁移工具
- [x] 前端原生 HTML/CSS/JS，无 npm、无 CDN、无构建步骤
- [x] 无外部服务依赖（`templates/`、`static/` 无 `http://` / `https://` 资源引用）
- [x] 测试依赖：pytest 9.2.0（可选，标准库 `unittest` 亦可）；Node v26.14.0（可选，仅前端行为夹具）

### 2.3 配置与运行约束

- [x] 固定地址 `http://127.0.0.1:5050`（`DEFAULT_HOST` / `DEFAULT_PORT` 锁定；端口占用时启动失败，不静默换端口）
- [x] 仅监听回环地址（`TODO_HOST` 非回环取值直接 `ValueError` 拒绝启动）
- [x] 默认数据库 `data/todo.db`，首次启动自动创建（父目录自动创建）
- [x] 可选环境变量仅 3 个：`TODO_DB_PATH` / `TODO_HOST` / `TODO_PORT`；前端 1 个：`window.__TODO_CONFIG__.reminderPollMs`
- [x] 无账号、无鉴权、无 Cookie/Session（NFR-001）
- [x] 无后台线程 / 定时器 / 调度器（提醒只在页面打开时由前端轮询触发）

### 2.4 数据与持久化

- [x] `tasks` 表 DDL 与 `docs/design/03-data-and-state.md` §1.2 一致（8 列 + `CHECK (completed IN (0, 1))` + `NOT NULL`）
- [x] 部分索引 `idx_tasks_remind` 存在
- [x] `init_db` 幂等（重复启动不清空数据）
- [x] 真实子进程重启后任务、完成状态、提醒字段仍在（`tests/test_fr004_persistence.py::RealProcessRestartTests`、`tests/smoke_server.py`）
- [x] 发布基线库为空库（0 条任务），无测试残留

### 2.5 接口契约

- [x] 路由表严格等于冻结契约（10 条业务路由 + Flask 默认静态路由），无多余功能路由
- [x] 统一响应包络 `{ok,data}` / `{ok,error}`，错误 `message` 为中文
- [x] 5 类错误码：`VALIDATION_ERROR`(400)、`BAD_REQUEST`(400)、`NOT_FOUND`(404)、`METHOD_NOT_ALLOWED`(405)、`STORAGE_ERROR`(500)
- [x] Task 资源严格 8 个字段（`id`/`title`/`note`/`remind_at`/`completed`/`reminded_at`/`created_at`/`updated_at`）
- [x] 列表排序固定 `completed ASC, id DESC`，不接受客户端排序参数
- [x] 提醒一次性由服务端 `reminded_at` 裁决；`GET /api/reminders/due` 为纯查询

### 2.6 已知限制（必须在发布说明中告知用户）

- [x] 提醒只在**页面打开时**触发；页面关闭期间到点的提醒不触发，重新打开后**不补发**（被静默消费）
- [x] 提醒精度约 ±5 秒（前端 5 秒轮询 + 分钟粒度到点判定）
- [x] 时间全部为本地时间字符串，无时区换算
- [x] 单机单用户、无鉴权；使用 Flask 开发服务器（`debug=False`），非生产级 WSGI 部署
- [x] 无分页、无自动备份、无日志文件、无 metrics/告警

### 2.7 文档与可复核性

- [x] `README.md` 提供安装 / 启动 / 使用 / 测试说明（`tests/test_readme.py` 14 个断言）
- [x] `docs/delivery/README.md` 提供安装构建、配置项、外部接口、运行限制、错误处理、验证入口
- [x] `docs/delivery/requirements-traceability.md` 提供需求 → 实现 → 测试 → 证据 → 复核命令
- [x] 文档引用的仓库路径真实存在（`check_delivery.py` 校验 66 个路径、57 个测试方法名）
- [x] 本文件 + `acceptance-and-rollback-record.md` + `version-and-compatibility.md` 已写入工作区
- [x] `docs/release/check_release.py` 可一键复核本文件与配套文档的必备内容

---

## 3. 集成验证记录（本轮 T11 实际运行）

> 全部命令在仓库根目录执行，**串行**运行（真实端口用例需要 5050 空闲）。

### 3.1 全量自动化测试

```
$ python -m pytest -q
238 passed, 8 subtests passed in 18.23s      （退出码 0）

# 发布文档落盘后复跑（确认新增文档未破坏任何既有断言）
$ python -m pytest -q
238 passed, 8 subtests passed in 22.94s      （退出码 0）
```

用例分布（`python -m pytest --collect-only -q` 实测：`238 tests collected in 0.61s`）

| 测试模块 | 用例数 | 覆盖需求 |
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

### 3.2 真实启动验证（按 README 步骤）

```
$ python tests/qa_startup_check.py
PASS | GET / -> 200（页面长度 1675 字节）
PASS | 页面语言为中文（lang=zh-CN）
PASS | POST /api/tasks -> 201 {"data":{...,"title":"QA 启动验证",...},"ok":true}
PASS | GET /api/tasks -> 200 标题=['QA 启动验证']
PASS | SQLite 文件已落盘：...\qa.db（16384 字节）
--- 服务进程输出 ---
 * Running on http://127.0.0.1:5050
QA 启动方式实测：全部通过
```

### 3.3 真实进程冒烟（增删改查 + 完成切换 + 提醒 + 重启持久化）

```
$ python tests/smoke_server.py
GET / -> 200
POST /api/tasks -> 201
GET /api/tasks -> 200 ['冒烟任务']
PUT /api/tasks/1 -> 200
PATCH completion true -> 200 True
PATCH completion false -> 200 False
GET /api/reminders/due -> 200 []
GET /api/reminders/due (过期) -> 200 ['过期提醒']
POST remind-ack -> 200 2026-12-15T21:13:23
GET /api/reminders/due (ack 后) -> 200 []
POST /api/reminders/consume-expired -> 200 {'consumed': 0}
DELETE /api/tasks/1 -> 200 {'data': {'deleted': True, 'id': 1}, 'ok': True}
GET /api/tasks -> 200 []
重启前任务 -> 3 completed=True
重启后 GET /api/tasks -> 200 [(3, '重启后仍在', True)]
FR-004 重启持久化 -> OK；db 文件: ...\smoke.db 16384 bytes
```

### 3.4 前端提醒行为（真实执行 `static/app.js`）

```
$ node tests/js/reminder_harness.js
共 23 项断言，失败 0 项      （退出码 0）
```

关键断言（节选）：`S1 页内横幅显示中文提醒文案`、`S1 浏览器通知被调用一次 count=1`、`S1 remind-ack 只调用一次 count=1`、`S1 多轮轮询后通知仍只触发一次 count=1`、`S3 页面加载先调用 consume-expired count=1`、`S3 过期提醒不弹横幅`、`S3 过期提醒被静默消费`、`S6 已完成任务不弹横幅`、`S7 到点任务行被高亮`。

### 3.5 交付文档自检

```
$ python docs/delivery/check_delivery.py
INFO | 交付文档 25501 字符，追溯索引 15115 字符
INFO | 校验仓库路径 66 个，校验测试方法名 57 个
INFO | 覆盖需求 6 条，验收用例 35 条，TC 编号 19 条
交付文档自检通过：2 份文档，6 条需求，6 个必备章节，35 条验收用例，19 条 TC 编号。
```

### 3.6 设计文档自检

```
$ python docs/design/check_design.py
设计自检通过：5 个交付文件，6 条需求，9 个接口，9 项关键术语。
```

### 3.7 环境与基线数据核对

| 命令 | 实测输出 |
|---|---|
| `python -c "import sys,flask,sqlite3,platform; ..."` | Python 3.14.5 / Flask 3.1.3 / SQLite 3.50.4 / `Windows-11-10.0.26100-SP0` |
| `python -m pytest --version` / `node --version` | pytest 9.2.0 / v26.14.0 |
| `python -c "import importlib.metadata as m; ..."` | flask 3.1.3 / werkzeug 3.1.8 / jinja2 3.1.6 |
| `python -c "... sqlite3.connect('data/todo.db') ..."` | `tasks` 表存在、0 条任务、索引 `idx_tasks_remind` 存在、文件 16384 字节 |

### 3.8 集成验证结论

**通过。** 6 条需求在「接口黑盒 / 直读 SQLite / 真实进程 / 真实前端执行」四类证据手段下全部验证通过；无失败、无跳过（Node 与 5050 端口均可用，真实端口用例与前端夹具用例均真实执行）。

---

## 4. 需求覆盖核对与缺口登记

### 4.1 需求覆盖核对（6 条需求 / 15 条验收标准）

| 需求 | 验收标准数 | 实现任务 | 自动化证据（用例数） | 覆盖判定 |
|---|---|---|---|---|
| FR-001 任务列表增删改 | 4 | T02 | `test_tasks_api.py`(35) + `test_page.py`(12) + `test_qa_acceptance.py::Fr001*`(7) | **全覆盖** |
| FR-002 完成状态切换与保持 | 3 | T03 | `test_completion.py`(25) + `test_qa_acceptance.py::Fr002*`(5) | **全覆盖** |
| FR-003 一次性提醒 | 3 | T04 | `test_reminders.py`(42) + `test_reminder_frontend.py`(9) + `reminder_harness.js`(23 断言) + `test_qa_acceptance.py::Fr003*`(8) | **全覆盖** |
| FR-004 SQLite 持久化 + 固定地址 + 中文界面 | 2 | T05 | `test_persistence.py`(3) + `test_fr004_persistence.py`(16) + `test_qa_acceptance.py::Fr004*`(4) | **全覆盖** |
| FR-005 README + 自动化测试 + 启动方式 | 2 | T07（实现）/ T08、T09（验证） | `test_readme.py`(14) + 全量 238 + `qa_startup_check.py` + `test_qa_acceptance.py::Fr005*`(4) | **全覆盖** |
| NFR-001 技术栈与范围约束 | 1 | T06 | `test_nfr001_stack.py`(47) + `test_qa_acceptance.py::Nfr001*`(7) | **全覆盖** |
| **合计** | **15** | — | **238 用例 + 8 subtest + 23 前端断言 + 2 个真实进程脚本** | **15/15 覆盖，0 缺口** |

> 逐条验收标准 → 用例 → 实现 → 复核命令的完整映射见 `docs/delivery/requirements-traceability.md` §2；
> 逐条验收标准的预期/实际/判定见 `docs/evidence/T09-verification-report.md` §2。

### 4.2 缺陷与偏差登记（发布前状态）

| 编号 | 描述 | 严重度 | 状态 | 关闭证据 |
|---|---|---|---|---|
| D-01 | `tests/test_reminders.py::ReminderDueTests::test_tc11_future_reminder_not_due` 曾偶发失败（用例用「当前分钟 + 1」构造未来提醒，整分钟边界前执行会跨分钟被判为到点） | 中（**测试缺陷，非产品缺陷**） | **已关闭**（T08 修复：改为「当前分钟 + 2」；产品代码与判定式未改动） | 本轮 `python -m pytest -q` → `238 passed, 8 subtests passed`；`tests/test_reminders.py` 42 passed |

**未关闭缺陷：0 条。未关闭偏差：0 条。**

### 4.3 未关闭 P0 需求 / 验证缺口核对

| 核对项 | 要求 | 实际 | 判定 |
|---|---|---|---|
| 未关闭 P0 需求 | 0 条 | **0 条**（6 条需求全部实现并通过独立验证，见 §4.1） | **通过** |
| 未关闭 P1 需求 | 0 条 | **0 条** | **通过** |
| 未关闭验证缺口 | 0 条 | **0 条**（15/15 验收标准有自动化证据；无 skipped 用例） | **通过** |
| 未关闭缺陷 | 0 条 | **0 条**（D-01 已关闭） | **通过** |
| 已知限制是否已告知 | 是 | 是（§2.6 + `docs/release/version-and-compatibility.md` §4） | **通过** |

**观察项（非缺陷、非缺口，不阻塞发布）**

| 编号 | 观察 | 处置 |
|---|---|---|
| O-01 | 到点判定为分钟粒度（`remind_at <= now_minute` 字符串比较），提醒时间不精确到秒 | 与 `docs/design/03-data-and-state.md` §2.4 冻结判定式一致，属设计选择；已在发布说明中告知 |
| O-02 | 真实端口用例（`test_qa_acceptance.py::AC-23`、`smoke_server.py`、`qa_startup_check.py`）需要 5050 空闲 | 复现前确保端口空闲；跳过会在 `-v` 输出中显式标记，不伪造通过 |
| O-03 | 前端提醒行为验证依赖 Node.js | 当前环境 Node v26.14.0 可用，相关用例真实执行，无跳过 |
| O-04 | 使用 Flask 开发服务器 | 首版定位为本地单机应用；已在发布说明中告知 |

---

## 5. 发布步骤（GO 之后按序执行）

1. **冻结发布物**：确认 §2.1 指纹表与工作区一致（`python docs/release/check_release.py` 会复核文档与路径）。
2. **备份现有数据**（若目标机器已有 `data/todo.db`）：停止服务后复制 `data/todo.db` → `data/todo.db.bak`。
3. **部署代码**：将工作区文件复制到目标目录（保留目标机器已有的 `data/todo.db`）。
4. **安装依赖**：`pip install -r requirements.txt`（幂等；仅 Flask）。
5. **启动**：`python app.py` → 控制台出现 `* Running on http://127.0.0.1:5050`。
6. **发布后验证（3 条命令，串行）**：
   - `python -m pytest -q` → 预期 `238 passed, 8 subtests passed`
   - `python tests/qa_startup_check.py` → 预期「QA 启动方式实测：全部通过」
   - `python tests/smoke_server.py` → 预期末行「FR-004 重启持久化 -> OK」
7. **手工验收**：按 `docs/delivery/README.md` §8.3 的 9 步手工脚本走一遍（新增/编辑/删除、勾选完成与恢复、提醒到点只弹一次、过期不补发、重启后数据仍在）。
8. **签字归档**：在 `docs/release/acceptance-and-rollback-record.md` §5 记录发布人、时间、门禁结果。

---

## 6. 发布后检查（Post-Release）

- [ ] 服务进程存活：`GET http://127.0.0.1:5050/` 返回 200
- [ ] 页面为中文（`lang="zh-CN"`，标题「每日待办」）
- [ ] 新增一条任务 → 刷新页面仍在 → 重启服务后仍在
- [ ] 勾选完成 → 刷新后仍为已完成 → 取消勾选恢复未完成
- [ ] 新增一条「当前时间 + 1 分钟」提醒的任务，保持页面打开 → 到点只弹一次页内横幅（+ 浏览器通知，若已授权）→ 30 秒内不重复
- [ ] 关闭页面 → 等提醒时间过去 → 重新打开 → 不补发
- [ ] 控制台无未预期异常堆栈
- [ ] `data/todo.db` 文件存在且非空（首次写入后）

---

## 7. 交接说明（给发布执行人 / 后续维护者）

1. **发布前必跑门禁**：§1 的 G-1 ~ G-6 六条命令，退出码均为 0 才可发布。
2. **端口要求**：`qa_startup_check.py`、`smoke_server.py`、`test_qa_acceptance.py::AC-23` 需要 `127.0.0.1:5050` 空闲；**串行**执行，不要并发跑。
3. **不要改冻结契约**：字段名、状态码、错误码、固定地址、端口为冻结契约（`docs/design/02-api-contract.md` §7）；如需变更须先在 `docs/design/04-review-record.md` 追加变更记录，并重跑 §1 全部门禁。
4. **不要提交运行时数据**：`data/todo.db` 是运行时自动生成的空库；发布基线保留空库即可。
5. **文档一致性**：改动文件结构后请同步更新文档，并重跑 `python docs/delivery/check_delivery.py`、`python docs/design/check_design.py`、`python docs/release/check_release.py`。
6. **回滚**：触发条件与步骤见 `docs/release/acceptance-and-rollback-record.md` §4；首版无数据库迁移，回滚只需回退代码 + 恢复备份文件。
7. **版本与兼容性**：见 `docs/release/version-and-compatibility.md`（版本号、依赖约束、数据格式兼容性、升级/降级路径）。
