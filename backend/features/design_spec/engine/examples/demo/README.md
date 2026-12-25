# 智能课程管理系统 · 模拟运行

用 `python main.py start --mock --non-interactive` 执行本案例。AutoGen 负责议题话轮编排，内置模拟模型返回样例响应。完整工作流已运行至 `HUMAN_APPROVAL`，需求规格状态为 **待人工审批**。人工确认与冻结分支由独立的 pytest 模拟操作者验证。

| 阶段 | 运行结果 | 记录 |
| --- | --- | --- |
| 想法 | 预置补充材料使 10 类信息完整 | [IdeaBrief.json](IdeaBrief.json) |
| 讨论 | 8 项共识、53 条发言，提醒权限争议在第二轮得到确认，校方接口仍待决 | [MeetingRecord.md](MeetingRecord.md)、[OpenIssues.md](OpenIssues.md) |
| 方案 | 两种备选。推荐移动端本地优先实现 | [方案 v1](SolutionProposal-v001.md)、[方案 v2](SolutionProposal-v002.md) |
| 评审 | v1 加权 4.25，因数据清除确认与取消通知缺口被退回。v2 整改后加权 4.25，且无阻断 | [评审 v1](Scorecard-v001.md)、[评审 v2](Scorecard-v002.md) |
| 规格 | 4 条功能需求、7 条非功能需求、11 个验收用例。追溯有效行 100% | [SRS](RequirementsSpec.md)、[追溯矩阵](TraceabilityMatrix.md) |

[Console.txt](Console.txt) 保存实际命令行输出。[Run.json](Run.json) 保存运行编号、模型模式、版本和阶段。[Metrics.json](Metrics.json) 保存本次运行的度量。模拟 Token 数据为样例用量。
