# M5 · 任务分解与编排（Spec2Plan）

把一个已审批的**设计规格**转成两份可直接交给多 Agent 执行模块的文档：

- `TaskPlan.documents.tasks_md`：任务分解文档（WBS / 工作包 / 任务 / 依赖 / 追溯）
- `TaskPlan.documents.orchestration_md`：任务编排文档（阶段、Agent、排期、关键路径、假设与风险；附录 A 给出执行工件清单和逐任务 DoR/DoD 索引，完整任务契约以 `tasks_md` 第 6 章和 TaskPlan JSON 为准）

模块边界：核心生成只做「规格 → 任务分解 + 任务编排」，不执行任务。独立 API 里的模型复核、规格理解是可选 advisory，不改变确定性 TaskPlan、排期、审计和发布门禁；Studio 不是运行时依赖。

## 输入

两种入口，输出结构一致：

1. **模块 1 设计交接**（推荐）：`DesignHandoff` + `RequirementsSpec`。
   `taskplan_service/handoff.py` 会重新编排输入文档：需求只取审批过的需求表，设计模块用表格呈现，避免把 `DES-001` 误识别成需求编号。只有带 `design_artifact_id` 的审批设计才产生 `design_traceability`；轻量流程没有设计时按需求模块派生 WBS 分组，并标 `design_derived=true`，不生成 `design_ids`，不冒充设计追溯。
2. **任意设计/需求规格正文**：`generate_from_spec(text)`。
   规格没有 `FR-001` 编号时，把带“必须 / 不得 / 应当 / must / shall”等规范词的条目提升为 `REQ-###`；仍无条目时用有实质内容的章节兜底。不会补造验收证据；独立 `## 验收` 小节只有唯一需求或带子标题/需求号归属时才绑定，多需求且无归属的验收会显式留缺口；需求后紧跟的“验收：/Acceptance:”行只在单需求章节或验收条数与需求数相等的可判定情形绑定。规格没有显式验收时，只能通过 `GenerationOptions.acceptance_contract` 按需求 ID 人工补齐；Test Plan / Summary 不会被转成验收。

## Python 用法

```python
from spec2plan.pipeline import GenerationOptions
from taskplan_service import service, approve_taskplan

bundle = service.generate_from_handoff(
    handoff=handoff_dict,      # 可为 None（仅需求规格）
    spec=requirements_dict,
    project_name="智能课程管理系统",
    run_id="<workflow_id>",
)
task_plan = bundle.task_plan
print(task_plan["validation_result"])   # 覆盖、缺口、checks、score
print(task_plan["documents"]["tasks_md"])
print(task_plan["documents"]["orchestration_md"])

# 任意规格；人工验收契约按需求 ID 补齐验收。
# 若只给 acceptance_contract、不给 verification_plan，模块会生成真实验证任务，
# 并把命令/探针写入验证任务；不会从 Test Plan / Summary 推测验收。
options = GenerationOptions(
    acceptance_contract={
        "requirements": {
            "FR-001": [
                {
                    "text": "登录成功返回 200，错误密码返回 401。",
                    "method": "Test",
                    "commands": ["pytest tests/test_login.py"],
                    "probes": ["tests/test_login.py#test_login"],
                }
            ]
        }
    },
    scope_map={"FR-001": ["src/auth/"]},
)
bundle = service.generate_from_spec(
    open("design.md", encoding="utf-8").read(), options=options
)

# 结构通过但审计/就绪为 conditional 时，必须显式人工放行才能进入执行。
# reviewer / scope / approved_at 会写入 validation_result.approval，
# 同时刷新 delivery 清单；结构未通过或 release blocked 时拒绝放行。
# 放行是一次修订：revision +1、lifecycle 记录 kind=approval 的审计 trail；
# 冻结修订版拒绝放行；编辑重排会使旧放行显式失效（decision=invalidated）。
approve_taskplan(
    bundle.task_plan,
    reviewer="release-manager",
    scope="预发环境第一批次",
    note="conditional 审计项已在评审会确认",
)
```

`acceptance_contract` 与 `verification_plan` 的分工：

- `acceptance_contract` 定义需求级“完成标准”，是需求验收的唯一人工输入；支持 `{需求 ID: [验收语句/对象]}` 或 `{"requirements": {...}}`，对象可带 `text`/`statement`、`method`、`environment`、`commands`、`probes`。未知需求 ID 直接报错，不会静默丢弃。
- `verification_plan` 定义“怎么验证”，在分解前写入需求验证契约并生成真实验证任务；只给验收契约时，模块用同一份人工输入派生验证任务。两者都不会把“登记了命令”写成“已经验证通过”，也不会从 Test Plan/Summary 补造验收。

`verification_map` 只把已有验证任务绑定到需求，适合补证据、不重建计划。

## CLI 的人工契约输入

```powershell
python -m spec2plan.cli -i design.md `
  --verification-plan verification-plan.json `
  --scope-map scope-map.json `
  -o outputs/design
```

- `verification-plan.json`：`{"requirements": {"FR-001": {"method": "Test", "statement": "...", "commands": ["..."], "probes": ["..."], "environment": "..."}}}`；缺少 `method` 或 `statement` 会直接报错。规格没有显式需求 ID 时，先按一次生成的 `REQ-###` 编号填写；未知 ID 会报错，不会静默丢弃。
- `scope-map.json`：`{"FR-001": ["src/auth/"]}`；只接受显式路径，不根据模块名猜目录。
- 不提供这两个文件时，模块仍会生成计划，但会把验证命令/探针、写域缺口显式标出来，发布基线保持 `conditional` 或 `blocked`。

## 输出要点

- `modules` / `work_packages` / `tasks`：模块 → 工作包 → 任务三级 WBS，任务带 `phase`、`owner_role`、`acceptance_criteria`、`source_refs`、`verification_*`、`scope_paths`。设计模块/需求可通过 `scope_paths`（兼容 `write_scope` / `affected_files` / `files`）显式声明写作用域；模块只绑定结构化工件中的路径，不从名称猜路径。验收用例可带 `commands` / `probes` / `environment`，没有显式命令时只生成人工取证要求。
- `validation_result`：需求覆盖、验收覆盖、未覆盖清单、checks、blocking、score。`passed` 只表示结构校验通过；`execution_ready` 还必须同时满足审计、发布基线和规格就绪门禁。没有可执行命令/探针时显式标缺口，不写虚假 100%。
- `WBS-05`：依赖图必须非空（多任务）且无环；空图不再空通过。`acceptance_ids` 按“需求 → 验收 → 直接验证任务”分配，不把同一需求全部验收复制到每个验证任务。
- `traceability_matrix` / `design_traceability`：需求 ↔ 设计 ↔ 任务双向追溯；支撑任务与验证缺口任务单列。
- `dependencies`：节点、边、层级、关键路径、关键人时、工期。
- `orchestration`：Agent、逐任务排期（`start` / `finish` / `duration` / 等待原因）、关键链、指标、假设与风险。
- `orchestration.topology`：编排建议层（`advisory=true`，不改变任务/依赖/排期）。轻量画像给出单 Dev 串行顺序；标准/分层画像给出 `Router → 区块负责人 → Workers`、区块统一入口/出口和交接契约。`integration_gate.review_gate`/`rollback` 只引用现有 api/e2e/review 任务，缺失时显式标缺口，不补造节点。
- `orchestration.policy` 固定为 `spec2plan-resource-aware`；不再出现旧的 `heft` 策略名。阶段 `waiting` 只统计 `start > data_ready` 的真实等待，不再把带等待标记但已准时开工的任务算进去。
- `documents`：Markdown + JSON 四件套，供执行模块和审计直接消费。编排文档包含层级链、串行顺序、区块边界、交接 bypass 缺口、回退闭包、上下文/报告预算和人工决策点。
- `delivery`：固定交付清单（`taskplan_json` / `tasks_md` / `orchestration_md`）及其 SHA-256、字节数、`plan_id` / `plan_version` / schema / generator 版本；`verify_delivery_manifest()` 可校验工件是否被替换或漏交。哈希只证明内容一致，不证明审计通过或验证已执行。
- 任务与编排入口：`/tools/planner` 是 M5 与任务工作台整合后的唯一入口（输入模块 1 输出或自定义设计规格 → 生成 → 直接进入工作台编辑/排期/下载）；输入框与下载复用同一套 `taskplan_service`，不另造第二套排期或 UI 口径。旧地址 `/tools/taskplan` 会重定向到该页。
- 模块 1 的 SDD Markdown（`# 软件设计规格 SDD-###` + `### DES-###` + `**职责** / **接口** / **关联需求** / **验收**`）会被自动识别为设计文档：模块级 `**验收**` 绑定到对应需求，不再把 `DES-###` 或“关联需求”误当成需求条目；追溯表里没有设计模块的需求会保留为显式验收缺口。
- `schema_version` / `generator` / `lifecycle` / `revision`：TaskPlan 公开契约、生成器版本、冻结状态与乐观锁版本。公开 JSON Schema 已声明可选的 `orchestration.topology`。

## 独立 API 服务（不依赖 Studio）

`backend/features/task_planning/engine/api_server.py` 是独立进程，直接复用 `taskplan_service`、`spec2plan` 和本模块的 TaskPlan 存储；不导入 `backend/app/main.py`、`backend/shared/engine` 或 Studio 的 `PlanStore`。

### 启动

```powershell
cd D:\SE\SE-Workflow
pip install -r backend/features/task_planning/engine/requirements-api.txt
python backend/features/task_planning/engine/api_server.py --host 127.0.0.1 --port 8020
# 或安装后：
pip install -e "backend/features/task_planning/engine[api]"
spec2plan-api
```

默认监听 `127.0.0.1:8020`，数据写到 `~/.spec2plan/taskplans`（可用 `TASKPLAN_DATA_DIR` 覆盖），模型配置写到 `SPEC2PLAN_SETTINGS_DIR` 或 `~/.spec2plan`。可复制 `backend/features/task_planning/engine/api.env.example` 为 `.env`；启动时会读取当前目录或模块目录下的 `.env`。

### 关键环境变量

| 变量 | 作用 |
|---|---|
| `TASKPLAN_API_HOST` / `TASKPLAN_API_PORT` | 监听地址与端口，默认 `127.0.0.1:8020` |
| `TASKPLAN_API_KEY` | API Key；设置后所有非公开接口要求 `X-API-Key`。未设置时只接受本机请求 |
| `TASKPLAN_TRUST_PROXY` | 置 `1` 才信任 `X-Forwarded-For` / `X-Real-IP`；默认不信任，避免本机反向代理把远程请求伪装成本机 |
| `TASKPLAN_TRUSTED_PROXIES` | 可信代理地址列表（逗号分隔，如 `127.0.0.1`）；配合 `TASKPLAN_TRUST_PROXY=1` 使用 |
| `TASKPLAN_DATA_DIR` | TaskPlan 存储目录，默认 `~/.spec2plan/taskplans` |
| `SPEC2PLAN_SETTINGS_DIR` | 模型 Provider/密钥/路由配置目录 |
| `TASKPLAN_MAX_CONCURRENT` | 同时生成数，默认 2；超过返回 429 |
| `LOG_LEVEL` | 日志级别 |

公开接口只有 `/api/v1/health`、`/api/v1/task-plans/health`、`/api/v1/openapi.json`、`/api/v1/docs`、`/api/v1/task-plans/schema`、`/api/v1/model-presets`。请求体上限 8 MiB，`spec_text` 上限 2,000,000 字符；日志只记录路径、状态、耗时和 `request_id`，不记录请求体或 Key。

### 接口

| 方法 | 路径 | 说明 |
|---|---|---|
| `POST` | `/api/v1/task-plans/from-spec` | 任意设计/需求规格正文 → TaskPlan；支持 `acceptance_contract`、`verification_plan`、`scope_map` |
| `POST` | `/api/v1/task-plans/from-handoff` | 模块 1 的 `handoff` + `spec` JSON → TaskPlan；兼容别名 `/task-plans/generate` |
| `POST` | `/api/v1/task-plans/import` | 导入已有 TaskPlan JSON；重复 `plan_id` 返回 409。服务端重算审计，不采信客户端 `validation_result`/`approval`；缺 `source.context` 的老快照显式降级 legacy 未验证（禁止直接执行） |
| `POST` | `/api/v1/task-plans/validate` | 只校验 TaskPlan 结构，不保存 |
| `GET` | `/api/v1/task-plans` | 列出已保存计划 |
| `GET` | `/api/v1/task-plans/<plan_id>` | 读取 TaskPlan（统一 envelope） |
| `GET` | `/api/v1/task-plans/<plan_id>/orchestration` | 读取编排快照（阶段、排期、关键链、Agent） |
| `GET` | `/api/v1/task-plans/<plan_id>/validation` | 读取结构校验、审计、发布基线 |
| `GET` | `/api/v1/task-plans/<plan_id>/documents/json` | 下载原始 TaskPlan JSON（不套 envelope） |
| `GET` | `/api/v1/task-plans/<plan_id>/documents/md?doc=tasks\|orchestration` | 下载原始任务分解/编排 Markdown |
| `POST` | `/api/v1/task-plans/<plan_id>/freeze` | 冻结计划；支持 `If-Match` 或请求体 `revision` 乐观锁；冻结前服务端重算审计结论 |
| `POST` | `/api/v1/task-plans/<plan_id>/approve` | 人工放行 conditional 计划；请求体需 `reviewer`、`scope`，可选 `note`、`basis`、`revision`。放行递增 revision、写入 lifecycle 审计 trail；冻结修订版拒绝放行 |
| `GET` | `/api/v1/task-plans/<plan_id>/approvals` | 人工放行审计 trail：当前结论 + 历史批准/失效记录（reviewer/scope/时间） |
| `GET` | `/api/v1/task-plans/<plan_id>/advisories` | 读取模型 advisory 记录 |
| `POST` | `/api/v1/task-plans/<plan_id>/review` | 对已保存计划执行模型复核；`persist=true` 默认保存 advisory |
| `POST` | `/api/v1/spec-insights` | 规格理解提案：歧义、候选需求、验收缺口；可传 `plan_id` 绑定已保存计划 |
| `GET/PUT` | `/api/v1/model-providers` | 读取/保存多 Provider 配置；Key 只以加密形式落盘，读取时只返回 `has_key` |
| `POST` | `/api/v1/model-providers/test` | 测试 Provider 连通性 |
| `GET/PUT` | `/api/v1/model-routing` | 读取/保存“用途 → Provider”路由 |
| `POST` | `/api/v1/model-routing/test` | 按用途解析 Provider 并测试连通性 |

### 生成示例

```json
POST /api/v1/task-plans/from-spec
{
  "spec_text": "# 登录设计\n\n- FR-001 系统必须支持邮箱登录。\n验收：登录成功返回 200，错误密码返回 401。",
  "project_name": "登录",
  "acceptance_contract": {
    "requirements": {
      "FR-001": [
        {
          "text": "登录成功返回 200 且包含会话 Cookie",
          "commands": ["pytest tests/test_auth.py -q"],
          "probes": ["harness/login.ok"]
        }
      ]
    }
  },
  "model_review": false
}
```

`model_review=true` 会在确定性计划生成后调用 `plan_review`；模型不可用或返回非法 JSON 时，计划仍成功返回，响应里的 `advisory.status=failed` 和 `warnings` 会显式记录失败，不会把模型失败伪装成通过。

人工放行示例：

```json
POST /api/v1/task-plans/<plan_id>/approve
{
  "reviewer": "release-manager",
  "scope": "预发环境第一批次",
  "note": "conditional 审计项已在评审会逐条确认",
  "basis": "评审记录 CR-2026-012"
}
```

只有 `passed=true`、`release_status=ready`、且审计/就绪不是 blocked 的计划可放行；放行后 `validation_result.execution_ready=true`，并保留原审计分数和 approval 证据。

### Provider 与用途路由

```json
PUT /api/v1/model-providers
{
  "revision": 0,
  "active_provider": "deepseek",
  "providers": [
    {
      "id": "deepseek",
      "name": "DeepSeek",
      "base_url": "https://api.deepseek.com/v1",
      "model": "deepseek-chat",
      "api_key": "<your-key>"
    }
  ]
}
```

```json
PUT /api/v1/model-routing
{
  "revision": 0,
  "purposes": {
    "spec_insights": {"provider_id": "deepseek"},
    "plan_review": {"provider_id": "openai"}
  }
}
```

当前可路由的用途只有两个：`spec_insights`（规格理解/澄清）和 `plan_review`（独立计划评审）。`provider_id` 可写 `auto`（使用 `active_provider`）或 `env`（环境变量 Provider），也可按用途覆盖 `model`、`temperature`、`max_tokens`、`timeout_seconds`。路由文件只保存选择，不保存 Key；Key 始终由 Provider 设置加密存储。

模型输出边界：

- `spec_insights` 不生成需求 ID，不写回 `source.requirements`；`quote_in_source` 表示模型引文是否能在原文定位，`acceptance_gaps[].valid_reference` 表示需求 ID 是否真实存在。
- `plan_review` 只引用已有任务/需求 ID；未知 ID 保留在 `unknown_task_ids` / `unknown_requirement_ids` 并标 `valid_reference=false`，不会静默变成有效结论。
- 两者都带 `advisory=true`、`does_not_change_plan=true`、provider/model/prompt_version/latency/usage、`spec_sha256`；`plan_review` 还带 `plan_sha256`，不改变任务、依赖、工期、审计分、验收覆盖率和发布门禁。
- `GET /api/v1/openapi.json` 和 `/api/v1/docs` 可查看完整路由。

### 测试

```powershell
cd D:\SE\SE-Workflow
python -m pytest backend/features/task_planning/engine/tests/test_standalone_api.py -q
```

覆盖独立进程 app factory、生成/读取/原始下载/冻结/导入、API Key 与远程默认拒绝、生成并发 429、请求体上限、Provider/路由 CRUD 与 revision 冲突、spec insights 引文定位、plan review 未知 ID 标记、模型失败不影响确定性计划、advisory 持久化。

## 与 Studio 的集成

- `integrations/se_workflow_studio/` 在 Flask 进程内调用本模块，不再启动 8010 服务。
- `backend/shared/engine/taskplan_bridge.py` 把 TaskPlan 转成 Studio 节点/边/阶段，排期直接采用本模块结果。
- `backend/shared/engine/spec2plan_runtime.py` 负责网页编辑后的重排：把节点还原成 Task，重新调度并重建两份文档，需求号、验收号、设计模块与来源引用完整往返。
- Web 端 `POST /tools/planner` 是统一生成入口：接受模块 1 SDD Markdown、模块 1 交接 JSON 或自定义设计规格，生成后重定向到任务工作台；输入区提供 `acceptance_contract`（需求 ID → 验收语句/命令/探针）人工补齐验收，不填时保持输入规格的显式验收或空缺口。`POST /tools/planner/from-spec` 和 API `POST /api/v1/task-plans/from-spec`、`POST /api/v1/task-plans/generate` 同样接受 `acceptance_contract`。API `from-spec`/`generate` 还接受 `verification_plan` 与 `scope_map`；未知验收契约需求 ID 会返回错误，不会静默丢弃。旧控制台 `POST /tools/taskplan` 仅作兼容保留。
- `GET /api/v1/task-plans/schema` 返回公开 JSON Schema；`GET /api/v1/task-plans/<id>/documents/json` 返回原始 TaskPlan（不套统一 envelope）；`POST /api/v1/task-plans/<id>/freeze` 冻结计划。

## 测试与工程门禁

```powershell
python -m pytest backend/features/task_planning/engine/tests -q
```

覆盖：真实交接形状、通用规格兜底、模块 1 SDD Markdown 的模块级验收绑定与追溯缺口、编辑后重排的追溯保持，以及 P2 不变量：空依赖 WBS-05、验收 ID 分配、策略名、阶段等待数、密钥掩码、verification_map 主任务选择。新增覆盖人工验收契约（需求 ID → 验收语句/命令/探针）在通用规格与模块 1 交接两条路径的绑定、未知需求 ID 拒绝、Test Plan 不产生伪验收、设计任务不复制需求验收、契约元数据持久化，以及 API/Web 主入口的契约输入。人工验证计划仍覆盖真实验证任务生成、设计模块 `scope_paths` 进入执行任务、编排文档执行包索引、API `from-spec` 的验证计划/写域输入。拓扑专项覆盖轻量单 Dev 顺序、分层 `Router → 区块负责人 → Workers`、区块入口/出口、review 回退闭包和人工决策点。执行交付专项覆盖设计模块写域绑定、验收命令/探针保留、人工取证、三件套哈希校验以及编辑后重排的字段保持。

根目录 `requirements.lock` 固定运行时直接依赖（含 pytest-cov）；`.github/workflows/ci.yml` 在 Python 3.11/3.12 上执行 `compileall`、`ruff check backend/features/task_planning/engine`、根集成面 `ruff --select E9,F`、平台 + M5 全量回归并带覆盖率棘轮 `--cov=spec2plan --cov-fail-under=60`（2026-12-13 实测基线 64%，随测试补齐上调）；独立 venv 只装 M5 包跑 `tests_standalone`，dev 工具版本在 CI 中显式 pin。M5 API 的访问日志包含 `request_id`、路径、状态和耗时；`/api/v1/health` 与 `/api/v1/task-plans/health` 返回 TaskPlan schema 与生成器版本。

加固不变量（`tests/test_hardening_api.py`）：导入服务端重算审计、不采信客户端结论；冻结前重算；人工放行递增 revision、冻结拒绝、审计 trail 可查询；存储更新在锁内做乐观锁复核（并发写只有一个成功）。
