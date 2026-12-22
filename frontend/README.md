# 前端目录

SE-Workflow 的主要页面已从 Jinja 模板 + 原生 JavaScript 迁移到 **React + TypeScript + Vite + Material UI**；结果页工作流程图使用 **React Flow**。旧 Jinja 仅保留错误页和已确认的后端表单兼容响应。

当前已迁移 **工作台首页 `/`**、**需求与设计页 `/requirements`**、**任务与编排页 `/tools/planner`**、**任务生成页 `/tools/decomposition`**、**设置页 `/settings`**、**测试与质量页 `/testing`** 和**结果页 `/result/<plan_id>`** 到 React + Material UI；结果页工作流程图使用 React Flow。React 工程、路由、API 请求层和测试基础设施已经建立。

页面 URL、页面顺序和操作流程保持不变；旧前端模板和旧原生 JS 已清理，只保留错误响应和兼容表单。独立 Agent 排期报告页已迁移到 React；v1 HTML 报告 API 和 M5 文档产物继续使用服务端渲染。

## 需求与设计规格

新建 core 运行默认生成 v2。页面中的“第 1 版”指该工件的修订序号。进入“高级视图” → “事件与用量” → “分阶段用量与耗时”，可核对六阶段的版本数、调用次数、Token、耗时、自动修订和未关闭问题。参见[操作截图和交接包说明](../docs/guides/m1-phase5.md)。

创建流程时，可添加最多 10 份 MD、TXT、CSV、TSV、JSON、DOCX 或 PDF 资料，也可选择一个已有项目目录或 ZIP。工作流会根据想法和文件内容判断一份资料是需求说明还是系统运行所需的初始数据，不需要先手工选择数据类别。目录选择器先排除隐藏目录、常见凭据和构建文件，再按每批最多 300 个文件、6 MiB 上传。导入前可指定完整提交哈希。确认基线后输入变更目标，或使用已导入资料直接开始。移除选择会解除当前表单的关联，已上传资料仍保留在本地输入区。

想法阶段如果判断核心场景需要一批已有数据，会显示运行数据需求，可上传真实数据、生成示例数据或暂不提供；生成的数据始终标注为示例，不作为真实业务数据。展开“导入资料与原文引用”可以核对文档名、哈希、位置与引文。已有项目会显示静态分析得出的候选模块、接口、数据模型、回归范围和增量建议。真实模型会收到文档片段和结构摘要，请在导入前脱敏。具体限制见 [设计规格引擎说明](../backend/features/design_spec/engine/README.md#导入与增量设计)。

`/requirements` 默认使用引导视图。创建时可自动选择分析深度，也可指定快速、标准或严格。引导视图展示六阶段进度、理解摘要、风险、未决项和当前版本的确认操作。完成后可切换查看并下载需求规格与设计规格。

高级视图保留阶段标签、历史版本、结构化内容、修订草案和事件记录。切换视图会保留同一确认节点中尚未提交的回答。带 `?stage=...` 的链接直接打开高级视图，兼容流程继续使用原工作台。

## 目录

```text
frontend/
├─ package.json                   # React / Material UI / React Flow / Vitest / Playwright 依赖
├─ package-lock.json
├─ index.html                     # Vite 入口 HTML
├─ vite.config.ts                 # 构建和开发代理配置
├─ vitest.config.ts               # Vitest 配置
├─ playwright.config.ts           # Playwright 配置
├─ src/                           # 新前端源码
│  ├─ main.tsx                    # React 挂载入口
│  ├─ theme.ts                    # Material UI 主题
│  ├─ app/                        # 路由、应用外壳和导航
│  ├─ pages/                      # 页面（首页、需求与设计页、任务与编排页、任务生成页、设置页、测试与质量页、结果页、独立排期报告）
│  ├─ islands/                    # 结果页分区组件（结果图、任务分解、编排文档、Agent 排期、执行；也可独立挂载测试）
│  ├─ api/                        # API 请求基础层
│  └─ test/                       # 测试工具和 setup
├─ e2e/                           # Playwright 端到端测试
├─ public/                        # 浏览器静态资源（favicon 等）
├─ templates/                     # 保留的旧 Jinja 错误页和表单兼容响应
└─ static/                        # 保留的旧基础 CSS（兼容表单/错误页）
```

保留的旧页面文件：

- `templates/app/`：旧基础布局、错误提示页和旧表单错误回退页。
- `templates/features/task_planning/tasks_empty.html`：旧自定义规格表单的错误回退页。
- `static/css/`：旧错误页和兼容表单使用的基础样式；旧页面 JavaScript 已移除。

## 开发命令

要求 Node.js 22.12+ 和 npm。最终用户仍只需安装 Python 使用构建后的前端；Node.js 只用于开发和构建。

```powershell
cd frontend
npm install
npx playwright install chromium firefox
npm run dev
```

其他命令：

```powershell
npm run lint          # oxlint
npm test              # Vitest 单元/组件测试
npm run test:e2e      # 先构建，再运行 Chromium + Firefox 流程测试
npm run build         # TypeScript 检查 + Vite 生产构建
npm run preview       # 预览构建产物
```

`npm run dev` 用于开发新 React 页面：`/`、`/requirements`、`/tools/planner`、`/tools/decomposition`、`/settings`、`/testing` 和 `/result/<plan_id>` 可预览；任务生成页和结果页还需要本地 Flask 提供 API、需求记录和方案数据。旧错误页和兼容表单继续通过根目录的 `python app.py` 访问；开发代理把 `/api` 请求转发到 `http://127.0.0.1:5000`。

## 当前迁移状态

- `/`、`/requirements`、`/tools/planner`、`/tools/decomposition`、`/settings`、`/testing`、`/result/<plan_id>` 和 `/result/<plan_id>/orchestration-report` 已由 React 接管；主要页面迁移完成，旧 Jinja 仅保留错误响应和已确认的兼容表单。
- 任务生成页保留从已审批需求/设计交接进入生成、`request_id` 幂等、`sessionStorage` 状态恢复、错误重试、来源规格和手动输入入口；旧 `task_generation.html`、`task_generation.js` 已移除。
- 结果页的五个 Tab、React Flow 工作流程图、任务/连线编辑、保存/导出/还原/重排、任务追溯和执行状态机均已由 React 实现；旧 `result.html`、`result.js` 与 vis-network 资源已移除。
- 独立 Agent 排期报告页 `/result/<plan_id>/orchestration-report` 已迁移到 React：保留概览、KPI、编排流程图、执行甘特图、阶段波次、浮动分析、质量指标、任务聚焦、拖拽、CSV 导出、打印和帮助；后端新增报告 JSON 接口，v1 HTML 报告 API 继续兼容。
- 新工程包含首页、需求与设计页、任务与编排页、任务生成页、设置页、测试与质量页、结果页和独立排期报告页；React 内部未知路径显示页面不存在，服务端 404 和兼容表单继续使用旧错误页，`/demo/<case_id>` 继续由 Flask 做服务端跳转。
- 旧 `templates/`、`static/` 仅服务错误页和兼容表单；旧页面脚本、旧任务面板模板、旧任务生成脚本和旧浏览器 JS 测试已移除。
- `src/api/client.ts` 统一处理 JSON 请求、错误信息和现有 `X-API-Key` 行为。
- 新前端测试基础设施已接入 Vitest + Playwright。
- `frontend/dist/` 已随仓库提交，保证最终用户不需安装 Node.js；前端代码变更后需要重新构建并提交构建产物。
- Flask 已为 `/`、`/requirements`、`/tools/planner`、`/tools/decomposition`、`/settings`、`/testing`、`/result/<plan_id>` 和 `/result/<plan_id>/orchestration-report` 提供 React 页面，并在 `/assets/` 提供构建资源；旧 Jinja 路由仅用于错误响应和兼容表单。
- `main.tsx` 保留各分区根的独立挂载入口，供组件级 E2E harness 使用；正常访问已迁移页面会直接加载 React 应用路由。结果页由 `ResultPage` 组合分区组件，不再由旧模板注入岛根节点。
- 执行状态机位于 `src/pages/result/ResultExecutionController.ts`，负责启动、步进、轮询、停止和人工决定；结果页通过 `window.__SE_WORKFLOW__` 适配层向既有分区组件提供当前执行状态和方案状态。

## 后续页面迁移规则

1. 保持现有 URL、页面顺序和操作流程不变。
2. 一次只替换一个页面或一个明确的页面分区，并补对应测试。
3. 使用 Material UI；结果页流程图使用 React Flow，并保留拖动、编辑、重排、关键路径、坐标保存等现有行为。
4. 真实模型/执行相关流程保留人工验收，自动化测试使用 Mock 或固定数据。
5. 已确认的旧表单兼容、重定向、下载和 v1 HTML 报告 API 继续保留；独立报告网页由 React 提供，不再增加可见的旧版入口。
6. 新页面接管路由后，把路径登记到 `src/app/migratedRoutes.ts`；同时让 Flask 对应路由返回 `frontend/dist/index.html`，并重新构建、提交 `frontend/dist/`。

项目内的结构说明见 [结构总览](../docs/architecture/overview.md)。
