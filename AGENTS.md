# AGENTS.md

本文件是 AI Agent 进入 SE-Workflow 仓库的第一入口。开始修改前，请先读：

1. `README.md`
2. `docs/architecture/overview.md`
3. `docs/architecture/migration.md`
4. 要修改的功能目录中的 `README.md`（目录迁移完成后）

## 项目定位

- 项目是本地单用户运行的 SE-Workflow Studio：需求/设计规格 → 任务计划 → 任务执行 → 质量测试。
- 当前技术栈：Python / Flask / Jinja 模板 / 原生 JS。
- 当前结构迁移不引入任何前端框架，不改后端框架，不增加登录或多用户体系。
- 当前正在分阶段迁移目录。目标结构见 `docs/architecture/overview.md`；实际进度见 `docs/architecture/migration.md`。迁移完成前，部分代码仍可能位于旧路径。

## 常用命令

当前基线命令（迁移完成后会随目录更新）：

```text
python -m pip install -r requirements.txt
python app.py
python tests/quality_gate/run_all.py
python -m pytest tests/platform tests/vendor -q
python -m pytest backend/features/design_spec/engine/tests -q
python -m pytest backend/features/task_planning/engine/tests -q
python -m pytest tests/quality_gate -q
```

测试运行需要可写的临时目录；不要为了让测试跳过必要依赖而修改测试逻辑。

## 目录边界

目标结构的主要规则：

- `frontend/`：当前正式前端的模板、JS、CSS；不是临时目录。
- `backend/app/`：Flask 平台壳、路由注册、API 网关、首页/设置等。
- `backend/shared/`：跨功能公共设施、配置、存储、LLM、图算法、契约与 schema；当前还包含暂未拆分的共享引擎 `engine/`。
- `backend/features/`：业务功能，包括 `design_spec`、`task_planning`、`task_execution`、`quality`。
- `backend/workflow/`：跨功能流水线。
- `vendor/`：第三方代码；`reference/`：M2-M4 参考实现。
- `tests/`：平台、前端、质量门禁和第三方测试；各功能自己的单元测试仍放在对应功能目录下。
- `data/`、`workspaces/`：运行时目录，由 git 忽略，不放入源码。
- `examples/`、`demo_cases/`、`deliverables/`：演示案例、回放数据、正常任务交付物，保持在顶层。

后续迁移完成后，功能之间不要直接导入彼此的内部实现；需要协作时通过 `backend/workflow` 或公开的 `service.py`。功能代码只依赖 `backend/shared`，不反向依赖 `backend/app`。

## 修改规则

- 不改变业务行为，不顺手重写功能；目录迁移阶段只解决移动、导入、路径、配置和测试引用。
- 不删除未明确要求删除的用户文件；`CONTRIBUTING.md` 等未确认文件先保持原样。
- 不提交 `.env`、密钥或运行时数据。
- 不执行 `git push`。只有在用户明确要求时才做本地提交之外的远程操作。
- 遇到需要产品决策、删除文件、改变行为或测试无法解释的问题时，先停下来询问用户，不要自行判断。
- 提交信息采用以下格式（来自用户提供的贡献指南）：

```text
type(scope) : subject
```

允许的 type：`feat`、`fix`、`docs`、`style`、`refactor`、`perf`、`test`、`build`、`revert`、`chore`。scope 可选，subject 必须简短清晰。目录结构变化使用 `style`。

## 当前迁移约定

- 阶段进度、每阶段的验证要求和本地提交记录见 `docs/architecture/migration.md`。
- 每个阶段完成后先在本地验证，再提交一个阶段 commit；不推送。
- 迁移前的基线测试已经通过；后续阶段以同一组测试作为回归门禁。
