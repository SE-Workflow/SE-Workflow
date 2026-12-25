# T07 · FR-005 实现与逐条验收证据

- 任务：T07 实现 FR-005（项目必须提供 README、自动化测试和清晰的启动方式；自动化测试必须覆盖任务增删改、完成状态切换、SQLite 持久化以及页面打开时的提醒触发逻辑）
- 需求原文：项目必须提供 README、自动化测试和清晰的启动方式；自动化测试必须覆盖任务增删改、完成状态切换、SQLite 持久化以及页面打开时的提醒触发逻辑。
- 验收标准：
  1. README 提供启动步骤
  2. `python -m pytest -q` 通过，覆盖增删改、完成切换、持久化和页面打开时的提醒逻辑
- 契约来源：`docs/design/01-architecture.md` §6 目录结构基线（`README.md # 启动方式与说明（T07）`）、§3 追溯矩阵 FR-005 行；`docs/design/02-api-contract.md` §6 测试用例清单（TC-01~TC-19）

---

## 1. 验收标准 → 交付物 → 证据

| # | 验收标准 | 交付物 | 自动化证据 | 结果 |
|---|---|---|---|---|
| 1 | README 提供启动步骤 | **`README.md`（项目根目录，本次新增）**：§1 环境要求、§2 安装（`pip install -r requirements.txt`）、§3 启动（`python app.py` → 打开 `http://127.0.0.1:5050`）、§3.1 可选环境变量（`TODO_DB_PATH` / `TODO_HOST` / `TODO_PORT`）、§4 使用说明、§5 运行自动化测试、§6 项目结构、§7 接口速查、§8 常见问题、§9 相关文档 | `tests/test_readme.py`（**本次新增，14 个用例**）：`test_readme_exists_at_project_root`、`test_readme_is_not_the_design_index`、`test_readme_has_install_step`、`test_readme_has_start_command`、`test_readme_states_fixed_address`、`test_readme_has_start_section_heading`、`test_readme_documents_environment_variables`、`test_readme_documents_default_db_file`、`test_readme_documents_pytest_command`、`test_readme_documents_smoke_script`、`test_readme_covers_all_requirements`、`test_readme_lists_test_evidence_files`、`test_readme_mentions_reminder_one_shot_semantics`、`test_referenced_paths_exist` | 通过 |
| 2 | `python -m pytest -q` 通过 | 测试套件（`tests/`，本次新增 `tests/test_readme.py`） | 实际运行：`python -m pytest -q` → **`203 passed, 8 subtests passed in 5.87s`**（退出码 0） | 通过 |
| 2a | 覆盖**增删改** | `tests/test_tasks_api.py` | `TaskCreateTests`（201 创建、字段回显、校验失败 400）、`TaskUpdateTests`（改标题/备注/提醒时间、清空提醒、404、校验失败）、`TaskDeleteTests`（删除后列表不含、重复删除 404）、`TaskListTests`、`TaskReadTests`、`ErrorEnvelopeTests` | 通过 |
| 2b | 覆盖**完成状态切换** | `tests/test_completion.py` | `CompletionToggleTests`（勾选完成、直读 SQLite 断言 `completed = 1`、排序契约、不动提醒字段）、`CompletionRestoreTests`（恢复未完成、True/False 交替 5 次）、`CompletionIdempotencyTests`、`CompletionValidationTests`（7 条异常路径）、`CompletionPersistenceTests`（5 条重启持久化） | 通过 |
| 2c | 覆盖 **SQLite 持久化** | `tests/test_persistence.py`、`tests/test_fr004_persistence.py` | `test_tasks_survive_app_restart`、`test_edit_and_delete_survive_app_restart`、`test_init_db_is_idempotent`；`RealProcessRestartTests.test_tasks_survive_real_process_restart`（**真实子进程**两次启动 `python app.py`，断言任务与完成状态仍在）；`SchemaContractTests`（DDL 逐列、部分索引、CHECK、NOT NULL）；`DefaultDbPathTests` | 通过 |
| 2d | 覆盖**页面打开时的提醒触发逻辑** | `tests/test_reminders.py`、`tests/test_reminder_frontend.py`、`tests/js/reminder_harness.js` | 服务端：`ReminderDueTests`（到点判定）、`ReminderAckTests`（一次性 + 幂等）、`ReminderConsumeExpiredTests`（过期不补发）、`ReminderInvariantTests`、`ReminderPersistenceTests`；前端：`ReminderFrontendContractTests`（静态契约：轮询间隔可配置、先 consume-expired 再轮询、先展示再 ack）+ `ReminderFrontendBehaviourTests.test_reminder_harness_passes`（**用 Node 真实执行 `static/app.js`**，断言「到点只弹一次页内横幅 + 尝试浏览器通知 + 只 ack 一次」「多轮轮询后通知仍只触发一次」「过期提醒不弹横幅且被静默消费」，输出 `失败 0 项`） | 通过 |

> 说明：`tests/test_reminder_frontend.py::ReminderFrontendBehaviourTests` 在未安装 Node.js 的机器上会自动跳过（`@unittest.skipUnless(shutil.which("node"), ...)`），不伪造结果；本机 Node v26.14.0 可用，该用例**实际执行并通过**。

## 2. 启动方式（README §2/§3 摘要，已实测）

```bash
pip install -r requirements.txt   # 仅 Flask>=3.0,<4.0
python app.py                     # 监听 127.0.0.1:5050
# 浏览器打开 http://127.0.0.1:5050
```

- 首次启动自动创建 `data/todo.db`（`todo/db.py::init_db` 幂等建表）。
- 真实进程启动证据：`python tests/smoke_server.py` → `GET / -> 200`（服务监听 `http://127.0.0.1:5050`），并走完增删改查、完成切换、提醒接口与「终止进程 → 同 db 重启 → 数据仍在」。
- 端口占用时启动直接失败（不静默改端口，地址为固定契约，见 `docs/design/01-architecture.md` ADR-06）。

## 3. 本次改动文件清单

| 文件 | 改动 |
|---|---|
| `README.md` | **新增**（项目根目录）：环境要求、安装、启动（`python app.py` + `http://127.0.0.1:5050`）、可选环境变量、使用说明、自动化测试运行方式与覆盖对照表、项目结构、接口速查、常见问题、相关文档 |
| `tests/test_readme.py` | **新增**：14 个用例断言 README 存在且含安装/启动步骤、固定地址、环境变量、默认 db 路径、pytest 与冒烟命令、6 条需求编号、测试证据文件清单、一次性提醒语义，并校验 README 引用的仓库路径真实存在 |
| `docs/evidence/T07-fr005-evidence.md` | **新增**：本证据文档 |

> 应用代码（`app.py`、`todo/`、`templates/`、`static/`）与既有测试文件本次**未改动**；FR-005 的「自动化测试」部分由 T02–T06 已交付的测试套件承担，本次补齐缺失的 README 交付物并新增 README 交付物断言。

## 4. 实际运行的验证

| 命令 | 结果 |
|---|---|
| `python -m pytest -q` | `203 passed, 8 subtests passed in 5.87s`（退出码 0） |
| `python -m pytest tests/test_readme.py -q` | `14 passed` |
| `python -m unittest discover -s tests -t .` | 同一套用例，全部通过（T02–T06 已记录；本次新增用例同样被 discover 收集） |
| `python tests/smoke_server.py` | 真实进程冒烟通过（需 5050 端口空闲） |

## 5. 交接说明（给下游任务）

1. **T08/T09（QA）**：FR-005 的两条验收标准落点 —— ① README 启动步骤 → `README.md` §2/§3 + `tests/test_readme.py`；② 测试覆盖 → `tests/test_tasks_api.py`（增删改）、`tests/test_completion.py`（完成切换）、`tests/test_persistence.py` + `tests/test_fr004_persistence.py`（持久化）、`tests/test_reminders.py` + `tests/test_reminder_frontend.py` + `tests/js/reminder_harness.js`（页面打开时的提醒触发）。一键验证：`python -m pytest -q`。
2. **T10（文档）**：安装/配置/接口说明可直接引用 `README.md` §2/§3.1/§7；环境变量语义与 `docs/design/03-data-and-state.md` §1.1 一致（`TODO_DB_PATH` 覆盖数据文件，`TODO_HOST`/`TODO_PORT` 仅测试可覆盖，默认锁定 `127.0.0.1:5050`）。
3. **T11（发布基线）**：`README.md` 已就位，`python -m pytest -q` 全绿（203 passed）；`data/todo.db` 为运行时生成物，不应纳入版本库。
4. **已知取舍**：`tests/test_readme.py` 只做静态断言（不启动服务、不联网），因此不会与 `smoke_server.py` 争抢 5050 端口；README 中「预期输出 203 passed」为当前用例数，后续新增用例时需同步更新该数字（该数字本身不被断言，避免与用例数耦合）。
