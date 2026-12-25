# M6 · 多 Agent 测试与端到端质量

对已集成的需求分析（M1）、平台 API、任务分解与编排、真实 HEFT 排期、任务文档与执行运行时做契约测试、边界测试、跨模块端到端门禁，并对真实 LLM 链路提供可选冒烟覆盖。

默认全部离线运行，不产生 API 费用。

## 使用

在仓库根执行：

```powershell
python -m pytest tests/quality_gate -q      # 722 通过 + 4 默认跳过 + 1 已知缺陷 xfail
python tests/quality_gate/run_all.py              # 全仓质量门禁 + 页面数字自检
```

依赖与主仓库相同（`pip install -r requirements.txt`），Python 3.11+。

真实模式冒烟需要显式开启并配好密钥：

```powershell
$env:SE_REAL_SMOKE = "1"; python -m pytest tests/quality_gate/test_real_mode_smoke.py -q
```

## 测试套件

| 文件 | 用例 | 对象 | 钉住的契约 |
| --- | --- | --- | --- |
| `tests/quality_gate/test_state_machine_boundary.py` | 509 | `idea2req/state_machine.py` 的 `EDGES` | 标准图全矩阵：合法边逐条通过、非法转移零副作用、FAILED/CANCELLED 特殊规则、自环禁止、状态三分完备、旧等待态出口、全状态可达 |
| `tests/quality_gate/test_state_machine_core_mode.py` | 57 | 同上的 `CORE_EDGES` 与产物门禁 | 两张图的差异边互斥、审批必经设计节点、六个等待态出口（含三个新增审批态）、**差分验证工件门禁只在 core 生效**（同一条合法边标准模式放行、core 模式拦截）、retry 只能恢复失败节点、`STAGE_GROUPS` 划分、`is_core` 读配置 |
| `tests/quality_gate/test_platform_api_contract.py` | 64 | `backend/features/design_spec/api.py`（lightweight 模式） | 创建输入边界（含 20000 字上界）、404/409/500 映射、后台异常不泄露上游内容、人工节点 12 种非法提交零改动、审批版本精确匹配、退回重生成、失败恢复续跑、导出 ZIP 与 spec.json 逐字节一致 |
| `tests/quality_gate/test_platform_core_flow.py` | 31 | `backend/features/design_spec/api.py`（**出厂 core 配置**） | 五个人工节点链路与各节点动作集、每个审批节点都提供退回选项、完成后仍可发起修订、工件绑定四类错误零改动、`request_id` 幂等与复用冲突、**core 快照契约**（profile / stages 六段 / gate / can_resume / retry_budget / change_requests）、**handoff 交接链接可解析且版本与冻结规格一致**、Mock 案例替换缺陷的 xfail |
| `tests/quality_gate/test_m2_taskdoc.py` | 8 | `backend/shared/engine/agent_document.py` + 文档接口 | 文档逐任务覆盖、交接与时间窗、编辑保留与 stale 标记、重新生成替换人工文本、空内容与未知方案 400/404 |
| `tests/quality_gate/test_m3_assignment.py` | 12 | `agent_orchestrator`（经 `backend/shared/engine/orchestrator_bridge.py`） | 每任务恰好指派一次、Agent 属目录、时间窗合法、依赖完成早于后继开始、评分与排期一致、确定性、关键路径合法、指标结构、编排接口 200/404 |
| `tests/quality_gate/test_m4_execution.py` | 20 | `backend/features/task_execution/engine/execution_runtime.py` + `task_executor.py` | 全任务到达终态、汇总与状态自洽、推进序尊重依赖、确定性、执行服务报错走「重试→人工」、失败后下游不完成、`needs_human` 直通人工、验收未过视为问题、retry/skip/abort 决策、停止会话、`normalize_result` 归一化契约 |
| `tests/quality_gate/test_e2e_pipeline.py` | 20 | 跨模块 | M1 冻结 SRS 原文作为分解输入；任务数区间、拓扑无环、阶段全覆盖、关键路径与统计一致；保存接口修复悬空引用、拒绝空节点；追溯覆盖率 100%；SRS→分解→编排→文档→执行四层任务集一致且关键路径在执行序中保序 |
| `tests/quality_gate/test_real_mode_smoke.py` | 4（默认跳过） | 真实 LLM 链路 | 结构化输出必须符合 Pydantic 契约、真实分解不退化为回显、编排报告覆盖全部任务且未降级 |

`tests/conftest.py` 把仓库根与 `vendor/` 加入 `sys.path`；`tests/quality_gate/conftest.py` 另外把 M1 引擎目录加入 `sys.path`。

## 为什么按 workflow.mode 分成两组

`backend/features/design_spec/engine/config/settings.yaml` 出厂是 `workflow.mode: core`，而 `state_machine.move()` 会按 `is_core(state)` 在 **两张不同的转移图**之间切换：

- `EDGES`（26 条边）—— 标准图
- `CORE_EDGES`（45 条边）—— 生产实际使用的图，并额外要求进入部分节点前存在已审批工件

两图互有独有边（例如 `HUMAN_APPROVAL → COMPLETED` 只在标准图，`SOLUTION_VALIDATION → PROPOSAL_APPROVAL` 只在 core 图）。因此：

- `test_state_machine_boundary.py` 与 `test_platform_api_contract.py` 覆盖标准图 / lightweight 平台链路
- `test_state_machine_core_mode.py` 与 `test_platform_core_flow.py` 覆盖生产图与 core 审批链

只跑前者会漏掉出厂配置真正走的那条路。

## 关于测试对象的选择

M2/M3/M4 的契约测试**直接对准产品真实实现**：任务文档用 `backend/shared/engine/agent_document.py`，分配与排期用 `agent_orchestrator`（经 `backend/shared/engine/orchestrator_bridge.py`），执行用 `backend/features/task_execution/engine/execution_runtime.py`。

仓库中另有 `reference/m2_m4/` 下的 `taskdoc`／`assign`／`executor` 三个包，是这些模块的参考实现，产品代码不引用它们。本套件不再对其建立契约。

## 门禁统计摘要

`run_all.py` 依次运行四个套件，并把本次收集数、通过数、跳过数和门禁结果写入 `data/quality_gate/latest.json`。测试与质量页面通过 `GET /api/testing/summary` 读取这份摘要，页面只展示最近一次完整门禁的真实数据；运行门禁后刷新页面即可更新。旧的 `testing.html` 仍保留到最终清理阶段，但已不再作为 `/testing` 提供；页面自检已移除，React 页面也不再使用写死的用例数。

## 已发现的上游问题（未在本模块修改）

- **`backend/features/design_spec/api.py` 条件写反**：`mode == "mock" and settings.workflow.mode != "core"` 在出厂 core 配置下恒为假，Mock 不再替换为课程案例原文，用户输入的短句会被直接当作已分析对象。该缺陷由 `test_platform_core_flow.py::TestKnownDefects` 以 xfail 记录，修复后会自动转为 XPASS 提醒删除标记
- **鉴权前缀不全**：`backend/app/api_gateway.py` 的 `_is_external_api()` 未包含 `/api/analyze` 与 `/api/requirements/*`，配置 `API_ACCESS_KEY` 后这两个端点仍可无鉴权调用（实测分别返回 400 与 409，均已通过鉴权）
- **CI 覆盖缺口**：`.github/workflows/ci.yml` 只跑 `tests/platform`、`tests/vendor` 与 `backend/features/task_planning/engine/tests`，M6 与 M1 共 838 例不在流水线内
- 保存方案接口对重复节点编号、自环、悬空引用采取静默修复而非报错，集成时应以返回体中的规范化 plan 为准
- 真实 LLM 模式下需求分析仍会终止：`model.py` 按主机名硬编码关闭 JSON 模式、`discussion.py` 未启用 `ignore_extra_fields`；`test_real_mode_smoke.py` 是该路径目前唯一的自动化探针
