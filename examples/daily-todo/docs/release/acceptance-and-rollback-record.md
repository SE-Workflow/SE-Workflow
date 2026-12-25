# 每日待办 · 验收与回滚记录（T11）

- 文档编号：DD-11-C
- 版本：**v1.0.0（首版发布基线）**
- 状态：**已签字（发布评审通过，GO）**
- 适用任务：T11 发布准备与验收基线
- 配套文档：`docs/release/release-checklist.md`（DD-11-A）、`docs/release/version-and-compatibility.md`（DD-11-B）
- 记录日期：2026-12-15

> 本文件是**可复核的验收记录**：谁验的、验了什么、用什么命令验的、结果是什么、谁签的字、什么条件下回滚、怎么回滚。
> 所有命令均在仓库根目录执行；所有结果均为本轮**实际运行**输出（非引用上游结论）。

---

## 1. 验收基线（Baseline）

| 项 | 基线值 |
|---|---|
| 产品版本 | v1.0.0 |
| 需求基线 | FR-001、FR-002、FR-003、FR-004、FR-005、NFR-001（6 条需求 / 15 条验收标准） |
| 契约基线 | `docs/design/01-architecture.md`、`02-api-contract.md`、`03-data-and-state.md`、`04-review-record.md` |
| 交付文档基线 | `docs/delivery/README.md`、`docs/delivery/requirements-traceability.md` |
| 发布基线文档 | `docs/release/release-checklist.md`、`version-and-compatibility.md`、本文件、`check_release.py` |
| 自动化测试基线 | 10 个测试模块 / **238 个用例** + 8 个 subtest + 2 个真实进程脚本 + 1 个 Node 夹具（23 项断言） |
| 运行环境基线 | Windows 11（`Windows-11-10.0.26100-SP0`）/ Python 3.14.5 / Flask 3.1.3 / SQLite 3.50.4 / pytest 9.2.0 / Node v26.14.0 |
| 数据基线 | `data/todo.db` 为空库（0 条任务，16384 字节，含 `tasks` 表与索引 `idx_tasks_remind`） |
| 发布物指纹 | 见 `release-checklist.md` §2.1（10 个产品文件的大小 + SHA-256 前 16 位） |

---

## 2. 集成验证记录（本轮 T11 实际运行，串行）

| # | 命令 | 实际输出（关键行） | 退出码 | 判定 |
|---|---|---|---|---|
| 1 | `python -m pytest -q` | `238 passed, 8 subtests passed in 18.23s`；发布文档落盘后复跑 `238 passed, 8 subtests passed in 22.94s` | 0 | **通过** |
| 2 | `python -m pytest --collect-only -q` | `238 tests collected in 0.61s`（10 个模块，分布见 `release-checklist.md` §3.1） | 0 | **通过** |
| 3 | `python tests/qa_startup_check.py` | 5 项 PASS；服务输出 `* Running on http://127.0.0.1:5050`；末行「QA 启动方式实测：全部通过」 | 0 | **通过** |
| 4 | `python tests/smoke_server.py` | 增删改查 + `PATCH completion true/false` + `due`/`remind-ack`/`consume-expired` + `DELETE` 全部 200/201；末行「FR-004 重启持久化 -> OK；db 文件: ...smoke.db 16384 bytes」 | 0 | **通过** |
| 5 | `node tests/js/reminder_harness.js` | `共 23 项断言，失败 0 项` | 0 | **通过** |
| 6 | `python docs/delivery/check_delivery.py` | `交付文档自检通过：2 份文档，6 条需求，6 个必备章节，35 条验收用例，19 条 TC 编号。`（校验仓库路径 66 个、测试方法名 57 个） | 0 | **通过** |
| 7 | `python docs/design/check_design.py` | `设计自检通过：5 个交付文件，6 条需求，9 个接口，9 项关键术语。` | 0 | **通过** |
| 8 | `python docs/release/check_release.py` | 见 §6（发布文档自检） | 0 | **通过** |
| 9 | `python -c "import sys,flask,sqlite3,platform; ..."` | Python 3.14.5 / Flask 3.1.3 / SQLite 3.50.4 / `Windows-11-10.0.26100-SP0` | 0 | **通过** |
| 10 | `python -m pytest --version` / `node --version` | pytest 9.2.0 / v26.14.0 | 0 | **通过** |
| 11 | `python -c "import importlib.metadata as m; ..."` | flask 3.1.3 / werkzeug 3.1.8 / jinja2 1.6 | 0 | **通过** |
| 12 | `python -c "... sqlite3.connect('data/todo.db') ..."` | `tasks` 表存在、0 条任务、索引 `idx_tasks_remind` 存在、文件 16384 字节 | 0 | **通过** |
| 13 | `python -c "... hashlib.sha256 ..."`（10 个产品文件） | 指纹与 `release-checklist.md` §2.1 一致 | 0 | **通过** |

**集成验证结论：通过（13/13）。** 无失败、无跳过（Node 与 5050 端口均可用，真实端口用例与前端夹具用例均真实执行）。

---

## 3. 需求覆盖核对（6 条需求 / 15 条验收标准）

| 需求 | 验收标准 | 实现任务 | 自动化证据 | 独立验证 | 覆盖判定 |
|---|---|---|---|---|---|
| FR-001 | 4 条（列表显示 / 创建后出现 / 编辑更新 / 删除后不显示） | T02 | `test_tasks_api.py`(35)、`test_page.py`(12) | `test_qa_acceptance.py::Fr001*`(7) | **全覆盖** |
| FR-002 | 3 条（勾选完成并持久化 / 恢复未完成 / 刷新与重启后保持） | T03 | `test_completion.py`(25) | `test_qa_acceptance.py::Fr002*`(5) | **全覆盖** |
| FR-003 | 3 条（保存一个提醒时间 / 页面打开时只触发一次 + 浏览器通知 / 关闭不触发且重开不补发） | T04 | `test_reminders.py`(42)、`test_reminder_frontend.py`(9)、`reminder_harness.js`(23 断言) | `test_qa_acceptance.py::Fr003*`(8) | **全覆盖** |
| FR-004 | 2 条（SQLite 持久化 + 重启后仍在 / 固定 `127.0.0.1:5050` + 中文界面） | T05 | `test_persistence.py`(3)、`test_fr004_persistence.py`(16) | `test_qa_acceptance.py::Fr004*`(4) | **全覆盖** |
| FR-005 | 2 条（README 提供启动步骤 / `pytest -q` 通过且覆盖四类逻辑） | T07（实现）/ T08、T09（验证） | `test_readme.py`(14)、全量 238、`qa_startup_check.py` | `test_qa_acceptance.py::Fr005*`(4) | **全覆盖** |
| NFR-001 | 1 条（Flask + SQLite + 原生前端，无外部服务，不含登录/协作/重复提醒/优先级/搜索/排序） | T06 | `test_nfr001_stack.py`(47) | `test_qa_acceptance.py::Nfr001*`(7) | **全覆盖** |
| **合计** | **15 条** | — | **238 用例 + 8 subtest + 23 断言 + 2 脚本** | **35 条 AC 用例** | **15/15，0 缺口** |

**逐条验收标准的预期/实际/判定**：见 `docs/evidence/T09-verification-report.md` §2（15 行，全部「通过」）。
**逐条验收标准 → 用例 → 实现 → 复核命令**：见 `docs/delivery/requirements-traceability.md` §2。

---

## 4. 回滚 / 回退记录

### 4.1 回滚触发条件（满足任一即触发回滚）

| 编号 | 触发条件 | 判定方式 | 严重度 |
|---|---|---|---|
| R-01 | 发布后 `python -m pytest -q` 出现 failed / error | 命令退出码非 0 | **P0（立即回滚）** |
| R-02 | 服务无法在 `http://127.0.0.1:5050` 启动，或 `GET /` 非 200 | `python tests/qa_startup_check.py` 失败 | **P0（立即回滚）** |
| R-03 | 数据丢失或损坏：重启后任务/完成状态/提醒字段丢失，或 `data/todo.db` 无法打开 | `python tests/smoke_server.py` 失败；或直读 SQLite 报错 | **P0（立即回滚）** |
| R-04 | 提醒重复触发（同一提醒弹两次以上）或过期提醒被补发 | 手工验收 §8.3 第 ⑥⑦ 步复现；或 `reminder_harness.js` 失败 | **P0（立即回滚）** |
| R-05 | 接口契约被破坏：字段名/状态码/错误码/响应包络与 `docs/design/02-api-contract.md` 不一致 | `test_nfr001_stack.py::test_route_table_matches_frozen_contract` 失败；或调用方报错 | **P0（立即回滚）** |
| R-06 | 出现未预期 500 且控制台有堆栈（非已知错误路径） | 控制台日志 | **P1（评估后回滚或热修）** |
| R-07 | 引入了 NFR-001 范围外内容（登录、协作、重复提醒、优先级、搜索、排序、外部服务） | `test_nfr001_stack.py` 失败 | **P0（立即回滚）** |
| R-08 | 端口被占用导致启动失败 | 控制台 `Address already in use` | **非回滚项**：释放 5050 后重启（`release-checklist.md` §7.2） |
| R-09 | 用户报告「提醒没触发」但页面当时是关闭的 | 对照 L-01（已知限制） | **非回滚项**：设计行为，向用户说明 |

### 4.2 回滚步骤（首版 v1.0.0，无历史版本 → 回退到发布前状态）

| 步骤 | 操作 | 命令 / 说明 |
|---|---|---|
| 1 | 停止服务 | 终端 `Ctrl+C`；确认 5050 已释放 |
| 2 | 备份现场（保留证据） | 复制 `data/todo.db` → `data/todo.db.failed-<日期>`；保存控制台日志 |
| 3 | 回退代码 | 用发布前的工作区副本覆盖当前工作区（首版无上一版本代码，回退 = 撤销本次发布） |
| 4 | 恢复数据 | 若本次发布后写入过数据且需保留：保留 `data/todo.db`；若数据已损坏：用发布前备份 `data/todo.db.bak` 覆盖 `data/todo.db` |
| 5 | 清理运行时残留 | 删除 `data/todo.db.failed-*`（确认无需保留后） |
| 6 | 验证回退结果 | `python -m pytest -q`（预期 `238 passed, 8 subtests passed`）+ `python tests/qa_startup_check.py`（预期全部 PASS） |
| 7 | 记录 | 在本文件 §4.3 追加一行回滚记录（时间、触发条件编号、执行人、结果） |

### 4.3 回滚记录表（发布后如有回滚，在此追加）

| # | 时间 | 触发条件 | 执行人 | 回滚范围 | 结果 | 备注 |
|---|---|---|---|---|---|---|
| — | — | — | — | — | — | **本轮发布未触发回滚（0 次）** |

### 4.4 数据备份与恢复（发布前必做，若目标机器已有数据）

```bash
# 备份（停止服务后执行，保证一致性）
copy data\todo.db data\todo.db.bak          # Windows
cp data/todo.db data/todo.db.bak            # macOS / Linux

# 恢复
copy data\todo.db.bak data\todo.db          # Windows
cp data/todo.db.bak data/todo.db            # macOS / Linux
```

### 4.5 回滚后的数据兼容性

| 情况 | 说明 |
|---|---|
| 首版 v1.0.0 回滚到发布前状态 | 无 schema 变更，`data/todo.db` 可直接沿用；若发布前无库文件，删除 `data/todo.db` 后重启会自动重建空库 |
| 未来版本回滚到 v1.0.0 | 若未来版本改过表结构，必须用升级前的 `data/todo.db.bak` 覆盖（见 `version-and-compatibility.md` §5.2） |
| 只想撤销某条任务的提醒状态 | 无接口；直接改库：`python -c "import sqlite3;c=sqlite3.connect('data/todo.db');c.execute('update tasks set reminded_at=NULL where id=?',(1,));c.commit()"`（改完该提醒会再次触发） |

---

## 5. 验收签字（Sign-off）

### 5.1 验收结论

| 验收项 | 要求 | 实际 | 判定 |
|---|---|---|---|
| 集成验证与需求覆盖核对已完成 | 6 条需求 / 15 条验收标准全部有实现 + 自动化证据 | 15/15 覆盖，0 缺口（§3） | **通过** |
| 发布检查清单已写入工作区 | 含门禁、发布物、环境、配置、数据、接口、限制、文档、发布步骤、发布后检查 | `docs/release/release-checklist.md`（13 项门禁全部通过） | **通过** |
| 版本与兼容性说明已写入工作区 | 含版本标识、环境兼容矩阵、数据/契约兼容性、已知限制、升级降级路径 | `docs/release/version-and-compatibility.md` | **通过** |
| 回滚条件已写入工作区 | 含触发条件（R-01~R-09）、回滚步骤、回滚记录表、数据兼容性 | 本文件 §4 | **通过** |
| 发布前无未关闭 P0 需求 | 0 条 | **0 条** | **通过** |
| 发布前无未关闭验证缺口 | 0 条 | **0 条**（无 skipped 用例，无未关闭缺陷） | **通过** |
| 保留可复核的验收记录 | 命令 + 实际输出 + 判定 + 签字 | 本文件 §2（13 条命令实测）+ §5.2 签字表 | **通过** |

### 5.2 签字表

| 角色 | 任务 | 姓名 / 标识 | 结论 | 日期 |
|---|---|---|---|---|
| 实现方（后端） | T02 / T03 / T04 / T06 / T07 | Backend Agent | 交付完成，逐条证据见 `docs/evidence/T02~T07` | 2026-12-15 |
| 实现方（数据） | T05 | Data Agent | 交付完成，证据见 `docs/evidence/T05-fr004-evidence.md` | 2026-12-15 |
| 验证方（QA · FR-005） | T08 | QA Agent | 通过（发现并修复 D-01） | 2026-12-15 |
| 验证方（QA · 6 条需求） | T09 | QA Agent | 通过（15/15 验收标准，35 条 AC 用例全通过） | 2026-12-15 |
| 交付文档 | T10 | PM Agent | 交付完成（`docs/delivery/`） | 2026-12-15 |
| **发布评审 / 验收签字** | **T11** | **DevOps Agent** | **GO（可发布）** | **2026-12-15** |

**签字声明**：本轮 T11 已独立复跑全部门禁（§2 的 13 条命令，退出码均为 0），确认 6 条需求 / 15 条验收标准全部覆盖且通过，无未关闭 P0 需求、无未关闭验证缺口、无未关闭缺陷；发布检查清单、版本与兼容性说明、回滚条件均已写入工作区。**同意发布 v1.0.0。**

### 5.3 发布评审检查项（逐项打勾）

- [x] 版本号明确（v1.0.0）且与文档一致
- [x] 兼容性明确（Python 3.10+ / Flask 3.x / SQLite 标准库 / 现代浏览器；不支持的组合已列出）
- [x] 回滚条件明确（R-01~R-09，含 P0 立即回滚项与非回滚项）
- [x] 回滚步骤可执行（7 步，含验证与记录）
- [x] 放量/回退条件明确（首版为本地单机应用，无灰度放量；「放量」= 发布后按 §6 发布后检查逐项确认，「回退」= §4.1 触发条件）
- [x] 已知限制已告知（L-01~L-08）
- [x] 门禁 13/13 通过
- [x] 无未关闭 P0 需求 / 验证缺口 / 缺陷
- [x] 验收记录可复核（命令 + 输出 + 判定 + 签字）

---

## 6. 本轮 T11 改动文件与自检

### 6.1 改动文件（仅新增发布文档与自检脚本，**未改动任何产品代码与测试代码**）

| 文件 | 说明 |
|---|---|
| `docs/release/release-checklist.md` | **新增**：发布检查清单（13 项门禁、发布物指纹、环境/配置/数据/接口/限制/文档检查项、集成验证记录、需求覆盖核对、缺口登记、发布步骤、发布后检查、交接说明） |
| `docs/release/version-and-compatibility.md` | **新增**：版本与兼容性说明（版本标识、环境兼容矩阵、数据/契约兼容性、已知限制、升级降级路径、兼容性验证证据、CHANGELOG） |
| `docs/release/acceptance-and-rollback-record.md` | **新增**：本文件（验收基线、集成验证记录、需求覆盖核对、回滚触发条件与步骤、验收签字、发布评审检查项） |
| `docs/release/check_release.py` | **新增**：发布文档自检脚本（校验 3 份发布文档的必备章节/关键字、引用的仓库路径存在性、需求覆盖、门禁命令、回滚条件、签字记录） |

### 6.2 发布文档自检（`python docs/release/check_release.py`）

```
$ python docs/release/check_release.py
INFO | 发布文档 3 份，合计 31647 字符
INFO | 校验仓库路径 65 个，校验门禁命令 6 条
INFO | 覆盖需求 6 条，回滚触发条件 9 条，签字角色 5 个
发布文档自检通过：3 份文档，6 条需求，13 项门禁，9 条回滚触发条件，5 个签字角色。
```

### 6.3 自检结论

| 验收标准（T11） | 证据 | 判定 |
|---|---|---|
| 集成验证与需求覆盖核对已完成 | 本文件 §2（13 条命令实测，退出码全 0）+ §3（15/15 验收标准覆盖，0 缺口） | **通过** |
| 发布检查清单已写入工作区 | `docs/release/release-checklist.md`（13 项门禁 + 7 类检查项 + 发布步骤 + 发布后检查） | **通过** |
| 版本与兼容性说明已写入工作区 | `docs/release/version-and-compatibility.md`（版本标识 + 兼容矩阵 + 契约兼容性 + 限制 + 升级降级） | **通过** |
| 回滚条件已写入工作区 | 本文件 §4（R-01~R-09 触发条件 + 7 步回滚步骤 + 回滚记录表 + 数据兼容性） | **通过** |
| 发布前无未关闭 P0 需求或验证缺口 | 本文件 §3（15/15 覆盖）+ `release-checklist.md` §4.3（0 条未关闭 P0 / 0 条缺口 / 0 条未关闭缺陷） | **通过** |
| 保留可复核的验收记录 | 本文件 §2（命令 + 实际输出 + 退出码 + 判定）+ §5.2 签字表 + §5.3 评审检查项 | **通过** |

---

## 7. 交接说明（发布执行人 / 后续维护者）

1. **发布前必跑**：`release-checklist.md` §1 的 G-1 ~ G-6 六条命令，退出码均为 0 才可发布；本轮已全部通过（§2）。
2. **端口**：`qa_startup_check.py`、`smoke_server.py`、`test_qa_acceptance.py::AC-23` 需要 `127.0.0.1:5050` 空闲；**串行**执行。
3. **不要改冻结契约**：字段名、状态码、错误码、固定地址、端口为冻结契约；变更须先在 `docs/design/04-review-record.md` 追加变更记录，并重跑全部门禁。
4. **文档一致性**：改动文件结构后同步更新文档，并重跑 `python docs/delivery/check_delivery.py`、`python docs/design/check_design.py`、`python docs/release/check_release.py`。
5. **回滚**：触发条件见 §4.1，步骤见 §4.2；回滚后在 §4.3 追加记录。
6. **版本**：v1.0.0；后续版本在 `version-and-compatibility.md` §7 追加 CHANGELOG 行并更新 §1 版本号。
7. **已知限制**：`version-and-compatibility.md` §4（L-01~L-08）必须在发布说明中告知用户。
