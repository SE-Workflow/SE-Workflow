# 贡献指南

感谢你参与 SE-Workflow Studio。本项目后端使用 Python + Flask；前端主要页面已迁移到 React + TypeScript + Vite + Material UI，结果页为 React + React Flow，独立 Agent 排期报告页也已迁移到 React；旧 Jinja 仅保留错误页和已确认的表单兼容响应，v1 HTML 报告 API 继续保留。

开始修改前，建议先阅读：

- [README.md](README.md)：项目启动、使用说明和主要模块。
- [结构总览](docs/architecture/overview.md)：当前目录分层、功能边界和运行时数据位置。
- [AGENTS.md](AGENTS.md)：给 AI Agent 的入口约定、命令和修改规则。

## 环境配置

- Python 3.10+；CI 使用 Python 3.11 和 3.12。
- 开发新前端需要 Node.js 22.12+ 和 npm；最终用户按确认方案只安装 Python，使用仓库提供的构建产物运行。
- 真实模型调用需要配置一个可用的 LLM API Key；不配置时可以使用 Mock 模式。

## 拉取仓库到本地

1. 在 GitHub 上 fork 本仓库。
2. `git clone` 你 fork 后的仓库。
3. 在你的 fork 中创建独立开发分支，并在修改前同步上游仓库，避免不必要的冲突。

## 安装依赖

在项目根目录执行：

```powershell
python -m pip install -r requirements.txt
```

前端开发依赖：

```powershell
cd frontend
npm install
npx playwright install chromium firefox
cd ..
```

配置：

```powershell
copy .env.example .env
```

Windows 下使用 `copy`；Linux/macOS 下使用 `cp .env.example .env`。然后按需要填写 `.env` 中的 `LLM_API_KEY`、`LLM_BASE_URL` 和 `LLM_MODEL`。

## 本地启动

```powershell
python app.py
```

也可以双击 Windows 的 `start_windows.bat`，然后打开 <http://127.0.0.1:5000>。

新前端的开发服务器（当前尚未接管旧页面路由）：

```powershell
cd frontend
npm run dev
```

## 修改前先看目录约定

当前主要目录：

- `frontend/src/`：React + TypeScript 新前端；`frontend/e2e/`：Playwright 测试。
- `frontend/templates/`、`frontend/static/`：保留的旧错误页、兼容表单和基础样式；主要页面和旧页面 JavaScript 已移除。
- `backend/app/`：Flask 平台壳、路由注册、API 网关和演示案例注册。
- `backend/shared/config/`：配置、Prompt、Agent 与规则数据。
- `backend/shared/engine/`：当前平台共享引擎，内部模块暂未拆分。
- `backend/features/`：需求/设计、任务计划、任务执行、测试与质量等功能入口。
- `vendor/`：第三方代码；`reference/`：M2-M4 参考实现。
- `tests/`：平台、第三方和质量门禁测试；前端测试位于 `frontend/src/**/*.test.tsx` 与 `frontend/e2e/`。
- `data/`、`workspaces/`：运行时目录，不应提交；`examples/`、`demo_cases/`、`deliverables/` 保持顶层独立。

更完整的目录说明见 [结构总览](docs/architecture/overview.md)。新增代码请遵循现有功能边界，不要直接把某个功能的内部实现导入到另一个功能中。

## 编写代码时

AI Agent 在修改本仓库前应先读取 `AGENTS.md`，并遵守其中的修改边界、测试命令和提交规则。

- 文档应在开发过程中同步维护，不要等代码合并后再补。
- 修改目录、启动命令、测试命令或依赖路径时，同步更新 README、架构说明和 CI。
- 不要提交 `.env`、API Key、运行时数据库或 `workspaces/` 内容。

## 提交代码前

至少运行与本次修改相关的测试；涉及公共能力或目录/配置变更时，运行完整门禁：

```powershell
python tests/quality_gate/run_all.py
```

分项测试入口：

```powershell
python -m pytest tests/platform tests/vendor -q
python -m pytest backend/features/design_spec/engine/tests -q
python -m pytest backend/features/task_planning/engine/tests -q
python -m pytest tests/quality_gate -q
```

如果修改了 React 新前端：

```powershell
cd frontend
npm run lint
npm test
npm run test:e2e
npm run build
```

如果修改了页面交互，旧页面请在项目根目录启动 `python app.py` 检查，新 React 页面请运行 `npm run dev` 检查，确认相关页面和接口后再提交。

## 提交信息规范

提交代码时，请使用下面的 commit message 格式：

```text
type(scope) : subject
```

1. `type`（必须）：只允许使用以下标识：

```text
feat: 新功能
fix: 修复bug
docs: 文档变更
style: 代码格式改变或仓库目录结构改变
refactor: 某个已有功能重构
perf: 性能优化
test: 测试相关的更改
build: 改变了编译构建的工具链
revert: 撤销上一次的 commit
chore: 构建过程或辅助工具的变动
```

2. `scope`（可选）：说明影响的模块，例如 `frontend`、`backend`、`features`、`tests`、`docs`。
3. `subject`（必须）：简短、清晰地描述这次提交。

## 提交与贡献

1. 将修改提交到你的开发分支。
2. 检查测试结果和 `git diff`，确认没有密钥、运行时数据或无关文件。
3. 将分支推送到你的 fork。
4. 在 GitHub 上创建 Pull Request。Pull Request 标题同样使用 `type(scope) : subject` 格式。

提交信息、目录约定和测试结果都清楚后，再发起或更新 Pull Request。
