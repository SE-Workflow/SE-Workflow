# T08 · FR-005 验证测试报告（QA）

- 任务：T08 验证 FR-005（项目必须提供 README、自动化测试和清晰的启动方式；自动化测试必须覆盖任务增删改、完成状态切换、SQLite 持久化以及页面打开时的提醒触发逻辑）
- 验证对象：T02（FR-001 增删改）、T03（FR-002 完成切换）、T04（FR-003 提醒）、T07（FR-005 README + 测试套件）
- 验证结论：**通过**（2 条验收标准全部满足；发现 1 个时间相关抖动缺陷，已修复并回归通过）
- 报告日期：2026-12-15

---

## 1. 测试环境

| 项 | 值 |
|---|---|
| 操作系统 | Windows（工作区本地运行） |
| Python | 3.14.5（MSC v.1944, 64-bit） |
| Flask | 3.1.3 |
| SQLite | 3.50.4（Python 标准库 `sqlite3`） |
| Node.js | v26.14.0（仅用于前端提醒行为夹具 `tests/js/reminder_harness.js`） |
| 测试框架 | pytest（`python -m pytest -q`）+ 标准库 unittest（同一套用例） |
| 数据隔离 | 每个用例使用 `tempfile` 下的独立 SQLite 文件（`tests/support.py::AppTestCase`），不触碰 `data/todo.db` |
| 端口 | 真实进程验证使用固定地址 `http://127.0.0.1:5050`（需端口空闲） |

## 2. 验收标准 → 验证方法 → 实际结果

| # | 验收标准 | 验证方法（可复现命令） | 预期结果 | 实际结果 | 判定 |
|---|---|---|---|---|---|
| 1 | README 提供启动步骤 | ① 人工核对 `README.md` §2 安装 / §3 启动 / §3.1 环境变量；② `python -m pytest tests/test_readme.py -q`（14 个静态断言）；③ `python tests/qa_startup_check.py`（按 README 步骤真实启动） | README 含 `pip install -r requirements.txt`、`python app.py`、固定地址 `http://127.0.0.1:5050`；按步骤可真实启动并访问 | 14 passed；真实启动输出 `* Running on http://127.0.0.1:5050`，`GET / -> 200`（中文页面 `lang="zh-CN"`）、`POST /api/tasks -> 201`、`GET /api/tasks -> 200`、SQLite 文件落盘 16384 字节 | **通过** |
| 2 | `python -m pytest -q` 通过 | `python -m pytest -q`（全量） | 退出码 0，无 failed / error | `203 passed, 8 subtests passed in 5.87s`，退出码 0 | **通过** |
| 2a | 覆盖**增删改** | `python -m pytest tests/test_tasks_api.py -q` | 新增 / 编辑 / 删除均有成功与异常路径断言 | 35 passed（`TaskCreateTests` 13、`TaskUpdateTests` 8、`TaskDeleteTests` 5、`TaskListTests` 3、`TaskReadTests` 2、`ErrorEnvelopeTests` 3，另含子测试） | **通过** |
| 2b | 覆盖**完成状态切换** | `python -m pytest tests/test_completion.py -q` | 勾选完成 / 恢复未完成 / 幂等 / 校验 / 持久化 | 25 passed（`CompletionToggleTests` 6、`CompletionRestoreTests` 4、`CompletionIdempotencyTests` 3、`CompletionValidationTests` 7、`CompletionPersistenceTests` 5） | **通过** |
| 2c | 覆盖 **SQLite 持久化** | `python -m pytest tests/test_persistence.py tests/test_fr004_persistence.py -q` | 应用实例重建与**真实子进程重启**后数据仍在；DDL / 索引 / CHECK 契约成立 | 19 passed（`PersistenceTests` 3、`SchemaContractTests` 4、`DefaultDbPathTests` 5、`FixedAddressTests` 3、`ChineseUiTests` 3、`RealProcessRestartTests` 1） | **通过** |
| 2d | 覆盖**页面打开时的提醒触发逻辑** | `python -m pytest tests/test_reminders.py tests/test_reminder_frontend.py -q` | 服务端到点判定 / 一次性 ack / 过期不补发；前端真实执行 `static/app.js` 断言「到点只弹一次 + 尝试浏览器通知 + 只 ack 一次」「过期不弹且被静默消费」 | 51 passed, 8 subtests passed（`test_reminders.py` 42；`test_reminder_frontend.py` 9，其中 `ReminderFrontendBehaviourTests.test_reminder_harness_passes` 真实调用 Node 执行夹具，输出 `失败 0 项`） | **通过** |

> 覆盖 FR-005 的 7 个测试文件合计：`144 passed, 8 subtests passed in 5.23s`（`python -m pytest tests/test_tasks_api.py tests/test_completion.py tests/test_persistence.py tests/test_fr004_persistence.py tests/test_reminders.py tests/test_reminder_frontend.py tests/test_readme.py -q`）。
> 全量套件 203 个用例 = 上述 144 + `tests/test_nfr001_stack.py` 47 + `tests/test_page.py` 12。

## 3. 输入数据与用例设计要点

| 维度 | 输入数据 | 断言要点 |
|---|---|---|
| 增删改 | 标题（含首尾空白、1 字符、超长、空串、缺失）、备注（含超长）、`remind_at`（合法 `YYYY-MM-DDTHH:MM`、非法格式、非法日期、非字符串）、非 JSON / 非对象请求体 | 201/200/400/404 状态码、统一包络 `{ok,data}` / `{ok,error}`、中文错误 message、列表回读一致 |
| 完成切换 | `{"completed": true/false}`、缺失字段、6 种非布尔取值、非 JSON、非对象、已删除任务、错误方法 | 状态码、`completed` 回显、**直读 SQLite 文件断言 `completed = 1`**、True/False 交替 5 次、幂等、`updated_at` 更新、不动 `remind_at`/`reminded_at` |
| 持久化 | 同一 `db_path` 重建 `create_app`；真实子进程两次启动 `python app.py`（`TODO_DB_PATH` 指向临时库） | 重启后任务、完成状态、提醒字段仍在；`init_db` 幂等；DDL 列名/类型、部分索引、CHECK、NOT NULL |
| 提醒（服务端） | `remind_at` 为过去分钟 / 当前分钟 / 未来分钟 / 空；已完成任务；已 ack 任务；重复 ack；`consume-expired` 重复调用 | `due` 判定式与排序、纯查询不改数据、ack 幂等且只写一次 `reminded_at`、过期提醒被静默消费且不返回内容、不变量 INV-1/2/3/6 |
| 提醒（前端） | Node 夹具中的内存版服务端 + 最小 DOM 桩，真实执行 `static/app.js` | 到点只弹一次页内横幅「提醒：<标题>」、`Notification` 被调用一次、`remind-ack` 只调用一次、多轮轮询不重复触发、过期提醒不弹横幅且被静默消费、无通知权限时降级为页内横幅 |
| 启动方式 | `python app.py`（默认 `127.0.0.1:5050`，`TODO_DB_PATH` 指向临时库） | 进程真实监听 5050、`GET /` 200 且 `lang="zh-CN"`、`POST /api/tasks` 201、`GET /api/tasks` 200、SQLite 文件生成 |

## 4. 缺陷与偏差登记

| 编号 | 现象 | 严重度 | 根因 | 处置 | 状态 |
|---|---|---|---|---|---|
| D-01 | 单独运行 `tests/test_reminders.py` 时 `ReminderDueTests::test_tc11_future_reminder_not_due` 偶发失败：`due` 返回了本应为「未来」的任务 | 中（时间相关抖动，非产品缺陷） | 用例用 `minute(1)`（当前分钟 + 1）构造「未来提醒」，而到点判定按**分钟粒度**比较（`remind_at <= now_minute`）。若用例恰好在整分钟边界前执行，`+1 分钟` 会跨到下一分钟而被判为已到点 | 将用例改为 `minute(2)`（当前分钟 + 2），并加注释说明原因；产品代码与判定式**未改动**（判定式符合 `docs/design/03-data-and-state.md` §2.4 契约） | **已修复并回归通过**（`tests/test_reminders.py` 42 passed；全量 203 passed） |

- 偏差单关闭证据：修复后连续运行 `python -m pytest tests/test_reminders.py -q` → `42 passed, 8 subtests passed`；`python -m pytest -q` → `203 passed, 8 subtests passed`。
- 其余用例无失败、无跳过（Node 可用，前端行为用例真实执行，未走 `skipUnless` 分支）。

## 5. 证据归档位置

| 证据 | 位置 |
|---|---|
| 本测试报告（环境、方法、数据、预期/实际、缺陷登记） | `docs/evidence/T08-fr005-test-report.md` |
| 测试用例清单（逐条用例名，144 条覆盖 FR-005） | 本报告 §2 与 §3；用例源码见 `tests/` |
| 启动方式实测脚本（可复跑） | `tests/qa_startup_check.py` |
| 真实进程冒烟（增删改查 + 完成切换 + 提醒接口 + 重启持久化） | `tests/smoke_server.py` |
| 上游实现证据 | `docs/evidence/T02-fr001-evidence.md`、`T03-fr002-evidence.md`、`T04-fr003-evidence.md`、`T05-fr004-evidence.md`、`T07-fr005-evidence.md` |
| 设计契约（判定式、状态机、不变量） | `docs/design/02-api-contract.md`、`docs/design/03-data-and-state.md` |

## 6. 本次 QA 改动文件

| 文件 | 改动 |
|---|---|
| `tests/test_reminders.py` | 修复 D-01：`test_tc11_future_reminder_not_due` 的「未来提醒」由 `minute(1)` 改为 `minute(2)`，消除整分钟边界抖动（仅测试数据，不改产品代码） |
| `tests/qa_startup_check.py` | **新增**：按 README §3 真实启动 `python app.py` 的启动方式实测脚本（临时库、不污染 `data/todo.db`） |
| `docs/evidence/T08-fr005-test-report.md` | **新增**：本测试报告 |

## 7. 复跑命令（一键）

```bash
python -m pytest -q                      # 全量：203 passed, 8 subtests passed
python -m pytest tests/test_readme.py -q # README 交付物断言：14 passed
python tests/qa_startup_check.py         # 按 README 步骤真实启动并访问（需 5050 空闲）
python tests/smoke_server.py             # 真实进程冒烟 + 重启持久化（需 5050 空闲）
```

## 8. 结论与遗留

- FR-005 两条验收标准均满足：README 提供可执行启动步骤（并已实测）；`python -m pytest -q` 全绿且覆盖增删改、完成切换、SQLite 持久化、页面打开时的提醒触发逻辑。
- 遗留风险（低）：`tests/qa_startup_check.py` 与 `tests/smoke_server.py` 需要 5050 端口空闲，属真实进程验证的固有前提，已在 README §5 注明；两者均使用临时数据库，不会污染 `data/todo.db`。
- 遗留风险（低）：前端提醒行为用例依赖 Node.js，未安装时自动跳过（不伪造结果）；本机 Node v26.14.0 可用，已真实执行通过。
