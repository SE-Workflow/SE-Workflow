# task_planning

任务分解与任务编排功能。

## 组成

- `adapter.py`：仓库内 M5 引擎的定位和导入适配层。
- `engine/`：原来的 `05taskplan_project`，包含 `spec2plan`、`taskplan_service`、Schema、测试和独立打包配置。
- 任务分解和任务编排暂时共用这个引擎；当前不拆分其内部实现。

## 说明

- M5 可以独立安装和运行，`engine/pyproject.toml` 保留。
- 平台代码需要 M5 时通过 `backend.features.task_planning.adapter` 定位引擎。
- 扩展需求的测试路径和 CI 安装命令会在后续阶段更新。

## 运行测试

```text
python -m pytest backend/features/task_planning/engine/tests -q
```
