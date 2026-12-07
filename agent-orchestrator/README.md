# Agent Orchestrator —— 工业级 Agent 编排与任务分配模块

一个**独立、可移植、零框架依赖**的多 Agent 编排引擎。输入「任务分解结果 + Agent 能力目录」，输出可直接执行与可视化的**任务编排方案**：DAG 依赖、Agent 指派、阶段波次、资源时间线、完整 CPM 浮动、成本与风险分析。

设计目标是"拼积木"：本模块是一个自包含的文件夹，前置任务分解模块产出后直接接入即可运行，不要求宿主系统做任何改造。**全部新字段都带默认值，旧输入的行为完全不变（向后兼容）。**

---

## 一、能力总览

除基础的 HEFT 调度外，本模块覆盖工业级调度器的完整能力面：

| 能力 | 说明 | 实现 |
| --- | --- | --- |
| 异构 DAG 调度 | HEFT upward rank + 插入式时隙 + EFT 选优 | `ranks.py` `timeline.py` `scheduler.py` |
| Filter → Score 两阶段 | K8s 风格先过滤可行性、再多维打分 | `filters.py` `scoring.py` |
| 通信网络建模 | 显式链路矩阵 / 默认延迟，同 Agent 通信为 0 | `network.py` |
| 完整 CPM 网络分析 | 正推 ES/EF、逆推 LS/LF、总浮动 TF、自由浮动 FF | `ranks.py` |
| 多维资源约束 | 资源容量 + 并发槽，事件扫描峰值占用 | `timeline.py` `filters.py` |
| 时间窗与截止期 | 到达时间 release、硬/软截止期 deadline | `models.py` `scheduler.py` |
| 成本多目标 | 五维加权、Pareto 非支配前沿、权重权衡 | `multiobjective.py` |
| PERT 与蒙特卡洛 | 三点估算、Beta-PERT/三角采样、工期分布 | `uncertainty.py` |
| WBS 质量校验 | 100% 规则、互斥、单一责任人、粒度、可度量验收 | `wbs_quality.py` |
| 离散事件模拟 | 任务状态机、故障注入、重试退避、延期传播 | `execution.py` |
| 自包含可视化 | 单文件零依赖 HTML，9 个视图 | `visualization.py` |
| 标准打包 | PEP 517/518 `pyproject.toml`，pip 可安装、含命令行入口 | `pyproject.toml` |
| 持续集成 | GitHub Actions 多版本矩阵（3.9–3.13）+ 覆盖率 + 构建 | `.github/workflows/ci.yml` |
| 统一结构化日志 | 文本 / 单行 JSON 两种格式，标准库实现 | `logconfig.py` |
| 持久化仓储 | 抽象接口 + 内存 / 文件实现，原子写、防路径穿越 | `repository.py` |
| 标准库 HTTP 服务 | REST 风格 CRUD + 健康检查，零第三方依赖 | `server.py` |

### 关键工程决策：LLM 不直接做决定

LLM 只产出**偏好提示（hints）**：建议边、建议 Agent、并行组、风险。最终方案由**确定性引擎**校验、修复、HEFT 优化后产出，保证可执行、可复现、可解释、可降级。

---

## 二、架构与数据流

```
        ┌────────────────── OrchestrationService ──────────────────┐
        │ 1. LLM 智能层（可选）→ LLMHints（偏好，非决定）           │
        │ 2. reconciliation 对账修复（清洗脏边/非法 Agent/兜底）     │
        │ 3. DAG 构建 + 传递规约 + 环检测                            │
        │ 4. HEFT 确定性调度：rank → Filter → Score → 绑定           │
        │ 5. 阶段波次 + 并行组                                       │
        │ 6. 关键路径 + 完整 CPM 浮动分析 + 质量指标                 │
        └───────────────────────────┬───────────────────────────────┘
                                     ▼
                            OrchestrationPlan
              （可叠加：蒙特卡洛 / WBS 质量 / 模拟执行 / 多目标）
                                     │
                          visualization / to_legacy
                                     ▼
                 单文件 HTML 报告 或 宿主同构 dict
```

### 目录结构

```
agent-orchestrator/
├── agent_orchestrator/            # 生产代码（纯标准库）
│   ├── __init__.py                # 公共 API
│   ├── service.py                 # 编排门面（两种模式 / 全流程）
│   ├── models.py                  # 领域模型（枚举 + dataclass，JSON 往返）
│   ├── ports.py                   # LLMPort 端口 + 配置 + 权重
│   ├── dag.py                     # DAG 引擎（环检测/拓扑/分层/规约）
│   ├── skills.py                  # 技能目录、推断与匹配
│   ├── ranks.py                   # HEFT rank、CPM 关键路径与浮动分析
│   ├── timeline.py                # 资源感知时间线（插入式时隙/峰值扫描）
│   ├── filters.py                 # Filter 可行性过滤链（含资源/技能/fail-open）
│   ├── scoring.py                 # Score 五维打分、DAT、EFT、成本
│   ├── scheduler.py               # HEFT 调度主循环 + 策略对照
│   ├── stages.py                  # 阶段波次与并行组
│   ├── metrics.py                 # 指标（利用率/均衡/并行/截止期/成本/健康度）
│   ├── network.py                 # 通信网络模型（链路矩阵/默认延迟）
│   ├── multiobjective.py          # 工期-成本 Pareto 多目标
│   ├── uncertainty.py             # PERT 三点估算与蒙特卡洛
│   ├── wbs_quality.py             # WBS 质量校验
│   ├── execution.py               # 离散事件模拟执行器
│   ├── reconciliation.py          # 输入对账、修复与兜底
│   ├── adapters.py                # 通用宿主对接适配器
│   ├── upstream.py                # 模块2 TaskPlan 上游对接（解析/转换/覆盖校验）
│   ├── visualization.py           # 自包含 HTML 报告生成器
│   ├── logconfig.py               # 统一日志配置（文本/JSON）
│   ├── repository.py              # 持久化仓储（抽象 + 内存/文件）
│   ├── server.py                  # 标准库 HTTP 服务（REST CRUD）
│   ├── exceptions.py              # 领域异常
│   └── llm/                       # LLM 智能层（planner/prompts/jsonio）
├── tests/                         # 191 个单元/集成测试
├── examples/
│   ├── sample_decomposition.json  # 含三点估算/资源/截止期的示例
│   ├── run_demo.py                # 离线演示（两种模式）
│   ├── build_report.py            # 一键生成并打开完整可视化报告
│   ├── data/TaskPlan.json         # 模块2 真实 TaskPlan 示例数据
│   ├── run_taskplan_demo.py       # 模块2 对接端到端演示
│   └── orchestration_report.html  # 生成的报告（单文件可离线打开）
├── pyproject.toml                 # 标准打包配置（PEP 517/518）
├── .github/workflows/ci.yml       # GitHub Actions 持续集成
├── .gitignore
├── requirements.txt               # 运行时零强制依赖
└── README.md
```

---

## 三、算法原理（完整链路）

### 1. DAG 清洗与校验

拒绝自环、重复边、悬空边，做 DFS 环检测，发现环抛出 `CyclicDependencyError` 并附带环路径。`transitive_reduction` 在不改变可达性的前提下删除冗余传递边。

### 2. 通信网络与数据到达时间（DAT）

每个任务在某 Agent 上的就绪时间由**数据到达时间**决定：

\[
DAT(t_i, a) = \max_{t_p \in pred(t_i)}\big(finish(t_p) + latency(agent_p, a)\big)
\]

同 Agent 通信 `latency=0`，异 Agent 取链路矩阵或默认延迟，再与 `release_time` 取 max。这使通信延迟真正进入 EFT，而非只进 rank。

### 3. HEFT upward rank

\[
rank_u(t) = \bar{w}(t) + \max_{s \in succ(t)}\big(\bar{c}(t,s) + rank_u(s)\big)
\]

\(\bar{w}\) 为平均执行成本，\(\bar{c}\) 为平均通信成本。rank 越大越优先，并融合 P0/P1/P2 业务优先级。

### 4. Filter（可行性过滤）

可组合谓词：启用状态 → 容量（并发槽）→ **多维资源容量** → 技能准入。显式 `required_skills` 是硬约束；全部不达标时 fail-open 放宽到匹配度最高者并告警。

### 5. Score（五维打分）

对可行 Agent 计算插入式时隙下的 EST/EFT，五个维度归一化加权：

| 维度 | 含义 | 默认权重 |
| --- | --- | --- |
| EFT | 最早完成时间（主导项） | 0.55 |
| Skill | 技能匹配度 | 0.20 |
| Locality | 前驱同 Agent / 先验 / 模块内聚 | 0.15 |
| Balance | 负载均衡 | 0.10 |
| Cost | 执行成本（时长 × 成本权重） | 0.00 |

`honor_suggestion=True`（默认）时，先验 Agent 的 EFT 若在 `suggestion_tolerance` 内则沿用；多目标探索时设为 False，由权重完全主导。

### 6. 完整 CPM 浮动分析

- 正推：\(ES = \max(前驱 EF)\)，\(EF = ES + duration\)；
- 逆推：收口活动 \(LF = 工期\)，其余 \(LF = \min(后继 LS)\)，\(LS = LF - duration\)；
- 总浮动 \(TF = LS - ES\)，自由浮动 \(FF = \min(后继 ES) - EF\)；\(TF \approx 0\) 即关键活动。

### 7. PERT 与蒙特卡洛

PERT 期望 \((a+4m+b)/6\)、方差 \(((b-a)/6)^2\)。蒙特卡洛从 Beta-PERT（默认）或三角分布反复采样、正推 DAG，输出均值/标准差、P50/P80/P90/P95 与给定截止期的按期概率，支持 seed 复现。

### 8. WBS 质量与离散事件模拟

`validate_wbs` 按 PMI 实践标准检查 100% 规则、互斥、单一责任人、粒度（默认 1–10 人天）、字段完整与可度量验收，输出分级问题与合规分。`simulate_execution` 驱动任务状态机（READY→RUNNING→DONE/FAILED），支持故障注入与重试退避，沿 DAG 传播延期，检验计划鲁棒性。

---

## 四、快速开始

**环境要求**：Python ≥ 3.9，运行时无需安装第三方包。

```powershell
cd agent-orchestrator
python examples/run_demo.py        # 离线演示两种模式
python examples/build_report.py    # 生成并打开完整可视化报告
```

### 安装为标准 Python 包

支持 PEP 517 标准安装，安装后得到 `agent-orchestrator` 命令行入口：

```powershell
python -m pip install .                  # 仅安装运行时（零第三方依赖）
python -m pip install -e ".[dev]"        # 开发模式，含 pytest/ruff/mypy/coverage
```

### 启动 HTTP 服务

```powershell
# 文件仓储：计划持久化到 data/plans/ 目录
python -m agent_orchestrator.server --host 127.0.0.1 --port 8000 --data-dir data/plans

# 或内存仓储（进程退出即清空，适合演示）
python -m agent_orchestrator.server --in-memory
```

服务接口（均返回 JSON）：

| 方法与路径 | 作用 |
| --- | --- |
| `GET /health` | 健康检查，返回状态与版本 |
| `GET /plans` | 列出全部计划 ID |
| `POST /plans` | 体为 `{"plan_id": "...", "plan": {...}}` |
| `GET /plans/{plan_id}` | 读取单个计划 |
| `PUT /plans/{plan_id}` | 体为完整 plan dict，创建或覆盖 |
| `DELETE /plans/{plan_id}` | 删除计划 |

也可在代码中嵌入：用 `FilePlanRepository` / `InMemoryPlanRepository` 配合 `create_server(host, port, repo)` 得到标准库 `ThreadingHTTPServer`。

### 统一日志

默认不输出任何日志，需显式开启；可在人类可读文本与单行 JSON（便于接入 ELK / Loki）之间切换：

```python
from agent_orchestrator import configure_logging

configure_logging(level="INFO")                 # 文本格式，输出到 stderr
configure_logging(level="DEBUG", json_output=True)  # 单行 JSON
```

报告为单文件、零依赖、可离线 HTML，包含 **9 个视图**：编排流程图、执行甘特图、阶段波次、浮动分析、质量指标，以及按需出现的风险分析、WBS 质量、模拟执行、成本权衡。

**面向新手的易用性设计（目标：任何人都能快速上手）**：① 顶部有可关闭的**新手引导卡片**，用 4 步说明阅读顺序，关闭后记住选择；② 紧随其后的**「项目概览」**用大白话卡片展示工期、任务数、关键任务数、平均并行度，并给出「计划可执行 + 两点提醒」的整体结论；③ 运行模式、算法等技术参数收进**默认折叠区**，不干扰普通用户；④ 每个视图都有一条**「怎么看」说明条**，专业术语全部配中文全称与解释；⑤ 右下角常驻**「使用帮助」按钮**，点开是分三组的通俗名词解释（含 ES/EF、TF/FF、CV 等），支持 Esc 关闭。

其中编排流程图采用**竖式（自上而下）布局**：任务按阶段纵向排列、同阶段横向展开。前后关系通过三层柔和表达，无需生硬箭头：① 节点右上角带**层级徽章**（L1、L2…），纵向位置即执行先后；② 每条连线在目标节点边缘有一个**终点圆点**（普通依赖灰点、关键路径橙点），静态即可看出每条线的流向；③ 工具栏提供**「流向动画」开关**，开启后连线呈虚线、沿路径向目标节点流动，运动方向即执行方向，最为直观。连线为柔和的平滑贝塞尔曲线（垂直对齐时走直线），在节点处垂直出入、自然散开，普通依赖淡入背景、关键路径橙色强调。**每个任务节点都可直接拖拽**，连线与圆点实时跟随；**悬停任一节点时仅高亮其直接相连的边（含圆点）与上下游节点、其余淡出**，便于聚焦单个任务的依赖关系；并提供「重置布局」按钮一键还原。

也可在代码中直接调用：

```python
from agent_orchestrator import render_plan_html

html = render_plan_html(
    plan, tasks, agents,
    quality_report=quality,
    risk_simulation=risk,
    execution_report=execution,
    tradeoffs=points,
)
```

### 最小可运行示例

```python
from agent_orchestrator import (
    OrchestrationService,
    tasks_from_decomposition,
    agents_from_catalog,
)

decomposition = {"tasks": [
    {"id": "T01", "name": "接口设计", "effort": 4, "agent": "backend",
     "optimistic": 3, "pessimistic": 6, "resources": {"cpu": 2}},
]}
catalog = {"backend": {"name": "后端工程师",
                       "resource_capacity": {"cpu": 4}, "cost_weight": 1.2}}

tasks = tasks_from_decomposition(decomposition)
agents = agents_from_catalog(catalog)
plan = OrchestrationService().orchestrate("实现协作平台", tasks, agents)
print(plan.metrics["makespan"])
```

### 对接模块2（TaskPlan）

整体链路为 **模块1 需求规格（SRS）→ 模块2 任务分解（三级 WBS）→ 模块3 Agent 编排**。模块3 不直接对接模块1，也不重新建立「需求 → 任务」映射，而是消费模块2 产出的 **TaskPlan**：

- 三级结构：交付模块（`module_id`）→ 工作包（`work_package_id`）→ 可执行任务（`task_id`）；
- 单位换算：模块2 的 `estimated_effort` 单位是**人时**，模块3 内部统一为**人天**，默认按每天 8 人时换算（`UpstreamConfig.hours_per_person_day` 可配），原始人时同时留存；
- 角色映射：模块2 的中文 `owner_role`（如「后端开发」）映射到与技能表一致的角色 key（`backend`），覆盖全部 12 个角色；
- 追溯透传：`requirement_ids`、`acceptance_ids` 随任务承接，编排后可回链；其余来源信息无损保留。

一条调用即可端到端编排（Agent 缺省时按 TaskPlan 角色自动生成标准画像）：

```python
import json
from agent_orchestrator import orchestrate_taskplan

taskplan = json.load(open("examples/data/TaskPlan.json", encoding="utf-8"))
plan = orchestrate_taskplan(taskplan)

coverage = plan.meta["orchestration_coverage"]
print(coverage["passed"], plan.critical_path)
```

需要在各环节嵌入自定义逻辑时，使用分步 API：`parse_taskplan` → `tasks_from_taskplan` → `agents_from_taskplan`（或传入自定义 Agent 目录）→ `OrchestrationService.orchestrate` → `verify_orchestration_coverage`。完整可运行示例见 `examples/run_taskplan_demo.py`。

**职责边界**：需求覆盖率（每个 FR/NFR 都有任务承接）以模块2 的 `validation_result` 为准；模块3 的 `OrchestrationCoverage` 只校验「每个上游任务都被分配、追溯链不断」的编排覆盖。

---

## 五、输入与输出 Schema

### TaskSpec 新增字段（均有默认值）

| 字段 | 含义 | 默认 |
| --- | --- | --- |
| `release_time` | 最早可开始（到达）时间 | 0.0 |
| `deadline` | 截止期（硬/软由 `enforce_deadline` 决定） | None |
| `resources` | 多维资源需求 dict | {} |
| `optimistic` / `pessimistic` | PERT 乐观 / 悲观时长（effort 为最可能值） | None |
| `module_id` / `work_package_id` | 模块2 上游交付模块 / 工作包编号 | "" |
| `requirement_ids` / `acceptance_ids` | 承接的来源需求 / 验收用例编号 | [] |
| `upstream_status` | 模块2 任务状态（todo/in_progress/done/blocked） | "" |

### AgentProfile 新增字段

| 字段 | 含义 | 默认 |
| --- | --- | --- |
| `resource_capacity` | 多维资源总量 dict | {} |
| `cost_weight` | 单位工时成本权重 | 1.0 |

未识别字段自动收入 `extra`，多次 JSON 往返不丢失、不嵌套。依赖解析优先级：显式 `depends_on` > LLM 建议边 > 模块兜底。

### 输出（OrchestrationPlan.to_dict / from_dict）

在原有 assignments / stages / timeline / metrics / critical_path 基础上，新增 `float_analysis`（每任务 ES/EF/LS/LF/TF/FF/is_critical）；`metrics` 新增 `deadlines`（逾期明细）与 `cost`（total/by_agent）块。

输出 dict 顶部带 `schema_version`（当前为 1）。所有嵌套对象（`ScoreBreakdown` / `TaskAssignment` / `ScheduleEntry` / `Stage` / `ParallelGroup` / `DependencyEdge`）均提供 `from_dict`，可用 `OrchestrationPlan.from_dict(data)` 完整重建，保证 `to_dict → from_dict → to_dict` 往返一致；缺失版本号的历史数据按版本 1 加载。未来结构演进时通过 `register_plan_migration` 注册逐级迁移函数，旧产物可自动升级。

---

## 六、配置项（OrchestrationConfig）

```python
OrchestrationConfig(
    weights=WeightProfile(eft=.55, skill=.20, locality=.15, balance=.10, cost=0),
    min_skill_score=.35,
    communication_cost=.5,
    network=None,              # 显式 NetworkModel；None 时用 communication_cost 兜底
    suggestion_tolerance=.15,
    honor_suggestion=True,     # False 时纯按总分选择（多目标探索）
    fail_open=True,
    enforce_deadline=False,    # True 硬截止期 / False 软告警
    reduce_edges=True,
    stage_name_prefix="阶段",
)
```

权重无需凑成 1，内部自动归一化。

---

## 七、质量指标含义

| 指标 | 含义 |
| --- | --- |
| `makespan` | 整体完工时间，越小越好 |
| `critical_path_length` | 关键路径长度，理论工期下界 |
| `utilization` | 各 Agent 忙碌占比（mean/min/max/spread） |
| `load_balance.cv` / `.gini` | 变异系数 / 基尼系数，越小越均衡 |
| `parallelism` | 平均并行度与并行任务占比 |
| `deadlines` | 逾期任务数与明细 |
| `cost` | 总成本与按 Agent 成本 |
| `health_score` | 综合健康度 |

---

## 八、测试

```powershell
python -m unittest discover -s tests -v
```

当前共 **191 个测试**，覆盖 DAG 引擎、网络与 DAT、CPM 浮动、多维资源、截止期、五维评分与成本、Pareto、PERT/蒙特卡洛、WBS 质量、模拟执行、LLM 容错、适配器同构、可视化生成、模块2 TaskPlan 对接（契约校验/单位换算/角色映射/覆盖校验/无损往返）、序列化往返与 schema 版本、结构化日志、持久化仓储（内存/文件/路径穿越防护）、HTTP 服务（真实端口 CRUD）与端到端集成。

CI 在 Python 3.9–3.13 五个版本上运行，步骤含可编辑安装、ruff、mypy、带覆盖率的单元测试与分发包构建；其中 ruff / mypy 当前为非阻断步骤，待代码风格与类型标注清理后可转为硬门禁。

---

## 九、标准溯源

**编排算法**

- HEFT 论文（IEEE TPDS）：https://www.computer.org/csdl/journal/td/2002/03/l0260/13rRUwghd8H
- HEFT 免费 PDF：http://dcg.ethz.ch/lectures/fs14/seminar/paper/Jochen/4.pdf
- Kubernetes 调度框架：https://kubernetes.io/docs/concepts/scheduling-eviction/scheduling-framework/
- Airflow DAG：https://airflow.apache.org/docs/apache-airflow/stable/core-concepts/dags.html
- Temporal：https://docs.temporal.io/temporal
- 六边形架构：https://alistair.cockburn.us/hexagonal-architecture
- CPM（MIT）：https://ocw.mit.edu/courses/esd-36-system-project-management-fall-2012/50d2b3499047b71baaa511aa809f6712_MITESD_36F12_Lec02.pdf

**WBS 实践标准**

- PMI WBS 实践标准：https://www.pmi.org/learning/library/practice-standard-work-breakdown-structures-8063
- PMI Blog（WBS 检验）：https://www.pmi.org/blog/work-breakdown-structure
- PMI 制定与细化 WBS：https://www.pmi.org/learning/library/developing-elaborating-work-breakdown-structures-7241
- Mosaic WBS 白皮书（字典字段）：https://mail.mosaicprojects.com.au/WhitePapers/WP1011_WBS.pdf
- NASA WBS 实例：https://ntrs.nasa.gov/api/citations/19950007222/downloads/19950007222.pdf?attachment=true
- NOAA WBS Handbook：https://www.nesdis.noaa.gov/s3/2021-08/NESDIS-HBK-1221-2.pdf

---

## 十、可移植性说明

- **零运行时依赖**：生产代码仅用标准库，既可直接拷贝 `agent_orchestrator/` 嵌入任意 Python 项目，也可通过 `pip install .` 标准安装；
- **零宿主改造**：适配器在边界转换宿主 dict、Agent 目录与 LLM 客户端，核心只认领域模型；
- **向后兼容**：新字段全有默认值，旧输入行为不变；输出带 schema 版本与迁移机制，旧产物可持续加载；
- **可独立部署**：内置标准库 HTTP 服务与文件仓储，无需 Web 框架即可作为独立编排服务运行；
- **边界清晰**：任务分解 → 编排 → 执行/可视化的拼装链路一一对应。
