# Studio 任务分解接入

Studio 通过 `install(app, save_plan=…, get_plan=…)` 注册任务分解工具，继续使用宿主现有的方案存取方法；`task_decomposition_panel.html` 展示任务树、依赖图、追溯和两份文档。

- 入口：`GET /tools/planner` 是任务与编排统一入口（模块 1 输出或自定义规格 → 工作台）；`GET /tools/decomposition?run=…&version=…&design=…` 仍用于核对模块 1 的已审批需求与设计交接。
- 人工验收契约：`POST /tools/planner`、`POST /tools/taskplan` 和 API 的 `acceptance_contract` 字段按需求 ID 输入验收语句/命令/探针；未填时只使用规格显式验收，不会从 Test Plan/Summary 推测。
- 生成：`POST /tools/planner/decomposition` 在 Flask 进程内调用 `backend/features/task_planning/engine`（M5 / Spec2Plan），保存为 Studio plan 后跳转结果页。
- 下载：`GET /tools/decomposition/<plan_id>/download/<md|json>` 读取随 plan 保存的 TaskPlan 文档。
- 演示：`GET /tools/taskplan/course-demo/import` 使用 `fixtures/course-demo/TaskPlan.json`，不参与真实生成。

不再需要 `requests`、FastAPI 后端、8010 端口或 `TASK_DECOMPOSITION_API_URL`。历史任务计划保留原来源引用；来源规格修订后，结果页会提示计划绑定的是旧审批版本。
