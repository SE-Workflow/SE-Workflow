# Idea2Req · 多 Agent 需求分析与方案评审

在命令行输入项目想法，依次完成需求澄清、议题讨论、备选方案设计、独立评审和需求规格生成。流程支持人工裁决、指定版本审批、SQLite 断点续跑和 Markdown／JSON 导出。

群聊采用 AutoGen AgentChat 0.7.5 的 `SelectorGroupChat`，跨阶段的回退和人工节点由 Python 状态机控制。 [AutoGen 群聊文档](https://microsoft.github.io/autogen/stable/user-guide/agentchat-user-guide/selector-group-chat.html) · [AutoGen 状态保存文档](https://microsoft.github.io/autogen/stable/user-guide/agentchat-user-guide/tutorial/state.html)

## 安装与运行

需要 Python 3.11 或以上。以下命令在项目根目录的 PowerShell 中执行。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe main.py start --mock --non-interactive
```

`--mock` 使用大学生课程管理案例和固定的模拟模型响应。启动后用 `runs` 查看运行编号。样例的原始描述和预置补充材料在 [course_idea.txt](examples/course_idea.txt)，本次执行产物在 [演示记录](examples/demo/README.md)。

连接模型服务时，从 `.env.example` 创建 `.env` 并填写 `MODEL_API_KEY`。默认使用 YAML 中的 `gpt-4o-mini`。OpenAI 兼容服务可配置 `MODEL_NAME`、`MODEL_BASE_URL`，地址通常以 `/v1` 结尾。

```powershell
.\.venv\Scripts\python.exe main.py start
.\.venv\Scripts\python.exe main.py start --idea-file .\examples\course_idea.txt
```

[settings.yaml](config/settings.yaml) 中可配置模型地址、超时、重试、信息完备度、讨论预算、投票规则、评审权重和修改上限。启动后有效配置与库版本会随运行保存。用 `main.py --config 其他配置.yaml start` 为新运行选择配置。

## 人工操作与结果查询

交互运行会在需要输入时显示可用操作。选择退出可保留状态。加 `--non-interactive` 可在人工节点直接返回，并用 `respond` 提交操作。`approve`、`reject-spec` 和 `reject-solution` 都需要指定已查看的需求版本。

| 操作 | 作用 |
| --- | --- |
| `clarify` | 补充原始想法缺失的事实 |
| `decide` / `defer` | 裁决当前议题，或带理由延期并登记待决事项 |
| `revise-review` | 在超过自动整改上限后提交人工整改意见，继续重审 |
| `approve` | 审批通过门禁的指定规格版本，并冻结该版本 |
| `reject-spec` / `reject-solution` | 填写退回理由，从需求生成或方案建设继续 |
| `cancel` | 取消当前流程并保存已有记录 |

```powershell
$runId = "替换为命令行输出的运行编号"
.\.venv\Scripts\python.exe main.py show $runId
.\.venv\Scripts\python.exe main.py resume $runId
.\.venv\Scripts\python.exe main.py respond $runId approve --by "审批人姓名" --note "已审阅需求规格" --version 1
```

| 查询命令 | 作用 |
| --- | --- |
| `runs` / `show RUN_ID` | 查询历史运行、上下游产物状态、方案及评分版本 |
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

语义复核指明具体编号时，程序会按反馈局部修订决策映射或未决事项处理建议。修订处理建议会保留会议记录、事项状态和决策人。检查内容相同的成功批次可以跨版本复用。方案用尽自动重写次数后，`resume RUN_ID --retry-failed` 可继续这类局部修复。其他已通过结构规则的保存版本可以重新执行语义复核。

方案映射先在本地检查全部决策和未决事项，再分批复核决策、代表性未决事项和本次修订的未决事项。可拆分的批次超时后会自动拆小，每批结果与拆分进度单独保存。硅基流动的 DeepSeek-V4.1-Flash 在仅复核未决事项时使用 768 token 思考预算。用 `resume RUN_ID --retry-failed` 可继续尚未完成的批次，并沿用已保存的反馈。

方案生成时，顾问建议、两套备选方向、每套方案的细节、映射及各批未决事项的处理建议都会分别保存。恢复时继续完成尚未提交的部分。

需求规格从已通过评审的方案编写。产品概述、需求背景、约束、假设、交互说明和技术方案分别取用相关章节，生成后逐节保存到 SQLite。每次模型请求只生成一条 FR 或 NFR 的正文，程序从已校验的提纲写入名称、类别、来源和方案章节。条目回复无法解析、未通过字段校验或被截断时，改用逐行字段格式重试，仍检查全部必填字段。提纲、已完成条目和语义复核结果单独保存。用 `resume RUN_ID --retry-failed` 从未完成的步骤继续。

## 系统架构

```mermaid
flowchart LR
    Operator[操作者] --> CLI[命令行与人工节点]
    CLI --> Workflow[工作流状态机]
    Workflow --> Board[FlowState 共享状态]
    Workflow --> Rules[共识与质量门禁]
    Workflow --> Group[SelectorGroupChat 议题团队]
    Workflow --> Review[五个独立评审]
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

```mermaid
flowchart TD
    Start([开始]) --> Idea[整理想法与核验原文引用]
    Idea --> CompleteIdea{关键信息完整且达标}
    CompleteIdea -->|待补充| Clarify[保存并等待用户输入]
    Clarify --> Idea
    CompleteIdea -->|通过| Agenda[主持人拆分八类议题]
    Agenda --> Debate[开题、提案、质询与主持归纳]
    Debate --> Consensus{结构化共识检查}
    Consensus -->|需修订且预算充足| Debate
    Consensus -->|达到预算或无法裁决| Escalate[保存并等待人工裁决]
    Escalate -->|裁决或延期| Next{还有议题}
    Consensus -->|确认决策| Next
    Next -->|是| Debate
    Next -->|否| Proposal[确定两套备选方向]
    Proposal --> Options[分别生成每套方案的细节]
    Options --> Links[编制决策映射与整改响应]
    Links --> IssuePlans[分批制定未决事项处理建议]
    IssuePlans --> Mapping{共识与未决项映射通过}
    Mapping -->|有限次数重写| Proposal
    Mapping -->|用尽重写次数| Failed([保存失败状态])
    Mapping -->|通过| Review[五位评审并行独立打分]
    Review --> Gate{加权分、阻断和分歧门禁}
    Gate -->|未通过且可自动整改| Proposal
    Gate -->|达到整改上限| HumanReview[保存并等待人工整改意见]
    HumanReview --> Proposal
    Gate -->|通过| SRS[生成需求规格和双向追溯矩阵]
    SRS --> Validation{规则和独立校验通过}
    Validation -->|有限次数修订| SRS
    Validation -->|用尽修订次数| Failed
    Validation -->|通过| Approve[保存并等待人工确认]
    Approve -->|退回规格| SRS
    Approve -->|退回方案| Proposal
    Approve -->|确认所查看版本| Done([冻结并完成])
    Escalate -->|取消| Cancel([保存取消状态])
    Clarify -->|取消| Cancel
    HumanReview -->|取消| Cancel
    Approve -->|取消| Cancel
```

- 澄清时保留上一轮已有原文支持的字段。用户提供有原文支持的新值时，采用本轮提取结果。
- 话轮按议题调度。每轮发言收到可引用的发言和决策编号。开题时若列表为空，程序将引用设为空。成员只可确认自己提出且已被本轮提案回应的意见。程序在记录确认前校验 `accept` 表态和编号范围。独立检查 Agent 核对改动后，程序才关闭异议。
- 一致共识要求必要角色全部表态、无阻断或待落实修改、关键约束明确。已有明确异议且无待复核的整改时，程序直接安排修订。达成共识时，程序从已保存的发言记录写入本轮提案与主持归纳的编号。可配置加权投票或主持人裁决，合规与风险议题默认保留领域专家否决权。各议题设轮次、消息、时间和 Token 预算。Token 用量在每次模型回复后结算，单次回复可跨过预算界线，后续调用随即停止。
- 方案使用已确认决定、议程和代表性未决事项，按方向、单套细节和映射发起独立请求。未决事项按每批最多六项制定处理建议，程序校验全部事项的覆盖及状态。完整发言和未决事项保存在记录及导出文件中。
- 五位评审者各自收到同一版方案及其维度，不共享对话历史。评审从方案正文、备选比较与推荐理由中选证据编号，程序把编号还原成该版本的章节和原文。整改可指向任一备选方案实际修改的章节。五项权重合计 100%。默认要求加权分至少 3.8、无阻断、独立总体评分的极差不超过 2。整改依据和历次评审随方案版本保留。
- 需求规格使用推荐方案正文和来源索引分批生成 FR 和 NFR。程序校验双向追溯和全部共识覆盖，独立复核再逐批检查正文与条目。冻结需要实际命令行操作者确认所查看的版本。

## Agent 与数据

| 阶段 | 角色 |
| --- | --- |
| 澄清 | IdeaClarifier 核对来自用户的原文依据，整理补充问题 |
| 议题讨论 | Chair 控议程并归纳，Proposer 提案及修订，Critic 核对风险，DomainExpert 检查约束，UserAdvocate 检查用户路径，ConsensusChecker 复核证据 |
| 方案 | SolutionArchitect 编写并修订两种以上备选，TechnicalExpert 与 BusinessExpert 提供独立建议 |
| 评审 | BusinessReviewer、TechnicalReviewer、SecurityReviewer、CostReviewer、UserReviewer 并行评分，ReviewChair 摘要程序门禁结果 |
| 规格 | RequirementsEngineer 编写规格，RequirementsValidator 校验覆盖、范围和验收 |
| 人工节点 | 命令行操作者补充信息、裁决、退回和审批 |

角色提示词在 [prompts](prompts/)，每次调用同时提供对应的 Pydantic JSON Schema。

| 核心数据结构 | 内容与关系 |
| --- | --- |
| `FlowState` / `IdeaBrief` | 原始想法、原文引用、关键信息缺口、阶段与各产物版本 |
| `AgendaItem` / `Utterance` / `MeetingRecord` | 话轮、发言人、提案版本、立场、引用和终止原因 |
| `ConsensusRecord` / `OpenIssue` / `Dissent` | 决策、发言依据、保留异议与待决事项 |
| `SolutionProposal` / `SolutionOption` | 方案版本、备选、共识到章节的映射和整改响应 |
| `ReviewResult` / `Scorecard` / `RemediationItem` | 独立评分、原文摘录、加权结论和整改要求 |
| `RequirementsSpec` / `TraceabilityMatrix` | FR／NFR、方案与评分卡、来源 ID、验收用例、反向索引 |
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
  idea.py               澄清完备度与议程校验
  discussion.py         议程调度、群聊、共识检查
  workflow.py           五阶段编排
  state_machine.py      合法状态边与人工等待状态
  evaluation.py         方案映射、评审依据与评分门禁
  planning.py           方案上下文与未决事项分批
  specification.py      需求规格上下文、提纲校验与复核批次
  traceability.py       追溯矩阵、审查与逆向查询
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

本次在 Python 3.12.7 下通过 62 个 pytest 用例，覆盖 TC-001 至 TC-016。附加用例核验澄清信息保留、首轮空引用、修订确认范围、共识依据、议题预算恢复、分批超时和断点续跑、需求正文截断后的恢复、决策映射与未决事项建议的局部修复、成本和风险章节的 JSON 序列化、主持与投票裁决、领域专家否决、评审分歧、原文证据、跨备选方案的整改章节、比较章节的追溯和并发写入冲突。命令行启动、需求生成和复核续跑、追溯、审批与冻结导出也在隔离数据库中完成验证。OpenAI 兼容客户端通过本地 HTTP 测试响应验证 JSON 模式、截断诊断及逐行字段重试。真实模型使用虚构样例验证过成本评审、独立共识复核、修订质询、未决事项处理、方案语义复核、需求提纲、分段正文和条目详情，也从含 8 个议题与 72 项未决事项的虚构材料生成了两套方案及决策映射。

当前将完整快照写入 SQLite，适合课程演示和小型项目。长期运行可按需归档旧快照。需要增加工具或审查角色时，可以扩充现有 Agent 提示词和 Pydantic 契约。
