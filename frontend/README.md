# 前端目录

SE-Workflow 的前端正在从 Jinja 模板 + 原生 JavaScript 迁移到 **React + TypeScript + Vite + Material UI**；结果页工作流程图使用 **React Flow**。

当前已迁移 **工作台首页 `/`**、**需求与设计页 `/requirements`**、**任务与编排页 `/tools/planner`**、**设置页 `/settings`**、**测试与质量页 `/testing`** 和**结果页 `/result/<plan_id>`** 到 React + Material UI；结果页工作流程图使用 React Flow。React 工程、路由、API 请求层和测试基础设施已经建立。

最终目标是：页面 URL、页面顺序和操作流程不变，按页面逐步替换，全部迁移完成后删除剩余旧前端模板和旧 JS，不再保留旧版入口。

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
│  ├─ pages/                      # 页面（首页、需求与设计页、任务与编排页、设置页、测试与质量页、结果页）
│  ├─ islands/                    # 结果页分区组件（结果图、任务分解、编排文档、Agent 排期、执行；也可独立挂载测试）
│  ├─ api/                        # API 请求基础层
│  └─ test/                       # 测试工具和 setup
├─ e2e/                           # Playwright 端到端测试
├─ public/                        # 浏览器静态资源（favicon 等）
├─ templates/                     # 迁移中的旧 Jinja 模板
└─ static/                        # 迁移中的旧前端 CSS/JS
```

旧页面目录：

- `templates/app/`：旧基础布局、首页、工作台、设置和提示页。
- `templates/features/`：需求与设计、任务生成、测试与质量页面。
- `static/js/app/`、`static/js/features/`：旧原生 JavaScript。
- `static/css/`：尚未迁移页面的旧样式。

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

`npm run dev` 用于开发新 React 页面：`/`、`/requirements`、`/tools/planner`、`/settings`、`/testing` 和 `/result/<plan_id>` 可预览；结果页还需要本地 Flask 提供 API 和方案数据。其他未迁移页面继续通过根目录的 `python app.py` 访问；开发代理把 `/api` 请求转发到 `http://127.0.0.1:5000`。

## 当前迁移状态

- `/`、`/requirements`、`/tools/planner`、`/settings`、`/testing` 和 `/result/<plan_id>` 已由 React 接管；其他现有 URL 仍由旧页面提供。
- 结果页的五个 Tab、React Flow 工作流程图、任务/连线编辑、保存/导出/还原/重排、任务追溯和执行状态机均已由 React 实现；旧 `result.html`、`result.js` 与 vis-network 资源已移除。
- 新工程当前包含首页、需求与设计页、任务与编排页、设置页、测试与质量页和其他页面的迁移占位页。
- 旧 `templates/`、`static/` 在剩余页面完成迁移前不要删除；结果页旧模板和旧脚本已删除。
- `src/api/client.ts` 统一处理 JSON 请求、错误信息和现有 `X-API-Key` 行为。
- 新前端测试基础设施已接入 Vitest + Playwright。
- `frontend/dist/` 已随仓库提交，保证最终用户不需安装 Node.js；前端代码变更后需要重新构建并提交构建产物。
- Flask 已为 `/`、`/requirements`、`/tools/planner`、`/settings`、`/testing` 和 `/result/<plan_id>` 提供 React 页面，并在 `/assets/` 提供构建资源；未迁移页面仍走旧 Jinja 路由。
- `main.tsx` 保留各分区根的独立挂载入口，供组件级 E2E harness 使用；正常访问已迁移页面会直接加载 React 应用路由。结果页由 `ResultPage` 组合分区组件，不再由旧模板注入岛根节点。
- 执行状态机位于 `src/pages/result/ResultExecutionController.ts`，负责启动、步进、轮询、停止和人工决定；结果页通过 `window.__SE_WORKFLOW__` 适配层向既有分区组件提供当前执行状态和方案状态。

## 后续页面迁移规则

1. 保持现有 URL、页面顺序和操作流程不变。
2. 一次只替换一个页面或一个明确的页面分区，并补对应测试。
3. 使用 Material UI；结果页流程图使用 React Flow，并保留拖动、编辑、重排、关键路径、坐标保存等现有行为。
4. 真实模型/执行相关流程保留人工验收，自动化测试使用 Mock 或固定数据。
5. 全量完成后删除剩余旧模板和旧 JS，不保留旧版入口。
6. 新页面接管路由后，把路径登记到 `src/app/migratedRoutes.ts`；同时让 Flask 对应路由返回 `frontend/dist/index.html`，并重新构建、提交 `frontend/dist/`。

项目内的结构说明见 [结构总览](../docs/architecture/overview.md)。
