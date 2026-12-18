# 前端目录

SE-Workflow 的前端正在从 Jinja 模板 + 原生 JavaScript 迁移到 **React + TypeScript + Vite + Material UI**；结果页工作流程图后续使用 **React Flow**。

当前处于迁移第一阶段：React 工程、Material UI 主题、路由骨架、API 请求基础层和测试基础设施已经建立。**旧页面仍由 Flask 使用 `templates/` 和 `static/` 提供，尚未切换任何现有 URL。**

最终目标是：页面 URL、页面顺序和操作流程不变，按页面逐步替换，全部迁移完成后删除旧前端模板、旧 JS 和 vis-network，不再保留旧版入口。

## 目录

```text
frontend/
├─ package.json                   # React / Material UI / Vitest / Playwright 依赖
├─ package-lock.json
├─ index.html                     # Vite 入口 HTML
├─ vite.config.ts                 # 构建和开发代理配置
├─ vitest.config.ts               # Vitest 配置
├─ playwright.config.ts           # Playwright 配置
├─ src/                           # 新前端源码
│  ├─ main.tsx                    # React 挂载入口
│  ├─ theme.ts                    # Material UI 主题
│  ├─ app/                        # 路由、应用外壳和导航
│  ├─ pages/                      # 页面（当前为迁移占位页）
│  ├─ api/                        # API 请求基础层
│  └─ test/                       # 测试工具和 setup
├─ e2e/                           # Playwright 端到端测试
├─ public/                        # 浏览器静态资源（favicon 等）
├─ templates/                     # 迁移中的旧 Jinja 模板
└─ static/                        # 迁移中的旧前端 CSS/JS/vendor
```

旧页面目录：

- `templates/app/`：旧基础布局、首页、工作台、设置、提示页和 `result.html`。
- `templates/features/`：需求与设计、任务生成、测试与质量页面。
- `static/js/app/`、`static/js/features/`：旧原生 JavaScript。
- `static/css/`、`static/vendor/`：旧样式和 `vis-network`。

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

`npm run dev` 目前只用于预览新 React 工程。旧页面继续通过根目录的 `python app.py` 访问；开发代理把 `/api` 请求转发到 `http://127.0.0.1:5000`。

## 当前迁移状态

- 现有 URL 尚未交给 React 接管。
- 新工程目前只包含应用外壳和迁移占位页，不代表最终首页。
- 旧 `templates/`、`static/` 在对应页面完成迁移前不要删除。
- `src/api/client.ts` 统一处理 JSON 请求、错误信息和现有 `X-API-Key` 行为。
- 新前端测试基础设施已接入 Vitest + Playwright。
- `frontend/dist/` 目前由 `.gitignore` 暂时忽略；接入 Flask 路由时改为提交构建产物，保证最终用户不需安装 Node.js。
- Flask 目前没有新增临时预览入口；为避免额外入口，静态文件服务和真实路由切换将在迁移第一个页面（设置页）时接入。

## 后续页面迁移规则

1. 保持现有 URL、页面顺序和操作流程不变。
2. 一次只替换一个页面或一个明确的页面分区，并补对应测试。
3. 使用 Material UI；结果页流程图使用 React Flow，并保留拖动、编辑、重排、关键路径、坐标保存等现有行为。
4. 真实模型/执行相关流程保留人工验收，自动化测试使用 Mock 或固定数据。
5. 全量完成后删除旧模板、旧 JS 和 vis-network，不保留旧版入口。

项目内的结构说明见 [结构总览](../docs/architecture/overview.md)。
