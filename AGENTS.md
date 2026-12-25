# AGENTS.md

本文件是 AI Agent 进入 SE-Workflow 仓库的第一入口。开始修改前，请先读：

1. `README.md`
2. `docs/architecture/overview.md`
3. 要修改的功能目录中的 `README.md`

## 项目定位

- 本地单用户运行的 SE-Workflow Studio：需求/设计规格 → 任务计划 → 任务执行 → 质量测试。
- 当前技术栈：后端 Python + Flask；前端主要页面已迁移到 React + TypeScript + Vite + Material UI，结果页工作流程图使用 React Flow。
- 前端主要页面迁移完成；`/`、`/requirements`、`/tools/planner`、`/tools/decomposition`、`/settings`、`/testing`、结果页 `/result/<plan_id>` 和独立 Agent 排期报告页 `/result/<plan_id>/orchestration-report` 已由 React 提供（结果页工作流程图使用 React Flow）；v1 HTML 报告 API 继续保留；旧 Jinja 仅保留错误页和已确认的后端表单兼容响应；不改后端框架，不增加登录或多用户体系。
- 目录分层已完成；结构与各层职责见 `docs/architecture/overview.md`，结构迁移记录见 `docs/architecture/migration.md`。
- 前端工程当前状态和开发命令见 `frontend/README.md`；主要页面和独立排期报告页已由 React 接管，旧兼容表单、错误页和 v1 HTML 报告 API 保留原有后端能力。

## 常用命令

```text
python -m pip install -r requirements.txt
python app.py
python tests/quality_gate/run_all.py
python -m pytest tests/platform tests/vendor -q
python -m pytest backend/features/design_spec/engine/tests -q
python -m pytest backend/features/task_planning/engine/tests -q
python -m pytest tests/quality_gate -q

cd frontend
npm install
npm run dev
npm test
npm run test:e2e
npm run build
```

测试运行需要可写的临时目录；不要为了让测试跳过必要依赖而修改测试逻辑。

## 目录边界

- `frontend/src/`：React + TypeScript 新前端；`frontend/e2e/`：Playwright 测试。
- `frontend/dist/`：构建产物，随仓库提交；修改 `frontend/src/` 后需重新运行 `npm run build` 并提交对应构建产物。
- `frontend/templates/`、`frontend/static/`：保留的旧错误页、兼容表单和基础样式；不再承载主要页面或旧页面 JavaScript。
- `backend/app/`：Flask 平台壳、路由注册、API 网关、首页/设置/演示案例注册。
- `backend/shared/config/`：配置、Prompt、Agent 与规则数据。
- `backend/shared/engine/`：当前平台共享引擎（按约定整体保留，后续再评估拆分）。
- `backend/features/`：业务功能，包括 `design_spec`、`task_planning`、`task_execution`、`quality`。
- `backend/integrations/`：Studio 等平台接入。
- `vendor/`：第三方代码；`reference/`：M2-M4 参考实现。
- `tests/platform/`：平台测试；`tests/vendor/`：第三方测试；`tests/quality_gate/`：质量门禁和 M6 测试。
- 功能自己的测试继续放在对应功能引擎的 `tests/` 下。
- `data/`、`workspaces/`：运行时目录，由 git 忽略。
- `examples/`、`demo_cases/`、`deliverables/`：演示案例、回放数据、正常任务交付物，保持在顶层。

功能之间不要直接导入彼此的内部实现；当前跨功能流程由 `backend/shared/engine/` 承载，后续需要时再拆出 `backend/workflow/`。功能代码只依赖 `backend/shared`，不反向依赖 `backend/app`。

## 修改规则

- 不改变业务行为，不顺手重写功能；结构已稳定，新增改动遵循现有职责边界。
- 前端重构只做已确认的方案和页面迁移，不改变 URL、页面顺序和业务操作流程；一次只替换一个可验证的页面或页面分区。
- 不删除未明确要求删除的用户文件；未确认的文件先保持原样。
- 不提交 `.env`、密钥或运行时数据。
- 不执行 `git push`。只有在用户明确要求时才做本地提交之外的远程操作。
- 遇到需要产品决策、删除文件、改变行为或测试无法解释的问题时，先停下来询问用户，不要自行判断。
- 提交信息采用以下格式：

```text
type(scope) : subject
```

允许的 type：`feat`、`fix`、`docs`、`style`、`refactor`、`perf`、`test`、`build`、`revert`、`chore`。scope 可选，subject 必须简短清晰。目录结构变化使用 `style`。

## 提交约定

- 完整的贡献指南和提交信息规范见 `CONTRIBUTING.md`。
- 每个阶段或每组独立改动完成后，先在本地验证，再提交本地 commit。
- 不做未要求的推送。
- 结构迁移阶段的提交记录保留在 `docs/architecture/migration.md`，后续开发不必沿用历史提交信息。
