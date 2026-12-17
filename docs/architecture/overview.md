# 项目结构与分层总览

本文档描述本次目录迁移的目标结构。迁移是纯结构整理：不引入前端框架、不改后端框架、不改变业务功能。

## 项目定位

- v1 定位：单用户、本机运行、从 GitHub 下载到本地使用。
- 暂不做登录、用户体系和多租户。
- 当前技术栈：Python 3.11+、Flask、Jinja 模板、原生 JavaScript。
- 当前前端就是正式前端，不是临时版本；后续如果进行前端框架重构，将整体替换 `frontend/` 这一层，后端目录不需要随之重排。

## 目标目录

```text
SE-Workflow/
├─ README.md
├─ AGENTS.md
├─ CONTRIBUTING.md
├─ requirements.txt
├─ requirements.lock
├─ .env.example
├─ .gitignore
├─ app.py
├─ start_windows.bat
├─ run_tests.bat
├─ .github/workflows/
│
├─ frontend/
│  ├─ README.md
│  ├─ templates/
│  │  ├─ app/
│  │  │  ├─ base.html
│  │  │  ├─ planner_home.html
│  │  │  ├─ workspace.html
│  │  │  ├─ result.html
│  │  │  ├─ settings.html
│  │  │  └─ message.html
│  │  └─ features/
│  │     ├─ design_spec/
│  │     │  ├─ requirements.html
│  │     │  └─ requirements_panel.html
│  │     ├─ task_planning/
│  │     │  ├─ task_generation.html
│  │     │  └─ tasks_empty.html
│  │     └─ quality/
│  │        └─ testing.html
│  └─ static/
│     ├─ css/
│     │  ├─ style.css
│     │  └─ workspace.css
│     ├─ js/
│     │  ├─ app/
│     │  │  ├─ home.js
│     │  │  ├─ workspace.js
│     │  │  ├─ result.js
│     │  │  └─ settings.js
│     │  └─ features/
│     │     ├─ design_spec/
│     │     │  ├─ requirements.js
│     │     │  └─ requirement_decision.js
│     │     └─ task_planning/
│     │        └─ task_generation.js
│     └─ vendor/
│        └─ vis-network.min.js
│
├─ backend/
│  ├─ README.md
│  ├─ app/
│  │  ├─ main.py
│  │  ├─ factory.py
│  │  ├─ api_gateway.py
│  │  ├─ routes.py
│  │  └─ demo_cases.py
│  ├─ shared/
│  │  ├─ config/
│  │  ├─ engine/                 # 当前平台共享引擎
│  │  ├─ llm/
│  │  ├─ storage/
│  │  ├─ graph/
│  │  ├─ render/
│  │  ├─ contracts/
│  │  └─ schemas/
│  ├─ workflow/
│  ├─ integrations/
│  └─ features/
│     ├─ design_spec/
│     │  ├─ api.py
│     │  ├─ service.py
│     │  ├─ engine/
│     │  ├─ tests/
│     │  └─ README.md
│     ├─ task_planning/
│     │  ├─ api.py
│     │  ├─ service.py
│     │  ├─ engine/
│     │  ├─ tests/
│     │  └─ README.md
│     ├─ task_execution/
│     │  ├─ api.py
│     │  ├─ service.py
│     │  ├─ tests/
│     │  └─ README.md
│     └─ quality/
│        ├─ api.py
│        ├─ service.py
│        ├─ tests/
│        └─ README.md
│
├─ vendor/
│  └─ agent_orchestrator/
├─ reference/
│  └─ m2_m4/
├─ tests/
│  ├─ platform/
│  ├─ frontend/
│  ├─ quality_gate/
│  └─ vendor/
├─ docs/
│  ├─ guides/
│  ├─ architecture/
│  └─ images/
├─ scripts/
├─ examples/
├─ demo_cases/
├─ deliverables/
├─ data/
└─ workspaces/
```

## 层的职责

### 前端

- `frontend/templates/app/`：全局页面壳和跨功能页面。
- `frontend/templates/features/`：按功能归属的页面片段。
- `frontend/static/js/app/`：全局交互和跨功能页面逻辑。
- `frontend/static/js/features/`：按功能归属的 JS。
- `frontend/static/vendor/`：浏览器端第三方资源。

当前 `result.html` 与 `result.js` 同时承载任务计划、编排和执行区域，这是现有页面的事实；本次迁移先把它们放在 `frontend/app/`，不强行拆页面，等以后前端重构时再按功能拆分。

### 后端

- `backend/app/`：Flask 应用组装、路由注册、API 网关、首页/设置/健康检查等平台能力。
- `backend/shared/`：跨功能复用的配置、LLM、存储、图算法、渲染、契约和 schema。
- `backend/shared/engine/`：当前平台共享引擎。按稳妥方案整体保留，暂不把内部计划、编排、执行模块拆散；后续再评估拆分。
- `backend/workflow/`：需要组合多个功能的流水线。
- `backend/features/`：业务功能：
  - `design_spec`：M1 需求到设计规格的流程。
  - `task_planning`：M5 的任务分解与任务编排；两者暂时共用一个 M5 引擎。
  - `task_execution`：simulated / http / 内置代码 Agent 的执行功能入口；当前执行引擎仍在 `backend/shared/engine/`。
  - `quality`：质量与测试页面对应的后端能力。
- `backend/integrations/`：平台对外接入。

### 外部与测试

- `vendor/agent_orchestrator/`：第三方 HEFT 引擎，保留 `LICENSE`、`UPSTREAM.md`。
- `reference/m2_m4/`：M2/M3/M4 参考实现，不作为主业务实现。
- `tests/platform/`：平台集成测试；原根目录 `tests/` 中的平台测试。
- `tests/frontend/`：浏览器端 JS 测试。
- `tests/quality_gate/`：原 `06testing_project/` 的 M6 质量门禁。
- `tests/vendor/`：第三方引擎相关测试。
- 各功能自己的单元测试仍放在 `backend/features/*/tests/`，不迁到顶层。

## 依赖规则

1. `backend/features/*` 可以依赖 `backend/shared/`，不要直接 import 其他 feature 的内部模块。
2. 功能之间需要组合时，由 `backend/workflow/` 或公开的 `service.py` 负责。
3. `backend/app/` 负责组装和注册功能；功能不反向依赖 `backend/app/`。
4. 前端只通过 HTTP API 调用后端，不能 import 后端 Python 模块。
5. 跨功能使用的数据结构（DesignSpec、TaskPlan、ExecutionRecord 等）放在 `backend/shared/contracts/` 或明确的共享模块中。
6. 运行时目录（`data/`、`workspaces/`）和生成交付物（`deliverables/`）不进入源码包。

## 本阶段明确不做

- 不引入 React、Vue、TypeScript、Vite、`package.json` 或任何前端构建工具。
- 不改变 Flask 后端框架。
- 不增加登录、权限、多用户和租户隔离。
- 不拆微服务。
- 不在目录迁移阶段重写业务逻辑、不重写页面交互。
- 不强行拆分 M5 的分解和编排内部代码，不强行拆分跨功能的 `result.*` 页面。
- 当前不拆分共享 `engine/` 的内部模块。
