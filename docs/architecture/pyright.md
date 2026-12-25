# Pyright / Pylance 类型检查范围

全仓类型检查使用 `npx pyright --outputjson`（或 VS Code 中的 Pylance）。

## 检查范围

纳入检查：

- `backend/`、`app.py`
- 顶层 `tests/`（`tests/platform/`、`tests/quality_gate/`）
- 各功能引擎测试，例如 `backend/features/*/engine/tests/`
- `examples/`
- `reference/m2_m4/`

排除：

- `workspaces/`：运行时目录。
- `vendor/`：第三方 HEFT 引擎，保留既有 `LICENSE` / `UPSTREAM.md`。该目录的诊断来自第三方代码自身的可选类型和动态结构，属于第三方类型标注限制；`tests/vendor/` 的 197 个测试仍会正常运行，不作为产品行为验证的替代。
- `tests/vendor/`：第三方引擎测试；排除静态检查，不改变测试执行。

如果未来需要改动 vendored 引擎的实现，应先单独评估上游代码和对应测试，再决定是否将其重新纳入类型检查。

## 本地验证

```powershell
npx --yes pyright --outputjson
python -m pytest tests/platform tests/vendor -q
python -m pytest tests/quality_gate -q
python -m pytest backend/features/design_spec/engine/tests -q
python -m pytest backend/features/task_planning/engine/tests -q
```

每日待办示例：

```powershell
cd examples/daily-todo
python -m pytest -q
```
