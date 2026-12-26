# Studio 任务分解接入

Studio 通过 `install(app, frontend_index=…)` 注册任务分解页面入口和设计交接上下文，不再提供 V1 同步生成、旧任务计划控制台、演示导入或旧结果下载接口。任务分解与编排的唯一正式入口是 M5 V2 工作流 API `/api/v1/task-plans/workflows`。

- 任务与编排入口：`GET /tools/planner` 返回 React 页面入口，表单提交到 M5 V2 工作流 API；旧 32 位历史计划在结果页显示已下线提示。
- 任务生成页：`GET /tools/decomposition` 返回 React 页面；带 `run`、`version` 和可选 `design` 参数时校验对应的模块 1 已审批需求/设计交接，无效来源返回 409。
- 设计交接上下文：`GET /api/planner/decomposition/context` 返回已审批需求、设计版本、设计模块、幂等请求号、`workflow_url: "/api/v1/task-plans/workflows"` 和页面链接，不生成任务计划。
- 输入标准：模块 1 输出的标准 SDD 设计规格 Markdown（以 `design-v001.md` 为唯一标准）。具体格式与接口见 [M5 引擎说明](../../features/task_planning/engine/README.md)。

不再需要 `requests`、FastAPI 后端、8010 端口或 `TASK_DECOMPOSITION_API_URL`。