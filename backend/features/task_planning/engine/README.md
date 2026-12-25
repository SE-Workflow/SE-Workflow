# M5 · 任务分解与编排

从 Studio 的任务与编排页打开 `/tools/planner`。页面、Studio API 和独立 API 共用 [正式工作流](taskplan_service/graph_workflow.py)。任务、交接依赖、三点人日、角色和引用由模型给出。服务端验证它们，人工确认后按工作日历和资源排期。通过最后一次审批才会冻结发布。

## 启动与配置

在仓库根目录使用 Python 3.11+ 和 Node.js 22.20.0+。

```sh
python -m pip install -r requirements.txt
npm ci --ignore-scripts
python app.py
```

只部署独立 API 时，在根目录安装 `python -m pip install "./backend/features/task_planning/engine[api]"`，用 `spec2plan-api` 启动。独立安装的 Python 包不依赖外部规格 CLI 或 Node.js。

模型使用现有加密 Provider 设置和用途路由。环境模式支持 `LLM_BASE_URL`、`LLM_MODEL`、`LLM_API_KEY`，亦可使用相应的 `SPEC2PLAN_LLM_*` 连接变量。`LLM_TEMPERATURE`、`LLM_MAX_TOKENS`、`LLM_TIMEOUT` 控制采样、输出上限和请求超时。未配置时，界面新建 Provider 默认输出上限 16384 token、超时 300 秒；环境 Provider 默认最多输出 65536 token、超时 600 秒。客户端单次输出上限为 65536 token，实际可用额度还受模型服务限制。正式流程不会切换到 Mock。不要将凭证放入规格或工作流请求。可通过环境变量 `M5_CONCURRENCY`（兼容 `TASKPLAN_MAX_CONCURRENT`，默认 2）调整并发槽位数，通过 `M5_MAX_REFINE_REQUESTS`（默认 12）调整局部修复与拆分请求预算。

若任务图生成报 `model_truncated`，系统会自动附带精简提示重试 1 次；若仍截断，请核对任务图生成和修订两条路由的 `max_tokens`（用途路由会覆盖 Provider 的设置），或开启 `"staged_generation": true`（规划页「大型规格分模块生成」）按模块分段生成。修改环境变量后重启服务，在「阶段质量 → 查看阻塞详情」点击「重试当前阶段」，或点击「让模型修复（需人工确认）」由模型给出待确认的完整修复提案。服务不会采用被截断的任务图。

| 用途 | 产物 |
|---|---|
| `spec_semantic_review` | 输入语义审查、阻塞项和警告 |
| `task_graph_generation` | 完整的 [Graph JSON](schemas/graph.v2.schema.json) |
| `task_graph_revision` | 依据反馈修订完整图，或按超限任务返回局部拆分结果 |
| `task_graph_review` | 独立请求，逐条核对实现、依赖、估算和验收 |
| `blocking_repair` | 任意阶段阻塞后的待确认修复提案，或向人工提问 |

独立 API 的 `/api/v1/model-providers` 和 `/api/v1/model-routing` 负责设置管理。`auto` 优先选活动 Provider，正式工作流也支持环境配置。各用途可指定不同模型，或使用同一服务的独立请求。独立复核不等于由两家供应商交叉验证。网页会显示实际请求使用的模型、请求号、耗时和结果。

## 任务粒度与自动拆分

正式工作流通过 `granularity` 指定粒度，默认为 `medium`。首次生成和整图修订的提示词都使用同一套[预设阈值](taskplan_service/granularity.py)。通过 `granularity_mode` 指定拆分和排期规则。未传时，旧字段 `auto_refine: true` 对应 `auto`，关闭或省略对应 `advisory`。

| granularity | 单任务建议人日 | 最多关联需求数 |
|---|---:|---:|
| coarse | 3～10 | 8 |
| medium | 1～5 | 4 |
| fine | 0.5～2 | 2 |

阈值包含边界。低于建议人日仅提示合并，有下级任务的父项交给人工核对。排期前会根据当前图重新计算超限任务，包括超限父项。

| granularity_mode | 生成或模型修订时自动拆分 | 仍有超限任务时，除常规确认外的要求 |
|---|---|---|
| advisory | 否 | 无 |
| auto | 是 | 提交 `oversized_confirmed: true` |
| strict | 是 | `waived_tasks` 列出所有且仅当前超限任务 ID，`waiver_reason` 填写 1～1000 字的理由 |

豁免信息写入 `plan.confirmation` 与 `history`。缺少确认或豁免不完整时返回 400，可补全后按原序号重试。编辑、恢复和重新审查已有图均不自动拆分。任一模式下都可以向 `POST /api/v1/task-plans/workflows/<id>` 提交 `action: "refine"`、`sequence`、`actor` 和 `reason`，从当前图创建新修订。该操作保留原模式，不重新生成整图。冻结版本仍可按原序号查看。

自动拆分和显式 `refine` 共用以下处理流程。

1. 先按唯一验收归属和逐字匹配的唯一上游交付物补齐需求与交接。存在设计映射时保留有效设计、移除无关设计，只补齐唯一对应项。任务和依赖的重复引文可按唯一完整标题路径修复行号。其余能定位到单项的引文、追溯、角色或估算错误只请求修订该项。
2. [分批处理](taskplan_service/refinement_batches.py)根据模型输出上限、预估子任务数及验收场景数分批，每批 1～2 个原任务。每轮只处理开始时已超限的叶子任务，最多两轮。发生截断或无效 JSON 时转为单项请求。可定位的校验错误只重试对应原任务一次。计费、鉴权、限流、网络错误不自动重试。每次生成或修订最多追加 12 次局部请求，含纠错。超出预算或重试失败会阻止排期，保留上一轮完整图。
3. 模型返回每组子任务和组内 `internal_dependencies`。服务端按[原有交接](taskplan_service/task_refinement.py)重建外部依赖。原输入或交付物遗漏时，按输出逐字匹配或唯一入口、出口归属补回。归属不明确时转入局部纠错。每组保留需求、设计、验收编号并集和独占资源。候选图通过结构、依赖、原文、角色和估算校验后才能整轮替换。人日变化超过 25% 或达到轮数上限后仍超限时提示人工核对。最终仍需独立审查和人工确认。
4. 新版排期同时计算原优先级方案和最早可启动任务优先的方案，后者工期更短才采用。两者均遵守依赖、Agent 容量、效率、日历与独占资源。旧版已生成的文档和排期仍按原算法复核，无需迁移。

工作流的 `granularity_report` 区分配置、实际执行状态和跳过原因，记录当前任务数、超限和可拆分数量，以及各批目标、请求 ID、纠错及继承内容。已合并轮次的变更记录随计划写入 `lifecycle.history`。通过 `GET /api/v1/task-plans/workflows/contract` 读取操作文案、粒度预设、处理模式和请求上限。

## 根据诊断与审查证据自动修订

在输入页勾选「根据诊断和审查证据自动修订一次」，或在规格输入 JSON 顶层传入 `"auto_revise": true`。默认关闭。每次 `new`、`generate`、`validate` 或 `revise` 实际生成任务图后，最多额外调用一次整图修订和一次增量复审。手动编辑、回退、文档再生成和单独拆分都不会触发此流程。粒度拆分与生成阶段的格式纠错单独计数。

规格明确要求上线或通过 `"release_required": true` 声明发布范围时，程序检查最终发布门禁、测试验收收口和实际业务依赖路径。开启自动修订后，初始图中已有的发布门禁也纳入检查。程序会回传发布阻塞、已确认的职责重叠、逻辑缺口和不可达前置。至少 6 项任务、测试验收人日占比低于 12% 且缺乏独立集成、回归或整体验收场景证据时也可触发。低占比本身不会阻塞排期。

候选图未通过结构、依赖、追溯或估算校验时保留原图并暂停。通过基础校验后重建阶段投影、重新诊断和独立复审。剩余程序阻塞必须修图，只有独立审查意见可人工裁决。质量页、`history[].auto_revisions` 和 `attempts` 可查看触发证据、请求 ID、图指纹与复验结果。

## 独立审查与人工裁决

冗余边检查保留逐字交接、具体输出和显式映射。其余直连仅在最短替代路径不超过 3 跳、沿途交接均有依据、首尾匹配原交付物与所需输入时提醒。同一任务对有多条交接时，替代路径必须覆盖全部交接。

质量页分别展示独立测试验收阶段人日占比、开发及缺陷修复任务内嵌测试证据占比、具备验证方法的规格验收场景占比，以及独立集成、回归或整体验收任务是否存在。缺少规格基线时场景覆盖率为 `null`。这些指标描述测试计划，实际执行结果需查看测试记录。

首次审查完整任务图。修订、拆分或恢复时，如果基准版本有审查记录，模型会收到前次意见、改动字段与依赖差异。服务端重新验证 DAG，过滤循环误报，将冗余、优化和已直接或传递可达的前置建议降为提醒。逻辑缺口仍需补证或裁决。旧版纯文本意见仅自动排除明确的循环误报。

在「查看阻塞详情」中查看编号、涉及任务和复核依据。只有独立审查阻塞时可以选择「人工裁决并放行」。逐项选择处置方式并填写依据，提交后重验来源、规格、结构、依赖、追溯和估算。通过后回到待确认状态，仍需另行确认排期和审批发布。裁决记录保存在新快照、TaskPlan 和编排文档第 13 节中。

API 动作 `adjudicate` 需要当前 `sequence`、`actor`、`reason`、`confirmed: true` 和 `decisions`。每条包含 `item_id`、`disposition`（`dismiss`、`downgrade_to_warning` 或 `accept_risk`）及 `rationale`。旧版阻塞按顺序编号为 `B1`、`B2` 等。重复或漏裁返回 400。

## 研发全生命周期阶段图

「工作流程图」默认显示任务执行 DAG。切换至「全生命周期阶段图」可查看 15 个标准阶段，点击阶段可查看前后置关系、任务归属依据并跳转到原任务。虚线阶段表示当前规格没有对应任务，计 0 人日。关键路径标记来自实际排期。

服务端从通过门禁的业务图生成只读的 `state.stage_flow`，确认后在 `TaskPlan.stage_flow` 保存含关键路径标记的投影。每个任务仅归入一个阶段。逆向跨阶段依赖记录在 `cross_stage_back_edges` 和告警中，原依赖仍参与排期。投影不进入 Graph、图哈希或 JSON 编辑器。历史计划可缺少该字段，缺少可用投影时仅展示任务执行 DAG。

## 输入标准

1. 在 Studio 选择已冻结需求及已审批设计。后台读取 M1 当前交接、验证版本和审批指纹，在生成、确认和发布时复核。对于旧版只有冻结 SRS 的项目，从原需求页进入，补交明确引用对应 SRS 版本的模块 1 SDD。
2. 粘贴或载入模块 1 标准 SDD 设计规格 Markdown（`# 软件设计规格 SDD-###`、`## 模块划分`、`### DES-###` 模块，含 `**职责**`、`**接口**`、`**依赖模块**`、`**关联需求**` 和 `**验收**`）。这是模块 1 输出的唯一输入标准（`design-v001.md`）。

M5 校验 SDD 文档结构、需求与设计追溯、编号及验收覆盖，拒绝空内容、不可测场景和目录/多文件输入。模块 1 缺失验收可以通过 `acceptance_contract` 按需求补齐；验收场景请在源 SDD 规格中修改。工作流接口只接受 `spec_text` 或已审批的 `handoff` + `spec` 结构化交接，不再支持旧格式文本、外部 CLI 校验或 `files` 映射输入。

## 工作流 API

基础地址为 `/api/v1/task-plans/workflows`。Studio 沿用 `API_ACCESS_KEY`，独立服务沿用 `TASKPLAN_API_KEY`，需要认证时发送 `X-API-Key`。JSON 响应从 `data` 取值，下载接口直接返回文件。

| 请求 | 作用 |
|---|---|
| `GET /contract` | Graph 和 TaskPlan Schema、Agent、阶段顺序与脱敏路由 |
| `POST` 到基础地址 | 提交输入，执行 SDD 格式与语义门禁，成功进入 `ready` |
| `GET /<id>` | 当前快照，添加 `?sequence=N` 查看历史 |
| `POST /<id>` | 提交一次操作，必须带最新 `sequence` |
| `GET /<id>/bundle` | 下载通过整体校验的任务计划 ZIP，支持历史序号 |
| `GET /api/v1/task-plans/schema?version=2` | 机器可读的 [TaskPlan v2](schemas/taskplan.v2.schema.json) |

例如在 Python 中通过 HTTP 异步调用（推荐携带 `?async=1&generate=1` 或请求头 `Prefer: respond-async`，避免长连接阻塞）运行到首次人工确认。

```python
import time
from pathlib import Path
import requests

url = "http://127.0.0.1:5000/api/v1/task-plans/workflows"
spec = Path("backend/features/task_planning/engine/tests/fixtures/sdd/design-v001.md").read_text(encoding="utf-8")
draft = requests.post(
    f"{url}?async=1&generate=1",
    json={"spec_text": spec, "source_name": "design-v001.md"},
    timeout=30,
).json()["data"]
while draft["status"] == "running":
    time.sleep(2)
    draft = requests.get(f"{url}/{draft['id']}", timeout=30).json()["data"]
print(draft["id"], draft["status"], draft.get("problem"))
```

· 操作 `generate` 通过后停在 `waiting_confirmation`。在网站打开 `/result/<id>` 查看任务、引用和审查意见。操作 `confirm` 后才会生成排期与文档，进入 `awaiting_approval`。操作 `approve` 冻结为 `published`。测试数据只能到 `test_approved`。

· `validate` 可带完整新 `input`，`edit` 提交完整 `graph`，`revise` 将修改要求交给模型，`regenerate` 复用原图重新审查。`rollback` 需指定 `restore_sequence` 与 `stage`。恢复会建立新修订，重新验证来源和所有受影响阶段，重新等待人工确认和审批。`cancel` 终止当前草稿。

· 任意阶段阻塞（`status: blocked` 且有 `problem`）后可提交 `repair` 请求模型生成待人工确认的修复提案：`input`、`design`、`semantics` 阶段修复目标为完整 SDD 文本，其余阶段为完整任务图。模型缺少信息时返回问题，状态进入 `awaiting_repair_input`，人工用 `repair_answer` 逐项回答；提案状态为 `awaiting_repair_confirmation`，用 `repair_confirm`（需 `confirmed: true`、`actor`、`repair_id`）应用并自动续跑后续门禁，或用 `repair_reject` 带 `feedback` 打回重新生成，或用 `repair_cancel` 回到原阻塞。确认前不改正式工件；单次修复会话模型调用上限 6 次。带 `run_id` 的模块 1 审批版本不会在 M5 被改写。

· 除初次导入、`generate` 和 `repair` 请求外，操作都需提交 `actor` 和对应说明（`reason`、`feedback` 或 `answers`）。确认、审批、回退、取消和修复确认另需 `confirmed: true`。`sequence` 是快照序号，`revision` 是内容修订号。并发更新返回 409，门禁失败返回 422 和 `data.problem`。模型输出结构错误至多修复两次，环、引文错误、未知角色或审查阻塞均要求人工处理。

· `calendar` 支持 `start_date`、`workdays`（周一为 0）和 `holidays`。`resources` 按 Agent ID 设置 `capacity` 和 `efficiency`。`exclusive:名称` 表示独占资源。依赖为完成后开始，资源等待单独记录，不改写任务依赖。关键路径为按工作日加权的最长逻辑依赖链，总工期另计实际资源等待。

## 交付与兼容性

`task-plan/<plan-id>/` 内包含原始 SDD 文档、`tasks.md`、`orchestration.md` 和 `TaskPlan.json`。编排文档是并列扩展，保留默认产物。文档头记录版本、来源、时间和正文 SHA-256。整体校验重算任务图指纹、逐字引用、追溯矩阵、排期与两份正文，核对清单任务集合。角色、工作量等更改保存在 `lifecycle.history`。读历史快照、下载和恢复均可指定序号。

Studio 版本库位于 `data/plans/graph-versions.sqlite3`。独立服务采用 `TASKPLAN_DATA_DIR`。存储包含规格和模型输出，请按项目权限保护数据库。工作流记录操作者申报的名字和理由，部署时由现有访问控制确定谁能调用 API。

M5 V2 工作流是唯一任务分解与编排入口。旧 V1 Python 接口 `generate_from_spec` / `generate_from_handoff`、`legacy-preview` 协商、离线 CLI 生成入口、旧 `/api/v1/task-plans/from-spec|from-handoff|generate|import|freeze|resequence` 路由和旧 32 位 `plan_id` 结果页均已下线。`spec2plan` 包仅保留 V2 工作流和平台共享引擎依赖的模型、排期、日历与文档渲染能力。新代码使用 `start_workflow` 或上述工作流 API。

## 本地验收

```sh
python -m pytest backend/features/task_planning/engine/tests -q
python backend/features/task_planning/engine/tests/browser_smoke.py
python tests/quality_gate/run_all.py
```

浏览器用例需要本机 Chrome。真实模型验证显式运行 `python backend/features/task_planning/engine/tests/live_graph_smoke.py --export-test-copy`，会产生 API 用量。此命令只发送合成订单 SDD 规格，将服务返回的任务图停在人工确认点。另取同一图的测试副本，模拟确认，导出任务计划包并校验 `TaskPlan.json`。结果在 `data/m5-acceptance/<id>/`。
