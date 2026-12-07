# M6 · 多 Agent 测试与端到端质量

对已集成的需求分析（M1）、平台 API、任务分解与编排、真实 HEFT 排期、任务文档与执行运行时做契约测试、边界测试、跨模块端到端门禁，并对真实 LLM 链路提供可选冒烟覆盖。

默认全部离线运行，不产生 API 费用。

## 使用

在仓库根执行：

```powershell
python -m pytest 06testing_project/tests -q      # 433 通过 + 4 默认跳过
python 06testing_project/run_all.py              # 全仓质量门禁 + 页面数字自检
```

依赖与主仓库相同（`pip install -r requirements.txt`），Python 3.11+。

真实模式冒烟需要显式开启并配好密钥：

```powershell
$env:SE_REAL_SMOKE = "1"; python -m pytest 06testing_project/tests/test_real_mode_smoke.py -q
```

## 测试套件

| 文件 | 用例 | 对象 | 钉住的契约 |
| --- | --- | --- | --- |
| `tests/test_state_machine_boundary.py` | 309 | `idea2req/state_machine.py` | 17 状态 × 17 转移全矩阵：24 条合法边、非法转移零副作用、FAILED/CANCELLED 特殊规则、自环禁止、状态三分完备、人工等待态出口、全状态可达 |
| `tests/test_platform_api_contract.py` | 64 | `platform_a.py` | 创建输入边界（含 20000 字上界）、404/409/500 映射、后台异常不泄露上游内容、人工节点 12 种非法提交零改动、审批版本精确匹配、reject-spec / reject-solution 退回重生成、失败恢复续跑、导出 ZIP 与 spec.json 逐字节一致 |
| `tests/test_m2_taskdoc.py` | 8 | `engine/agent_document.py` + 文档接口 | 文档逐任务覆盖、交接与时间窗、编辑保留与 stale 标记、重新生成替换人工文本、空内容与未知方案 400/404 |
| `tests/test_m3_assignment.py` | 12 | `agent_orchestrator`（经 `engine/orchestrator_bridge.py`） | 每任务恰好指派一次、Agent 属目录、时间窗合法、依赖完成早于后继开始、评分与排期一致、确定性、关键路径合法、指标结构（makespan / load_balance / agent_stats）、编排接口 200/404 |
| `tests/test_m4_execution.py` | 20 | `engine/execution_runtime.py` + `engine/task_executor.py` | 全任务到达终态、汇总与状态自洽、推进序尊重依赖、确定性、执行服务报错走「重试→人工」、失败后下游不完成、上游照常完成、`needs_human` 直通人工、验收项未过视为问题、retry/skip/abort 三种决策、停止会话、`normalize_result` 归一化契约 |
| `tests/test_e2e_pipeline.py` | 20 | 跨模块 | M1 冻结 SRS 原文作为分解输入；任务数区间、拓扑无环、阶段全覆盖、关键路径与统计一致；保存接口修复悬空引用、拒绝空节点；追溯覆盖率 100%；SRS→分解→真实编排→文档→执行运行时四层任务集一致，且关键路径在执行序中保序 |
| `tests/test_real_mode_smoke.py` | 4（默认跳过） | 真实 LLM 链路 | 结构化输出必须符合 Pydantic 契约（不靠文本兜底）、真实分解不退化为回显、编排报告覆盖全部任务且未降级 |

`tests/conftest.py` 只把 `01idea2req_project` 与仓库根加入 `sys.path`。

## 关于测试对象的选择

M2/M3/M4 的契约测试**直接对准产品真实实现**：任务文档用 `engine/agent_document.py`，分配与排期用 `agent_orchestrator`（经 `engine/orchestrator_bridge.py`），执行用 `engine/execution_runtime.py`。

仓库中另有 `02taskdoc_project`／`03assignment_project`／`04execution_project` 三个包，是这些模块尚未提交时的占位参考实现，产品代码不引用它们。本套件不再对其建立契约，以免测试通过却掩盖真实实现的覆盖缺口。

## 门禁自检

`run_all.py` 除依次运行三个套件外，还会把实际通过数与 `templates/testing.html` 中写死的数字逐一比对；不一致时明确报出，并指出页面是否同时标称「用例数为当前收集值」。页面数字属于平台层，长期看应改为运行时收集，本自检是过渡防线。

## 已发现的上游问题（未在本模块修改）

- `platform_a.py` 后台失败时把 `state.stage` 赋为字符串 `"FAILED"` 而非 `Stage.FAILED`，触发一条 Pydantic 序列化警告；StrEnum 使行为不受影响
- 保存方案接口对重复节点编号、自环、悬空引用采取静默修复而非报错，集成时应以返回体中的规范化 plan 为准
- 真实 LLM 模式下需求分析在讨论阶段会因 JSON 模式被硬编码关闭、以及模型回显输入字段而终止；本模块的 `test_real_mode_smoke.py` 是该路径目前唯一的自动化探针
