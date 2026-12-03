# Idea2Req 完整工作流程

Idea2Req 将一段项目想法转化为可验收、可追溯的软件需求规格（SRS）。每次运行保留澄清记录、议题决策、方案版本、评审和验收用例。操作者批准当前规格后，程序冻结该版本。

## 流程总览

命令从 `main.py` 进入，`Workflow` 根据当前状态推进各阶段，AutoGen 的 `SelectorGroupChat` 调度议题内的发言。模型网关读取角色提示词，提供 JSON Schema 并校验返回内容。程序执行评分、引用和状态迁移规则，使用 SQLite 保存运行进度。 [命令入口](main.py) · [编排](idea2req/workflow.py) · [状态机](idea2req/state_machine.py) · [模型网关](idea2req/model.py)

```mermaid
flowchart TD
    Input["输入原始想法"] --> Idea["澄清并核验用户原文"]
    Idea -->|信息不足| Clarify["等待用户补充"]
    Clarify -->|clarify| Idea
    Idea -->|达标| Discuss["逐议题讨论和共识复核"]
    Discuss -->|需修订且预算充足| Discuss
    Discuss -->|仍未裁决且预算用尽| Decide["等待人工裁决或延期"]
    Decide -->|decide 或 defer| Discuss
    Discuss -->|议题全部处理完| Proposal["生成备选方案"]
    Proposal --> Mapping["方案映射校验"]
    Mapping -->|修订或重写| Proposal
    Mapping -->|修订用尽仍失败| Failed["保存失败状态"]
    Mapping -->|通过| Review["五维独立评审"]
    Review -->|自动整改| Proposal
    Review -->|整改次数用尽| Rectify["等待人工整改意见"]
    Rectify -->|revise-review| Proposal
    Review -->|通过| Spec["生成需求规格和追溯矩阵"]
    Spec --> Validate["规则校验和语义复核"]
    Validate -->|校验未通过且可修订| Spec
    Validate -->|修订用尽仍失败| Failed
    Validate -->|通过| Approve["等待人工审批"]
    Approve -->|reject-spec| Spec
    Approve -->|reject-solution| Proposal
    Approve -->|approve| Complete["冻结规格并完成"]
```

## 启动与配置

项目需要 Python 3.11 或以上版本。首次在项目根目录运行时，创建虚拟环境并安装依赖。已有 `.venv` 时，可直接设置下面的 `$projectPython` 并运行项目。

```powershell
python -m venv .venv
$projectPython = '.\.venv\Scripts\python.exe'
& $projectPython -m pip install -r requirements.txt
```

使用模型服务时，在 `.env` 或环境变量中设置 `MODEL_API_KEY`。默认配置的模型是 `gpt-4o-mini`。可用 `MODEL_NAME` 和 `MODEL_BASE_URL` 配置 OpenAI 兼容服务。`start` 支持终端输入、`--idea` 文本和 `--idea-file` UTF-8 文件。`--mock` 使用内置课程管理案例和模拟响应。 [.env 模板](.env.example) · [默认配置](config/settings.yaml)

```powershell
& $projectPython main.py start --idea-file .\examples\course_idea.txt
```

启动后生成一个 `run_id`，并保存模型模式、有效配置和依赖库版本。可用 `main.py --config <配置文件> start` 为新运行选择配置。`--non-interactive` 可让 `start` 和 `resume` 在人工节点保存并返回，便于从终端另行提交操作。 [命令定义](idea2req/cli.py)

## 各阶段的输入、处理和产物

### 1. 澄清想法并建立议程

澄清 Agent 从原始描述和用户补充中提取项目名称、背景、目标、目标用户、痛点、场景、范围、约束、相关方和成功标准。每条确认事实都要有用户原文支持。程序把缺乏引用的提取项记为待确认假设，并保留上一轮仍有原文依据的字段。

默认完备度门槛为 80%，即十类信息至少填齐八类。项目名称、目标、目标用户、范围和成功标准必须齐全。信息不足时，程序保存 `IdeaBrief` 和补充问题，进入 `WAITING_FOR_USER`。达标后，主持人建立目标、用户需求、范围、可行性、约束、成本、风险和验收八类议题，为每项分配 `AG-*` 编号。 [澄清与议程规则](idea2req/idea.py)

### 2. 讨论议题并记录决策

主持人开题，提案人提出方案，批评者、领域专家和用户代表质询，主持人最后归纳。续轮质询时，仍有异议的成员优先发言。独立共识检查 Agent 核对候选决策、各方表态和对应的发言编号。异议需由原提出者确认改动，再经共识检查复核，方可关闭。

默认采用一致共识。提案人、批评者、领域专家和用户代表都要对当前版本表态，阻断和待落实的修改需已处理，关键约束需有明确结论。达成共识后生成 `DEC-*` 决策，关联本轮提案、归纳和其他有效发言。也可配置为在最后一轮满足条件时进行加权投票或由主持人裁决。约束与风险议题默认保留领域专家否决权。 [共识实现](idea2req/discussion.py) · [讨论配置](config/settings.yaml)

每个议题默认限 3 轮、60 条发言、900 秒和 200,000 Token。需要修改且仍有预算时进入下一轮。达到预算仍未裁决时，程序进入 `HUMAN_ESCALATION`。人工裁决会形成决策，延期会留下 `OI-*` 未决事项。发言、决策、保留异议和未决事项汇总到 `MeetingRecord`。 [议题处理](idea2req/workflow.py) · [人工裁决](idea2req/human.py)

### 3. 生成备选方案并校验映射

技术和业务顾问并行提供建议。方案架构师据此提出两套备选方向，比较取舍并给出推荐理由，再分别补全功能、流程、架构、实施、成本和风险。每版 `SolutionProposal` 都记录决策与方案章节的映射、未决事项处理建议和对历次必需整改的响应。推荐方案的未决事项处理建议分批编写，每批最多 6 项。

程序先检查所有已确认决策是否被推荐方案覆盖、所有未决事项是否有处理建议，以及引用的章节和事项状态是否有效。技术专家随后分批复核决策映射、代表性未决事项和本次修订涉及的未决事项，核对处理建议与章节原文。可拆分的复核批次遇到超时会缩小后再检查。语义反馈指明具体的 `DEC-*` 或 `OI-*` 时，可以局部修复。其他校验错误可触发整版重写。默认允许 2 次映射修订，仍未通过时保存为 `FAILED`。 [方案结构校验](idea2req/evaluation.py) · [分批与修复](idea2req/planning.py)

### 4. 独立评审与整改

五位评审并行读取同一版本的方案，分别负责业务、技术、安全、成本和用户体验。每位评审给出所负责的维度分、对方案的总体分、证据和整改建议。默认维度权重依次为 **20%、25%、20%、15%、20%**。证据编号由程序还原为对应章节的原文。

程序生成 `Scorecard` 并判定是否通过。评审主持人根据结果写摘要。默认通过条件如下。

- 五项维度的加权分至少为 **3.8/5**。
- 五位评审给出的总体分中，最高分与最低分相差至多 **2**。
- 阻断意见为 **0**，且方案映射检查通过。

未通过时，评分卡保留 `RV-*` 评审记录和 `RM-*` 整改项，下一版方案需要回应具体问题并重新接受评审。默认最多自动整改 3 次。达到上限后，程序进入 `HUMAN_ESCALATION`，操作者用 `revise-review` 提交下一轮整改方向。 [评分与整改规则](idea2req/evaluation.py) · [默认权重](config/settings.yaml)

### 5. 编写和校验需求规格

需求工程师使用当前已通过评审的方案。生成过程分为四步。

1. **校验提纲。** 程序检查提纲同时包含功能需求和非功能需求。每一项都需要关联已映射的共识或人工裁决及对应章节，提纲还要覆盖全部已确认决策。
2. **逐节生成正文。** 产品概述、需求背景、约束、假设、交互说明和技术方案分别使用相关的方案章节，生成一节就保存一节。
3. **逐条编写需求。** 每次请求只生成一项功能需求（FR）或非功能需求（NFR）的正文。名称、类别、来源和方案章节由已校验的提纲写入。条目回复截断或校验失败时，程序会尝试逐行字段格式并再次校验必填字段。
4. **装配规格和追溯矩阵。** 程序分配 `FR-*`、`NFR-*` 和 `AC-*` 编号，将需求连接到议题、决策、人工裁决、方案章节、评分卡、评审及验收用例。矩阵支持从这些来源编号反查需求。

规则校验先检查每条需求的引用和全部决策的覆盖。通过后，独立校验 Agent 会分批复核正文范围、交互和技术方案，以及各条需求的内容与验收条件。校验失败会标记当版规格为 `invalid` 并依据反馈生成新版本。语义校验退回时，若追溯有效且仍使用同一方案，程序可沿用已校验的提纲。默认允许 2 次自动修订，仍未通过则进入 `FAILED`。 [需求提纲与复核分组](idea2req/specification.py) · [追溯矩阵](idea2req/traceability.py)

### 6. 人工审批并冻结

规格校验通过后进入 `HUMAN_APPROVAL`。审批时，程序要求所指定的需求版本是最新草案，追溯覆盖率为 100%，且关联的当前方案已通过评审。批准后，规格状态变为 `frozen`，记录 `HD-*` 审批决定，运行进入 `COMPLETED`。 [审批规则](idea2req/human.py)

| 人工节点 | 操作 | 执行后的状态 |
| --- | --- | --- |
| `WAITING_FOR_USER` | `clarify`，补充事实 | 重新澄清想法 |
| `HUMAN_ESCALATION`，讨论待裁决 | `decide`，给出结论。`defer`，填写延期原因 | 保存决策或未决事项，继续处理议题 |
| `HUMAN_ESCALATION`，评审待整改 | `revise-review`，提供整改方向 | 生成新的方案版本并重新评审 |
| `HUMAN_APPROVAL` | `approve`，批准所查看的需求版本 | 冻结规格并完成 |
| `HUMAN_APPROVAL` | `reject-spec`，填写规格退回意见 | 按意见生成新规格 |
| `HUMAN_APPROVAL` | `reject-solution`，填写方案退回意见 | 重建方案，重新评审后生成规格 |
| 任一人工等待节点 | `cancel`，记录取消原因 | 保存已有记录并进入 `CANCELLED` |

交互模式会提示输入操作、姓名和说明。通过命令提交时，`respond` 需要 `--by` 和 `--note`。批准或退回时还要用 `--version` 指定已查看的需求版本。需要继续自动阶段时，在提交操作后执行 `resume`。 [人工操作入口](idea2req/cli.py)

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
| `SolutionProposal-vNNN.md` / `.json`、`Scorecard-vNNN.md` / `.json` | 各版备选方案、评分、证据、整改要求和响应 |
| `RequirementsSpec.md` / `.json`、`RequirementsSpec-vNNN.md` / `.json` | 最新规格与各历史版本，包含状态和审批记录 |
| `TraceabilityMatrix.md` / `.json` | 最新规格的正反向追溯关系和历史评审整改路径 |
| `HumanDecisions.json` | 操作者、时间、处理对象和理由 |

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

案例中，两版方案的加权分都是 4.25。v1 的安全评审 `RV-001-security` 指出，清空数据缺少操作确认和取消已安排通知的处理，因此阻断通过。v2 在 `A.risks` 补齐两项处理并通过评审。该整改可继续追溯到非功能需求 `NFR-001` 和验收用例 `AC-NFR-001-01`。 [v1 评分卡](examples/demo/Scorecard-v001.md) · [v2 评分卡](examples/demo/Scorecard-v002.md) · [示例追溯矩阵](examples/demo/TraceabilityMatrix.md)

模拟运行生成 4 条功能需求、7 条非功能需求和 11 个验收用例，停在 `HUMAN_APPROVAL`。查看 `outputs/<运行编号>/RequirementsSpec.md` 后，可对示例的需求 v1 执行审批。`show` 随后会显示 `COMPLETED` 和 `frozen`。 [示例需求规格](examples/demo/RequirementsSpec.md)

```powershell
& $projectPython main.py respond $runId approve --by '审批人姓名' --note '已审阅需求规格 v1' --version 1
& $projectPython main.py show $runId
```
