# SE-Workflow 六阶段重构报告

## 参考版本

| 仓库 | 基线 |
| --- | --- |
| AM-Workflow | main · e54055fa443f4adb44884d9a21f34db249181165。独立检出到 SE-Workflow 项目外，用于阅读模板、源码和测试。 [固定版本源码](https://github.com/TheBland73/am-workflow/tree/e54055fa443f4adb44884d9a21f34db249181165) |
| SE-Workflow | feature/y4met · 1729cafb5b458729343b65c332beb1234b0bdec2。比较和测试包含开始时的未提交工作树内容。 |

[源码对比](workflow_comparison.md) · [重构设计](workflow_design.md) · [实施计划](refactoring_plan.md) · [使用说明](../../01idea2req_project/WORKFLOW.md)

## 实现与取舍

- 借鉴 AM 的议点账本、基于表态的共识规则、独立评审、差异复核、机械校验和人工门。SE 在原有状态机中加入方案、评审和设计审批，所有新阶段沿用原运行入口。人工操作绑定工件编号、版本、内容指纹和运行修订。驳回或修改只重置相应产物及依赖它的下游版本。
- 复用 Flask、SQLite、AutoGen 模型客户端、Pydantic、原文证据校验、原审批指纹逻辑和现有 FR/NFR 追踪矩阵。TaskPlan 继续使用既有 WBS、依赖校验及 HEFT。主界面沿用紫色工作台与轮询。
- 新运行默认只生成一份方案。产品与技术独立提出候选，匹配时结束议题，分歧时才质疑及修订。主持人安排议题，程序汇总候选、表态和结论。专项角色随议题启用。评审对带证据的问题分级、去重和处理，阻塞与重大问题不能用评分抵消。
- 需求正文、FR、NFR 分开保存，保留可验收的行为与来源编号。设计以已冻结的 SRS 为输入，独立校验模块、依赖、验收和 FR/NFR 到 DES 的覆盖。设计发现上游冲突时由人裁决。自动校验、人工决定与模型调用均在日志中可查。
- 工件目录引用 SQLite 已提交快照，同一结构化对象生成 Markdown 和 JSON。Stage 用量记录请求次数、回执 Token 与耗时。运行文件锁、数据库修订检查和保存的检查点支持局部恢复。浏览器冷启动复验发现 SQLite 初始化竞争，平台现按数据库路径复用已初始化的存储实例，并添加并发回归。
- 设计批准后，流程发布交接版本。用户在编排工作台手动触发生成。任务关联需求、验收用例及对应设计模块，已有任务计划继续绑定原审批来源并显示过期提示。Mock 使用本次设计生成离线任务预览，模拟工时明确标记。

## 变更文件

| 范围 | 文件 |
| --- | --- |
| 状态、版本、审批与接口 | M1 的 schemas.py、state_machine.py、store.py、workflow.py、human.py、approval.py、cli.py、reports.py，新增 artifacts.py、core_human.py。根目录 platform_a.py、api_gateway.py。 |
| 六阶段处理与模型 | M1 的 idea.py、evaluation.py、traceability.py、model.py、mock.py、config.py、config/settings.yaml。新增 core.py、core_meetings.py、core_mock.py、design.py，提示词 prompts/core_workflow.md。 |
| 工作台 | app.py、templates/requirements_panel.html、templates/workspace.html、templates/task_generation.html、templates/tasks_empty.html、static/js/requirements.js、static/js/task_generation.js、static/css/workspace.css。 |
| TaskPlan 交接 | integrations/se_workflow_studio 下的 __init__.py、source.py、templates/task_decomposition_panel.html，新增 design_preview.py。source_gateway/main.py、source_gateway/contract.py，backend/app 下的 main.py、models.py、integrations/source.py、services/analysis.py、services/llm.py、documents/markdown.py，及 engine/schema.py、engine/taskplan_bridge.py。 |
| 测试 | 新增 tests/test_core_handoff.py、01idea2req_project/tests/test_core_workflow.py，扩展 tests/test_platform_a.py 和 M6 的 test_platform_api_contract.py、test_state_machine_boundary.py、test_e2e_pipeline.py。 |
| 文档 | README.md、操作流程.md、M1 README.md 和 WORKFLOW.md、Studio 接入 README.md、docs/refactoring 的四份交付文档。 |

## 数据与接口兼容

- 原 runs 与 snapshots 表继续使用。工件元数据、设计内容和阶段用量作为带默认值的快照字段保存。原分支工作树和已有历史版本保留，数据库无需迁表。
- 已有 lightweight 和 legacy 运行按创建时协议恢复。原规格查询、归档下载与 SRS 交接入口仍服务历史运行。旧导出的审批指纹使用原静态字段编码。
- 新运行的响应增加 stages、gate、工件清单和设计版本。正式 TaskPlan 来源同步对 core 工件携带 design_handoff，并在生成前核对当前版本和传输指纹。手动分析、历史课程演示和既有计划导入可继续使用。

## 回归与集成验证

| 检查 | 重构前 | 重构后 |
| --- | --- | --- |
| 根目录 python -m unittest discover -s tests | 275 通过 | 279 通过 |
| M1 在 01idea2req_project 内运行 python -m pytest tests -q | 96 通过 | 111 通过 |
| M6 python -m pytest 06testing_project/tests -q | 409 通过 | 609 通过 |
| TaskPlan 在 backend 目录运行子服务 pytest | 6 通过 | 6 通过，测试客户端有一条 Starlette 弃用提示 |
| 前端 Node 语法检查及会议组件回归 | — | 语法通过，10 项回归通过 |
| 本机 Edge | — | 新建 Mock、审阅六阶段、查看冻结设计、显式发起任务分解、结果页设计追踪均通过 |

M1 新用例覆盖动态议程、专项角色、轮次上限、裁决、阻塞回退、局部复审、版本编辑、回滚、追踪缺口修复、模型超时、输出修复和旧快照加载。Flask 集成覆盖重复提交、冷启动并发、审批快照过期、设计变更后任务失效。本地 OpenAI 兼容 HTTP 假模型与 TaskPlan 假传输走通正式接口，从 SRS 和 SDD 冻结一直执行到任务追踪校验。

## 离线性能对照

同一 Windows 环境、同一课程管理原始文本、每次全新临时 SQLite。使用重构前工作树的 lightweight Mock 与当前 core Mock，各连续运行三次，测试程序在人工门到达后提交相同的确认说明。可比区间截止 SRS 获批，计数取三次运行中位数。离线 Token 由模拟客户端估算。

| 可比指标 | 重构前 | 重构后 |
| --- | ---: | ---: |
| 模拟模型请求 | 59 | 17 |
| 输入模拟 Token | 39,689 | 12,195 |
| 输出模拟 Token | 3,189 | 2,740 |
| 耗时中位数 | 1.755 秒 | 0.681 秒 |
| 有效需求与追踪覆盖 | 11 条，100% | 11 条，100% |
| 检出的阻断方案版本 | 1 | 1 |
| SRS 成功冻结 | 3/3 | 3/3 |

新增的 SDD 生成、确认与交接发布包含在完整 core 测量中。完整流程中位数为 18 次模拟请求、13,786 输入模拟 Token、3,487 输出模拟 Token、0.752 秒，三次均完成。此样本验证协议、持久化及请求开销，实际供应商质量、计费 Token 和等待时间仍需真实项目数据验证。

## 范围与剩余验证

- 一般文本和结构化编辑经确定性规则检查。语义复核可配置，真实项目仍需要人工审阅事实、证据、验收和设计可行性。
- 超大规格可能触及字符或输出预算。当前以正文、FR 和 NFR 为主要检查点，可进一步按业务模块拆分大型批次。
- Web 执行沿用本机单服务进程。重启后从保存的运行恢复。多实例后台调度和跨主机管理可在部署需求明确后验证。
- 本次对照未直接移植 AM 源代码。使用已声明依赖和离线测试服务，变更保留在当前工作树。
