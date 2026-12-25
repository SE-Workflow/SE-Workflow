# Idea2Req 六阶段工作流程

## 当前默认流程

```mermaid
flowchart LR
    I[想法] --> D[多方讨论] --> P[建设方案] --> R[多方评审] --> S[需求规格] --> G[设计规格]
    R -->|内容返工| P
    R -->|人工裁决后复议| D
    G -->|确认来源变更| S
    G -->|人工批准| T[TaskPlan 工作台]
```

1. 在 `/requirements` 填写原始想法。离线 Mock 可点击「填入课程案例」，或按「名称、目标、用户、范围、验收」每行填写一个字段。需要补充时，页面显示缺失的关键问题和已校验原文。
   想法分析同时判断核心场景是否需要一批已有数据。已上传的记录型文件会先被识别为初始数据，不交给需求文档抽取；缺少必需数据时，用户可选择上传真实数据、生成示例数据或暂不提供。生成数据会标注为示例，并随后续需求、设计和交接保留其来源状态。
2. 讨论按议题保存候选、发言、异议和决策。程序根据同一提案的表态判断是否收敛。达到上限、发现关键信息缺口或多轮无增量时等待裁决。已形成的 `AG`、`DEC` 和 `OI` 编号在历史版可查。
3. 在人工门审阅建设方案。独立评审用当前方案章节和证据定位问题。重大或阻塞问题须解决。局部整改生成新的方案版本，复审使用修改章节和未结问题。涉及关键决策时，操作者可选择复议对应决定或重新核对想法。
4. 审批前可在方案、需求或设计页点击「载入为修订草案」，编辑 JSON 后提交校验。载入历史版会基于其内容建立新版本。需求通过结构、追溯和验收校验后可冻结。需求与设计分别确认。
5. 在设计页核对 `FR/NFR → DES` 和验收依据，批准后打开任务编排工作台。工作台自动加载上游版本，点击「开始任务分解」才生成计划。修订上游会让既有计划显示原版本提示，便于人工核对。

## 配置及恢复

新运行使用 [settings.yaml](config/settings.yaml) 的 `workflow.mode: core`。快照保存有效配置，`lightweight` 与 `legacy` 历史运行按原协议续跑。CLI 与 Flask 共用运行状态和审批规则。

| 配置 | 默认 | 行为 |
| --- | --- | --- |
| `required_core_fields` | `goals, target_users, scope, success_criteria` | 需要原文证据或人工明确裁决的澄清字段。 |
| `max_idea_clarification_rounds` | `2` | 想法澄清中用户回答的累计轮次上限。达到上限后，未解决的阻塞项降级为非阻塞待确认事项，避免反复追问。已回答字段的问题会按结构化回答确定性关闭。 |
| `target_min_topics` / `target_max_topics` | `3` / `5` | 议程目标范围。涉及关键取舍时由 `allow_topic_expansion` 允许增加。 |
| `max_discussion_rounds` / `max_unchanged_rounds` | `3` / `2` | 单议题轮次与连续无新增信息的上限。独立角色意见存在分歧时才启动质疑。 |
| `recent_discussion_turns` / `full_discussion_context` | `4` / `false` | 默认保留当前候选、未结异议和近期相关发言。完整记录在会议档案。 |
| `max_review_revisions` / `max_validation_revisions` | `2` / `2` | 限制自动方案返工和需求修订。达到上限时保留稿件，交人工处理。 |
| `max_stage_calls` / `max_context_chars` / `max_output_tokens` | `300` / `500000` / `10000` | 阶段请求次数、单请求字符数与输出上限。字符预算包含任务、提示词和 Schema，Token 来自模型用量回执。 |
| `max_agenda_tokens` | `2000000` | 每个讨论议题的 Token 上限。 |
| `proposal_confirmation` / `requirements_semantic_review` | `true` / `false` | 方案人工门与附加的模型语义复核开关。确定性追溯、需求审批和设计审批始终执行。 |
| `model.timeout_seconds` / `model.retries` | `90` / `2` | 每次请求时限及有限的失败／无效输出修复。 |

在 Web 中用「重试／恢复流程」继续已保存节点。CLI 用 `show RUN_ID` 查 `gate`，然后提交 `respond RUN_ID ACTION --by 操作者 --note 说明 --artifact-id 工件编号 --version 版本 --revision 修订号`。`resume RUN_ID` 从提交点继续。失败时可传 `--retry-failed`，以及 `--model-timeout`、`--max-stage-calls` 或 `--max-context-chars` 以重试预算受限的节点。

## Core 返工与人工重开

下列参数位于 `settings.yaml` 的 `workflow`。启动后以运行快照为准。自动返工按进入整改节点的次数计费，网络重试和从中断节点继续执行沿用原轮次。

| 配置 | 默认 | 作用 |
| --- | --- | --- |
| `max_issue_attempts` | 2 | 单个问题可自动修复的次数 |
| `max_review_revisions`、`max_validation_revisions`、`max_design_revisions` | 各 2 | 方案评审、需求校验、设计校验分别计数 |
| `max_auto_revisions` | 6 | 整个运行的自动返工总数 |
| `max_stalled_revisions` | 2 | 连续未验证关闭问题的自动轮数达到上限后转人工 |
| `max_human_reopens` | 1 | 按重开的目标阶段分别计费 |

方案独立复审跟踪原意见编号和修改章节。程序校验只在对应检查实际运行通过、关联编号仍存在时关闭原问题。自动修复无法处理需求变更时，在设计审批门交给用户决定。阻断问题未关闭时不提供对应批准操作。批准非阻断意见时记录决定编号与涉及的问题。

退回想法、复议讨论、拒绝方案或评审、退回需求或设计、完成后重开都记录原因和预算变化。直接编辑当前草案仍需创建新版本并校验，不消耗人工重开额度。两类操作均保留已使用的自动额度。

每轮修订从快照重新组装原文、澄清、确认事实、决策、约束、验收条件、问题和证据、版本差异及失败记录。模型请求过大时先移除最近发言正文并保留引用。如果仍超限，保存为可恢复失败并暂停。核对材料后可用 `resume RUN_ID --retry-failed --max-context-chars N` 指定新的字符上限。

运行详情中的 `state.issue_ledger` 保存问题明细，`metrics.loop_usage` 和 `metrics.loop_budget` 展示次数、最近进展、停止原因和余额。阶段迁移与人工决定沿用现有事件记录。导出文件包含 `IssueLedger.json` 和 `Metrics.json`。旧运行保留原有计数，历史中未记录的问题和人工操作预算不做推断。

## 工件与 HTTP 接口

早期以文件保存的记录依赖数据库旁的 `workflows.sdd-history`。导出时按运行编号定位本地历史目录，逐文件校验 SHA-256。仅有归档文件、没有结构化需求与设计的已完成记录可只读查阅。评审和交接清单展示已保存的元数据，不签发新的交接凭据。

| 请求 | 返回 |
| --- | --- |
| `GET /api/requirements/runs/<id>` | 六阶段状态、`actions`、当前 `gate` 和交接链接。 |
| `POST /api/requirements/runs/<id>/respond` | 提交 `action`、`actor`、`note` 及 `gate` 中的 `artifact_id`、`version`、`revision`。编辑另提交 `content`。复议可传 `decision_id`。 |
| `GET /api/requirements/runs/<id>/artifacts` | 工件目录、输入版本、校验和审批状态。 |
| `GET /api/requirements/runs/<id>/artifacts/<kind>/<version>` | Markdown、结构化内容和可编辑的内容字段。用 `?format=md` 或 `?format=json` 下载。 |
| `GET /api/requirements/runs/<id>/artifacts.zip` | 历史工件、决策与评审账本、需求及设计追踪、交接文件和运行统计。 |

统一 API 提供对应的 `/api/v1/requirements/…` 路径。每版产物保留上游编号，回退或修改会把受影响的产物标记为 `stale`。连续编辑用新版本重新校验，审批始终针对已查看的工件与运行修订。

## v2 规格与交接

core 的 Mock 和真实模型运行默认使用 v2，快速、标准、严格三种分析深度共用同一格式。Web 创建接口 `POST /api/requirements/runs` 及其别名 `/api/v1/requirements/runs` 接受整数 `schema_version`，显式请求 1 可创建兼容运行。CLI 读取 `workflow.spec_schema_version`。旧工作流模式沿用 v1。恢复时以运行快照为准，缺失版本字段的旧快照按 v1 处理。重试同一请求编号时，省略版本可取回原运行，显式指定冲突版本会被拒绝。

运行指标的 `stages` 按想法、讨论、方案、评审、需求和设计记录用量、耗时、版本、指纹及问题处理情况。阶段 ZIP 另含 `StageMetrics.json`。已完成的 v2 交接导出 `M1Evidence.json`，将运行编号、修订号、交接指纹与十份 JSON 文件的 SHA-256 绑定。校验方法见[离线评测说明](../../../../docs/guides/m1-benchmark.md)。

```json
{
  "mode": "mock",
  "schema_version": 2,
  "idea": "名称：物品借还\n目标：追踪记录\n用户：社团成员\n范围：登记借用、确认归还\n验收：能查询未归还物品"
}
```

### 数据与审批

- `RequirementsSpecV2` 沿用 `requirements[].details` 和 `tests`。条目补充验证方法、操作探针、证据要求、关联决策、版本和状态。审批时同步冻结条目。验证描述是计划，M1 不执行被设计项目的命令。
- `DesignSpecV2` 由程序固定章序。目标与范围、架构、模块契约、接口、数据、非功能目标、验证计划、决策和风险分别来自结构化字段。`sections` 只保存流程、规则、安全、失败恢复和测试策略五类正文。模型不能指定章节编号。模块契约按模块保存检查点。没有独立接口或实体的模块必须说明理由。新建项目的基线章节标注 `not_applicable`。已有项目的基线与影响分析由 Phase 4 接入。
- 每条验收用例对应一个验证计划。需求编号关联验收编号和设计模块，模块关联接口、数据、验收及来源。设计校验检查冻结版本与指纹、引用、覆盖、依赖和豁免。程序校验通过后，独立设计复核须引用对应模块和需求的原文。可修复项沿用返工预算，冲突转人工。复核结果绑定设计指纹，重新编辑后必须复核新版本。
- 编辑时使用工件接口返回的 `editable`。可以修改内容，不能增删字段、章节或结构化条目，不能直接改来源、模块键和需求绑定。结构性调整可通过现有退回操作处理。

### 下载与下游

运行详情中的 `state.schema_version` 表示规格格式，与 HTTP 路由的版本独立。沿用 `spec.json`、`spec.md`、工件版本接口和 `artifacts.zip`。v2 压缩包新增按设计指纹索引的 `DesignReviews.json`。审批完成后，`handoff.json` 保留原有 `design_content`、`design_modules`、`traceability`、`acceptance_criteria`，补充以下数据。

| 字段 | 用途 |
| --- | --- |
| `schema_version`、`design_contracts` | 版本和完整结构化设计 |
| `requirement_acceptance`、`verification_plan`、`evidence_refs` | 需求到验收及验证计划的映射、来源证据 |
| `project_impact`、`risks_and_open_items` | 项目基线、风险、假设与未决事项 |
| `requirements_approval_id`、`requirements_digest`、`design_approval_id`、`design_digest` | 双版本审批和内容指纹 |

任务分解页面的上下文接口继续返回模块摘要。实际生成任务时，Studio 通过原有 `design_bundle` 读取审批后的完整交接包。下游独立判定执行及发布条件，场景描述本身不构成可执行测试证据。

## 历史轻量流程参考

Idea2Req 将一段项目想法转化为可验收、可追溯的软件需求规格（SRS）。每次运行保留澄清记录、议题决策、方案版本、评审和验收用例。操作者批准当前规格后，程序冻结该版本。

## 流程总览

命令从 `main.py` 进入，Studio 使用同一个 Python 状态机。AutoGen 调度必要角色，模型网关按 JSON Schema 校验回复。SQLite 保存状态、评审和人工决定。 [编排](idea2req/workflow.py) · [状态机](idea2req/state_machine.py)

```mermaid
flowchart TD
    Idea["用户想法和补充"] --> Core{"核心信息足够讨论"}
    Core -->|缺关键条件| Clarify["追问关键缺口"]
    Clarify --> Idea
    Core -->|足够| Agenda["提取有实际取舍的议题"]
    Agenda --> More{"还有议题"}
    More -->|有| Debate["提案与必要角色表态"]
    Debate -->|达成共识或可延期| Record["记录 DEC 或待定事项"]
    Debate -->|仍有异议且有预算| Debate
    Debate -->|缺关键资料或未达成决定| Decide["人工裁决议题"]
    Decide --> Record
    Record --> More
    More -->|没有| Proposal["生成主方案，有重大取舍时附备选"]
    Proposal --> Map{"原文和决策映射有效"}
    Map -->|可修复| Patch["定向修改方案章节和映射"]
    Map -->|修订预算用尽| Failed["记录失败并保留快照"]
    Map -->|通过| Review["产品与技术独立评审，按风险增加专项"]
    Review --> Gate{"必需评审齐全且阻断已关闭"}
    Gate -->|局部问题| Patch
    Gate -->|修改确认事项或用尽整改预算| Arbitration["人工裁决或提供整改方向"]
    Arbitration --> Patch
    Patch --> Map
    Patch -->|局部无法维持一致性| Proposal
    Gate -->|通过| Spec["生成单份 SRS 与追溯矩阵"]
    Spec --> Validate{"SRS 完整性与语义复核"}
    Validate -->|可修订| Spec
    Validate -->|修订预算用尽| Failed
    Validate -->|通过| Approve["人工审批已查看版本"]
    Approve -->|退回规格| Spec
    Approve -->|退回方案| Patch
    Approve -->|通过| Freeze["记录审批与内容指纹并冻结"]
    Freeze -->|发起修订| Spec
    Freeze --> Handoff["校验已冻结版本、审批和阻断项"]
    Handoff --> TaskPlan["正式 TaskPlan"]
```

## 启动与配置

项目需要 Python 3.11 或以上版本。首次在项目根目录运行时，创建虚拟环境并安装依赖。已有 `.venv` 时，可直接设置下面的 `$projectPython` 并运行项目。

```powershell
python -m venv .venv
$projectPython = '.\.venv\Scripts\python.exe'
& $projectPython -m pip install -r requirements.txt
```

使用模型服务时，在 `.env` 或环境变量中设置 `MODEL_API_KEY`。仓库默认 YAML 使用 `deepseek-chat`。可用 `MODEL_NAME` 和 `MODEL_BASE_URL` 配置 OpenAI 兼容服务。`start` 支持终端输入、`--idea` 文本和 `--idea-file` UTF-8 文件。`--mock` 使用内置课程管理案例和模拟响应。 [.env 模板](.env.example) · [默认配置](config/settings.yaml)

```powershell
& $projectPython main.py start --idea-file .\examples\course_idea.txt
```

启动后生成一个 `run_id`，并保存模型模式、有效配置和依赖库版本。可用 `main.py --config <配置文件> start` 为新运行选择配置。`--non-interactive` 可让 `start` 和 `resume` 在人工节点保存并返回，便于从终端另行提交操作。 [命令定义](idea2req/cli.py)

## 默认设置

```yaml
workflow:
  mode: lightweight
  required_core_fields: [goals, target_users, scope, success_criteria]
  max_idea_clarification_rounds: 2
  target_min_topics: 3
  target_max_topics: 5
  allow_topic_expansion: true
  max_discussion_rounds: 3
  max_review_revisions: 2
  max_validation_revisions: 2
proposal:
  max_option_count: 2
review:
  default_reviewers: [product, technical]
  partial_revision: true
  partial_recheck: true
```

`target_min_topics` 和 `target_max_topics` 是议程目标。简单项目可低于目标，超过目标上限须允许扩展并给出原因。`max_option_count: 1` 可以限制生成数量。`default_reviewers` 必须包含产品与技术。可加入常驻专项评审，发现重大风险时还会动态增加安全、成本或合规角色。配置随运行快照保存。 [settings.yaml](config/settings.yaml)

旧快照缺少 `workflow.mode` 时按 `legacy` 续跑。显式设置 `workflow.mode: legacy` 可运行原来的八类议题、双方案和评分流程。完备度门槛、投票和裁决配置，以及 `review.weights`、`review.threshold`、`review.max_spread` 仅在旧模式使用。

## 各阶段的输入、处理和产物

### 1. 澄清与议程

核心字段默认为项目目标、目标用户、首版范围和验收口径。仅对影响范围、关键约束、验收或重要技术决策的缺口发问。已确认事实保留用户原文。合理假设和待确认事项分别记录。用户可以补充或更正事实，轻量流程的完备度用于展示。 [澄清规则](idea2req/idea.py)

### 2. 讨论与决策记录

八类主题用于内部检查。默认筛选 3–5 项实质取舍，也允许空议程。轻量流程省去主持人逐项开场和归纳。必要角色均明确接受、共识复核有依据时，当轮结束。续轮只处理实质分歧。缺少关键资料或达到限制时保存依据并请求人工处理。 [讨论规则](idea2req/discussion.py)

`DEC-*` 保留议题、参与者、依据、状态、相关约束、假设和后续影响。人工批准的变更创建新决定，原有记录标为已替代。可延期的待定项以 `OI-*` 保留负责人和建议。 [人工决策](idea2req/human.py)

### 3. 主方案与映射

`options` 保持列表结构，默认一套主方案并自动选为评审对象。出现重大取舍或用户要求备选时，可以生成第二套方案，同时记录扩展原因、实际比较和推荐理由。 [方案编排](idea2req/workflow.py)

`decision_links` 与 `source_links` 将有效决定和用户原文分别连接到稳定章节 ID，例如 `A.acceptance`。结构规则验证来源、章节、覆盖和引用原文。语义复核判断实际章节是否落实相关决定和原文。 [映射规则](idea2req/planning.py)

### 4. 独立评审与定向整改

产品和技术独立审查。重大安全、成本或合规风险会触发专项评审。`blocking` 问题必须关闭，`non_blocking` 和 `suggestion` 保留供后续处理。映射有效、必要角色齐全且阻断关闭时放行。模型调用和解析失败保存为可恢复状态。 [评审门禁](idea2req/evaluation.py)

局部整改只提交受影响的章节或映射。复核按实际变更、共用决定和依赖章节确定范围，并验证原意见是否确实关闭。映射验证复用输入相同的成功批次。变更目标、范围、约束、验收或决定时，人工节点显示原文、修改建议、原因、章节和影响。 [整改规则](idea2req/planning.py)

### 5. SRS 校验

先校验需求提纲，再分节生成规格正文、逐条生成 FR 和 NFR。需求可以引用已确认决定和用户原文，必须连接实际方案章节和可复验的验收用例。程序检查编号、验收、追溯以及阻碍交接的待确认事项。独立校验检查需求、范围、交互设计、数据与接口和已评审方案是否一致。 [规格校验](idea2req/specification.py) · [追溯](idea2req/traceability.py)

### 6. 审批、冻结与 TaskPlan

通过校验的草案保存内容指纹。审批指定操作者实际查看的版本并比对指纹。审批号、同一内容指纹和冻结状态原子保存。正式 TaskPlan 校验冻结、审批记录、版本、指纹、SRS 完整性和交接阻断项。Mock 有单独的演示路径。 [审批校验](idea2req/approval.py) · [Studio 交接](../integrations/se_workflow_studio/source.py)

| 人工节点 | 操作 | 下一步 |
| --- | --- | --- |
| 澄清 | `clarify` | 补充关键事实 |
| 讨论裁决 | `decide` 或对非关键事项 `defer` | 保存决定或待办 |
| 评审裁决 | `decide-review --issue REV-…` | 创建新决定并整改 |
| 评审待处理 | `revise-review` | 提供整改方向并重审 |
| SRS 审批 | `approve --version N` | 冻结已查阅的规格 |
| SRS 审批 | `reject-spec --version N` 或 `reject-solution --version N` | 整改并提交新规格 |
| 冻结后修订 | `revise-spec --version N` | 创建新版本并重新校验和审批 |
| 可取消的阶段 | `cancel` | 保留运行记录并结束 |

CLI 同时要求 `--by` 与 `--note`，自动阶段使用 `resume` 继续。历史双方案和旧评审可直接读取。缺少内容指纹的旧冻结规格可在原运行发起 `revise-spec`，审批新版本后交接。旧记录继续可读。 [命令说明](README.md)

## 断点保存与恢复

默认 SQLite 文件是 `data/workflows.sqlite3`。状态迁移、模型调用记录、已完成发言、方案与需求的分步结果、复核批次和人工决定都会保存。每次提交同步更新当前状态和历史快照。续跑时，程序从最后一次已提交状态恢复，已保存的话轮、结果和批次可继续使用。 [SQLite 存储实现](idea2req/store.py)

- **主动中断或退出。** 按 Ctrl+C 中断后，用 `resume RUN_ID` 继续。人工提示处直接回车会保留待处理状态。
- **模型请求失败。** 默认单次请求时限为 90 秒，配置的重试上限为 2 次。请求用尽重试仍失败时，程序保存 `FAILED` 和出错阶段。修复服务或凭据后，用 `resume RUN_ID --retry-failed` 继续可恢复的步骤。`--model-timeout 180` 可将该运行后续单次请求时限设为 180 秒。重试讨论或共识检查时，`--agenda-time-limit 1800` 可调整当前议题的总时限，已花费的讨论时间计入其中。
- **方案映射修订用尽。** 已保存的方案若仍符合本地结构规则，`--retry-failed` 可以重新执行语义复核，或根据留存的具体编号启动局部修复。 [重试入口与限制](idea2req/workflow.py)

## 导出与查询

默认报告目录为 `outputs/<运行编号>/`。流程到达人工节点或终止状态时，程序按已提交的状态导出已有产物。 [导出实现](idea2req/reports.py)

| 文件 | 内容 |
| --- | --- |
| `Run.json`、`Metrics.json` | 当前阶段、配置和版本，以及阶段耗时、发言数、Token 和调用异常等 |
| `IdeaBrief.json` | 带原文依据的想法摘要、信息缺口和假设 |
| `MeetingRecord.md`、`MeetingRecord.json`、`OpenIssues.md` | 议程、发言、决策、异议、未决事项及处理建议 |
| `SolutionProposal-vNNN.md` / `.json`、`Scorecard-vNNN.md` / `.json` | 各版建设方案、评审结果、证据、整改要求和响应 |
| `RequirementsSpec.md` / `.json`、`RequirementsSpec-vNNN.md` / `.json` | 最新规格与各历史版本，包含状态和审批记录 |
| `TraceabilityMatrix.md` / `.json` | 最新规格的正反向追溯关系和历史评审整改路径 |
| `HumanDecisions.json` | 操作者、时间、处理对象和理由 |
| `DataNeeds.json`、`DataAssets.json`、`data_assets/` | 运行时数据需求的判断结果、来源状态，以及用户提供或生成的真实/示例数据文件 |

以下子命令都通过 `main.py` 执行。查询自定义数据库时，在子命令前传入 `--db <路径>`。 [查询命令](idea2req/cli.py)

| 子命令 | 用途 |
| --- | --- |
| `runs`、`show RUN_ID` | 列出运行或查看指定运行的阶段、可用操作与产物版本 |
| `history RUN_ID`、`snapshot RUN_ID 15` | 查看提交事件或读取指定修订号的完整快照 |
| `replay RUN_ID --agenda AG-005` | 按原始顺序查看指定议题的发言和人工裁决 |
| `compare RUN_ID 1 2` | 比较方案 v1 和 v2 的内容 |
| `trace RUN_ID AC-NFR-001-01` | 按需求、决策、评审或验收编号查看追溯链 |
| `metrics RUN_ID`、`export RUN_ID --directory <目录>` | 查看指标或将当前可用产物及历史版本导出到指定目录 |

## 课程管理案例

在项目根目录运行内置模拟案例，复制本次命令输出中的运行编号。`runs` 也可用于查询运行编号。 [示例输入](examples/course_idea.txt) · [示例运行记录](examples/demo/README.md)

```powershell
& $projectPython main.py start --mock --non-interactive
$runId = '替换为本次运行编号'
& $projectPython main.py show $runId
& $projectPython main.py compare $runId 1 2
& $projectPython main.py trace $runId AC-NFR-001-01
```

轻量案例由技术评审发现本地清空缺少确认和取消计划通知的处理。局部整改只修改 `A.risks`，可以追溯到 `NFR-001` 和 `AC-NFR-001-01`。仓库的 [旧版演示](examples/demo/README.md) 保留原有双方案和评分记录。

模拟运行生成 4 条功能需求、7 条非功能需求和 11 个验收用例，停在 `HUMAN_APPROVAL`。查看 `outputs/<运行编号>/RequirementsSpec.md` 后，可对示例的需求 v1 执行审批。`show` 随后会显示 `COMPLETED` 和 `frozen`。 [示例需求规格](examples/demo/RequirementsSpec.md)

```powershell
& $projectPython main.py respond $runId approve --by '审批人姓名' --note '已审阅需求规格 v1' --version 1
& $projectPython main.py show $runId
```

## 课程案例离线对照

基线为重构前的 `1729caf`。两次运行使用同一份课程需求、内置 Mock 响应、等价的人工审批和独立 SQLite 数据库。通过 Studio 来源路由同步 SRS，由 TaskPlan 后端使用本地模拟 HTTP 响应完成任务分解和计划校验。

| 指标 | 基线 | 轻量流程 |
| --- | ---: | ---: |
| 澄清问题 | 0 | 0 |
| 议题／实际轮次 | 8／9 | 3／4 |
| 每版方案数／每轮评审角色 | 2／5 | 1／2 |
| Idea2Req 模型调用 | 124 | 58 |
| Idea2Req 模拟 Token | 114,669 | 43,334 |
| 人工暂停／自动整改 | 1／1 | 1／1 |
| 单次端到端耗时 | 7.715 秒 | 3.895 秒 |
| 有效决定映射 | 8／8 | 3／3 |
| SRS 需求与验收用例 | 4 FR、7 NFR、11 用例 | 4 FR、7 NFR、11 用例 |
| TaskPlan 校验通过的任务 | 11 | 11 |

两版规格均通过校验，保留四项核心功能、移动端本地存储、手动录入、校方接入限制和通知授权约束。样例在两次运行时已给齐核心信息。耗时取自两次离线运行，Token 由 Mock 客户端估算。
