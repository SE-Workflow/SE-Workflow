# Studio 任务分解接入

Studio 通过 `install(app, save_plan=…, get_plan=…, frontend_index=…)` 注册任务分解工具，继续使用宿主现有的方案存取方法和 SPA 入口。任务生成页 `/tools/decomposition` 与结果页任务分解分区均由 React 提供；后端保留上下文/生成 API、旧表单兼容入口和下载接口。

- 入口：`GET /tools/planner` 是任务与编排统一入口（模块 1 输出或自定义规格 → 工作台）；`GET /tools/decomposition?run=…&version=…&design=…` 仍用于核对模块 1 的已审批需求与设计交接。
- 任务生成上下文：`GET /api/planner/decomposition/context` 返回已审批需求、设计交接、设计模块、幂等请求号和页面链接；无效来源返回 409。
- 任务生成 API：`POST /api/planner/decomposition` 接收 `source`、`request_id`、`design_version`，在 Flask 进程内完成 M5 / Spec2Plan 生成并返回 `plan_id` 与结果页地址；相同请求号保持幂等。
- 人工验收契约：`POST /tools/planner`、`POST /tools/taskplan` 和 API 的 `acceptance_contract` 字段按需求 ID 输入验收语句/命令/探针；未填时只使用规格显式验收，不会从 Test Plan/Summary 推测。
- 生成：`POST /tools/planner/decomposition` 在 Flask 进程内调用 `backend/features/task_planning/engine`（M5 / Spec2Plan），保存为 Studio plan 后跳转结果页。
- 下载：`GET /tools/decomposition/<plan_id>/download/<md|json>` 读取随 plan 保存的 TaskPlan 文档。
- 演示：`GET /tools/taskplan/course-demo/import` 使用 `fixtures/course-demo/TaskPlan.json`，不参与真实生成。

不再需要 `requests`、FastAPI 后端、8010 端口或 `TASK_DECOMPOSITION_API_URL`。历史任务计划保留原来源引用；来源规格修订后，结果页会提示计划绑定的是旧审批版本。
