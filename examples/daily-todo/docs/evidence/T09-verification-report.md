# T09 · 验证报告（需求：Test，6 条需求）

- 任务：T09 验证 需求：Test（6 条需求）
- 验证方法：**Test**（黑盒功能验证 + 真实进程 / 真实 SQLite 文件 / 真实前端执行）
- 验证对象：T02（FR-001）、T03（FR-002）、T04（FR-003）、T05（FR-004）、T06（NFR-001）、T07（FR-005）
- 覆盖需求：FR-001、FR-002、FR-003、FR-004、FR-005、NFR-001
- **验证结论：通过**（15 条验收标准全部满足；35 条独立验收用例全部通过；0 失败、0 跳过、0 未关闭偏差）
- 报告日期：2026-12-15
- 用例/证据包：`docs/evidence/T09-acceptance-cases.md`

---

## 1. 验证环境与版本

| 项 | 值 |
|---|---|
| 操作系统 | Windows 11（`Windows-11-10.0.26100-SP0`） |
| Python | 3.14.5（MSC v.1944, 64-bit） |
| Flask | 3.1.3 |
| SQLite | 3.50.4（标准库 `sqlite3`，无 ORM） |
| Node.js | v26.14.0（仅用于真实执行 `static/app.js` 的提醒行为夹具） |
| 测试框架 | pytest 9.2.0 + 标准库 unittest（同一套用例） |
| 应用地址 | `http://127.0.0.1:5050`（固定回环地址） |
| 数据隔离 | 每用例独立 `tempfile` SQLite 文件；真实进程用例用 `TODO_DB_PATH` 指向临时库，不触碰 `data/todo.db` |

**复现方式（未参与实现的评审人可按此复现全部结论）**

```bash
python -m pytest tests/test_qa_acceptance.py -q     # 35 passed（T09 独立验收用例）
python -m pytest -q                                 # 238 passed, 8 subtests passed（全量）
python tests/qa_startup_check.py                    # 按 README 步骤真实启动并访问 5050
node tests/js/reminder_harness.js                   # 23 项断言，失败 0 项
```

## 2. 验收标准逐条结论（15 条）

| # | 验收标准 | 需求 | 验证方法 | 预期结果 | 实际结果 | 判定 | 证据 |
|---|---|---|---|---|---|---|---|
| 1 | 任务列表能显示任务 | FR-001 | M1 接口黑盒：新增 2 条后 `GET /api/tasks` | 200，两条标题都在，字段齐全 | 标题集合 `['买牛奶','写周报']`，字段齐全 | **通过** | AC-01 |
| 2 | 创建后任务出现在列表中 | FR-001 | M1：`POST /api/tasks` 后回读列表 | 201，列表含新 id | 201，列表 `[id]` 与创建 id 一致 | **通过** | AC-02 |
| 3 | 编辑后标题、备注和提醒时间更新 | FR-001 | M1 + M2：`PUT` 后接口回显、列表回读、直读 SQLite | 三字段全部更新，`id` 不变，SQLite 行值一致 | 三处一致：`('新标题','新备注','2030-12-31T23:59')` | **通过** | AC-03、AC-03b |
| 4 | 删除后任务不再显示 | FR-001 | M1 + M2：`DELETE` 后列表、详情、SQLite 计数 | 列表不含该任务；详情 404；`COUNT(*)=1` | 列表仅剩保留任务；404 `NOT_FOUND`；计数 1 | **通过** | AC-04 |
| 5 | 勾选完成后任务显示已完成状态并持久化 | FR-002 | M1 + M2：`PATCH completion true` 后接口回读 + 直读 SQLite | `completed=true`；SQLite `completed = 1` | 接口 `true`，SQLite `1` | **通过** | AC-07 |
| 6 | 再次操作可恢复未完成 | FR-002 | M1 + M2：`true→false→true→false` 四次切换 | 每次回显与请求一致；最终 SQLite `completed = 0` | 4 次全部一致，落库 0 | **通过** | AC-08 |
| 7 | 刷新与重启后状态保持 | FR-002 | M1 刷新（重复 GET + 重建 `create_app`）+ M3 真实子进程重启 | 刷新后映射不变；重启后 `QA已完成\|True`、`QA未完成\|False` | 刷新一致；子进程重启后输出符合预期 | **通过** | AC-09、AC-10 |
| 8 | 任务可保存一个提醒时间 | FR-003 | M1 + M2：`POST` 带 `remind_at` 后详情回读 + 直读 SQLite | `remind_at` 原样保存，`reminded_at=null` | SQLite 行 `('2030-07-07T07:07', None)` | **通过** | AC-12 |
| 9 | 页面打开时到点只触发一次页内提醒并尝试浏览器通知 | FR-003 | M4 真实执行 `static/app.js`（Node 夹具）+ M1 服务端一次性裁决 | 横幅「提醒：写周报」显示一次；`Notification` 调用 1 次；`remind-ack` 1 次；多轮轮询不重复；ack 后 `due` 为空 | 夹具 23 项断言失败 0 项；`S1 浏览器通知被调用一次 count=1`、`S1 多轮轮询后通知仍只触发一次 count=1`；服务端 ack 后 `due=[]` | **通过** | AC-13、AC-14、AC-18 |
| 10 | 关闭页面不触发，重新打开不补发过期提醒 | FR-003 | M4 夹具 S3 + 源码静态检查（无后台调度）+ M1 `consume-expired` | 页面加载先 `consume-expired`；过期提醒不弹横幅、不发通知、被静默消费；后端无后台线程/调度器 | `S3 页面加载先调用 consume-expired count=1`、`S3 过期提醒不弹横幅`、`S3 过期提醒被静默消费`；`consume-expired` 返回 `consumed=1` 后 `due=[]`；后端无 `threading/Timer/apscheduler/asyncio` | **通过** | AC-16、AC-19、AC-18 |
| 11 | 应用可在 127.0.0.1:5050 打开中文页面 | FR-004 | M3 真实启动 `python app.py` + `GET /` | 进程监听 5050；首页 200 且 `lang="zh-CN"` | 服务输出 `* Running on http://127.0.0.1:5050`；`GET / -> 200`，页面含 `lang="zh-CN"`、「每日待办」、「任务列表」 | **通过** | AC-20、AC-21、AC-23 |
| 12 | 任务保存在 SQLite 文件，重启 Flask 进程后任务和完成状态仍在 | FR-004 | M3：真实进程写入 → 终止 → 重启 → 读取 | 重启后列表仍有该任务且 `completed=true`、`remind_at` 保持；SQLite 文件非空 | 重启后 1 条任务、`completed=true`、`remind_at=2030-09-09T09:09`；文件落盘 16384 字节 | **通过** | AC-23、AC-22 |
| 13 | README 提供启动步骤 | FR-005 | 静态断言 + 按 README 真实启动 | README 含安装/启动/固定地址/测试命令；按步骤可启动 | 6 个关键要素齐全；`python tests/qa_startup_check.py` 全部 PASS | **通过** | AC-24、AC-25 |
| 14 | `python -m pytest -q` 通过，覆盖增删改、完成切换、持久化和页面打开时的提醒逻辑 | FR-005 | 全量运行 + 分文件运行 + `--collect-only` | 退出码 0；四类逻辑各有测试文件且用例非空 | `238 passed, 8 subtests passed in 9.34s`（退出码 0）；四类文件分别 35 / 25 / 19 / 51 passed | **通过** | AC-26、AC-27 |
| 15 | 项目仅使用 Flask、SQLite 与原生前端，不要求登录、不依赖外部服务，不包含重复提醒、优先级、搜索和排序 | NFR-001 | 静态扫描 + 行为断言 + 路由表枚举 | 依赖仅 Flask；前端原生；无登录；无外部 URL/出网调用；无被排除功能；路由表严格等于契约 | `requirements.txt` 仅 1 行 Flask；无框架/CDN/构建产物；无凭据可读写且无 `Set-Cookie`；除回环外无外部 URL；schema/页面/JS 无被排除字段与入口；路由表 11 条与契约一致；任务字段严格 8 个 | **通过** | AC-28 ~ AC-34 |

## 3. 实际运行的验证命令与结果

| # | 命令 | 结果 |
|---|---|---|
| 1 | `python -m pytest tests/test_qa_acceptance.py -q` | `35 passed in 3.63s`（退出码 0） |
| 2 | `python -m pytest tests/test_qa_acceptance.py -v` | 35 条全部 `PASSED`，**无 SKIPPED**（真实端口用例 AC-23 与 Node 夹具用例 AC-18 均真实执行） |
| 3 | `python -m pytest -q` | `238 passed, 8 subtests passed in 9.34s`（退出码 0） |
| 4 | `python -m pytest tests/test_tasks_api.py -q` | `35 passed in 1.24s`（增删改） |
| 5 | `python -m pytest tests/test_completion.py -q` | `25 passed in 1.20s`（完成状态切换） |
| 6 | `python -m pytest tests/test_persistence.py tests/test_fr004_persistence.py -q` | `19 passed in 1.00s`（SQLite 持久化） |
| 7 | `python -m pytest tests/test_reminders.py tests/test_reminder_frontend.py -q` | `51 passed, 8 subtests passed in 1.92s`（页面打开时的提醒逻辑） |
| 8 | `python -m pytest tests/test_readme.py -q` | `14 passed in 0.01s`（README 交付物） |
| 9 | `python -m pytest tests/test_nfr001_stack.py -q` | `47 passed in 0.72s`（NFR-001） |
| 10 | `python -m pytest tests/test_page.py -q` | `12 passed in 0.22s`（页面/前端契约） |
| 11 | `python tests/qa_startup_check.py` | 全部 PASS：`GET / -> 200`（1675 字节，`lang="zh-CN"`）、`POST /api/tasks -> 201`、`GET /api/tasks -> 200`、SQLite 落盘 16384 字节；服务输出 `* Running on http://127.0.0.1:5050` |
| 12 | `node tests/js/reminder_harness.js` | `共 23 项断言，失败 0 项`（退出码 0） |

> 全量 238 = T09 独立验收 35 + 实现方既有 203（`test_tasks_api` 35、`test_completion` 25、`test_persistence`+`test_fr004_persistence` 19、`test_reminders`+`test_reminder_frontend` 51、`test_readme` 14、`test_nfr001_stack` 47、`test_page` 12）。

## 4. 偏差与缺陷登记

| 编号 | 现象 | 严重度 | 根因 | 处置 | 状态 |
|---|---|---|---|---|---|
| — | 本轮 T09 独立验收**未发现新的产品缺陷** | — | — | — | — |
| D-01（沿用 T08） | `tests/test_reminders.py::ReminderDueTests::test_tc11_future_reminder_not_due` 曾偶发失败（分钟粒度边界抖动） | 中（测试缺陷，非产品缺陷） | 用例用「当前分钟 + 1」构造未来提醒，恰在整分钟边界前执行会跨分钟被判为到点 | T08 已改为「当前分钟 + 2」；T09 的 AC-15 同样使用 `+2 分钟` 规避 | **已关闭**（本轮 `tests/test_reminders.py` 42 passed，全量 238 passed） |

**偏差单关闭证据**：`python -m pytest tests/test_reminders.py -q` → `42 passed, 8 subtests passed`；`python -m pytest -q` → `238 passed, 8 subtests passed`。

**观察项（非缺陷，供下游知悉）**

| 编号 | 观察 | 影响 | 处置 |
|---|---|---|---|
| O-01 | 到点判定为**分钟粒度**（`remind_at <= now_minute`，`YYYY-MM-DDTHH:MM` 字符串比较），提醒时间不精确到秒 | 与 `docs/design/03-data-and-state.md` §2.4 冻结判定式一致，属设计选择 | 无需修改；已在 AC-15 用例注释中说明 |
| O-02 | 真实端口用例 AC-23 在 `127.0.0.1:5050` 被占用时会 `skipTest`（本轮端口空闲，**真实执行并通过**） | 并发运行测试时可能跳过 | 复现时请确保 5050 空闲；跳过会在 `-v` 输出中显式标记，不会伪造通过 |
| O-03 | 前端提醒行为验证依赖 Node.js（`tests/js/reminder_harness.js`）；Node 不可用时相关用例走 `skipUnless` | 无 Node 环境时该层证据缺失 | 本轮 Node v26.14.0 可用，AC-18 与 `test_reminder_frontend.py` 均真实执行，无跳过 |

## 5. 质量门判定

| 门禁项 | 要求 | 实际 | 判定 |
|---|---|---|---|
| 方法明确 | 每条需求有可复现的验证方法 | M1 接口黑盒 / M2 直读 SQLite / M3 真实进程 / M4 真实前端执行，逐条标注 | **通过** |
| 环境明确 | 记录 OS、Python、Flask、SQLite、Node、pytest 版本 | 见 §1 | **通过** |
| 数据明确 | 每条用例给出输入数据 | 见 `T09-acceptance-cases.md` §3 输入列 | **通过** |
| 预期/实际明确 | 逐条给出预期与实际结果 | 见 §2 与用例包 §3 | **通过** |
| 证据归档明确 | 证据有固定位置且可复现 | 见 §6 | **通过** |
| 失败项闭环 | 失败项有偏差单与关闭证据 | 无新增失败；D-01 已关闭并有回归证据 | **通过** |
| 可复现性 | 未参与实现的评审人可按同一环境复现 | §1 给出 4 条复现命令，全部退出码 0 | **通过** |

**质量门结论：验证评审通过。**

## 6. 证据归档位置

| 证据 | 位置 |
|---|---|
| 验证用例/证据包（35 条，输入/预期/实际/证据） | `docs/evidence/T09-acceptance-cases.md` |
| 本验证报告 | `docs/evidence/T09-verification-report.md` |
| 独立验收测试代码 | `tests/test_qa_acceptance.py` |
| 前端提醒行为夹具（23 项断言） | `tests/js/reminder_harness.js` |
| 启动方式实测脚本 | `tests/qa_startup_check.py` |
| 实现方逐条证据 | `docs/evidence/T02-fr001-evidence.md`、`T03-fr002-evidence.md`、`T04-fr003-evidence.md`、`T05-fr004-evidence.md`、`T07-fr005-evidence.md` |
| T08 FR-005 测试报告 | `docs/evidence/T08-fr005-test-report.md` |
| 设计契约（判定式/状态机/DDL/接口） | `docs/design/02-api-contract.md`、`docs/design/03-data-and-state.md` |
| 启动说明 | `README.md` |

## 7. 结论与交接

- 6 条需求（FR-001、FR-002、FR-003、FR-004、FR-005、NFR-001）的 **15 条验收标准全部通过**，无未关闭偏差。
- 本轮新增的 35 条独立验收用例已并入自动化套件（全量 238 passed），可作为 T11 发布验收基线的回归门。
- 交接给 T11（发布准备与验收基线）：建议将 `python -m pytest -q`（238 passed）与 `python tests/qa_startup_check.py` 作为发布前必跑门禁；真实端口用例需保证 `127.0.0.1:5050` 空闲。
