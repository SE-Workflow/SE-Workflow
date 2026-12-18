# 项目结构与分层总览

本文档描述当前项目结构。目录迁移完成后，项目按“前端/后端”和“功能板块”两个维度组织，公共能力和运行时数据单独分层；前端框架迁移正在进行中。

## 项目定位

- v1 定位：单用户、本机运行、从 GitHub 下载到本地使用。
- 暂不做登录、用户体系和多租户。
- 当前技术栈：后端 Python 3.11+ + Flask；前端正从 Jinja 模板 + 原生 JavaScript 迁移到 React + TypeScript + Vite + Material UI，结果页逐步使用 React Flow。
- 目前 `/`、`/requirements`、`/tools/planner`、`/settings`、`/testing` 已由 React 接管，结果页的任务分解、编排文档、Agent 排期和执行分区已通过 React 岛接入，其余页面和结果页其余分区仍由旧前端承接；新前端工程位于 `frontend/src/`，按页面逐步替换，迁移完成后移除旧前端。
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
│  ├─ templates/                   # 迁移中的旧 Jinja 页面
│  │  ├─ app/                     # 全局布局、首页、工作台、设置、result
│  │  └─ features/                # design_spec / task_planning / quality
│  └─ static/                      # 迁移中的旧前端资源
│     ├─ css/
│     ├─ js/app/                  # 全局交互与跨功能 result.js
│     ├─ js/features/             # design_spec / task_planning
│     └─ vendor/                  # vis-network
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
│     ├─ task_execution/          # 功能边界已保留，执行引擎暂在 shared/engine
│     └─ quality/                 # 功能边界已保留，质量门禁测试在 tests/quality_gate
│
├─ vendor/agent_orchestrator/     # 第三方 HEFT 引擎（保留 LICENSE / UPSTREAM.md）
├─ reference/m2_m4/               # M2/M3/M4 参考实现
├─ tests/
│  ├─ platform/                   # 平台测试
│  ├─ vendor/                     # 第三方引擎测试
│  ├─ frontend/                   # 浏览器 JS 测试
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

- `frontend/src/`：React + TypeScript 新前端，目前包含应用外壳、路由、Material UI 主题、API 请求层、已迁移的首页、需求与设计页、任务与编排页、设置页、测试与质量页，以及结果页的 React 岛。
- `frontend/dist/`：构建后的前端资源，随仓库提交；Flask 用它提供已迁移页面入口和 `/assets/` 构建资源。
- `frontend/e2e/`：Playwright 浏览器流程测试。
- `frontend/templates/`：尚未迁移的旧 Jinja 页面，在对应 URL 切换前继续提供服务。
- `frontend/static/`：旧前端 CSS、JavaScript 和 `vis-network` 等资源。

旧版 `result.html` 与 `result.js` 同时承载任务计划、编排和执行区域；React 迁移已按分区开始：任务分解、编排文档、Agent 排期和执行分区由 React 岛提供，工作流程图仍由旧页面承接，页面顺序和操作流程保持不变。

### 后端

- `backend/app/`：Flask 应用组装、路由注册、API 网关、首页/设置/健康检查等平台能力。
- `backend/shared/config/`：配置、Prompt、Agent 与规则数据。
- `backend/shared/engine/`：按稳妥方案整体保留的平台共享引擎；其中包含当前计划、编排、执行桥接、存储、图算法、渲染等实现，后续再评估拆分。
- `backend/features/`：业务功能：
  - `design_spec`：M1 需求到设计规格的流程。
  - `task_planning`：M5 的任务分解与任务编排；两者暂时共用一个 M5 引擎。
  - `task_execution`：simulated / http / 内置代码 Agent 的执行功能入口；执行引擎当前仍在 `backend/shared/engine/`。
  - `quality`：质量与测试功能入口；实际门禁测试在 `tests/quality_gate/`。
- `backend/integrations/`：平台对外接入。

### 外部与测试

- `vendor/agent_orchestrator/`：第三方 HEFT 引擎，保留 `LICENSE`、`UPSTREAM.md`。
- `reference/m2_m4/`：M2/M3/M4 参考实现，不作为主业务实现。
- `tests/platform/`：平台集成测试。
- `tests/frontend/`：浏览器端 JS 测试。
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

- 前端框架迁移进行中：使用 React + TypeScript + Vite + Material UI，结果页逐步使用 React Flow；按页面逐步替换旧前端。
- 将共享引擎中属于执行、计划等功能的代码逐步抽到对应 feature；当前执行引擎仍整体在 `backend/shared/engine/`。
- 为 `task_execution`、`quality` 补齐独立 API/service 目录；当前它们先保留清晰的功能入口。
- 视需要把跨功能流水线单列为 `backend/workflow/` 和共享 contracts 层。
