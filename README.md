# SE Workflow Studio · V5

## 统一紫色工作台

全站复用 Studio 紫色主题、顶部导航与公共模板。首页 `/` 提供阶段说明和服务端需求记录，`/requirements` 用于分析和审批需求，`/tools/planner` 用于继续已有项目，`/settings` 用于配置。结果页提供任务分解、工作流程图、编排文档、Agent 排期和执行任务。排期甘特图支持在结果页查看或单独打开。

启动：在项目根目录运行 `python -m pip install -r requirements.txt`，再运行 `python app.py`。

需求工作页连接 `01idea2req_project` 的真实后端，支持后台讨论、人工补充/裁决、方案与评审、按版本确认和 MD/JSON 下载。真实模型读取 `01idea2req_project/.env` 中的 `MODEL_API_KEY`、`MODEL_NAME`、`MODEL_BASE_URL`，改配置后重启服务；会产生 API 用量。Mock 明确使用固定课程管理案例。

需求记录保存于 `data/idea2req_platform/workflows.sqlite3`，页面每 3 秒同步状态。适用于本机单服务进程运行；多进程部署前需引入跨进程任务管理。服务中断后可从历史记录恢复非人工等待节点。

已审批需求规格可由序图任务分解直接读取；也可下载规格后在其他入口手动输入。**任务分解已接入序图 TaskPlan 模块**（需要已审批冻结的真实规格，内置课程演示数据可直接查看）；Agent 编排已接入外部 **agent-orchestrator v1.2.0**（HEFT 调度）；任务执行默认是可视化模拟，配置 `EXECUTION_BACKEND=http` 后可把每个任务 POST 给外部 Agent 执行服务。真实代码执行仍取决于该服务本身。

公共模板与主题：`templates/base.html`、`static/css/style.css`、`static/css/workspace.css`。工作台：`templates/workspace.html`、`static/js/workspace.js`。需求页面：`templates/requirements.html`、`templates/requirements_panel.html`、`static/js/requirements.js`。连接层：`platform_a.py`；原需求模块代码不做 UI 改动。

验证：`python -m unittest discover -s tests`（264 个，含外部包 196 个）。新增 M6 质量门禁后，完整命令见「测试与质量」；测试使用 Mock 和本地假服务，不消耗真实 API 额度。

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

需求分析、任务分解后端（8010，自动启动）和 Agent 编排都会复用根目录 `.env` 的 `LLM_API_KEY`。

## 任务分解（序图 TaskPlan）

- 来源：`C:\Users\Nelson\Desktop\tem-main` 的 `integrations/se_workflow_studio` + `backend`，已复制到 `integrations/se_workflow_studio/` 与 `backend/`。
- 在需求工作页确认规格后，点击「继续任务分解」进入生成页。完成后，结果页「任务分解」展示三级 WBS（交付模块 / 工作包 / 可执行任务）、依赖图、追溯矩阵和 TaskPlan.md。
- 生成后走 `engine/taskplan_bridge.py`：
  1. TaskPlan 任务 → Studio `nodes`（人时换算人天，`owner_role` 映射 Agent）；
  2. TaskPlan 依赖 → `edges`；
  3. TaskPlan levels → 阶段；
  4. 继续走现有外部 HEFT 编排；
  5. TaskPlan 快照随 plan 保存，结果页任务分解 Tab 可继续查看 WBS 和文档。
- 后端默认自动启动：主项目调用 `ensure_backend()`，用当前 Python 启动 `uvicorn app.main:app --app-dir backend --port 8010`。已有独立后端时设置 `TASK_DECOMPOSITION_API_URL` 复用。
- 数据：默认 `storage/workspace.db`；连接密钥在 `storage/connection.key`。`storage/` 已被 `.gitignore` 忽略。
- 内置 `course-demo` 课程案例可直接查看；正式生成需要 `platform_a` 中存在真实运行、已冻结且带审批编号的规格。
- 导入入口：`GET /tools/taskplan/<task_plan_id>/import` 把序图 TaskPlan 转成 Studio plan 并跳转结果页。

![任务分解面板](docs/task-decomposition.png)

![结果页任务分解 Tab](docs/task-decomposition-result.png)

## 测试与质量

- 已纳入 M6 测试模块：`06testing_project/tests/`（409 个 pytest 用例）。
- 已纳入 M2/M3/M4 参考实现：`02taskdoc_project/`、`03assignment_project/`、`04execution_project/`，供 M6 契约测试使用，后续可替换为真实实现。
- 三套门禁合计 **744** 个用例：平台与 V5 **272** + M1 需求分析 **63** + M6 **409**。
- 最简单用法：双击根目录 `run_tests.bat`，看到 `门禁结果：全部通过` 即成功。
- 或执行 `python 06testing_project/run_all.py`。
- 完整操作步骤见 [操作流程.md](操作流程.md)；测试页面：`http://127.0.0.1:5000/testing`。

![测试与质量](docs/testing.png)

## 统一 API（给其他人接入）

所有能力统一到：

```text
http://127.0.0.1:5000/api/v1
```

- `GET /api/v1`：接口目录
- `GET /api/v1/openapi.json`：OpenAPI 文档
- `GET /api/v1/docs`：在线接口列表
- 设置 `API_ACCESS_KEY` 后，请求需带 `X-API-Key: 你的Key`；未设置时本机可匿名访问。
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

任务分解后端也收在主入口下，外部不需要访问 8010：

```text
GET  /api/v1/task-plans
GET  /api/v1/task-plans/health
GET  /api/v1/task-plans/<task_plan_id>
POST /api/v1/task-plans/generate
POST /api/v1/task-plans/import        {"task_plan_id":"..."}
GET  /api/v1/requirements-source/...
```

旧 `/api/...` 路径继续保留，现有页面不受影响；新接入请统一使用 `/api/v1`。

## Agent 编排、编排文档与任务执行

- 外部包已复制到 `agent_orchestrator/`，纯标准库、无第三方运行时依赖；来源与 MIT 许可见 `agent_orchestrator/UPSTREAM.md`。
- 流水线阶段二默认由外部 `OrchestrationService` 接管：LLM 只提供依赖/Agent 提示，最终指派、阶段、关键路径、时间线与质量指标由 HEFT 确定性计算；失败时回退原 LLM 编排，再失败回退规则串行。
- **编排结果直接呈现在工作流程图上**：节点位置、依赖连线、阶段分层、Agent 指派、关键路径就是编排结果，节点仍然可点击编辑；「Agent 排期」Tab 内嵌完整 HEFT 甘特报告，也可新窗口打开。
- **编排文档**：编排完成后自动生成「Agent 编排任务文档」，按子 Agent 汇总任务、依赖、计划时间、验收标准、下游交接；文档以 Markdown 形式可编辑、保存、重新生成和导出。
- **任务执行**：按 DAG 顺序执行，当前节点高亮、完成后标绿；执行结果默认隐藏在节点详情/执行卡片中，展开可看；冲突先自动调整，最多连续 3 次，仍失败则弹出人工干预，提供问题、详细说明、可选方案与人工决定。默认模拟执行；配置 `EXECUTION_BACKEND=http` 后每个任务会调用外部 Agent 服务。
- 相关代码：`engine/orchestrator_bridge.py`、`engine/agent_document.py`、`engine/execution_runtime.py`、`engine/pipeline.py`、`app.py`、`templates/result.html`、`static/js/result.js`。
- API：`GET/PUT /api/plan/<plan_id>/document`、`POST /api/plan/<plan_id>/document/regenerate`、`POST /api/plan/<plan_id>/execution/start|step|stop|decision`、`GET /api/plan/<plan_id>/execution`；后端保留 `GET /result/<plan_id>/orchestration-report`，结果页「Agent 排期」Tab 通过它展示完整甘特图。

![Agent 编排文档](docs/document.png)

![任务执行中的流程图](docs/execution.png)

![人工干预](docs/human-intervention.png)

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
    }
  }
}
```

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
- `output`、`artifacts`、`checks` 会显示在节点详情和右侧执行卡片中。

相关代码：[engine/task_executor.py](engine/task_executor.py)、[engine/execution_runtime.py](engine/execution_runtime.py)、[config/settings.py](config/settings.py)、[.env.example](.env.example)。

> 当前 `/execution/step` 是同步调用：执行服务耗时会占用该次 HTTP 请求，已用 `EXECUTION_TIMEOUT` 限制。生产环境建议把执行服务放到独立 worker/队列，前端继续轮询状态；不要把执行 endpoint 直接暴露到公网，务必配置认证、超时、资源隔离和审计。

---

> 输入一句需求：由**大模型完成任务分解**（或从已审批规格生成序图 TaskPlan），再由**外部 HEFT 编排引擎**完成 Agent 编排与调度，最终呈现为可编辑工作流程图 + 可编辑的 Agent 编排文档 + 可视化任务执行。

- **方框 = 分解出来的任务**：名称、描述、所属模块、优先级、工作量、验收标准、承接 Agent。
- **连线 + 排版 = Agent 编排结果**：依赖方向、串行 / 并行、按执行阶段分层、每个任务的承接 Agent。
- **点击方框即可编辑**：改字段、增删任务、增删依赖；保存后实时重算分层与关键路径，并同步底层 JSON。
- **任务执行**：当前节点高亮、完成节点标绿，结果默认折叠；冲突自动调整最多 3 次，失败进入人工干预。
- **真实 LLM**：兼容 OpenAI / DeepSeek / 通义 / Moonshot 等 OpenAI 风格接口，Key 只放在 `.env`。
- **无 Key 可演示**：Mock 模式复用项目自带的规则引擎，仍能生成一张有业务含义的流程图。

![首页](docs/home.png)

![工作流程图](docs/result.png)

> 截图为 Mock 演示模式；结果页会明确标注「Mock 规则模拟」，不会伪装成 LLM 结果。真实 LLM 模式下，方框、连线与分层规则完全一致。

---

## 目录

- [从 GitHub 下载后怎么跑](#从-github-下载后怎么跑)
- [任务分解（序图 TaskPlan）](#任务分解序图-taskplan)
- [测试与质量](#测试与质量)
- [统一 API（给其他人接入）](#统一-api给其他人接入)
- [Agent 编排、编排文档与任务执行](#agent-编排编排文档与任务执行)
- [接真实 HTTP Agent 执行服务](#接真实-http-agent-执行服务)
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

`requirements.txt` 已包含 `backend/requirements.txt`（FastAPI / SQLAlchemy 等）。首次使用任务分解时，主项目会自动启动 `backend/` 到 `127.0.0.1:8010`；也可以提前运行：

```powershell
python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8010
```

Windows 也可以直接双击 `start_windows.bat`：脚本会检查依赖，并在缺少 `.env` 时提示配置。

### 不配置 Key 也能看效果

- 从需求工作页启动 Mock 流程，完成需求演示后点击「继续任务分解」，进入预置课程计划。
- 也可直接打开 `/tools/planner?task_plan=course-demo` 体验 HEFT 排期和模拟执行。这个入口不调用大模型。

---

## 配置 `.env`

`config/settings.py` 通过 `python-dotenv` 读取项目根目录的 `.env`；如果没有安装 `python-dotenv`，会退化为内置的 `KEY=VALUE` 解析器，保证仍可启动。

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
| `API_ACCESS_KEY` | 空 | `/api/v1` 的 X-API-Key；留空则本机匿名访问 |
| `EXECUTION_BACKEND` | `simulated` | `simulated` 内置模拟；`http` 调用外部 Agent 服务 |
| `EXECUTION_ENDPOINT` | 空 | HTTP 执行服务地址，如 `http://127.0.0.1:9100/api/execute` |
| `EXECUTION_API_KEY` | 空 | 可选，发送 `Authorization: Bearer <key>` |
| `EXECUTION_TIMEOUT` | `300` | 单任务执行超时（秒） |
| `TASK_DECOMPOSITION_API_URL` | 空 | 空则自动启动 `backend/`；也可填已运行的后端地址 |
| `STUDIO_REQUIREMENTS_SOURCE_URL` | 空 | 后端读取 Studio 已审批规格的来源地址 |
| `DATABASE_URL` | SQLite | 序图后端数据库；默认 `storage/workspace.db` |
| `STORAGE_DIR` | `storage/` | 序图后端数据目录 |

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

> 结果页的任务分解来自已审批的规格：`approved spec → TaskPlan → engine/taskplan_bridge.py → HEFT`。下图及本节描述 `/analyze` 和 `/api/analyze` 保留的 LLM 分解兼容流程，两条路径共用 HEFT、编排文档和执行能力。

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

Prompt 位于 `config/prompts.py`，要求模型只输出 JSON：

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

约束：任务数量 8–24 个；`id` 从 `T01` 连续编号；`priority` 只能是 `P0/P1/P2`；`effort` 为 0.5–10 人天；`agent` 必须来自 `config/agents.py` 的 Agent 清单。

### 阶段二：外部 Agent 编排（HEFT）

阶段二默认由 `agent_orchestrator/`（外部包 v1.2.0）接管，接口在 `engine/orchestrator_bridge.py`：

1. 当前任务清单 → `TaskSpec`；
2. 若启用 LLM，`LLMClientAdapter` 把当前 `.env` 模型接入外部 `LLMOrchestrator`，只生成**依赖/Agent/并行组/风险提示**；
3. `reconciliation` 校验并修复提示，`Scheduler` 用 HEFT 计算最终指派、开始/结束时间；
4. 生成阶段、并行组、关键路径、CPM 浮动、质量指标；
5. `to_legacy_orchestration()` 转回当前 `build_plan()` 认识的结构，因此工作流程图、节点编辑、保存逻辑保持不变。

外部 LLM 提示的字段包括 `edges`、`assignments`、`parallel_groups`、`risks`，并要求给出理由/置信度；最终方案由确定性引擎决定，保证可复现、可解释、可降级。

外部引擎失败时：

- 先回退原 `engine/orchestrate.py` 的 LLM 编排；
- 仍失败则回退规则串行依赖；
- 阶段一失败则按既有策略回退 Mock。

编排结果直接落在工作流程图上：节点、依赖、阶段分层、Agent 指派与关键路径就是编排视图，节点仍可编辑。另生成一份按 Agent 分组的 Markdown 编排文档，并基于同一张图做可视化任务执行。

### JSON 校验、纠错与降级

1. `engine/json_utils.py` 从模型输出中提取 JSON，兼容代码围栏、前后解释文字、中文引号、尾逗号；
2. `engine/schema.py` 做字段归一化：别名映射、类型收敛、ID 去重、边端点对齐、环检测、Agent 名称归一化；
3. 解析或校验失败时，`engine/llm_json.py` 会把**错误信息 + 上一次输出**回传给模型，要求只修复 JSON，最多重试 `LLM_MAX_RETRIES` 次；外部 `agent_orchestrator.llm` 也会对编排提示做最多 3 次 JSON 纠错；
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

Mock 的数据来自 `engine/legacy/` 中保留的规则引擎：它读取 `config/modules.py` 的领域模块模板，将模块展开为任务、依赖、优先级与工作量；随后同样交给外部 HEFT 引擎计算 Agent 指派、阶段、时间线与报告，因此 Mock 和真实模式共用同一套编排算法与看板。

特点：

- 不联网、不消耗 Token；
- 仍然是“方框 = 任务、连线 = 依赖、分层 = 阶段”，可完整演示编辑 / 保存 / 导出；
- 结果页会明确标注 `Mock 规则模拟`，不会伪装成 LLM 结果。

---

## 目录结构

```text
se-workflow/
├── app.py                     # Flask 入口：页面 + JSON API + 方案存储
├── api_gateway.py             # /api/v1 统一入口 / X-API-Key / OpenAPI
├── requirements.txt           # Flask + 序图后端（FastAPI/SQLAlchemy 等）
├── .env.example               # 配置模板（复制为 .env）
├── .gitignore                 # 忽略 .env、data/ 等
├── start_windows.bat          # Windows 一键启动
├── run_tests.bat              # Windows 一键运行全部测试
├── 操作流程.md                # 极简使用说明
│
├── config/                    # ★ 配置层（改这里即可调优，不用动引擎）
│   ├── settings.py            #   .env → Settings；API Key 掩码
│   ├── prompts.py             #   任务分解 Prompt + 编排兜底 Prompt
│   ├── agents.py              #   Agent 类型 / 职责 / 颜色 / 别名归一化
│   ├── rules.py               #   任务数量、工作量、阶段名、示例需求
│   ├── domains.py             #   规则引擎（Mock）使用的领域关键词
│   └── modules.py             #   规则引擎（Mock）使用的任务模块模板
│
├── engine/
│   ├── pipeline.py            #   任务分解 → 外部 HEFT 编排 → 统一 plan
│   ├── llm_client.py          #   OpenAI 兼容客户端（超时 / 重试 / 错误映射）
│   ├── llm_json.py            #   JSON 解析 + 纠错重试
│   ├── json_utils.py          #   从脏输出中提取 JSON
│   ├── decompose.py           #   阶段一：任务分解
│   ├── orchestrate.py         #   原 LLM 编排（外部引擎失败时的兜底）
│   ├── orchestrator_bridge.py #   当前 plan ↔ 外部 agent-orchestrator 桥接
│   ├── taskplan_bridge.py     #   序图 TaskPlan → 当前 plan / HEFT
│   ├── agent_document.py      #   按子 Agent 生成可编辑的编排任务文档
│   ├── execution_runtime.py   #   可视化执行、冲突自调整、人工干预状态机
│   ├── task_executor.py       #   模拟 / HTTP Agent 执行器适配
│   ├── schema.py              #   归一化 / 校验 / 计划组装 / 编辑回写
│   ├── graph.py               #   DAG 校验、分层、CPM 关键路径、并行分组
│   ├── render.py              #   页面统计 / 图例 / 阶段视图模型
│   ├── mock.py                #   规则引擎 → V5 流程图
│   ├── store.py               #   内存 LRU + data/plans/*.json 持久化
│   └── legacy/                #   Mock 使用的早期规则引擎
│
├── agent_orchestrator/        # ★ 外部 Agent 编排引擎 v1.2.0（MIT，见 UPSTREAM.md）
│   ├── service.py             #   OrchestrationService（HEFT 门面）
│   ├── scheduler.py           #   HEFT 调度
│   ├── ranks.py               #   CPM / 关键路径 / 浮动分析
│   ├── visualization.py       #   后端调试用自包含 HTML 编排报告
│   └── ...                    #   模型、DAG、指标、执行模拟、上游 TaskPlan 对接
│
├── backend/                   # 序图任务分解 FastAPI 后端（自动启动 8010）
│   ├── app/                   #   API / SQLAlchemy / LLM 规划 / TaskPlan
│   └── tests/                 #   后端单元测试
│
├── integrations/
│   └── se_workflow_studio/    # 序图接入包：面板 / WBS / 文档 / 演示数据
│       ├── templates/         #   task_decomposition_panel.html / 文档
│       ├── static/            #   decomposition.css / .js
│       └── fixtures/          #   course-demo TaskPlan
│
├── source_gateway/            # 可选的 idea2req 只读导出服务（测试/独立部署）
│
├── 02taskdoc_project/         # M2 任务文档参考实现
├── 03assignment_project/      # M3 分配算法参考实现
├── 04execution_project/       # M4 执行与时间线参考实现
├── 06testing_project/         # M6 质量门禁（409 个 pytest 用例）
│
├── templates/
│   ├── base.html              #   全局头部 / 导航 / 模式徽标
│   ├── workspace.html         #   工作台与需求记录
│   ├── task_generation.html   #   从已审批规格生成任务计划
│   ├── tasks_empty.html       #   尚无任务计划时的入口
│   ├── result.html            #   任务、流程图、文档、排期与执行
│   ├── settings.html          #   LLM 配置 / 测试连接 / Prompt 预览
│   └── message.html           #   提示页
│
├── static/
│   ├── css/style.css
│   ├── js/workspace.js        #   工作台与需求记录
│   ├── js/task_generation.js  #   生成任务计划与重试提示
│   ├── js/result.js           #   vis-network 图、编辑、保存、文档、任务执行
│   ├── js/settings.js         #   测试连接
│   └── vendor/vis-network.min.js
│
├── tests/                     # 项目测试 + tests/orchestrator_suite/（外部 196 个测试）
└── data/                      # 运行数据（git 忽略）
    └── plans/<plan_id>.json   # 生成 / 保存的方案
```

---

## 主要模块

| 层 | 文件 | 职责 |
| --- | --- | --- |
| 配置层 | `config/settings.py` | 读取 `.env`、类型收敛、掩码 Key、运行模式 |
| 配置层 | `config/prompts.py` | 任务分解 Prompt 与编排兜底 Prompt（集中管理） |
| LLM 客户端 | `engine/llm_client.py` | `/chat/completions` 调用、超时、HTTP 错误翻译 |
| 任务分解（序图） | `integrations/se_workflow_studio/` + `backend/` | 已审批规格 → 三级 WBS / 依赖 / 追溯 / TaskPlan 文档 |
| TaskPlan 桥接 | `engine/taskplan_bridge.py` | TaskPlan → Studio plan，并继续走 HEFT |
| 旧 LLM 分解（兼容） | `engine/decompose.py` + `schema.normalize_decomposition` | 原输入页的 LLM 阶段一，保留兼容 |
| Agent 编排 | `agent_orchestrator/` + `engine/orchestrator_bridge.py` | 外部 HEFT 调度、Agent 指派、阶段、指标 |
| 编排文档 | `engine/agent_document.py` | 按子 Agent 汇总任务，生成可编辑 Markdown |
| 任务执行 | `engine/execution_runtime.py` + `engine/task_executor.py` | DAG 顺序执行、节点状态、真实/模拟执行器、自调整与人工干预 |
| 测试与质量 | `06testing_project/` + `run_tests.bat` | 744 个用例的平台/M1/M6 质量门禁 |
| 兼容兜底 | `engine/orchestrate.py` + `schema.normalize_orchestration` | 外部引擎失败时回退原 LLM 编排 |
| 图计算 | `engine/graph.py` | 环检测、拓扑排序、最长路径分层、CPM、关键路径 |
| 计划组装 | `engine/schema.py` | 合并任务与编排、补齐统计 / 图例 / 阶段 / 并行组 |
| 渲染视图 | `engine/render.py` + `static/js/result.js` | 服务端视图模型 + vis-network 交互图 + 文档/执行 UI |
| 持久化 | `engine/store.py` | `data/plans/*.json` + 内存 LRU |
| Web | `app.py` | 页面路由、API、TaskPlan 导入、文档与执行接口 |
| 统一 API | `api_gateway.py` | `/api/v1` 别名、X-API-Key、统一响应、OpenAPI、任务后端代理 |

---

## HTTP 接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `*` | `/api/v1/*` | **对外统一 API**；详见上一节与 `/api/v1/openapi.json` |
| `GET` | `/api/v1/docs` | 在线接口列表 |
| `GET` | `/` | 工作台：阶段入口和需求记录 |
| `GET` | `/tools/planner` | 继续已有项目、导入演示计划或接收审批规格 |
| `POST` | `/analyze` | 表单提交；`mode=llm` 或 `mode=mock`；成功 302 到结果页 |
| `GET` | `/result/<plan_id>` | 结果页：任务分解 / 工作流程图 / 编排文档 / Agent 排期 / 执行任务 |
| `GET` | `/result/<plan_id>/orchestration-report` | HEFT HTML 报告，可嵌入排期标签或独立打开 |
| `GET` | `/tools/decomposition` | 验证指定的已审批规格并打开任务生成页 |
| `GET` | `/tools/taskplan/<task_plan_id>/import` | TaskPlan → Studio plan，跳转结果页 |
| `GET` | `/tools/decomposition/<plan_id>/download/<fmt>` | 下载 TaskPlan JSON / Markdown |
| `GET` | `/testing` | 测试与质量面板 / 一键测试说明 |
| `GET` | `/settings` | 配置状态 / 测试连接 / Prompt 预览 |
| `POST` | `/api/analyze` | JSON `{ "requirement": "...", "mock": false }` → `{ plan_id, plan }` |
| `GET` | `/api/plan/<plan_id>` | 读取方案 |
| `GET` | `/api/plan/<plan_id>/orchestration` | 当前任务图的 HEFT 编排 JSON + 指标（调试/集成） |
| `GET` | `/api/plan/<plan_id>/document` | 读取 Agent 编排文档（不存在则生成） |
| `PUT` | `/api/plan/<plan_id>/document` | 保存人工编辑后的文档 `{ "markdown": "..." }` |
| `POST` | `/api/plan/<plan_id>/document/regenerate` | 按当前任务图重新生成文档 |
| `POST` | `/api/plan/<plan_id>/execution/start` | 开始任务执行（可选 `inject_conflict` 演示冲突） |
| `POST` | `/api/plan/<plan_id>/execution/step` | 推进一步执行 |
| `POST` | `/api/plan/<plan_id>/execution/stop` | 停止执行 |
| `POST` | `/api/plan/<plan_id>/execution/decision` | 人工决定 `{ "option": "retry｜skip｜abort", "note": "..." }` |
| `GET` | `/api/plan/<plan_id>/execution` | 读取当前执行状态 |
| `PUT` | `/api/plan/<plan_id>` | 保存编辑后的方案 `{ "plan": {...} }`，服务端重算并返回 `{ ok, plan, view, stats }` |
| `POST` | `/api/llm/test` | 测试 LLM 连通性；未配置 Key 返回 400 |
| `GET` | `/api/settings` | 配置状态（Key 已掩码） |
| `GET` | `/api/health` | 健康检查 + 当前模式 / 模型 |

序图任务分解后端默认运行在 `http://127.0.0.1:8010`，接口文档 `/docs`；主项目通过 `TASK_DECOMPOSITION_API_URL` 或自动启动连接。后端提供 `/api/integrations/requirements/*`（连接/同步规格）和 `/api/task-plans/*`（生成/读取/审核/文档）。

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

完整方案由 `engine/schema.finalize_plan()` 产出，前端与导出 JSON 使用同一结构：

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

编辑保存时，服务端通过 `engine/schema.rebuild_plan()` 重新计算层级、关键路径、Agent 聚合与统计，避免前端与后端数据不一致。`agent_document` 随方案持久化；任务执行状态保存在服务进程内，不写入方案 JSON。

---

## 测试

```bash
python -m unittest discover -s tests -v
```

测试覆盖 264 个用例（其中外部 `agent-orchestrator` 包 196 个），另有 4 个序图后端测试：

- JSON 提取 / 尾逗号修复 / 非法输出；
- 字段别名、ID 去重、工作量与优先级收敛、Agent 名称归一化；
- DAG 环移除、边端点对齐、阶段层级提示、关键路径；
- Mock 模式（小红书 / 微信 / 专业规格）的节点、边、Agent、阶段、图例；
- 序图 TaskPlan：→ Studio plan、18 个任务/40 条依赖、TaskPlan 快照、工作台和结果页面板；
- 本地假 LLM 服务：LLM 提示 + 外部 HEFT 编排、JSON 纠错重试、外部编排失败回退、阶段一失败回退 Mock、禁止 Mock 时抛错、`response_format` 不支持时自动回退；
- 外部编排桥接：当前 plan → TaskSpec → HEFT → legacy 结构、报告 HTML、指标快照；
- 编排文档：按 Agent 分组生成、文档保存、任务图变更后自动更新/标记过期；
- 任务执行：正常完成、节点状态、执行结果、连续 3 次自调整后人工干预、人工 skip/abort；
- HTTP 执行器：请求体/鉴权头、响应规范化、HTTP 错误、真实执行成功后 3 次验收失败进入人工；
- M6 质量门禁：状态机边界、平台 API 契约、SRS→分解→文档→分配→执行端到端；
- M2/M3/M4 参考实现：任务文档、波次分配、执行时间线冒烟链路；
- Flask 页面、`/api/analyze`、`/api/plan/<id>` 保存、文档/执行/报告接口、404、空输入、健康检查；
- 方案存储的磁盘往返（服务重启后结果链接仍可打开），以及编辑保存后拖拽坐标 `x` / `y` / `pinned` 的保留；
- Key 掩码与配置状态不泄露完整 Key。

测试不依赖真实 API Key，也不会访问外网。

---

## 扩展点

| 想改什么 | 改哪里 |
| --- | --- |
| 换模型 / 换服务商 | `.env` 的 `LLM_BASE_URL`、`LLM_MODEL` |
| 调整任务数量、工作量边界 | `config/rules.py` 的 `MIN_TASKS` / `MAX_TASKS` / `MIN_EFFORT` / `MAX_EFFORT` |
| 改 Prompt 口径 | `config/prompts.py` |
| 增加 Agent 类型 | `config/agents.py` 的 `AGENTS`；Prompt 与前端下拉框自动读取 |
| 改阶段默认名称 | `config/rules.py` 的 `PHASE_LABELS`；前端 `static/js/result.js` 中有同名的兜底常量 |
| 改图样式 / 交互 | `static/js/result.js` 的 `networkOptions()` / `nodeView()` / `edgeView()` |
| 改页面样式 | `static/css/style.css` |
| 改 Mock 的任务模板 | `config/modules.py`、`config/domains.py`（规则引擎） |
| 调 HEFT 权重 / 通信成本 / 阶段命名 | `agent_orchestrator/ports.py` 的 `OrchestrationConfig`、`WeightProfile` |
| 改编排文档模板 | `engine/agent_document.py` 的 `generate_agent_document()` |
| 改执行规则 / 冲突判定 / 自调整上限 | `engine/execution_runtime.py` 的 `MAX_ADJUSTMENTS`、`_detect_issue()` |
| 改编排报告样式（后端调试） | `agent_orchestrator/visualization.py` |
| 升级外部编排包 | 替换 `agent_orchestrator/`，检查 `engine/orchestrator_bridge.py` 的 API 兼容性 |
| 换持久化 | `engine/store.py`（当前为本地 JSON 文件 + 内存 LRU） |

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
默认是可视化模拟：按 DAG 顺序推进节点、高亮当前任务、标绿完成节点，并生成模拟自检结果；不会调用外部服务。把 `EXECUTION_BACKEND=http` 并配置 `EXECUTION_ENDPOINT` 后，每个任务会调用真实 HTTP Agent 执行服务，失败仍走 3 次自调整和人工干预。

**Q：任务执行的状态刷新后还在吗？**
执行会话保存在当前服务进程内，页面刷新后会自动恢复；重启服务会清空。执行结果只用于当前会话演示，不写入方案 JSON。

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
- **任务执行默认是模拟器**：默认用于验证可视化联动、结果折叠、3 次自调整与人工干预流程；配置 `EXECUTION_BACKEND=http` 后才会调用真实 Agent 执行服务，真实执行能力取决于该服务。
- **TaskPlan 与 Studio plan 的映射**：序图 P3 优先级归并为 P2，工时按 8 人时/人天换算；TaskPlan 原始快照保存在 `plan.task_decomposition`，可回溯，不丢失来源信息。
- **序图后端是独立进程**：默认 SQLite `storage/workspace.db`，主项目自动启动 8010；生产环境建议独立部署、加认证/HTTPS，并备份 `storage/`。
- **单用户本地应用**：没有登录、权限与多用户并发冲突处理；请勿直接部署到公网。若要多人使用，需要增加认证、按用户隔离方案存储、CSRF 防护等。
- **编辑以客户端为主**：前端实时重算并同步 JSON，保存时服务端再校验一次；多人同时编辑同一方案时以最后一次保存为准。
- **LLM 输出质量取决于模型**：Prompt、校验与重试能兜住格式问题，但无法保证任务拆分一定符合业务预期；可通过编辑面板人工修正。
- **Mock 不是 LLM**：Mock 仅用于无 Key / 离线演示，结果页会明确标注；不要把它当作真实模型效果评估。
- **规模上限**：LLM 任务数上限 24，手动新增不受该上限限制；节点过多时建议用搜索 / 筛选与分层布局查看。
- **`response_format` 兼容性**：部分 OpenAI 兼容服务不支持该参数，客户端已做自动降级，但仍建议使用支持 JSON 模式的模型。

---

## License / 说明

本项目为演示与工程实践用途；vis-network 使用 MIT 许可证（已本地化到 `static/vendor/`）；外部 Agent 编排引擎 `agent_orchestrator/` 来自 agent-orchestrator v1.2.0，MIT 许可，来源见 `agent_orchestrator/UPSTREAM.md`。
