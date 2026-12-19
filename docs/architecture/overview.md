# 项目结构与分层总览

本文档描述当前项目结构。目录迁移完成后，项目按“前端/后端”和“功能板块”两个维度组织，公共能力和运行时数据单独分层；前端主要页面迁移已完成。

## 项目定位

- v1 定位：单用户、本机运行、从 GitHub 下载到本地使用。
- 暂不做登录、用户体系和多租户。
- 当前技术栈：后端 Python 3.11+ + Flask；前端主要页面已迁移到 React + TypeScript + Vite + Material UI，结果页工作流程图使用 React Flow。
- 目前 `/`、`/requirements`、`/tools/planner`、`/tools/decomposition`、`/settings`、`/testing`、结果页 `/result/<plan_id>` 和独立 Agent 排期报告页 `/result/<plan_id>/orchestration-report` 已由 React 接管；旧 Jinja 仅保留错误页和已确认的后端表单兼容响应。
- 目录结构迁移已完成；前端框架迁移是后续独立阶段，当前状态见 `frontend/README.md`。

## 当前目录

```text
SE-Workflow/
├─ README.md
├─ AGENTS.md
├─ CONTRIBUTING.md
├─ requirements.txt
├─ requirements.lock
├─ .env.example
├─ .gitignore
├─ app.py                         # 根启动入口，转调 backend/app/main.py
├─ start_windows.bat
├─ run_tests.bat
├─ .github/workflows/
│
├─ frontend/
│  ├─ README.md
│  ├─ package.json                 # 新前端依赖
│  ├─ src/                         # React + TypeScript 新前端
│  ├─ dist/                        # 构建产物（随仓库提交）
│  ├─ e2e/                         # Playwright 测试
│  ├─ templates/                   # 保留的旧 Jinja 错误页和表单兼容响应
│  │  ├─ app/                     # 基础布局、错误页、旧表单回退页
│  │  └─ features/                # 任务生成兼容回退页
│  └─ static/                      # 保留的旧基础样式（兼容表单/错误页）
│     └─ css/
│
├─ backend/
│  ├─ README.md
│  ├─ app/                        # Flask 平台壳、API 网关、演示案例注册
│  ├─ shared/
│  │  ├─ config/                  # .env、配置、Prompt、Agent/规则数据
│  │  └─ engine/                  # 平台共享引擎（当前整体保留）
│  ├─ integrations/               # Studio 面板接入
│  └─ features/
│     ├─ design_spec/             # M1：api.py + engine/ + README
│     ├─ task_planning/           # M5：adapter.py + engine/ + README
│     ├─ task_execution/          # 执行 API + engine（模拟、HTTP、内置代码 Agent）
│     └─ quality/                 # 功能边界已保留，质量门禁测试在 tests/quality_gate
│
├─ vendor/agent_orchestrator/     # 第三方 HEFT 引擎（保留 LICENSE / UPSTREAM.md）
├─ reference/m2_m4/               # M2/M3/M4 参考实现
├─ tests/
│  ├─ platform/                   # 平台测试
│  ├─ vendor/                     # 第三方引擎测试
│  └─ quality_gate/               # 质量门禁与 run_all.py
├─ docs/
│  ├─ guides/                     # 操作流程、任务执行流程说明
│  ├─ architecture/               # 结构总览与迁移记录
│  └─ images/                     # 页面截图
├─ scripts/
├─ examples/                      # 演示案例
├─ demo_cases/                    # 案例回放数据
├─ deliverables/                  # 正常任务生成的交付物
├─ data/                          # 运行时数据（git 忽略）
└─ workspaces/                    # 运行时工作区（git 忽略）
```

## 层的职责

### 前端

- `frontend/src/`：React + TypeScript 新前端，目前包含应用外壳、路由、Material UI 主题、API 请求层、首页、需求与设计页、任务与编排页、任务生成页、设置页、测试与质量页、结果页和独立排期报告页；结果页工作流程图、任务分解、编排文档、Agent 排期和执行任务组件均在 `frontend/src/` 内。
- `frontend/dist/`：构建后的前端资源，随仓库提交；Flask 用它提供已迁移页面入口和 `/assets/` 构建资源。
- `frontend/e2e/`：Playwright 浏览器流程测试。
- `frontend/templates/`：保留的旧 Jinja 错误页和表单兼容响应；不再承载主要页面。
- `frontend/static/`：保留的旧基础 CSS，用于错误页和兼容表单；旧页面 JavaScript 已移除。

结果页已整体迁移到 React：五个 Tab、工作流程图、任务/连线编辑、保存/导出/还原/重排、Agent 排期和执行状态机均由 React 组件和控制器负责；旧 `result.html`、`result.js` 与 vis-network 资源已移除，结果页 URL、Tab 顺序和操作流程保持不变。

独立 Agent 排期报告页已迁移到 React：结果页「Agent 排期」Tab 和新窗口共用 `/result/<plan_id>/orchestration-report`，页面通过 `GET /api/plan/<plan_id>/orchestration-report` 读取报告数据；`GET /api/v1/plans/<plan_id>/report` 继续保留服务端 HTML 报告兼容。

任务生成页 `/tools/decomposition` 已迁移到 React：保留从已审批需求/设计交接读取上下文、`request_id` 幂等、`sessionStorage` 状态恢复、成功跳转结果页、失败重试以及来源规格/手动输入入口。对应新 API 为 `GET /api/planner/decomposition/context` 和 `POST /api/planner/decomposition`。

### 后端

- `backend/app/`：Flask 应用组装、路由注册、API 网关、首页/设置/健康检查等平台能力。
- `backend/shared/config/`：配置、Prompt、Agent 与规则数据。
- `backend/shared/engine/`：平台共享引擎；保留跨功能的计划、编排桥接、存储、图算法、渲染等实现，后续再评估拆分。
- `backend/features/`：业务功能：
  - `design_spec`：M1 需求到设计规格的流程。
  - `task_planning`：M5 的任务分解与任务编排；两者暂时共用一个 M5 引擎。
  - `task_execution`：simulated / http / 内置代码 Agent 的执行功能；`api.py` 提供执行路由，`engine/` 提供执行运行时、执行器、工作区与内置代码 Agent。
  - `quality`：质量与测试功能入口；实际门禁测试在 `tests/quality_gate/`。
- `backend/integrations/`：平台对外接入。

### 外部与测试

- `vendor/agent_orchestrator/`：第三方 HEFT 引擎，保留 `LICENSE`、`UPSTREAM.md`。
- `reference/m2_m4/`：M2/M3/M4 参考实现，不作为主业务实现。
- `tests/platform/`：平台集成测试。
- `frontend/src/**/*.test.tsx`：Vitest 前端测试；`frontend/e2e/`：Playwright 流程测试。
- `tests/quality_gate/`：全仓质量门禁和 M6 测试。
- `tests/vendor/`：第三方引擎测试。
- 各功能自己的测试仍放在对应功能引擎目录内，不迁到顶层。

## 依赖规则

1. `backend/features/*` 可以依赖 `backend/shared/`，不要直接 import 其他 feature 的内部模块。
2. 跨功能组合目前由 `backend/shared/engine/` 中的流水线负责；后续可以单列 `backend/workflow/`。
3. `backend/app/` 负责组装和注册；功能不反向依赖 `backend/app/`。
4. 前端只通过 HTTP API 调用后端，不能 import 后端 Python 模块。
5. 跨功能共用的数据结构目前由 `backend/shared/engine/schema.py` 和各模块的契约模型承载；后续再抽出统一 contracts。
6. 运行时目录（`data/`、`workspaces/`）和生成交付物（`deliverables/`）不进入源码包。

## 结构迁移阶段约定（已完成）

- 结构迁移阶段只整理目录，不引入 React、Vue、TypeScript、Vite、`package.json` 或前端构建工具；前端框架迁移作为后续独立阶段进行。
- 不改变 Flask 后端框架。
- 不增加登录、权限、多用户和租户隔离。
- 不拆微服务。
- 不在目录迁移阶段重写业务逻辑、不重写页面交互。
- 不强行拆分 M5 的分解和编排内部代码，不强行拆分跨功能的 `result.*` 页面。
- 当前不拆分共享 `engine/` 的内部模块。

## 后续可选方向

- 前端主要页面和独立排期报告页迁移已完成：使用 React + TypeScript + Vite + Material UI；后续继续评估旧兼容表单的清理。
- 将共享引擎中仍属于计划等功能的代码逐步抽到对应 feature；任务执行引擎已归入 `backend/features/task_execution/`。
- 为 `quality` 补齐独立 API/service 目录；当前它保留清晰的功能入口，质量门禁测试位于 `tests/quality_gate/`。
- 视需要把跨功能流水线单列为 `backend/workflow/` 和共享 contracts 层。
