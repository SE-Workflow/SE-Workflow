# 序图 · Task Decomposition System

序图从只读 HTTP 接口同步已审批的需求规格，调用配置的模型生成三级 WBS，并将任务树、依赖图、追溯矩阵和 Markdown 文档绑定到同一份 TaskPlan。独立工作区使用 React、TypeScript 和 React Flow。Studio 的「02 任务分解」和独立工作区可共用同一个 FastAPI 后端和同一份任务数据。

## 本地安装与启动

需要 Python 3.12 和 Node.js 22.12 或以上。以下命令从仓库根目录执行。首次安装时用根目录模板创建 `.env`，并填入模型配置。

```sh
cp -n .env.example .env
python3.12 -m venv backend/.venv
backend/.venv/bin/python -m pip install -r backend/requirements.txt
npm --prefix frontend ci
python3.12 dev.py
```

在 Windows 中使用 `py -3.12` 和 `backend\.venv\Scripts\python.exe`。独立工作区地址为 `http://127.0.0.1:5174`，API 文档为 `http://127.0.0.1:8010/docs`。前端将 `/api` 代理到 `http://127.0.0.1:8010`，开发时可用 `TASK_API_URL` 指向其他后端。

### 与 Studio 共用后端

Studio 的安装步骤见 [项目 README](../README.md#从-github-下载后怎么跑)。先启动 `dev.py` 再启动 Studio 时，Studio 会复用 8010 端口的后端。若 Studio 已启动该后端，可运行 `npm --prefix frontend run dev` 单独启动 React 前端。独立后端部署在其他地址时，在 Studio 设置 `TASK_DECOMPOSITION_API_URL`，并按需设置 `STUDIO_REQUIREMENTS_SOURCE_URL` 为后端可访问的 Studio 地址。

在 React 的「需求项目连接」中添加 Studio 的地址，例如 `http://127.0.0.1:5000`，或通过根目录 `.env` 的 `SOURCE_BASE_URL` 预置。也可按下节配置只读网关，然后运行 `python3.12 dev.py --with-source`，使用 `http://127.0.0.1:8766` 作为来源。

如需分别启动后端、前端和只读网关，可在不同终端运行以下命令。

```sh
backend/.venv/bin/python -m uvicorn app.main:app --app-dir backend --port 8010
npm --prefix frontend run dev
backend/.venv/bin/python -m uvicorn source_gateway.main:app --env-file .env --port 8766
```

## 配置来源与模型

- 在来源机器上把 `IDEA2REQ_OUTPUTS` 指向 idea2req 的 `outputs`。只读网关使用 Run.json 与版本化规格，核对运行类型、版本、冻结状态及审批编号。网关只需读权限。配置网关时，后端通过 HTTP 读取导出内容。
- 使用 `SOURCE_BASE_URL` 预置来源，或在「需求项目连接」中添加地址、Token 和接口路径。若网关启用了 `SOURCE_API_TOKEN`，为后端连接配置同一个 Token。网页手工添加的 Token 在数据库中加密保存。
- 配置 `LLM_BASE_URL`、`LLM_MODEL` 和 `LLM_API_KEY`。基地址须包含供应商约定的路径前缀，后端会追加 `/chat/completions`。本机可用 `LLM_ENV_FILE` 引用 SE-Workflow 的 `.env`，也兼容使用 `MODEL_BASE_URL`、`MODEL_NAME`、`MODEL_API_KEY` 的 idea2req 环境文件。按模型能力设置输出上限和 `LLM_JSON_MODE`。修改环境后重启后端。
- 生产环境通过 HTTPS 反向代理和组织身份验证保护工作区，并设置 `APP_ENV=production` 和 `SOURCE_ALLOWED_ORIGINS`。本地启动器及 Compose 发布的端口默认仅绑定回环地址。审核记录中的操作人由操作者填写。
- 默认数据库为 `storage/workspace.db`。可用 `DATABASE_URL` 指向 PostgreSQL。备份数据库时同时备份 `storage/connection.key`，或自行保存 `CONNECTION_ENCRYPTION_KEY`。

## 使用顺序

1. 在 Studio 或 idea2req 的真实模型流程中审批并冻结规格。使用独立网关时，再从 idea2req 导出规格。打开序图的「需求项目连接」，测试 API 并读取项目列表。
2. 选择项目和已审批版本，点击“同步需求”。检查文件名、版本、审批状态、同步时间和 SHA-256。选“使用此规格”进入总览。
3. 点击“生成任务计划”。模型先按 SE-Workflow v5.1 的阶段一规则拆分已审批规格，再把任务组织为三级 WBS、关联来源编号并分批细化。分解时建议的角色和优先级进入任务详情，预估人天按每天 8 人时换算。计划和初版 TaskPlan.md 同一事务提交。覆盖率、任务完整度和阻塞审核的问题显示在总览。
4. 在 WBS 中搜索任务，在依赖图定位关键路径，在追溯矩阵核对原始验收标准。点击任务打开完整详情。编辑任务或计划后填写原因，保存为新版本。
5. 校验通过后填写审核意见，审核通过的版本可发布。退回的版本通过“编辑为新版本”继续修改。打开“任务文档”，选择计划版本及文档修订号，预览或下载 Markdown。

## Docker Compose

先准备根目录 `.env`，填写 `POSTGRES_PASSWORD` 及 `LLM_*` 的实际值。容器里的回环地址指向该容器。连接独立部署的源服务时，把 `COMPOSE_SOURCE_BASE_URL` 设为容器可访问的来源地址，或从网页添加。

```sh
docker compose up --build -d
```

如需同时启动来源网关，将 `IDEA2REQ_OUTPUTS` 设为宿主机的绝对导出路径，设 `COMPOSE_SOURCE_BASE_URL=http://source-gateway:8766`，然后运行 `docker compose --profile idea2req up --build -d`。导出目录仅以只读方式挂载进网关。数据库和连接密钥使用独立命名卷。容器部署使用 PostgreSQL，访问端口与本机启动方式相同，切换前请关闭占用这些端口的服务。

## 验证

```sh
(cd backend && PYTHONPATH=.. .venv/bin/python -m unittest discover -s tests -v)
npm --prefix frontend run build
```

自动化测试使用临时数据库以及隔离的来源、模型 HTTP 响应。覆盖只读接入、审批拦截、同版本变化、模型错误、并发版本分配、审核发布、离线读取及历史文档一致性。

[API 协议](API.md) · [架构与来源适配](ARCHITECTURE.md) · [TaskPlan 与文档格式](TASK_PLAN_FORMAT.md)
