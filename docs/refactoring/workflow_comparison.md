# AM-Workflow 与 SE-Workflow 流程对比

| 仓库 | 分支与基准提交 | 阅读范围 |
| --- | --- | --- |
| AM-Workflow | `main` · `e54055fa443f4adb44884d9a21f34db249181165` | 项目外的 `am-workflow-reference` 独立检出，MIT。 [固定版本源码](https://github.com/TheBland73/am-workflow/tree/e54055fa443f4adb44884d9a21f34db249181165) |
| SE-Workflow | `feature/y4met` · `1729cafb5b458729343b65c332beb1234b0bdec2` | 以开始时的工作树为准。需求轻量流程、审批指纹、来源契约等已有未提交实现也纳入分析和基线测试。 |

AM 的 README 部分路径对应较早的目录结构。实际调度与 Runner 已拆成包。以下 AM 路径相对于 `backend/app/`，SE 需求子模块路径相对于 `01idea2req_project/idea2req/`。

| 维度 | AM-Workflow 实现 | SE-Workflow 现状 | 存在的问题 | 重构措施 |
| --- | --- | --- | --- | --- |
| 流程控制 | `templates/sdlc_workflow.json` 定义节点、阶段、`deps` 和人工门。`engine/orchestrator/scheduling.py` 按依赖和重试窗口选择节点，`engine/runners/dispatch.py` 分发。 | `workflow.py::Workflow.run` 串行分派，`state_machine.py::move` 校验边，`platform_a.background` 运行至等待或终态。 | 既有校验节点可复用。方案和评审之间、SRS 与任务之间缺少独立门。 | **保留并扩展** `move`、`Workflow.run` 和 SQLite 快照，给六阶段定义执行节点与准入条件。 |
| 想法澄清 | `idea` 为 `PASS` 节点，讨论协议进入后生成简报、澄清与约定。`meeting/protocols/discussion/roster.py` 负责参会者。 | `idea.py::build_brief/complete` 从用户输入核对逐字引文，轻量模式已有四个关键字段。 | 简报与议程在同一节点，议程失败可能重复提取，无明确的缺口人工裁决。 | **保留** 证据校验。**新增** 独立简报版本与人工裁决，议程由讨论节点调度。 |
| 多方讨论 | `meeting/protocols/discussion/state.py::_settle_round` 按当前表态结算议点。`rules.py::step_restance/step_consensus` 和 `meeting/checkpoints.py` 支持重开与人工裁决。 | `discussion.py::run_round/check_consensus` 在 AutoGen 团队内调度固定四位讨论成员。`human.py::finish_agenda` 已有 `AG/DEC/OI` 关联。 | 同一议题的历史多次注入。已有轮次预算，缺少停滞判定和按议题选人。 | **简化** 默认为产品、技术、主持人。先独立提意见，遇分歧才质疑和复核。**改进** 决策账本、轮次持久化、连续无增量升级。 |
| 建设方案 | `meeting/protocols/discussion/roster.py::_save_proposal` 根据议点账本转成方案。`gate_proposal` 负责进入评审前的审批。 | `workflow.py::_solution/_draft_solution_outline` 分次生成方向、细节、证据映射和未决项处理。`evaluation.py::check_solution` 检查引用。 | 单份方案的常见路径仍串联多次生成和映射复核，缺方案确认。 | **简化** 单份结构化方案及证据一次提交，复用引用校验。**新增** 方案版本门。 |
| 多方评审 | `meeting/protocols/review/steps.py` 独立评审、裁决、修订、验证和报告。决策问题可重开讨论，文字修订可按差异复审。 | `workflow.py::_issue_reviews/_review_aggregation` 与 `evaluation.py::aggregate_issues` 已支持两位独立评审、证据和局部复核。 | 缺统一去重和审后人工确认。原轻量协议只区分阻断、非阻断和建议。 | **改进** 保留独立角色、证据定位和有限返工，按严重度程序裁决，显式绑定方案版本。 |
| 需求规格 | `requirement` 由 `engine/runners/docs_agent.py::_run_doc_agent` 生成。`engine/validate.py::validate_artifact` 检查 EARS 等文本结构。`confirm` 会议机械核对后检查遗漏、走样及质量。 | `specification.py`、`traceability.py::build_matrix`、`approval.py::frozen_spec_errors` 共同生成和确认 SRS，包含架构设计内容。 | 条目、章节和语义核查产生较多调用。需求与设计职责交叠。 | **保留** 结构、编号追踪、指纹。**简化** SRS 按正文、FR、NFR 检查点生成，先确定性校验，按配置补语义复核。 |
| 设计规格 | `design` 普通 Agent 使用 requirement/proposal，`gate_design` 审批。`validate_artifact` 检查编号章节。 | `schemas.py::TechnicalDesign` 仅嵌入 SRS。 | 无独立版本、审批、需求到设计映射。 | **新增** `DesignSpec`、`DES` 模块、确定性追踪与覆盖校验和设计门。 |
| 人工审批 | `engine/gates.py::decide_gate` 对会议确认点记录决定，对工件门批准或带反馈回退，沿依赖重置。 | `human.py::actions/respond` 处理澄清、讨论裁决和 SRS 审批，SRS 带内容指纹。 | 审批版本约束只覆盖 SRS。 | **改进** 后端返回动作与版本门，编辑生成新版本并重新校验，绑定运行、版本和快照。 |
| 上下文管理 | `conversation/builder.py::ContextBuilder` 管理冻结段、可压缩段、尾部指令。`meeting/calls.py` 组装章程和相关议点，`conversation/compact.py` 保留近期轮次。 | `planning.py::planning_meeting` 已裁剪方案上下文，讨论成员仍带当前议题历史，SRS 反复按章节发送材料。 | 冗余文字与历史积累，跨阶段用量只记录累计。 | **改进** 用已确认事实、有效决策和局部证据构造请求，给输入长度、调用次数设预算，并按阶段记账。 |
| 工件管理 | `artifacts/store.py::write_artifact/artifact_version` 维护版本和上游输入元数据。`api/meetings.py` 按会议绑定的版本读报告。 | `store.py::StateStore` 有 CAS 更新与 `snapshots`。`reports.py::export` 从 Pydantic 对象渲染多种格式。 | 缺统一工件标识、上游版本链及失效传播。 | **保留** SQLite 与确定性双格式导出。**新增** 工件索引引用已提交快照，更新工件与状态原子落库。 |
| 异常恢复 | `engine/orchestrator/recovery.py::recover` 恢复未完成尝试并保留人工门。`meeting/runner.py` 恢复持久化协议进度。 | `Workflow` 已保存发言、评审和 SRS 批次。平台按 run 防重复启动，失败可按保存节点恢复。 | 跨入口可能同时启动，少数状态写入绕过 `move`。 | **保留** 局部检查点和模型超时重试。**改进** 统一重试迁移、运行互斥和取消期间的并发保护。 |
| 任务交接 | `tasks` 依赖 `gate_design`，`engine/plan_generation/` 读取设计内容并校验任务。 | `integrations/se_workflow_studio` 同步已冻结 SRS，`backend/app/services/llm.py::Planner.generate` 生成 TaskPlan，`engine/taskplan_bridge.py::plan_from_taskplan` 接到既有 HEFT。 | 没有设计输入与版本失效提示，旧生成页进入即提交。 | **新增** 版本绑定的设计交接适配器，沿用审批源与 TaskPlan。手动触发生成，按需求映射设计编号。 |

## 三种会议协议

- `discussion` 管理候选意见、参会表态和待裁决议点，生成决策与方案。`test_discussion_protocol.py` 覆盖轮次上限、程序共识及中断恢复。
- `review` 针对既有方案定位问题，按问题性质修文本或重开决策。`test_review_protocol.py` 覆盖阻塞问题重开、局部复审和已记录裁决复用。
- `confirm` 检验 SRS 对已了结议点的忠实程度与需求质量。`confirm/__init__.py::ConfirmProtocol.step_prepare` 在机械校验失败时跳过模型复核。`test_confirm_protocol.py` 覆盖遗漏、擅加需求和机械短路。
- `MEETING` 由 `meeting/runner.py::run_meeting` 持久化协议状态，可多次等待确认。`AGENT` 文档节点只生成和校验自身产物。`test_template_front_half.py` 和 `test_e2e_front_half.py` 固定了节点依赖、驳回和恢复契约。

## SE-Workflow 基线

- 入口为 `app.py` 注册的 `platform_a` 蓝图。`requirements.js` 轮询状态并提交人工决定。CLI 共用 `Workflow`、`StateStore` 和 `human.respond`。
- 依赖补齐后，根目录 unittest 275 项通过，M1 pytest 96 项通过，M6 pytest 409 项通过，TaskPlan 子服务 pytest 6 项通过。首次运行遇到环境缺少 AutoGen 和 OpenAI 依赖，复验使用独立目录安装项目已有依赖。
- 课程案例 Mock 单次基线到 SRS 冻结，59 次模拟请求，39,694 输入与 3,189 输出模拟 Token，2.403 秒，11 条需求有效追踪覆盖率 100%，v1 方案检测到阻断并返工。记录范围截止 SRS，供重构后同范围比较。
