# AGENTS.md

本文件是 AI Agent 进入 SE-Workflow 仓库的第一入口。开始修改前，请先读：

1. `README.md`
2. `docs/architecture/overview.md`
3. 要修改的功能目录中的 `README.md`

## 项目定位

- 本地单用户运行的 SE-Workflow Studio：需求/设计规格 → 任务计划 → 任务执行 → 质量测试。
- 当前技术栈：Python / Flask / Jinja 模板 / 原生 JS。
- 当前不引入前端框架，不改后端框架，不增加登录或多用户体系。
- 目录分层已完成；结构与各层职责见 `docs/architecture/overview.md`，迁移过程和提交记录见 `docs/architecture/migration.md`。
- 后续前端框架重构将替换 `frontend/`；后端在 `backend/`，功能入口在 `backend/features/`。

## 常用命令

```text
python -m pip install -r requirements.txt
python app.py
python tests/quality_gate/run_all.py
python -m pytest tests/platform tests/vendor -q
python -m pytest backend/features/design_spec/engine/tests -q
python -m pytest backend/features/task_planning/engine/tests -q
python -m pytest tests/quality_gate -q
node tests/frontend/test_requirement_decision.js
```

测试运行需要可写的临时目录；不要为了让测试跳过必要依赖而修改测试逻辑。

## 目录边界

- `frontend/`：当前正式前端的模板、JS、CSS；不是临时目录。
- `backend/app/`：Flask 平台壳、路由注册、API 网关、首页/设置/演示案例注册。
- `backend/shared/config/`：配置、Prompt、Agent 与规则数据。
- `backend/shared/engine/`：当前平台共享引擎（按约定整体保留，后续再评估拆分）。
- `backend/features/`：业务功能，包括 `design_spec`、`task_planning`、`task_execution`、`quality`。
- `backend/integrations/`：Studio 等平台接入。
- `vendor/`：第三方代码；`reference/`：M2-M4 参考实现。
- `tests/platform/`：平台测试；`tests/vendor/`：第三方测试；`tests/frontend/`：JS 测试；`tests/quality_gate/`：质量门禁和 M6 测试。
- 功能自己的测试继续放在对应功能引擎的 `tests/` 下。
- `data/`、`workspaces/`：运行时目录，由 git 忽略。
- `examples/`、`demo_cases/`、`deliverables/`：演示案例、回放数据、正常任务交付物，保持在顶层。

功能之间不要直接导入彼此的内部实现；当前跨功能流程由 `backend/shared/engine/` 承载，后续需要时再拆出 `backend/workflow/`。功能代码只依赖 `backend/shared`，不反向依赖 `backend/app`。

## 修改规则

- 不改变业务行为，不顺手重写功能；结构已稳定，新增改动遵循现有职责边界。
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
