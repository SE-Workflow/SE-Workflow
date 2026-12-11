# 重构实施计划

| 顺序 | 涉及文件 | 验收 |
| --- | --- | --- |
| 1–4 | `docs/refactoring/` | 参考版本、工作树基线、关键源码对照、设计和实施顺序已记录。代码编辑前完成离线基线。 |
| 5a | `schemas.py`、`state_machine.py`、`store.py`、`artifacts.py` | 原数据库可读，边校验拒绝非法迁移，工件与引用随快照保存，历史版可读，并发与取消可重入。 |
| 5b | `workflow.py`、`core.py`、`human.py`、`idea.py`、`evaluation.py`、`config.py`、`model.py`、提示词 | 逐步运行 Idea、Discussion、Proposal 和 Review，手工裁决及局部修订可回退，重试保留已提交结果。 |
| 5c | `core.py`、`traceability.py`、`reports.py`、`platform_a.py`、`cli.py` | SRS 和 SDD 分开验证冻结。API/CLI 可恢复人工门。历史版本、Markdown/JSON 和审批绑定通过验证。 |
| 6 | `requirements_panel.html`、`requirements.js`、`workspace.js`、现有主题样式 | 页面显示六阶段、当前门、讨论记录、工件版本、评审严重度、编辑及导出，按钮使用后端动作集合。 |
| 7 | Studio TaskPlan 适配器、`backend/app/integrations/source.py`、编排工作台结果页 | 已批准设计在工作台加载，主动发起任务生成，任务带需求/设计追踪，来源变化产生提示。旧入口继续正常。 |
| 8 | 根测试、M1 测试、M6、TaskPlan 测试 | 两种项目输入完整走通。覆盖无效模型输出、超时、断点、旧数据、审批竞态和阻塞返工。测量同案例 Mock 的可比区间。 |
| 9 | `README.md`、配置说明、子模块 `WORKFLOW.md`、最终报告 | 交付使用方式、变更清单、实际验证结果、性能口径和剩余限制。 |

实现先全文校验再保存审批候选。受影响的局部处理先运行定向测试，再执行相邻模块与完整回归。测试通过项目已有 Mock 和本地假服务执行。
