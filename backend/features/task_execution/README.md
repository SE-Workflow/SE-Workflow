# task_execution

任务执行功能：模拟执行、HTTP 任务执行和内置代码 Agent 执行。

## 组成

- `api.py`：任务执行的 Flask Blueprint 和依赖装配。
  - 保留 `/api/plan/<plan_id>/execution...` 原有 URL。
  - 包含执行状态、执行上下文、启动/步进/停止/人工决定，以及工作区列表、文件读取和 ZIP 下载。
- `engine/execution_runtime.py`：执行状态机、冲突检测与人工干预、模拟执行运行时。
- `engine/task_executor.py`：模拟/HTTP 任务执行器和结果归一化。
- `engine/agent_execution.py`：内置代码 Agent 的执行排队、自动返工、交付验收和执行记录。
- `engine/agent_task_executor.py`：把内置代码 Agent 封装成单任务执行器，供 M5 工作台的真实 Agent 模式复用；包含独立工作区、执行/独立验收循环和验收结果归一化。
- `engine/agent_workspace.py`：工作区、文件读写、命令执行、安全检查和 git checkpoint。
- `engine/coding_agent.py`：执行 Agent 和独立验收 Agent 的工具调用循环。

## 边界

- 执行功能的代码在 `backend/features/task_execution/` 内；`backend/shared/engine/` 只保留跨功能的图算法、计划存储、Schema、编排桥接等共享能力。
- `backend/app/main.py` 负责 Flask 组装和 Blueprint 注册，不再承载执行运行时路由。
- TaskPlan 的人工放行接口（`/api/plan/<plan_id>/approval`、`/approvals`）属于任务规划产物上的门禁操作，继续由平台/任务规划层提供；它们不是执行会话状态。
- 前端执行 Tab 仍在 `frontend/src/islands/ExecutionIsland.tsx`、`ExecutionRecord.tsx`、`ExecutionTaskResult.tsx`、`executionMeta.ts` 和 `frontend/src/pages/result/ResultExecutionController.ts`；执行 API URL 未改变。

## 给测试模块的运行交接 API

用启动执行响应中的 `run_id` 查询 `GET /api/execution/runs/<run_id>`。接口仅提供内置 Agent 的实际运行，JSON 合同版本为 `execution-run/v1`。

- `plan_version` 记录启动时的计划修订号 `revision`、TaskPlan ID、TaskPlan 版本和来源需求版本。旧记录缺少版本时返回 `null`。
- `verification.tasks[].checks` 按任务提供验收项 ID、通过状态和该次尝试的工具证据。未产生验收结果的条目返回 `passed: null`，已有证据校验未通过时返回 `false`。最终交付验收单列在 `verification.delivery`。
- 运行结束或中断后可按 `artifacts.files` 查看相对路径和大小，使用 `artifacts.download_url` 下载该次运行的 ZIP。优先使用成功归档的交付物，归档不可用时使用原工作区。仍在执行的会话产物状态为 `pending`，下载接口返回 409。运行或产物不存在时返回 404。
- `record_source` 为 `live` 时是当前会话，为 `saved` 时从磁盘快照读取。执行记录和产物保留期间，更换计划版本、重复执行或重启服务后仍可以查询旧 `run_id`。

### 重启后查看和下载

重启后仍使用原 `run_id` 查询。已完成的运行保留原状态、验收证据和产物地址。若保存时仍在执行、等待人工或归档，报告状态显示为 `interrupted`。`interruption` 给出最后保存的阶段、任务 ID、任务名称和执行次数。阶段不属于具体任务时，任务字段返回 `null`。`last_saved_at` 和 `recent_events` 可用来定位最后一次保存的进度。

中断前已写入工作区且仍保留的文件可下载，报告以 `artifacts.partial: true` 标明部分产物。查询和下载不会启动模型或继续执行旧任务。

### 归档状态和重试

以 `verification.delivery.passed` 判断最终验收是否通过，以 `artifacts.delivered` 判断是否已交付。归档失败时运行状态为 `archive_failed`，最终验收结果保留，`artifacts.archive_error` 提供原因。原工作区存在时仍可下载供排查。

修复归档原因后，对 `artifacts.archive_retry_url` 发送 POST（无需请求体）。接口只复制原工作区，沿用原 `run_id`、计划版本和验收证据。成功返回更新后的运行报告，重复请求返回同一份归档。归档仍然失败返回 500 和更新后的报告，运行未通过最终验收时返回 409。

```powershell
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:5000/api/execution/runs/<run_id>/archive/retry"
```

## 按任务断点续跑

在单进程 Studio 中，先查询 `GET /api/execution/runs/<run_id>`。需要重试时，对返回的
`resume_url` 发送 POST。接口会启动真实模型并产生用量。原来的「开始执行」仍然新建运行。

```powershell
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:5000/api/execution/runs/<run_id>/resume"
```

成功返回 202，沿用原运行 ID、工作区、历史尝试及累计用量。`resumes` 保存续跑前的阶段、
任务与保留的任务 ID。等待人工、失败、停止、中断或部分完成的运行可以申请续跑。
未完成任务从任务开头重做并重新验收，跳过和阻塞的任务也要重新处理。所有任务已通过时
只重做最终交付验收。归档失败使用上面的归档重试接口。

原计划必须仍通过真实执行门禁。版本、任务定义、依赖、历史证据和 Git 检查点须一致。
未跟踪的草稿保留。已跟踪文件有改动时返回 409，请先人工核对，不自动覆盖文件。
请勿让多个平台进程同时操作同一工作区。

## 运行测试

```text
python -m pytest tests/quality_gate/test_m4_execution.py -q
python -m pytest tests/platform/test_executor.py tests/platform/test_coding_agent.py -q
python -m pytest backend/features/task_execution/tests -q
```

完整门禁仍运行：

```text
python tests/quality_gate/run_all.py
```
