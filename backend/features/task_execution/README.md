# task_execution

任务执行功能：模拟执行、HTTP 任务执行和内置代码 Agent 执行。

## 组成

- `api.py`：任务执行的 Flask Blueprint 和依赖装配。
  - 保留 `/api/plan/<plan_id>/execution...` 原有 URL。
  - 包含执行状态、执行上下文、启动/步进/停止/人工决定，以及工作区列表、文件读取和 ZIP 下载。
- `engine/execution_runtime.py`：执行状态机、冲突检测与人工干预、模拟执行运行时。
- `engine/task_executor.py`：模拟/HTTP 任务执行器和结果归一化。
- `engine/agent_execution.py`：内置代码 Agent 的执行排队、自动返工、交付验收和执行记录。
- `engine/agent_workspace.py`：工作区、文件读写、命令执行、安全检查和 git checkpoint。
- `engine/coding_agent.py`：执行 Agent 和独立验收 Agent 的工具调用循环。

## 边界

- 执行功能的代码在 `backend/features/task_execution/` 内；`backend/shared/engine/` 只保留跨功能的图算法、计划存储、Schema、编排桥接等共享能力。
- `backend/app/main.py` 负责 Flask 组装和 Blueprint 注册，不再承载执行运行时路由。
- TaskPlan 的人工放行接口（`/api/plan/<plan_id>/approval`、`/approvals`）属于任务规划产物上的门禁操作，继续由平台/任务规划层提供；它们不是执行会话状态。
- 前端执行 Tab 仍在 `frontend/src/islands/ExecutionIsland.tsx`、`ExecutionRecord.tsx`、`ExecutionTaskResult.tsx`、`executionMeta.ts` 和 `frontend/src/pages/result/ResultExecutionController.ts`；执行 API URL 未改变。

## 运行测试

```text
python -m pytest tests/quality_gate/test_m4_execution.py -q
python -m pytest tests/platform/test_executor.py tests/platform/test_coding_agent.py -q
```

完整门禁仍运行：

```text
python tests/quality_gate/run_all.py
```
