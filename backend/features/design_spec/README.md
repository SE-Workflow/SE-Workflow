# design_spec

需求讨论到设计规格的 M1 功能模块。

## 组成

- `api.py`：需求平台 Blueprint 与 M1 的适配接口。
- `engine/`：原来的 `01idea2req_project`，包含 `idea2req` 包、Prompt、配置、示例和测试。
- `engine/tests/`：M1 回归测试。

## 边界

- 本功能负责需求讨论、需求规格和设计规格流程。
- 数据根目录仍为仓库根目录的 `data/idea2req_platform/`。
- 引擎依赖由 `engine/requirements.txt` 指定；根 `requirements.txt` 通过新路径引用它。

## 运行测试

```text
python -m pytest backend/features/design_spec/engine/tests -q
```
