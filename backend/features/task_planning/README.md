# task_planning

任务分解与任务编排功能。

## 组成

- `adapter.py`：仓库内 M5 引擎的定位和导入适配层。
- `engine/`：原 M5 任务规划模块，包含 `spec2plan`、`taskplan_service`、Schema、测试和独立打包配置。
- 任务分解和任务编排暂时共用这个引擎；当前不拆分其内部实现。

## 说明

- M5 V2 正式工作流是任务分解与编排的唯一入口；`engine/` 保留 V2 所需的 `spec2plan` 底层模型、排期、日历与文档渲染能力。
- M5 可以独立安装和运行，`engine/pyproject.toml` 保留。
- 平台代码需要 M5 时通过 `backend.features.task_planning.adapter` 定位引擎。
- 输入统一为模块 1 标准 SDD 设计规格 Markdown（以 `design-v001.md` 为唯一标准）。
- 测试位于 `engine/tests/`；CI 使用 `engine` 的 `[api,dev]` 可选依赖安装并运行独立测试。

## 运行测试

```text
python -m pytest backend/features/task_planning/engine/tests -q
```
