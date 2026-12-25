# SE Workflow Studio · V5

> 从想法到设计规格，见 [六阶段操作与 v2 交接](docs/guides/m1-phase5.md) 和 [M1 公开数据集评测报告](docs/guides/m1-benchmark.md)。

> 新手先看：[任务执行流程说明.md](docs/guides/任务执行流程说明.md) —— 一页看懂 Agent 任务执行流程和所有生成文件的位置。
> 想了解目录分层和各层职责：[结构总览](docs/architecture/overview.md)。
> 贡献方式与提交信息规范：[CONTRIBUTING.md](CONTRIBUTING.md)。
> 前端主要页面已迁移到 React + Material UI：工作台首页 `/`、需求与设计页 `/requirements`、任务与编排页 `/tools/planner`、任务生成页 `/tools/decomposition`、设置页 `/settings`、测试与质量页 `/testing` 和结果页 `/result/<plan_id>`；结果页工作流程图使用 React Flow。旧结果页 islands 和旧任务计划控制台已移除，旧 Jinja 仅保留错误页/提示页；新前端工程在 `frontend/src/`，开发说明见 [frontend/README.md](frontend/README.md)。
> 想直接打开并测试内置的每日待办案例：[打开与测试说明.md](examples/daily-todo/打开与测试说明.md)，应用本体在 `examples/daily-todo/`。
> 正常任务执行通过最终交付验收后，交付物会自动保存到 [deliverables/](deliverables/README.md)。

## 工作台与页面主题

错误提示页继续使用 Studio 紫色基础模板；主要 React 页面使用 Material UI 的蓝/青主题。首页 `/` 提供阶段说明、演示案例和需求记录，`/requirements` 用于分析和审批需求，`/tools/planner` 和 `/tools/decomposition` 用于提交模块 1 已审批设计规格或标准 SDD 文档进入 M5 V2 工作流，`/settings` 用于配置，`/testing` 用于查看质量门禁。结果页 `/result/<plan_id>` 展示 M5 V2 任务工作台；历史 32 位 `plan_id` 结果页已下线。

启动：在项目根目录运行 `python -m pip install -r requirements.txt`，再运行 `python app.py`。

需求工作页连接 `backend/features/design_spec/engine`，新运行依次完成**想法、讨论、建设方案、评审、需求规格、设计规格**。阶段产物支持历史版本、原文和决策追踪、人工审批、局部返工及 Markdown／JSON 导出。Mock 可填入课程案例，也可按「名称、目标、用户、范围、验收」分行填写自定义输入。真实模型连接读取根目录 `.env` 的 `LLM_*`，独立需求模块也识别 `MODEL_*`。

需求记录保存于 `data/idea2req_platform/workflows.sqlite3`，页面每 3 秒同步状态。单服务进程运行时，工作线程在人工门暂停，重启后可根据已保存快照继续当前节点。旧记录依照创建时的流程配置运行。

设计获批后可在 `/tools/planner` 或 `/tools/decomposition` 进入 M5 V2 正式工作流，由模型生成任务图、经人工确认后按工作日历和资源约束排期并生成任务分解与编排文档。输入标准为模块 1 输出的 SDD 设计规格 Markdown（`design-v001.md` 格式）。旧 V1 同步生成、离线 Mock 预览和旧 32 位结果页已下线。 [六阶段使用说明](backend/features/design_spec/engine/WORKFLOW.md)

已迁移 React 页面的主题由 `frontend/src/theme.ts` 与 Material UI 提供；错误页/提示页仍使用 `frontend/templates/app/base.html`、`message.html` 与 `frontend/static/css/`。需求与设计的人工操作由 `frontend/src/pages/RequirementsPage.tsx` 根据 `backend/features/design_spec/api.py` 返回的合法动作展示。

验证命令见「测试与质量」。集成测试使用 Mock 和本地假模型服务。

## 从 GitHub 下载后怎么跑

只需要一个根目录 `.env`，不需要分别配置需求模块、任务分解后端或编排模块。

```powershell
# 1. 安装依赖
python -m pip install -r requirements.txt

# 2. 复制配置
copy .env.example .env

# 3. 只改这一行：填自己的 API Key
# LLM_API_KEY=你的Key

# 4. 启动
python app.py
```

默认按 DeepSeek 配置（`LLM_BASE_URL=https://api.deepseek.com/v1`、`LLM_MODEL=deepseek-chat`）。如果使用其他服务商，再改这两项即可。

需求分析（模块 1）和旧版 `/analyze` 的 LLM 编排会复用根目录 `.env` 的 `LLM_API_KEY`；M5 任务分解与编排通过模型路由调用独立配置的模型 Provider。

## 任务分解与编排（M5 V2）

- 模块位置：`backend/features/task_planning/engine/`（底层 `spec2plan/` + 应用层 `taskplan_service/`）。M5 V2 工作流接口 `/api/v1/task-plans/workflows` 是任务分解与编排的唯一正式入口，V1 同步生成接口、旧任务计划控制台和旧结果页已下线。
- 输入：模块 1 已审批需求/设计交接及标准 SDD 设计规格 Markdown（`# 软件设计规格 SDD-###`、`### DES-###`、`**关联需求**`、`**验收**`，以 `design-v001.md` 为唯一输入标准）。不再接受其他格式、目录导入或任意自定义 Markdown。
- 流程：模型生成任务图 → 结构、DAG、引用、估算与独立审查 → 人工确认任务图 → 按工作日历与资源排期 → 生成 `tasks.md`、`orchestration.md` 和 `TaskPlan.json` → 人工审批发布。详细流程见 [M5 README](backend/features/task_planning/engine/README.md)。
- 入口：`/tools/planner` 和 `/tools/decomposition` 均提交至 `/api/v1/task-plans/workflows`；生成后进入 `/result/<plan_id>` 的 M5 V2 任务工作台，继续确认、编辑修订、查看审查/质量门禁、下载文档与审批发布。
- 兼容边界：历史提交中已有的 32 位 `plan_id` 结果页已下线，访问时显示下线提示；`backend/shared/engine/spec2plan_runtime.py` 等共享渲染与排期能力仍供平台旧数据兼容和测试使用。 [Idea2Req 工作流程](backend/features/design_spec/engine/WORKFLOW.md)

![任务生成页](docs/images/task-decomposition.png)

![结果页任务分解 Tab](docs/images/task-decomposition-result.png)

## 测试与质量

- M6 通用契约与集成测试位于 `tests/quality_gate/`，直接覆盖产品实现 `backend/shared/engine/agent_document.py`、`agent_orchestrator` 和 `backend/features/task_execution/engine/execution_runtime.py`。
- 已纳入 M2/M3/M4 参考实现：`reference/m2_m4/taskdoc/`、`reference/m2_m4/assign/`、`reference/m2_m4/executor/`，供 M6 契约测试使用，后续可替换为真实实现。
- 平台测试：`python -m pytest tests/platform tests/vendor -q`；M1/M5 测试在各自 `backend/features/.../engine/tests/`；完整门禁：`python tests/quality_gate/run_all.py`。最近验证结果见 [测试说明](tests/quality_gate/README.md)。
- 类型检查：`npx pyright` 检查项目代码；检查范围、纳入/排除目录与第三方例外见 [Pyright/Pylance 类型检查范围](docs/architecture/pyright.md)。
- 最简单用法：双击根目录 `run_tests.bat`，看到 `门禁结果：全部通过` 即成功。
- 或执行 `python tests/quality_gate/run_all.py`。
- 完整操作步骤见 [操作流程.md](docs/guides/操作流程.md)；任务执行流程与文件位置见 [任务执行流程说明.md](docs/guides/任务执行流程说明.md)；测试页面：`http://127.0.0.1:5000/testing`。
- 新前端测试：在 `frontend/` 目录运行 `npm test`、`npm run test:e2e`；工作台首页、需求与设计页、任务与编排页、任务生成页、设置页、测试与质量页和 M5 V2 结果页已迁移；错误页/提示页仍使用旧模板。

![测试与质量](docs/images/testing.png)

## 统一 API（给其他人接入）

所有能力统一到：

```text
http://127.0.0.1:5000/api/v1
```

- `GET /api/v1`：接口目录
- `GET /api/v1/openapi.json`：OpenAPI 文档
- `GET /api/v1/docs`：在线接口列表
- 设置 `API_ACCESS_KEY` 后，请求需带 `X-API-Key: 你的Key`；未设置时本机可匿名访问。
  鉴权面覆盖 `/api/v1`、旧 backend 兼容入口与 Web 数据接口 `/api/plan/*`：
  非本机请求一律要求 Key；网页控制台在收到 401 时会提示输入一次 Key 并保存在
  浏览器 localStorage，后续同源请求自动携带。
- 反向代理部署必须显式设置 `TASKPLAN_TRUST_PROXY=1`（可选
  `TASKPLAN_TRUSTED_PROXIES` 限定代理地址）才会解析 `X-Forwarded-For`/`X-Real-IP`；
  未声明信任时转发头一律按非本机处理，防止伪造本机免鉴权。
- 所有 JSON 响应统一为：

```json
{"ok": true, "data": {}, "request_id": "..."}
```

失败时为：

```json
{"ok": false, "error": "错误说明", "data": {}, "request_id": "..."}
```

示例：

```bash
curl -X POST http://127.0.0.1:5000/api/v1/plans/analyze \
  -H "X-API-Key: 你的Key" \
  -H "Content-Type: application/json" \
  -d '{"requirement":"我要做一个小红书","mock":true}'
```

任务分解与编排统一走 M5 V2 工作流入口：

```text
GET  /api/v1/task-plans/health
GET  /api/v1/task-plans
GET  /api/v1/task-plans/schema
GET  /api/v1/task-plans/workflows/contract
POST /api/v1/task-plans/workflows
GET  /api/v1/task-plans/workflows/<id>
POST /api/v1/task-plans/workflows/<id>
GET  /api/v1/task-plans/workflows/<id>/bundle
```

旧 `/api/v1/task-plans/from-spec|from-handoff|generate|import|freeze|resequence` 和旧 `/api/task-plans/*` 兼容别名已下线；旧路径返回 404/405。新接入请统一使用 `/api/v1`。

## Agent 编排、编排文档与任务执行

- 外部包已复制到 `vendor/agent_orchestrator/`，纯标准库、无第三方运行时依赖；来源与 MIT 许可见 `vendor/agent_orchestrator/UPSTREAM.md`。
- M5 V2 是任务分解与编排的唯一正式入口；首页 `/analyze` 的早期 LLM 流程仅作为历史兼容保留。旧 V1 Spec2Plan 生成/任意导入/重排/审批写口和旧结果页资源已移除。
- **编排结果直接呈现在工作流程图上**：节点位置、依赖连线、阶段分层、Agent 指派、关键路径就是编排结果，节点仍然可点击编辑；「Agent 排期」Tab 复用同一份快照，不再二次重算。
- **编排文档**：编排完成后自动生成「Agent 编排任务文档」，按子 Agent 汇总任务、依赖、计划时间、验收标准、下游交接；文档以 Markdown 形式可编辑、保存、重新生成和导出。
- **任务执行**：按 DAG 顺序执行，当前节点高亮、完成后标绿；执行结果默认隐藏在节点详情/执行卡片中，展开可看；冲突先自动调整，最多连续 3 次，仍失败则弹出人工干预，提供问题、详细说明、可选方案与人工决定。M5 工作台页面支持三种方式：默认模拟执行；配置好编码模型后可直接点击「真实 Agent 执行」（内置代码 Agent，无需启动外部服务）；配置 `EXECUTION_BACKEND=http` 并启动外部服务后还可点击「真实 HTTP 执行」。M5 真实执行（内置 Agent / HTTP）单任务首次未通过即进入人工确认。
- **执行门禁分两种模式**：模拟执行只检查任务与依赖结构（节点唯一、无环、结构校验未失败），conditional 计划也可以演示推进；真实执行（内置 Agent / HTTP）必须 `validation_result.execution_ready=true`（零验收、审计/发布 blocked 会被 409 拒绝），可先通过结果页或 `/api/plan/<id>/approval` 记录 reviewer/scope 人工放行。`passed=false` 的计划在两种模式下都不允许执行。
- 相关代码：`backend/features/task_planning/engine/taskplan_service/graph_workflow.py`、`graph_api.py`、`frontend/src/pages/m5/`、`frontend/src/pages/result/M5WorkbenchPage.tsx`、`frontend/src/pages/result/ResultPage.tsx`；旧结果页 islands 已移除，共享桥接/执行代码保留用于平台旧数据兼容测试。
- 旧结果页 API：旧 `/api/plan/<plan_id>/task-decomposition` 与旧任务计划生成/导入/重排/审批路由已移除；保留的 `/api/plan/<plan_id>/*` 执行、文档、报告接口仅服务历史平台数据和测试兼容，不属于新的 M5 V2 入口。

![Agent 编排文档](docs/images/document.png)

![Agent 排期甘特](docs/images/schedule.png)

![独立 Agent 排期报告](docs/images/schedule-report.png)

![任务执行面板](docs/images/execution.png)

![人工干预](docs/images/human-intervention.png)

### 接真实 HTTP Agent 执行服务

默认 `EXECUTION_BACKEND=simulated`，不访问外部服务。配置 `.env` 后重启：

```env
EXECUTION_BACKEND=http
EXECUTION_ENDPOINT=http://127.0.0.1:9100/api/execute
EXECUTION_API_KEY=你的执行服务密钥
EXECUTION_TIMEOUT=300
```

每个任务会收到如下请求：

```json
{
  "run_id": "exec_xxx",
  "plan_id": "a1b2c3",
  "requirement": "我要做一个小红书",
  "task": {
    "id": "T01",
    "name": "需求澄清",
    "description": "...",
    "acceptance": "...",
    "agent": "pm",
    "agent_name": "PM Agent"
  },
  "context": {
    "upstream_results": {
      "T00": {"summary": "...", "output": "...", "checks": []}
    },
    "m5": {
      "task_inputs": ["..."],
      "deliverables": ["..."],
      "requirements": {"FR-001": {"...": "..."}},
      "handoffs": [{"source_task_id": "T00"}]
    }
  }
}
```

> `context.m5` 仅在 M5 发布任务执行时附带，包含任务输入、交付物、验收标准、需求/验收/设计编号、来源引文和前置交接；普通 Studio 任务不含该字段，旧执行服务可忽略此扩展字段。

执行服务应返回：

```json
{
  "summary": "执行完成",
  "output": "实际产出说明",
  "artifacts": ["outputs/T01.md"],
  "checks": [
    {"item": "验收标准 1", "passed": true},
    {"item": "验收标准 2", "passed": false, "error": "..."}
  ],
  "error": null,
  "needs_human": false,
  "duration_ms": 1234
}
```

主项目的处理规则：

- `checks` 有失败、`error` 非空或 `needs_human=true` → 计入冲突，自动重试最多 3 次；
- 3 次仍失败 → 进入现有人工干预（问题、方案、人工决定）；
- 执行服务超时/HTTP 错误 → 同样走自调整与人工干预；
- M5 发布任务在真实执行（HTTP / 内置 Agent）下默认不自动重放任务，单任务首次失败即进入人工确认；模拟执行沿用最多 3 次自调整。
- 内置 Agent 模式失败时，人工确认弹窗会同时显示具体失败原因（如模型错误、验收未通过项），重试时会把人工补充说明和上一次验收检查结果反馈给下一轮执行。
- `output`、`artifacts`、`checks` 会显示在节点详情和右侧执行卡片中。

相关代码：[backend/features/task_execution/engine/task_executor.py](backend/features/task_execution/engine/task_executor.py)、[backend/features/task_execution/engine/execution_runtime.py](backend/features/task_execution/engine/execution_runtime.py)、[backend/features/task_execution/api.py](backend/features/task_execution/api.py)、[backend/shared/config/settings.py](backend/shared/config/settings.py)、[.env.example](.env.example)。

### 内置代码 Agent 真实执行

除了 `simulated` 和 `http`，标准任务执行通道可以设置 `EXECUTION_BACKEND=agent`，让平台自己的子 Agent 真实写代码；M5 工作流工作台无需设置 `EXECUTION_BACKEND=agent`，只要配置了可用的编码模型（`LLM_API_KEY` 或 `CODING_LLM_API_KEY`），任务执行页就会出现「真实 Agent 执行」按钮：

```env
EXECUTION_BACKEND=agent
# 默认复用 LLM_API_KEY / LLM_BASE_URL / LLM_MODEL；需要单独的编码模型时再填：
# CODING_LLM_API_KEY=
# CODING_LLM_BASE_URL=
# CODING_LLM_MODEL=
AGENT_MAX_TURNS=80
AGENT_MAX_RETRIES=2
AGENT_MAX_TOKENS=16384
AGENT_COMMAND_TIMEOUT=120
AGENT_MAX_COMMANDS=80
AGENT_ALLOW_INSTALL=false
AGENT_TOOL_PROTOCOL=auto
```

- 每个任务节点使用独立的编码子 Agent 会话，在共享工作区中读取文件、写代码、执行命令和测试；按 DAG 顺序推进。
- 每次运行使用 `workspaces/<plan_id>/<run_id>/` 独立工作区；任务验收通过后写入 git checkpoint，不修改平台自身源码。
- 每个任务执行完成后由**独立验收 Agent**核验：必须实际读取/运行工作区内容、逐条覆盖验收标准并给出证据；未通过会自动返工，默认最多 2 次，之后进入人工干预。
- 全部任务通过后还会执行一次整体交付验收，检查交付文件完整性、启动说明、可运行验证和核心范围；未通过不会被标记为完成。
- 执行页面通过后台线程实时更新任务状态、工具调用、命令输出、验收证据、文件列表与产物下载；不需要手动调用 `step`。
- 仅操作工作区内的相对路径，拦截危险/联网安装命令，设置命令超时与输出截断，并在子进程环境中移除模型和执行相关的密钥。它**不是容器级安全沙箱**，不要用它执行不可信代码。
- 工具调用优先使用 OpenAI 兼容的 native tool calling；模型不支持时自动切换 JSON 工具协议。
- 相关代码：`backend/features/task_execution/engine/agent_execution.py`、`backend/features/task_execution/engine/coding_agent.py`、`backend/features/task_execution/engine/agent_workspace.py`、`backend/shared/engine/llm_client.py`。
- 产物接口：`GET /api/plan/<plan_id>/execution/workspace`、`GET /api/plan/<plan_id>/execution/file?path=...`、`GET /api/plan/<plan_id>/execution/workspace.zip`。

> 当前 `/execution/step` 是同步调用：执行服务耗时会占用该次 HTTP 请求，已用 `EXECUTION_TIMEOUT` 限制。生产环境建议把执行服务放到独立 worker/队列，前端继续轮询状态；不要把执行 endpoint 直接暴露到公网，务必配置认证、超时、资源隔离和审计。

---

> 输入一句需求：由**大模型完成需求与设计**（模块 1），再由**M5 V2** 完成任务图生成、人工确认、资源受限编排和文档产出，最终在结果页工作台确认、编辑、审批和导出文档。输入标准为模块 1 SDD 设计规格 Markdown（`design-v001.md`），旧格式兼容输入已移除。

- **方框 = 分解出来的任务**：名称、描述、所属模块、优先级、工作量、验收标准、承接 Agent。
- **连线 + 排版 = Agent 编排结果**：依赖方向、串行 / 并行、按执行阶段分层、每个任务的承接 Agent。
- **点击方框即可编辑**：改字段、增删任务、增删依赖；保存后实时重算分层与关键路径，并同步底层 JSON。
- **任务执行**：当前节点高亮、完成节点标绿，结果默认折叠；冲突自动调整最多 3 次，失败进入人工干预。
- **真实 LLM**：兼容 OpenAI / DeepSeek / 通义 / Moonshot 等 OpenAI 风格接口，Key 只放在 `.env`。
- **无 Key 可演示**：Mock 模式复用项目自带的规则引擎，仍能生成一张有业务含义的流程图。

![首页](docs/images/home.png)

![工作流程图](docs/images/result.png)

> 截图为 Mock 演示模式；结果页会明确标注「Mock 规则模拟」，不会伪装成 LLM 结果。真实 LLM 模式下，方框、连线与分层规则完全一致。

## 演示案例：每日待办

首页的「演示案例」区域可以选择「每日待办」。案例展示同一项目的完整链路：

```text
首页 → 需求讨论与设计规格 → 任务分解与 Agent 编排 → 结果页执行任务 → 真实交付物
```

- 需求讨论、任务分解、编排、执行和验收全部使用平台已有页面，不需要新的案例页。
- 需求讨论阶段保留真实模型生成的完整讨论与设计背景；实际代码执行使用 `mvp_spec.md` 定义的首版 MVP 范围：任务增删改、完成标记、页面打开时的一次性提醒和 SQLite 持久化。这是为了聚焦用户确认的每日待办核心功能，模型讨论中扩展出的安全、并发等约束保留为后续迭代参考。
- 案例数据来自真实运行并固化在 `demo_cases/daily-todo/`：
  - `requirements_state.json`：完成的讨论、方案、评审、需求规格与设计规格；
  - `mvp_spec.md`：首版 MVP 规格；
  - `plan.json`：历史 V1 Spec2Plan 阶段固化数据，仅作为回放资料保留，不再参与新生成；
  - `verification_plan.json`：首版 6 条需求的验证方法、命令与环境；
  - `execution.json`：内置代码 Agent 的逐任务工具日志、独立验收和最终交付验收；
  - `case.json`：首页入口与案例导航信息。
- 页面打开的是**只读回放**：讨论、审批、保存、编辑、重新生成、放行与重新执行都在服务端和界面上被锁定；不提供在线重跑。
- 每日待办是内置案例，位于 `examples/daily-todo/`，按其中的 `README.md` 启动；最简单的打开与测试步骤见 [打开与测试说明.md](examples/daily-todo/打开与测试说明.md)。它是由 Agent 执行计划产生的工作区内容，不是手工另写的展示壳。正常任务执行通过最终交付验收后，会自动把交付物保存到 `deliverables/`。
- 案例构建脚本：`scripts/build_demo_requirements.py`、`scripts/build_demo_execution.py`。旧 V1 计划生成脚本 `scripts/build_demo_plan.py` 已随 V1 下线移除；案例中的历史计划数据仅作回放和兼容测试资料保留。

---

## 目录

- [从 GitHub 下载后怎么跑](#从-github-下载后怎么跑)
- [任务分解与编排（M5 / Spec2Plan）](#任务分解与编排m5--spec2plan)
- [测试与质量](#测试与质量)
- [统一 API（给其他人接入）](#统一-api给其他人接入)
- [Agent 编排、编排文档与任务执行](#agent-编排编排文档与任务执行)
- [接真实 HTTP Agent 执行服务](#接真实-http-agent-执行服务)
- [演示案例：每日待办](#演示案例每日待办)
- [快速开始](#快速开始)
- [配置 `.env`](#配置-env)
- [工作原理：任务分解 + 外部 HEFT 编排](#工作原理任务分解--外部-heft-编排)
- [工作流程图怎么看](#工作流程图怎么看)
- [节点编辑操作](#节点编辑操作)
- [Mock 模式](#mock-模式)
- [目录结构](#目录结构)
- [主要模块](#主要模块)
- [HTTP 接口](#http-接口)
- [数据结构](#数据结构)
- [测试](#测试)
- [扩展点](#扩展点)
- [常见问题](#常见问题)
- [设计取舍与限制](#设计取舍与限制)

---

## 快速开始

环境要求：**Python 3.10+**（开发环境为 Python 3.14 + Flask 3.1）。

```bash
# 1. 安装依赖
pip install -r requirements.txt

# 2. 复制配置模板，填入自己的 Key
#    Windows
copy .env.example .env
#    macOS / Linux
cp .env.example .env

# 3. 编辑 .env，至少填写 LLM_API_KEY
#    （默认使用 DeepSeek，也可以换成任意 OpenAI 兼容服务）

# 4. 启动
python app.py
```

浏览器打开 <http://127.0.0.1:5000>。

`requirements.txt` 不再包含 FastAPI / SQLAlchemy：任务分解已改为进程内调用，首次使用也不需要再启动 8010 服务。

Windows 也可以直接双击 `start_windows.bat`：脚本会检查依赖，并在缺少 `.env` 时提示配置。

### 不配置 Key 也能看效果

- 从需求工作页启动 Mock 流程，完成需求演示后点击「继续任务分解」，M5 会按本次审批内容在进程内生成计划。
- 历史课程演示计划入口已随旧结果页下线移除；当前请从需求工作页完成需求与设计审批后，在 `/tools/planner` 或 `/tools/decomposition` 进入 M5 V2 工作流。

---

## 配置 `.env`

`backend/shared/config/settings.py` 通过 `python-dotenv` 读取项目根目录的 `.env`；如果没有安装 `python-dotenv`，会退化为内置的 `KEY=VALUE` 解析器，保证仍可启动。

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `LLM_API_KEY` | 空 | **必填**。服务商 API Key；不要提交到仓库 |
| `LLM_BASE_URL` | `https://api.deepseek.com/v1` | OpenAI 兼容接口地址 |
| `LLM_MODEL` | `deepseek-chat` | 模型名 |
| `LLM_TEMPERATURE` | `0.2` | 采样温度，结构化生成建议 0.1–0.4 |
| `LLM_TIMEOUT` | `90` | 单次请求超时（秒） |
| `LLM_MAX_RETRIES` | `2` | JSON 解析 / 校验失败后的纠错重试次数（总尝试次数 = 1 + 该值） |
| `LLM_ALLOW_MOCK` | `true` | 调用失败时是否自动回退 Mock |
| `LLM_MOCK_MODE` | `false` | 强制 Mock（离线演示） |
| `LLM_JSON_MODE` | `true` | 是否发送 `response_format={"type":"json_object"}`；不支持时自动去掉重试 |
| `HOST` / `PORT` | `127.0.0.1` / `5000` | Web 服务监听地址 |
| `API_ACCESS_KEY` | 空 | `/api/v1`、legacy 兼容入口与 `/api/plan/*` 的 X-API-Key；留空则本机匿名访问 |
| `TASKPLAN_TRUST_PROXY` | `false` | 显式信任反向代理后才解析 X-Forwarded-For/X-Real-IP |
| `TASKPLAN_TRUSTED_PROXIES` | 空 | 逗号分隔的可信代理地址；留空表示不限定（仍须 TRUST_PROXY=1） |
| `EXECUTION_BACKEND` | `simulated` | `simulated` 内置模拟；`http` 调用外部 Agent 服务；`agent` 使用内置代码 Agent 真实执行 |
| `EXECUTION_ENDPOINT` | 空 | HTTP 执行服务地址，如 `http://127.0.0.1:9100/api/execute` |
| `EXECUTION_API_KEY` | 空 | 可选，发送 `Authorization: Bearer <key>` |
| `EXECUTION_TIMEOUT` | `300` | 单任务执行超时（秒） |
| `CODING_LLM_*` | 复用 `LLM_*` | 可选的独立编码模型 Key / Base URL / Model / 温度 / 超时 |
| `AGENT_MAX_TURNS` | `80` | 单个编码子 Agent 的最大模型轮次 |
| `AGENT_MAX_RETRIES` | `2` | 单任务验收失败后的自动返工次数 |
| `AGENT_MAX_TOKENS` | `16384` | 单次模型调用最大输出 token |
| `AGENT_COMMAND_TIMEOUT` | `120` | Agent 单条命令超时（秒） |
| `AGENT_MAX_COMMANDS` | `80` | 单任务命令次数上限 |
| `AGENT_ALLOW_INSTALL` | `false` | 是否允许 Agent 执行依赖安装命令 |
| `AGENT_TOOL_PROTOCOL` | `auto` | `auto`：优先 native tool calling，失败时切换 JSON 协议 |
| `AGENT_WORKSPACE_ROOT` | `workspaces/` | Agent 运行工作区根目录（已被 .gitignore 忽略） |

### 常见服务商示例

| 服务商 | `LLM_BASE_URL` | `LLM_MODEL` 示例 |
| --- | --- | --- |
| OpenAI | `https://api.openai.com/v1` | `gpt-4o-mini` |
| DeepSeek | `https://api.deepseek.com/v1` | `deepseek-chat` |
| Moonshot | `https://api.moonshot.cn/v1` | `moonshot-v1-8k` |
| 通义千问（DashScope 兼容模式） | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen-plus` |
| 本地 Ollama | `http://127.0.0.1:11434/v1` | `qwen2.5:7b` |

### 密钥安全

- `.gitignore` 已忽略 `.env`、`.env.local`、`data/` 与常见缓存目录；
- 代码、仓库与导出的方案 JSON 中**不包含 Key**；
- 网页设置页只显示掩码后的 Key（如 `sk-1****cdef`）；
- 日志只记录阶段、耗时、任务数、Token 用量等元信息，不打印请求头；
- 方案里只保存模型名与 `base_url`，便于排查配置问题。

修改 `.env` 后**重启服务**生效。

---

## 工作原理：任务分解 + 外部 HEFT 编排

> 结果页的任务分解来自已审批的规格：`approved spec → M5 规格编排 → TaskPlan → backend/shared/engine/taskplan_bridge.py → 统一 plan`。下图及本节描述 `/analyze` 和 `/api/analyze` 保留的 LLM 分解兼容流程，它仍使用 HEFT；M5 路径复用同一套节点、文档和执行能力。

```mermaid
flowchart LR
  A[用户需求] --> B["阶段一：LLM 任务分解"]
  B --> C["严格 JSON：任务清单<br/>ID/名称/描述/模块/优先级/工作量/建议 Agent/验收标准"]
  C --> D["阶段二：外部 agent-orchestrator<br/>LLM 仅给提示 + HEFT 确定性调度"]
  D --> E["OrchestrationPlan<br/>DAG / 指派 / 阶段 / 时间线 / 浮动 / 指标"]
  E --> F["to_legacy_orchestration + build_plan"]
  F --> G["结果页：可编辑工作流程图（编排结果直接呈现在图上）"]
  F --> R["Agent 编排文档 / 任务执行"]
  C -. "解析失败" .-> H["纠错重试<br/>回传错误 + 上次输出"]
  B -. "多次失败" .-> I["回退 Mock（可配置）"]
  D -. "外部编排失败" .-> J["回退原 LLM 编排<br/>→ 规则串行兜底"]
```

### 阶段一：任务分解

Prompt 位于 `backend/shared/config/prompts.py`，要求模型只输出 JSON：

```json
{
  "summary": "一句话目标",
  "domain": "内容社区",
  "scale": "中型",
  "platforms": ["Web", "iOS / Android"],
  "tasks": [
    {
      "id": "T01",
      "name": "需求澄清与验收标准",
      "description": "明确目标、范围、关键产出与不做清单",
      "module": "规划与需求",
      "priority": "P0",
      "effort": 2.5,
      "agent": "pm",
      "acceptance": "范围说明与验收标准通过评审"
    }
  ]
}
```

约束：任务数量 8–24 个；`id` 从 `T01` 连续编号；`priority` 只能是 `P0/P1/P2`；`effort` 为 0.5–10 人天；`agent` 必须来自 `backend/shared/config/agents.py` 的 Agent 清单。

### 阶段二：外部 Agent 编排（HEFT）

阶段二默认由 `vendor/agent_orchestrator/`（外部包 v1.2.0）接管，接口在 `backend/shared/engine/orchestrator_bridge.py`：

1. 当前任务清单 → `TaskSpec`；
2. 若启用 LLM，`LLMClientAdapter` 把当前 `.env` 模型接入外部 `LLMOrchestrator`，只生成**依赖/Agent/并行组/风险提示**；
3. `reconciliation` 校验并修复提示，`Scheduler` 用 HEFT 计算最终指派、开始/结束时间；
4. 生成阶段、并行组、关键路径、CPM 浮动、质量指标；
5. `to_legacy_orchestration()` 转回当前 `build_plan()` 认识的结构，因此工作流程图、节点编辑、保存逻辑保持不变。

外部 LLM 提示的字段包括 `edges`、`assignments`、`parallel_groups`、`risks`，并要求给出理由/置信度；最终方案由确定性引擎决定，保证可复现、可解释、可降级。

外部引擎失败时：

- 先回退原 `backend/shared/engine/orchestrate.py` 的 LLM 编排；
- 仍失败则回退规则串行依赖；
- 阶段一失败则按既有策略回退 Mock。

编排结果直接落在工作流程图上：节点、依赖、阶段分层、Agent 指派与关键路径就是编排视图，节点仍可编辑。另生成一份按 Agent 分组的 Markdown 编排文档，并基于同一张图做可视化任务执行。

### JSON 校验、纠错与降级

1. `backend/shared/engine/json_utils.py` 从模型输出中提取 JSON，兼容代码围栏、前后解释文字、中文引号、尾逗号；
2. `backend/shared/engine/schema.py` 做字段归一化：别名映射、类型收敛、ID 去重、边端点对齐、环检测、Agent 名称归一化；
3. 解析或校验失败时，`backend/shared/engine/llm_json.py` 会把**错误信息 + 上一次输出**回传给模型，要求只修复 JSON，最多重试 `LLM_MAX_RETRIES` 次；外部 `agent_orchestrator.llm` 也会对编排提示做最多 3 次 JSON 纠错；
4. 仍失败时：
   - 阶段一失败 → 整个方案回退 Mock（`LLM_ALLOW_MOCK=true` 时），结果页显示降级原因；
   - 阶段二外部编排失败 → 先回退原 LLM 编排，再失败回退规则串行依赖；
   - `LLM_ALLOW_MOCK=false` 且阶段一失败 → 页面 / API 返回友好错误，不静默失败。

常见的 HTTP 错误会转换成可读提示：401 Key 无效、403 无权限、404 base_url/模型不存在、429 限流、5xx 服务暂不可用、超时、输出被长度截断等。

---

## 工作流程图怎么看

| 视觉元素 | 含义 |
| --- | --- |
| 方框 | 一个 LLM 分解出的任务 |
| 方框第二行 `🧭 PM Agent` | 承接该任务的 Agent 类型 |
| 方框边框颜色 | 由 Agent 主题色决定（见图例） |
| 红色边框 / 红色连线 | 关键路径（CPM 计算，时差为 0） |
| 上下层级 | 依赖先后；同一层可并行推进 |
| 实线 | 交付依赖 `dependency` |
| 虚线 | 流转 / 交接 `flow` |
| 点线 | 评审 / 验收 `review` |
| 悬停方框 | 完整描述、模块、优先级、工作量、Agent、阶段、时间窗口、前置/后继、验收标准 |
| 点击方框 | 打开右侧编辑面板，并高亮其全部上下游 |
| 点击连线 | 查看 / 删除这条依赖 |
| 左侧阶段列表 | 每个执行阶段的任务数、工作量、是否可并行；点「定位」飞到该阶段 |
| Agent 负载 | 每个 Agent 的任务数、总工作量、占比 |
| 可并行任务 | LLM 显式标注的并行组 + 同层自动识别结果 |
| 蓝色节点 `▶` | 当前正在执行的任务 |
| 绿色节点 `✓` | 已完成任务；结果默认折叠在节点详情 |
| 橙色节点 `?` | 连续 3 次自调整仍未解决，等待人工干预 |

工具栏支持：搜索、按 Agent / 优先级筛选、分层 / 力导向布局切换、关键路径高亮、缩放与适应窗口。

**「编排文档」Tab**：编排完成后自动生成按子 Agent 分组的任务文档，左侧 Markdown 可编辑，右侧实时预览；支持保存、重新生成、导出 `.md`。任务图修改并保存后，未人工编辑的文档会自动跟随更新，人工编辑过的文档会标记为「建议重新生成」。

**任务执行**：点工具栏「▶ 任务执行」，节点按依赖顺序逐个高亮；完成后变绿并带 `✓`。执行结果默认折叠在节点编辑面板的「执行结果」和右侧「任务执行」卡片中，点击展开、再次点击收起。

执行冲突先自动调整，最多连续 3 次；仍无法解决时弹出「需要人工干预」，展示问题、详细说明、可选方案（重试 / 跳过 / 终止）和补充说明，由人工决定下一步。工具栏「模拟冲突」可演示这条路径。

---

**自由拖拽**：分层模式下，每个方框都可以直接拖到任意位置；拖拽后节点会被标记为手动固定，后续编辑、筛选、重排之外的刷新不会把它吸回原位。点工具栏「重排」可清除手动位置，恢复自动分层排版。手动坐标会随方案一起保存（节点 JSON 的 `x` / `y` / `pinned` 字段），刷新页面后仍然保留。

**排版策略**：层级由依赖关系计算，同层节点用重心法排序以减少连线交叉；画布按可用宽度自动选择一个"舒适缩放"，避免横向裁切，竖向看不完时可以拖拽平移。点「适应窗口」（⤢）可一次看全图。

---

## 节点编辑操作

| 操作 | 方式 |
| --- | --- |
| 修改任务字段 | 点击方框 → 右侧表单修改名称、描述、模块、优先级、工作量、承接 Agent、职责、验收标准 → **保存修改** |
| 增删前置依赖 | 编辑面板的依赖区：点依赖 chip 删除，或在下拉框选择任务添加 |
| 增删后继依赖 | 在编辑面板的后继区点 chip 删除；或在另一个任务的前置依赖中加入当前任务 |
| 两个方框快速连线 | 点工具栏 **「连线模式」** → 点起点方框 → 点终点方框；按 `Esc` 退出 |
| 自由移动方框 | 直接拖拽方框；位置会自动持久化到节点 `x` / `y` / `pinned`，保存后刷新仍保留 |
| 恢复自动排版 | 点工具栏 **「重排」**，清除手动坐标并重新按依赖分层 |
| 新增任务 | 工具栏 **「＋ 新增任务」**；若当前选中了某个任务，会自动建立「选中任务 → 新任务」的依赖 |
| 删除任务 | 编辑面板底部 **「删除任务」**（同时删除相连依赖） |
| 保存到服务端 | 顶部 **「保存」** 或 `Ctrl/Cmd + S`；保存后服务端重新校验并重算图指标 |
| 导出 JSON | 顶部 **「导出」** 或 JSON 弹窗里的 **「下载 plan.json」** |
| 查看底层 JSON | 顶部 **「JSON」**，可复制完整方案 |
| 放弃编辑 | 工具栏 **「还原」**，恢复为上次生成 / 保存的方案 |

编辑保存后：

1. 立即在前端重算**层级、关键路径、Agent 负载、可并行组、统计**；
2. 方框内容与连线实时刷新；
3. `state.plan`（即底层 JSON）同步更新；
4. 点顶部「保存」后调用 `PUT /api/plan/<id>`，服务端再次校验、重算并落盘到 `data/plans/<id>.json`。

新增依赖时前端会阻止自环、重复边和任何会形成环的连线；服务端保存时也会再做一次环检测与移除。

---

## Mock 模式

触发条件（任一）：

- 未配置 `LLM_API_KEY`；
- `LLM_MOCK_MODE=true`；
- 兼容接口显式请求 Mock，如 `POST /api/analyze` 传入 `mock: true`；
- 真实调用失败且 `LLM_ALLOW_MOCK=true`（结果页会显示降级原因）。

Mock 的数据来自 `backend/shared/engine/legacy/` 中保留的规则引擎：它读取 `backend/shared/config/modules.py` 的领域模块模板，将模块展开为任务、依赖、优先级与工作量；随后同样交给外部 HEFT 引擎计算 Agent 指派、阶段、时间线与报告，因此 Mock 和真实模式共用同一套编排算法与看板。

特点：

- 不联网、不消耗 Token；
- 仍然是“方框 = 任务、连线 = 依赖、分层 = 阶段”，可完整演示编辑 / 保存 / 导出；
- 结果页会明确标注 `Mock 规则模拟`，不会伪装成 LLM 结果。

---

## 目录结构

```text
SE-Workflow/
├─ README.md
├─ AGENTS.md
├─ CONTRIBUTING.md
├─ requirements.txt / requirements.lock
├─ .env.example
├─ .gitignore
├─ app.py                         # 根启动入口，转调 backend/app/main.py
├─ start_windows.bat
├─ run_tests.bat
├─ .github/workflows/ci.yml
│
├─ frontend/
│  ├─ README.md
│  ├─ package.json                # React / Material UI 前端依赖
│  ├─ src/                        # 新前端 React + TypeScript 源码
│  ├─ e2e/                        # Playwright 测试
│  ├─ dist/                       # 构建后的前端资源（随仓库提交）
│  ├─ templates/                  # 保留的旧 Jinja 错误页和表单兼容响应
│  │  ├─ app/
│  │  └─ features/
│  └─ static/                     # 保留的旧基础样式（兼容表单/错误页）
│     └─ css/
│
├─ backend/
│  ├─ README.md
│  ├─ app/                        # Flask 平台壳、API 网关、演示案例注册
│  ├─ shared/
│  │  ├─ config/                  # .env、配置、Prompt、Agent/规则数据
│  │  └─ engine/                  # 当前平台共享引擎（稳妥方案，暂不拆）
│  ├─ integrations/               # Studio 面板接入
│  └─ features/
│     ├─ design_spec/             # M1：api.py + engine/ + README
│     ├─ task_planning/           # M5：adapter.py + engine/ + README
│     ├─ task_execution/          # api.py + engine/ + README
│     └─ quality/                 # 测试与质量功能入口
│
├─ vendor/agent_orchestrator/     # 第三方 HEFT 引擎
├─ reference/m2_m4/               # M2/M3/M4 参考实现
├─ tests/
│  ├─ platform/                   # 平台测试
│  ├─ vendor/                     # 第三方引擎测试
│  └─ quality_gate/               # 质量门禁与 run_all.py
├─ docs/
│  ├─ guides/                     # 操作流程、任务执行流程说明
│  ├─ architecture/               # 结构总览与迁移记录
│  └─ images/                     # 页面截图
├─ scripts/
├─ examples/                      # 演示案例
├─ demo_cases/                    # 案例回放数据
├─ deliverables/                  # 正常任务生成的交付物
├─ data/                          # 运行时数据（git 忽略）
└─ workspaces/                    # 运行时工作区（git 忽略）
```

---

## 主要模块

| 层 | 文件 | 职责 |
| --- | --- | --- |
| 配置层 | `backend/shared/config/settings.py` | 读取 `.env`、类型收敛、掩码 Key、运行模式 |
| 配置层 | `backend/shared/config/prompts.py` | 任务分解 Prompt 与编排兜底 Prompt |
| LLM 客户端 | `backend/shared/engine/llm_client.py` | `/chat/completions` 调用、超时、HTTP 错误翻译 |
| 需求与设计（M1） | `backend/features/design_spec/` | 需求讨论、需求规格、设计规格流程 |
| 任务分解与编排（M5） | `backend/features/task_planning/engine/` | 设计规格 / 交接 → WBS / 依赖 / 追溯 / 资源受限排期 / 两份文档 |
| TaskPlan 桥接 | `backend/shared/engine/taskplan_bridge.py` + `backend/shared/engine/spec2plan_runtime.py` | TaskPlan → Studio plan；M5 排期回填、编辑后重排 |
| 旧 LLM 分解（兼容） | `backend/shared/engine/decompose.py` + `schema.normalize_decomposition` | 原输入页的 LLM 阶段一，保留兼容 |
| Agent 编排 | `vendor/agent_orchestrator/` + `backend/shared/engine/orchestrator_bridge.py` | 外部 HEFT 调度、Agent 指派、阶段、指标 |
| 编排文档 | `backend/shared/engine/agent_document.py` | 按子 Agent 汇总任务，生成可编辑 Markdown |
| 任务执行 | `backend/features/task_execution/api.py` + `engine/execution_runtime.py` + `task_executor.py` + `agent_execution.py` + `agent_task_executor.py` | API 路由、DAG 顺序执行、节点状态、simulated/http/内置 Agent 执行器；内置代码 Agent 的真实工作区、验收、返工与交付 |
| 测试与质量 | `tests/quality_gate/` + `run_tests.bat` | 平台、M1、M5 和 M6 质量门禁 |
| 兼容兜底 | `backend/shared/engine/orchestrate.py` + `schema.normalize_orchestration` | 外部引擎失败时回退原 LLM 编排 |
| 图计算 | `backend/shared/engine/graph.py` | 环检测、拓扑排序、最长路径分层、CPM、关键路径 |
| 计划组装 | `backend/shared/engine/schema.py` | 合并任务与编排、补齐统计 / 图例 / 阶段 / 并行组 |
| 渲染视图 | `backend/shared/engine/render.py` + `frontend/src/pages/result/` + `frontend/src/pages/m5/` | 服务端历史视图模型 + React 结果页外壳、M5 V2 任务工作台与文档/审批 UI |
| 持久化 | `backend/shared/engine/store.py` | `data/plans/*.json` + 内存 LRU |
| Web | `backend/app/main.py` + `backend/features/*/api.py` | 页面与平台组装、TaskPlan 导入、文档和人工放行接口；功能 API 由各自 Blueprint 注册 |
| 统一 API | `backend/app/api_gateway.py` | `/api/v1` 别名、X-API-Key、统一响应、OpenAPI、M5 进程内接口 |

---

## HTTP 接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `*` | `/api/v1/*` | **对外统一 API**；详见上一节与 `/api/v1/openapi.json` |
| `GET` | `/api/v1/docs` | 在线接口列表 |
| `GET` | `/` | 工作台：阶段入口和需求记录 |
| `GET` | `/demo/<case_id>` | 首页演示案例入口：只读回放，进入需求讨论并连接后续阶段 |
| `GET` | `/tools/planner` | 任务与编排页：M5 V2 输入表单（模块 1 SDD 标准文档）+ 最近 V2 工作流列表 |
| `POST` | `/api/v1/task-plans/workflows` | 提交 M5 V2 输入，创建/推进正式工作流 |
| `GET` | `/api/planner/context` | 任务与编排页默认表单、选项、已审批设计和最近 V2 计划 |
| `GET` | `/api/planner/decomposition/context` | 读取已审批需求、设计交接和任务生成页上下文（不生成计划） |
| `POST` | `/analyze` | 早期历史表单入口；仅作旧流程兼容 |
| `GET` | `/result/<plan_id>` | M5 V2 任务工作台；历史 32 位 `plan_id` 显示已下线提示 |
| `GET` | `/tools/decomposition` | React 任务生成页；带 `run/version/design` 时校验已审批设计交接 |
| `GET` | `/testing` | 测试与质量面板 / 一键测试说明 |
| `GET` | `/api/testing/summary` | 最近一次完整门禁的收集数、通过数、跳过数和结果 |
| `GET` | `/settings` | 配置状态 / 测试连接 / Prompt 预览 |
| `POST` | `/api/analyze` | JSON `{ "requirement": "...", "mock": false }` → `{ plan_id, plan }` |
| `GET` | `/api/demo-cases` | 首页演示案例元数据 |
| `GET` | `/api/requirements/runs` | 最近的需求流程记录（首页“继续工作”） |
| `GET` | `/api/requirements/example` | 需求与设计页的课程案例示例文本 |
| `GET` | `/api/plan/<plan_id>` | 读取历史方案（兼容保留） |
| `GET` | `/api/plan/<plan_id>/graph-context` | 读取历史方案、Agent 目录、演示案例和项目列表（兼容保留） |
| `GET` | `/api/plan/<plan_id>/orchestration` | 当前任务图的编排快照 JSON + 指标（调试/集成） |
| `GET` | `/api/plan/<plan_id>/document` | 读取 Agent 编排文档（不存在则生成）、只读标记和来源设计链接 |
| `PUT` | `/api/plan/<plan_id>/document` | 保存人工编辑后的文档 `{ "markdown": "..." }` |
| `POST` | `/api/plan/<plan_id>/document/regenerate` | 按当前任务图重新生成文档 |
| `POST` | `/api/plan/<plan_id>/execution/start` | 开始任务执行（可选 `inject_conflict` 演示冲突） |
| `POST` | `/api/plan/<plan_id>/execution/step` | 推进一步执行 |
| `POST` | `/api/plan/<plan_id>/execution/stop` | 停止执行 |
| `POST` | `/api/plan/<plan_id>/execution/decision` | 人工决定 `{ "option": "retry｜skip｜abort", "note": "..." }` |
| `GET` | `/api/plan/<plan_id>/execution` | 读取当前执行状态 |
| `GET` | `/api/plan/<plan_id>/execution-context` | 读取执行方式、执行门禁、演示只读和人工放行条件 |
| `GET` | `/api/plan/<plan_id>/execution/workspace` | 列出 Agent 工作区文件（真实执行 / 演示记录） |
| `GET` | `/api/plan/<plan_id>/execution/file?path=...` | 读取或下载工作区文件 |
| `GET` | `/api/plan/<plan_id>/execution/workspace.zip` | 下载工作区 ZIP（不含 .git 与缓存） |
| `PUT` | `/api/plan/<plan_id>` | 保存编辑后的方案 `{ "plan": {...} }`，服务端重算并返回 `{ ok, plan, view, stats }` |
| `POST` | `/api/llm/test` | 测试 LLM 连通性；未配置 Key 返回 400 |
| `GET` | `/api/settings` | 配置状态（Key 已掩码） |
| `GET` | `/api/settings/prompts` | 设置页 Prompt 模板（阶段一/二） |
| `GET` | `/api/health` | 健康检查 + 当前模式 / 模型 |

M5 V2 任务分解与编排入口：

```text
GET  /api/v1/task-plans/health
GET  /api/v1/task-plans
GET  /api/v1/task-plans/schema
GET  /api/v1/task-plans/workflows/contract
POST /api/v1/task-plans/workflows
GET  /api/v1/task-plans/workflows/<id>
POST /api/v1/task-plans/workflows/<id>
GET  /api/v1/task-plans/workflows/<id>/bundle
```

V1 旧接口 `/api/v1/task-plans/from-spec|from-handoff|generate|import|freeze|resequence` 已移除。

错误返回统一为 JSON：

```json
{
  "error": "API Key 无效或已过期（401）",
  "hint": "请检查 .env 中的 LLM_API_KEY 是否正确、是否有多余空格。",
  "detail": "…"
}
```

页面路径返回 HTML 提示页，`/api/*` 路径返回 JSON。

---

## 数据结构

完整方案由 `backend/shared/engine/schema.finalize_plan()` 产出，前端与导出 JSON 使用同一结构：

```json
{
  "meta": {
    "version": "2.0.0",
    "engine": "external-orchestrator",
    "engine_label": "外部 HEFT 编排引擎",
    "model": "deepseek-chat",
    "base_url": "https://api.deepseek.com/v1",
    "generated_at": "2026-01-01 12:00:00",
    "duration_ms": 12345,
    "degraded": false,
    "degraded_reason": "",
    "llm_calls": [
      {"stage": "decompose", "status": "ok", "attempts": 1, "latency_ms": 8000, "usage": {}},
      {"stage": "orchestrate", "status": "ok", "attempts": 1, "latency_ms": 9000, "usage": {}}
    ],
    "edited": false,
    "plan_id": "a1b2c3d4e5f6"
  },
  "requirement": {
    "raw": "我要做一个小红书",
    "summary": "一句话目标",
    "domain": "内容社区",
    "scale": "中型",
    "platforms": ["iOS / Android", "Web"]
  },
  "nodes": [
    {
      "id": "T01",
      "name": "需求澄清与验收标准",
      "description": "…",
      "module": "规划与需求",
      "priority": "P0",
      "effort": 2.5,
      "agent": "pm",
      "agent_name": "PM Agent",
      "agent_color": "#6366f1",
      "agent_icon": "🧭",
      "agent_role": "需求澄清、范围管理、验收把关",
      "role": "负责需求边界与验收口径",
      "acceptance": "范围说明与验收标准通过评审",
      "level": 0,
      "stage": "阶段 1 · 规划与需求",
      "critical": true,
      "earliest_start": 0,
      "earliest_finish": 2.5,
      "latest_start": 0,
      "slack": 0,
      "depends_on": [],
      "successors": ["T02"],
      "x": 0,
      "y": 0,
      "pinned": false,
      "order": 0
    }
  ],
  "edges": [
    {"id": "E001", "from": "T01", "to": "T02", "kind": "dependency", "label": "", "critical": true}
  ],
  "stages": [
    {"level": 0, "name": "阶段 1 · 规划与需求", "parallel": false, "node_ids": ["T01"], "effort": 2.5}
  ],
  "critical_path": ["T01", "T02"],
  "parallel_groups": [
    {"name": "前后端并行", "level": 2, "node_ids": ["T03", "T04"], "source": "llm"}
  ],
  "stats": {
    "nodes": 1,
    "edges": 1,
    "agents": 1,
    "modules": 1,
    "stages": 1,
    "total_effort": 2.5,
    "critical_days": 2.5,
    "critical_nodes": 1,
    "parallel_nodes": 0,
    "parallel_ratio": 0,
    "avg_parallelism": 1,
    "p0_nodes": 1
  },
  "agents": [
    {
      "id": "pm",
      "name": "PM Agent",
      "role": "需求澄清、范围管理、验收把关",
      "color": "#6366f1",
      "icon": "🧭",
      "node_ids": ["T01"],
      "effort": 2.5,
      "p0_count": 1,
      "node_count": 1,
      "share": 1
    }
  ],
  "legend": {
    "agents": [{"id": "pm", "label": "PM Agent", "color": "#6366f1", "icon": "🧭"}],
    "priorities": [],
    "edge_kinds": [{"kind": "dependency", "label": "交付依赖", "dashed": false, "dotted": false}],
    "critical": {"label": "关键路径", "color": "#ef4444"},
    "stages": [{"level": 0, "name": "阶段 1 · 规划与需求"}]
  },
  "agent_document": {
    "markdown": "# Agent 编排任务文档\n\n## 二、子 Agent 工作任务\n…",
    "generated_at": "2026-01-01 12:00:00",
    "edited": false,
    "stale": false
  },
  "warnings": []
}
```

编辑保存时，服务端通过 `backend/shared/engine/schema.rebuild_plan()` 重新计算层级、关键路径、Agent 聚合与统计，避免前端与后端数据不一致。`agent_document` 随方案持久化；任务执行状态保存在服务进程内，不写入方案 JSON。

---

## 测试

```bash
python tests/quality_gate/run_all.py
# 或分项运行
python -m pytest tests/platform tests/vendor -q
```

2026-12-20 的完整本地门禁共收集 1,323 项，1,318 项通过，4 项跳过，1 项预期失败。平台与第三方通过 344 项，M1 通过 183 项，M5 通过 69 项，M6 通过 722 项。测试与质量页面读取 `data/quality_gate/latest.json`，运行完整门禁后刷新页面即可查看最新统计。

- JSON 提取 / 尾逗号修复 / 非法输出；
- 字段别名、ID 去重、工作量与优先级收敛、Agent 名称归一化；
- DAG 环移除、边端点对齐、阶段层级提示、关键路径；
- Mock 模式（小红书 / 微信 / 专业规格）的节点、边、Agent、阶段、图例；
- M5 任务分解：真实设计交接 → 27 任务 / 13 模块 / 24 工作包、需求与验收覆盖 100%、两份文档、编辑后重排仍保留需求与设计追溯；
- 通用规格：无需求编号时把规范条目提升为 `REQ-###`，仍输出可追溯任务与缺口标注；
- 本地假 LLM 服务：LLM 提示 + 外部 HEFT 编排、JSON 纠错重试、外部编排失败回退、阶段一失败回退 Mock、禁止 Mock 时抛错、`response_format` 不支持时自动回退；
- 外部编排桥接：当前 plan → TaskSpec → HEFT → legacy 结构、报告 HTML、指标快照；
- 编排文档：按 Agent 分组生成、文档保存、任务图变更后自动更新/标记过期；
- 任务执行：正常完成、节点状态、执行结果、连续 3 次自调整后人工干预、人工 skip/abort；
- HTTP 执行器：请求体/鉴权头、响应规范化、HTTP 错误、真实执行成功后 3 次验收失败进入人工；
- M6 质量门禁：状态机边界、平台 API 契约、SRS→分解→文档→分配→执行端到端；
- Flask 页面、`/api/analyze`、`/api/plan/<id>` 保存、文档/执行/报告接口、404、空输入、健康检查；
- 方案存储的磁盘往返（服务重启后结果链接仍可打开），以及编辑保存后拖拽坐标 `x` / `y` / `pinned` 的保留；
- Key 掩码与配置状态不泄露完整 Key。
- 工业级加固不变量（`tests/test_hardening_regressions.py`）：导入不采信客户端
  validation_result/approval（服务端重算，缺 context 显式降级 legacy 未验证）；
  保存锚定服务端 source.context；编辑重排后 meta 门禁与 validation 同源且旧放行
  显式失效；人工放行递增 revision、拒绝冻结修订版、`/api/plan/<id>/approvals`
  可查询审计 trail；节点验收编辑不被基线回退；存储锁内乐观锁复核；模拟执行显式
  标模式与未验证，HTTP 零验收仍拒假通过。
- CI 覆盖率棘轮：`--cov=spec2plan --cov-fail-under=60`（实测基线 64%，随测试补齐上调）。

测试不依赖真实 API Key，也不会访问外网。

---

## 扩展点

| 想改什么 | 改哪里 |
| --- | --- |
| 换模型 / 换服务商 | `.env` 的 `LLM_BASE_URL`、`LLM_MODEL` |
| 调整任务数量、工作量边界 | `backend/shared/config/rules.py` 的 `MIN_TASKS` / `MAX_TASKS` / `MIN_EFFORT` / `MAX_EFFORT` |
| 改 Prompt 口径 | `backend/shared/config/prompts.py` |
| 增加 Agent 类型 | `backend/shared/config/agents.py` 的 `AGENTS`；Prompt 与前端下拉框自动读取 |
| 改阶段默认名称 | M5 V2 阶段名称见 `backend/features/task_planning/engine/taskplan_service/graph_workflow.py` 的 `STAGES`；前端展示文案见 `frontend/src/pages/m5/m5Utils.ts` |
| 改图样式 / 交互 | `frontend/src/pages/m5/M5DagCanvas.tsx`、`M5LifecycleCanvas.tsx` 和 `M5WorkbenchPage.tsx` |
| 改页面样式 | `frontend/static/css/style.css` |
| 改 Mock 的任务模板 | `backend/shared/config/modules.py`、`backend/shared/config/domains.py`（规则引擎） |
| 调 HEFT 权重 / 通信成本 / 阶段命名 | `vendor/agent_orchestrator/ports.py` 的 `OrchestrationConfig`、`WeightProfile` |
| 改编排文档模板 | `backend/shared/engine/agent_document.py` 的 `generate_agent_document()` |
| 改执行规则 / 冲突判定 / 自调整上限 | `backend/features/task_execution/engine/execution_runtime.py` 的 `MAX_ADJUSTMENTS`、`_detect_issue()` |
| 改编排报告样式（后端调试） | `vendor/agent_orchestrator/visualization.py` |
| 升级外部编排包 | 替换 `vendor/agent_orchestrator/`，检查 `backend/shared/engine/orchestrator_bridge.py` 的 API 兼容性 |
| 换持久化 | `backend/shared/engine/store.py`（当前为本地 JSON 文件 + 内存 LRU） |

---

## 常见问题

**Q：没有 API Key，能跑吗？**
可以。从需求工作页启动 Mock 流程，或打开 `/tools/planner?task_plan=course-demo` 体验预置任务、排期和模拟执行。使用兼容分解接口时，也可以设置 `LLM_MOCK_MODE=true`。

**Q：401 / 403 怎么办？**
检查 `.env` 中 `LLM_API_KEY` 是否正确、是否多了空格、是否已过期，或账号是否有该模型权限。设置页的「测试连接」可以快速验证。

**Q：404 怎么办？**
确认 `LLM_BASE_URL` 是**兼容 OpenAI 的地址**（通常以 `/v1` 结尾），以及 `LLM_MODEL` 在该服务商可用。

**Q：报错 “模型输出被长度限制截断”？**
说明单次返回超过 `max_tokens`。可以减少任务数量（调整 Prompt 的 `MAX_TASKS`），或换上下文更长的模型。

**Q：服务商不支持 `response_format` 怎么办？**
客户端会自动去掉该参数重试一次，同时 Prompt 仍然强制 JSON 输出；也可以在 `.env` 设置 `LLM_JSON_MODE=false`。

**Q：改了 `.env` 为什么不生效？**
配置在启动时加载，重启 `python app.py` 即可。设置页会显示当前生效的模型 / base_url / 掩码 Key。

**Q：编排文档怎么生成/编辑？**
编排完成后自动生成「编排文档」Tab；左侧直接编辑 Markdown，右侧预览，点「保存文档」持久化。任务图修改并保存后，未人工编辑的文档自动更新；人工编辑过的文档会标记为建议重新生成，可点「重新生成」覆盖。

**Q：任务执行是真实执行吗？**
取决于你在哪个入口执行以及 `EXECUTION_BACKEND`：默认 `simulated` 只做结构可视化；`http` 调用外部 Agent 服务；`agent` 使用平台内置代码 Agent，在独立工作区真实写代码、运行命令和测试，并由独立验收 Agent 检查，失败自动返工后进入人工干预。标准任务执行通道需要设置 `EXECUTION_BACKEND=agent`；M5 工作流任务执行页只要配置了可用的 LLM Key 和支持工具调用的模型，就会直接显示「真实 Agent 执行」按钮。M5 内置 Agent 模式单任务首次失败即进入人工确认，工作区位于 `workspaces/<工作流ID>/<运行ID>/`。

**Q：任务执行的状态刷新后还在吗？**
页面刷新后会自动恢复当前服务进程内的执行会话；重启服务会清空实时会话。Agent 模式会把执行记录写入工作区旁的同名 `.execution.json`，并支持下载工作区与产物。首页预置演示案例使用固化的只读执行记录，不依赖实时会话。

**Q：报告里的工期和流程图的“关键路径”不完全一致？**
后端 HEFT 报告会把跨 Agent 交接成本、资源并发和调度等待算进去；流程图的 CPM 只按任务工作量计算。两者口径不同，流程图是主视图，报告接口保留供调试/集成。

**Q：5000 端口被占用？**
在 `.env` 设置 `PORT=8000`（或启动前 `set PORT=8000` / `$env:PORT=8000`）。

**Q：结果页刷新后还在吗？**
生成 / 保存时方案会写入 `data/plans/<plan_id>.json`，重启后结果链接仍可打开；`data/` 已被 `.gitignore` 忽略。长期运行会按数量清理旧文件。

**Q：编辑后没有点保存，刷新会丢吗？**
会。编辑先在前端生效，点顶部「保存」才写入服务端；有未保存修改时关闭页面会弹出浏览器提示。

---

## 设计取舍与限制

- **同步两阶段调用**：阶段一 LLM + 阶段二外部 HEFT，没有做流式输出与后台任务队列，生成期间页面显示阶段提示；对普通需求（8–24 个任务）足够。
- **外部编排的边界**：LLM 只给依赖/Agent 提示，最终方案由 HEFT 决定；报告与节点排期使用同一份 HEFT 快照，CPM 仅作为无资源估算单独标注，不能混读成实际排期。
- **任务执行默认是模拟器**：默认用于验证可视化联动、结果折叠、3 次自调整与人工干预流程；配置 `EXECUTION_BACKEND=http` 后才会调用外部 Agent 执行服务，真实执行能力取决于该服务；M5 工作台任务执行页还可以在配置编码模型后直接选择内置真实 Agent，不依赖外部 HTTP 服务。
- **TaskPlan 与 Studio plan 的映射**：TaskPlan 人时按 8 小时/人天换算；原始快照保存在 `plan.task_decomposition`，网页编辑后由 `backend/shared/engine/spec2plan_runtime.py` 送回 M5 重排并重建文档，需求号、验收号、设计模块和来源引用原样往返。
- **任务分解无独立服务**：M5 在 Flask 进程内运行，数据随 `data/plans/*.json` 保存；部署时只需保证模块 1 的 `data/idea2req_platform/` 可读。
- **单用户本地应用**：没有登录、权限与多用户并发冲突处理；请勿直接部署到公网。若要多人使用，需要增加认证、按用户隔离方案存储、CSRF 防护等。
- **编辑以客户端为主**：前端实时重算并同步 JSON，保存时服务端再校验一次；多人同时编辑同一方案时以最后一次保存为准。
- **LLM 输出质量取决于模型**：Prompt、校验与重试能兜住格式问题，但无法保证任务拆分一定符合业务预期；可通过编辑面板人工修正。
- **Mock 不是 LLM**：Mock 仅用于无 Key / 离线演示，结果页会明确标注；不要把它当作真实模型效果评估。
- **规模上限**：LLM 任务数上限 24，手动新增不受该上限限制；节点过多时建议用搜索 / 筛选与分层布局查看。
- **`response_format` 兼容性**：部分 OpenAI 兼容服务不支持该参数，客户端已做自动降级，但仍建议使用支持 JSON 模式的模型。

---

## License / 说明

本项目为演示与工程实践用途；React Flow（`@xyflow/react`）使用 MIT 许可证；外部 Agent 编排引擎 `vendor/agent_orchestrator/` 来自 agent-orchestrator v1.2.0，MIT 许可，来源见 `vendor/agent_orchestrator/UPSTREAM.md`。
