# Agent Orchestrator（Vendored）

本目录是外部交付包 **agent-orchestrator v1.2.0** 的生产代码副本，作为主项目「Agent 编排」板块的编排引擎。

- 上游项目：<https://github.com/wwr0327/agent-orchestrator>
- 交付包版本：1.2.0
- 许可证：MIT
- 运行时依赖：无（仅 Python 标准库）
- 集成方式：`engine/orchestrator_bridge.py` 负责主项目任务/Agent 与外部引擎的互转；
  结果页「Agent 编排」Tab 通过 `/result/<plan_id>/orchestration-report` 展示其完整报告。

本目录保留上游代码结构，未修改核心算法；主项目集成改动集中在 `engine/`、`app.py` 与模板/静态资源中。
