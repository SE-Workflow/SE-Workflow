# Idea2Req · 多 Agent 需求分析与方案评审

在命令行或 Studio 输入项目想法，依次完成想法澄清、多方讨论、建设方案、多方评审、需求规格和设计规格。流程支持版本化工件、人工裁决、SQLite 断点续跑和 Markdown／JSON 导出。 [六阶段工作流程与配置](WORKFLOW.md)

Python 状态机控制跨阶段迁移、版本校验和人工门。模型请求复用 AutoGen 模型客户端与结构化网关，历史群聊运行仍使用原 `SelectorGroupChat` 协议。

core 六阶段流程新建运行默认生成 v2 规格和交接包。兼容调用可显式指定 `schema_version: 1`，历史运行按创建时的格式恢复。详见 [v2 规格与交接](WORKFLOW.md#v2-规格与交接)、[页面操作](../../../../docs/guides/m1-phase5.md) 和 [M1 评测与测试板块接口](../../../../docs/guides/m1-benchmark.md)。

## 安装与运行

需要 Python 3.11 或以上。以下命令在项目根目录的 PowerShell 中执行。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe main.py start --mock --non-interactive
```

`--mock` 默认使用大学生课程管理案例，也可通过 `--idea-file` 提交带字段标签的自定义想法。启动后用 `runs` 查询编号，用 `show RUN_ID` 查看待处理工件。 [课程想法](examples/course_idea.txt) · [历史演示记录](examples/demo/README.md)

连接模型服务时，从 `.env.example` 创建 `.env` 并填写 `MODEL_API_KEY`。默认使用 YAML 中的 `deepseek-chat`。OpenAI 兼容服务可配置 `MODEL_NAME`、`MODEL_BASE_URL`，地址通常以 `/v1` 结尾。

```powershell
.\.venv\Scripts\python.exe main.py start
.\.venv\Scripts\python.exe main.py start --idea-file .\examples\course_idea.txt
```

[settings.yaml](config/settings.yaml) 中可配置模型地址、超时、重试、核心澄清字段、议题目标、讨论预算、方案上限、必要评审和复核范围。启动后有效配置与库版本会随运行保存。用 `main.py --config 其他配置.yaml start` 为新运行选择配置。

## 分析深度

新建六阶段流程时，`POST /api/requirements/runs` 可传 `profile`。省略时使用 `config/settings.yaml` 的 `workflow.profile`，传 `null` 时自动判断。可手动指定 `quick`、`standard` 或 `rigorous`。手动选择会保留系统建议和风险提示。分析深度与规格版本相互独立。

- 默认情况下，简短的新项目在 180 字以内且没有明显风险或复杂约束时采用快速分析，其他一般项目采用标准分析。达到 1500 字、涉及高风险或明确要求严格分析时采用严格分析。对应配置为 `quick_max_chars` 和 `rigorous_min_chars`。文档正文计入字数。文档数量阈值 `rigorous_min_documents` 默认为 2，已有项目文件数阈值 `rigorous_min_files` 默认为 100，达到任一阈值时推荐严格分析。
- 快速分析通常聚焦 2 至 3 个议题，标准分析沿用配置，严格分析通常从 4 个议题起并启用需求语义复核。议题上限仍受配置约束。三种深度共用审批、返工预算与版本校验。
- 澄清后会重新检查风险，模型只能建议提高深度。快照中的 `state.profile` 是实际深度，`state.profile_history` 与导出包的 `AnalysisProfile.json` 保存选择记录。顶层 `profile` 仍标识 `core` 或 `compat`。旧快照没有选择记录时沿用原策略。
- 已有项目无论选择哪种深度都必须提供有效项目基线，不能通过指定新项目绕过分析。

## 导入与增量设计

在平台根目录安装更新后的 `requirements.txt`。PDF 使用 pypdf，DOCX 通过 defusedxml 解析正文，不运行宏、不访问外部引用。以下接口也支持 `/api/v1/requirements/` 前缀，版本化响应的结果位于 `data`。

| POST 路径 | 输入 | 结果 |
| --- | --- | --- |
| `/api/requirements/documents` | 表单 `file`，每次一份 MD、TXT、CSV、TSV、JSON、DOCX 或 PDF | `document_id`、文件名、大小、SHA-256、解析时间、分段数 |
| `/api/requirements/projects` | 表单 `file` 为 ZIP，或多个 `files`，文件名包含同一根目录下的相对路径 | `project_id`、基线摘要、清单指纹、处理数量 |
| `/api/requirements/runs` | 原 JSON 参数可增加 `document_ids`、`project_id` 和 `project_kind` | 仍返回 `run_id`。提供文档时可以省略想法。项目编号会自动选择 `existing` |

一次最多绑定 10 份不同文档。单份最多 4 MiB、40 万字，PDF 不超过 300 页。MD、TXT、CSV、TSV、JSON 等文本资料使用 UTF-8。只有图片的 PDF 需要先做文字识别。每段最多 4000 字，按标题、行、段落或页码记录位置。提取调用计入现有阶段预算，恢复时按 `document_cursor` 继续。离线模式识别按名称、目标、用户、范围、约束、验收等标签分行填写的事实。未提取到的内容需要人工澄清。

平台单请求上限为 8 MiB，包含表单开销。目录分批时带上上一批的 `previous_id`（即返回的 `project_id`），使用最后一批的编号创建运行。可传入 `commit` 记录完整提交哈希，ZIP 也接受 Git 归档注释中的提交哈希。未提供时记录为未知。浏览器只传项目目录名和相对路径。提交信息来自导入者或归档，未连接 Git 仓库验证。实际基线由纳入的相对路径和文件内容哈希确定。

静态分析每批处理 100 个文件，最多 5000 个条目、64 MiB 展开内容，跳过超过 1 MiB 的单个项目文件。仅纳入支持的源码、测试、说明和部分依赖清单。跳过隐藏目录、凭据、依赖、缓存和构建产物。ZIP 在内存中读取，拒绝路径穿越、特殊文件、重复路径、加密和异常压缩比。不会运行项目或安装项目依赖。分析按路径、路由、模型名及直接导入关系推断影响范围，需要人工确认动态依赖和回归范围。

输入资料保存在 `data/idea2req_platform/inputs/`。文档保存解析后的文本，项目保存清单与结构线索。上传前请移除敏感资料，自动筛查无法识别所有秘密。选择真实模型时，文档分段用于事实提取，项目只提供有限的结构摘要。快照与规格包含已引用的原文。导出包增加 `Inputs.json`、`DocumentSources.json`，已有项目另含 `ProjectInventory.json` 和 `ProjectImpact.json`；存在数据需求时另含 `DataNeeds.json`，存在初始数据时另含 `DataAssets.json` 与 `data_assets/` 下的数据文件。v1、v2 设计与交接均携带已有项目的变更建议。

想法阶段会把需求文档和运行数据分开判断。带有明显表格/记录结构的文本或 CSV、TSV、JSON 文件会先识别为初始数据候选，不再送去做需求事实抽取；模型根据想法判断系统是否需要这类“已有数据才能成立”的核心场景，并给出字段、用途和必需程度。缺失的数据需求会要求用户上传真实数据、生成示例数据或选择暂不提供，选择会绑定到该次运行和对应数据需求。真实数据与生成数据在想法、需求、设计和交接中区分记录；生成数据明确标记为示例。文件的结构化识别和字段判断只是辅助，想法判断不确定时仍会进入人工澄清。

在想法人工门处理数据需求时，`respond` 的请求体可使用 `data_choices`：每项包含 `need_id` 和 `action`（`provide`、`generate`、`skip`、`not_needed`）。选择 `provide` 时先用 `/api/requirements/documents` 上传真实数据，再把返回的 `input_id` 作为该项的 `input_id`。服务端会校验需求编号和文件引用，同一数据需求的已回答选择不会在后续轮次反复追问。

## 人工操作与结果查询

交互运行在人工门显示允许的操作。选择退出可保留状态。非交互模式先用 `show RUN_ID` 查看 `gate`，提交 `respond` 时使用 `--artifact-id`、`--version` 和 `--revision` 绑定当前工件。编辑草稿时另传 `--content-file`，复议旧决定时传 `--decision DEC-…`。

| 操作 | 作用 |
| --- | --- |
| `clarify` | 补充原始想法缺失的事实 |
| `decide` / `defer` | 裁决当前议题，或带理由延期并登记待决事项 |
| `approve-proposal` / `approve-review` | 确认当前方案与独立评审结果 |
| `edit-artifact` | 用提交的结构化内容创建新版本并重新校验 |
| `approve-design` / `revise-design` | 冻结设计并生成交接，或发起设计修订 |
| `revise-review` | 提交人工整改意见并继续重审 |
| `decide-review --issue REV-…` | 确认具体变更，创建新决定并整改 |
| `approve` | 审批通过门禁的指定规格版本，并冻结该版本 |
| `reject-spec` / `reject-solution` | 填写退回理由，从需求生成或方案建设继续 |
| `revise-spec` | 基于已冻结版本发起修订，重新校验与审批 |
| `cancel` | 取消当前流程并保存已有记录 |

```powershell
$runId = "替换为命令行输出的运行编号"
.\.venv\Scripts\python.exe main.py show $runId
.\.venv\Scripts\python.exe main.py resume $runId
.\.venv\Scripts\python.exe main.py respond $runId approve --by "审批人姓名" --note "已审阅需求规格" --artifact-id SRS-001 --version 1 --revision 56
```

| 查询命令 | 作用 |
| --- | --- |
| `runs` / `show RUN_ID` | 查询历史运行、上下游产物状态、方案与评审版本 |
| `history RUN_ID` / `snapshot RUN_ID 15` | 查询提交、模型调用和快照索引，读取指定快照 |
| `replay RUN_ID --agenda AG-007` | 按原始顺序回看该议题的发言和人工裁决 |
| `compare RUN_ID 1 2` | 查看方案版本的内容差异 |
| `trace RUN_ID FR-001` / `trace RUN_ID DEC-001` | 按需求或决策查询追溯链 |
| `trace RUN_ID RV-001-security` | 查询历史评审对应的整改与需求 |
| `trace RUN_ID AC-FR-001-01` | 按验收编号反查需求 |
| `metrics RUN_ID` | 查看发言、共识、整改、耗时、Token 和异常次数 |
| `export RUN_ID --directory 目录` | 导出阶段产物和历史版本 |

中断后执行 `resume RUN_ID` 恢复。可恢复的模型错误进入 `FAILED` 并保留出错步骤，修复连接或配置密钥后使用 `resume RUN_ID --retry-failed`。默认 SQLite 文件为 `data/workflows.sqlite3`，默认导出目录为 `outputs/<运行编号>/`。运行报告及终端日志的可读时间使用 UTC+08:00，结构化记录保留带时区时间戳。

重试讨论或共识检查时，可以用 `resume RUN_ID --retry-failed --agenda-time-limit 1800` 将当前议题的总时间上限设为 1800 秒。累计耗时计入该上限，已保存的话轮可继续使用。

模型请求超时时，可用 `resume RUN_ID --retry-failed --model-timeout 180` 将这条流程后续单次模型请求的时限设为 180 秒。

下列分批语义复核、方案映射和逐条起草行为适用于历史 `lightweight` / `legacy` 运行。新运行的检查点与预算见 [六阶段工作流程](WORKFLOW.md#配置及恢复)。

语义复核指明具体编号时，程序会按反馈局部修订决策映射或未决事项处理建议。修订处理建议会保留会议记录、事项状态和决策人。检查内容相同的成功批次可以跨版本复用。方案用尽自动重写次数后，`resume RUN_ID --retry-failed` 可继续这类局部修复。其他已通过结构规则的保存版本可以重新执行语义复核。

方案映射先在本地检查全部决策和未决事项，再分批复核决策、代表性未决事项和本次修订的未决事项。可拆分的批次超时后会自动拆小，每批结果与拆分进度单独保存。硅基流动的 DeepSeek-V4.1-Flash 在仅复核未决事项时使用 768 token 思考预算。用 `resume RUN_ID --retry-failed` 可继续尚未完成的批次，并沿用已保存的反馈。

方案生成时，主方案方向、可选备选的取舍、各方案细节、映射及各批未决事项的处理建议都会分别保存。恢复时继续完成尚未提交的部分。

需求规格从已通过评审的方案编写。产品概述、需求背景、约束、假设、交互说明和技术方案分别取用相关章节，生成后逐节保存到 SQLite。每次模型请求只生成一条 FR 或 NFR 的正文，程序从已校验的提纲写入名称、类别、来源和方案章节。条目回复无法解析、未通过字段校验或被截断时，改用逐行字段格式重试，仍检查全部必填字段。提纲、已完成条目和语义复核结果单独保存。用 `resume RUN_ID --retry-failed` 从未完成的步骤继续。

## 系统架构

```mermaid
flowchart LR
    Operator[操作者] --> CLI[命令行与人工节点]
    CLI --> Workflow[工作流状态机]
    Workflow --> Board[FlowState 共享状态]
    Workflow --> Rules[共识与质量门禁]
    Workflow --> Group[SelectorGroupChat 议题团队]
    Workflow --> Review[产品、技术与必要专项评审]
    Workflow --> Stages[澄清、方案、需求 Agent]
    Group --> Gateway[模型调用与 Pydantic 校验]
    Review --> Gateway
    Stages --> Gateway
    Config[YAML 与 dotenv] --> Workflow
    Gateway --> Model[OpenAI 兼容服务或 MockModelClient]
    Board --> DB[(SQLite 状态与事件快照)]
    DB --> Reports[Markdown、JSON、回放与追溯]
    Reports --> CLI
```

## 工作流

轻量模式依次完成四项核心澄清、关键议题、主建设方案、产品与技术独立评审、SRS 校验和最终审批。复杂项目按实际取舍增加议题、备选或专项评审。可定向修复的问题在局部复核后继续，涉及已确认事项的变更需要人工裁决。流程图和配置见 [完整工作流程](WORKFLOW.md)。

## Agent 与数据

| 阶段 | 角色 |
| --- | --- |
| 澄清 | IdeaClarifier 核对来自用户的原文依据，整理补充问题 |
| 议题讨论 | Chair 控议程并归纳，Proposer 提案及修订，Critic 核对风险，DomainExpert 检查约束，UserAdvocate 检查用户路径，ConsensusChecker 复核证据 |
| 方案 | SolutionArchitect 编写并修订两种以上备选，TechnicalExpert 与 BusinessExpert 提供独立建议 |
| 评审 | 产品与技术独立评审，按风险加入安全、成本或合规 |
| 规格 | RequirementsEngineer 编写规格，RequirementsValidator 校验覆盖、范围和验收 |
| 人工节点 | 命令行操作者补充信息、裁决、退回和审批 |

角色提示词在 [prompts](prompts/)，每次调用同时提供对应的 Pydantic JSON Schema。

| 核心数据结构 | 内容与关系 |
| --- | --- |
| `FlowState` / `IdeaBrief` | 原始想法、原文引用、关键信息缺口、阶段与各产物版本 |
| `AgendaItem` / `Utterance` / `MeetingRecord` | 话轮、发言人、提案版本、立场、引用和终止原因 |
| `ConsensusRecord` / `OpenIssue` / `Dissent` | 决策、发言依据、保留异议与待决事项 |
| `SolutionProposal` / `SolutionOption` | 方案版本、备选、共识到章节的映射和整改响应 |
| `IssueReviewResult` / `Scorecard` / `RemediationItem` | 问题等级、原文证据、复核和整改要求 |
| `RequirementsSpec` / `TraceabilityMatrix` | FR／NFR、方案与评审、来源 ID、验收用例、反向索引 |
| `HumanDecision` | 操作者、时间、操作对象、版本和人工说明 |

编号在同一运行内引用。实时发言和阶段状态在一个 SQLite 事务中提交。每轮保存 AutoGen 团队快照，续跑时从已提交发言重建本轮，仅调度剩余话轮。回放读取历史记录，重试可重新发出尚未提交的请求。

## 目录

```text
main.py                 命令行入口
idea2req/
  cli.py                操作入口、输出与恢复
  schemas.py            数据契约与共享状态
  config.py             YAML 配置与环境变量
  model.py              AgentChat 模型调用、校验与有限重试
  idea.py               原文核验、关键缺口和议程校验
  data_assets.py        运行数据需求、数据文件识别与数据资产收敛
  discussion.py         议程调度、群聊、共识检查
  workflow.py           五阶段编排
  state_machine.py      合法状态边与人工等待状态
  evaluation.py         方案映射、评审依据与问题门禁
  planning.py           方案上下文与未决事项分批
  specification.py      需求规格上下文、提纲校验与复核批次
  traceability.py       追溯矩阵、审查与逆向查询
  approval.py           SRS 内容指纹与交接门禁
  human.py              人工操作与审批
  store.py              SQLite 事务、历史快照与回放数据
  reports.py            Markdown／JSON 导出及运行指标
  mock.py               课程案例的模拟模型
prompts/                18 个独立角色提示词
config/settings.yaml    模型设置和阶段门槛
examples/               示例输入及已执行的导出产物
tests/                  Mock ModelClient 与本地 HTTP 响应测试
```

## 测试与适用范围

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

如果执行环境限制系统临时目录，可用 `--basetemp` 指定工作区内一个新的测试目录。

```powershell
$testDir = Join-Path ".pytest_cache" ([guid]::NewGuid().ToString("n"))
.\.venv\Scripts\python.exe -m pytest -q --basetemp $testDir
```

测试使用 Mock 模型或本地 HTTP 假服务。轻量流程用例覆盖核心澄清、可变议程、提前共识、单方案和备选、独立评审、定向整改、人工裁决、审批与冻结。历史用例继续覆盖旧方案、评分、数据读取和断点恢复。正式 TaskPlan 接入由仓库根目录的 Studio 和后端测试验证。
