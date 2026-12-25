# 目录迁移记录与阶段计划

本迁移只做目录归位、导入/路径修复、测试与文档同步，不改业务行为。每个阶段完成后在本地做一次提交，**不执行 `git push`**。

> 说明：基线记录和阶段记录中出现的迁移前目录名只用于保留历史上下文；当前目录以 `docs/architecture/overview.md` 为准。

## 基线（迁移前）

- 日期：2026-12-17
- 分支：`feature/Nelson`
- 基线提交：`70a79de`
- 执行命令：`python 06testing_project/run_all.py`
- 结果：
  - 平台与 V5：328 passed
  - M1 idea2req：127 passed
  - M5 任务分解与编排：通过
  - M6 测试模块：721 passed, 4 skipped, 1 xfailed
  - 门禁结果：全部通过
- 已知既有问题：前端测试页的展示用例数与实际收集值不一致（页面自检报告）；本迁移不把它当作结构调整的阻塞项，也不擅自改页面数字。

## 阶段状态

| 阶段 | 内容 | 验证 | 状态 |
| --- | --- | --- | --- |
| 1 | 添加目标结构文档和 Agent 指南 | 检查 diff、确认不触碰运行代码 | ✅ 已完成 |
| 2 | 将当前前端迁到 `frontend/` 并更新模板/静态引用 | 平台测试 + 页面/资源检查 | ✅ 已完成 |
| 3 | 将 Flask 平台壳与公共后端迁到 `backend/` | 平台测试 + 启动检查 | ✅ 已完成 |
| 4 | 将功能模块、第三方和参考实现归位 | 平台/M1/M5/M6 测试 | ✅ 已完成 |
| 5 | 重组测试、质量门禁、脚本和 CI 路径 | 完整门禁 | ✅ 已完成 |
| 6 | 更新项目文档、完成最终验证 | 完整门禁 + 页面冒烟 | ✅ 已完成 |

## 阶段 1

- 新增 `AGENTS.md`。
- 新增 `docs/architecture/overview.md` 和本文件。
- 不移动任何运行代码，不修改业务逻辑。
- 计划提交信息：`docs(architecture) : 添加分层迁移说明和 Agent 指南`。

## 阶段 2 起的工作原则

- 移动文件优先使用 `git mv`，保留 Git 历史。
- 每完成一个阶段先做对应验证；无法解释的失败先停下来询问用户。
- 保留根入口 `app.py`、`start_windows.bat`、`run_tests.bat` 的可用性。
- 保留 M1、M5 各自独立测试和 M5 独立安装能力。
- 保留旧接口、页面行为和运行数据格式；不把运行时目录移入源码。
- 修改引用时同步更新 CI、测试路径、requirements 引用和文档链接。

## 阶段 2 验证记录

- 前端模板和静态资源已移动到 `frontend/templates/`、`frontend/static/`。
- Flask 模板目录、静态目录和 `/static` URL 已切换，页面和静态资源访问正常。
- 平台测试：328 passed。
- 完整门禁：平台 328 passed、M1 127 passed、M5 通过、M6 721 passed（4 skipped, 1 xfailed）。
- 前端 JS 测试：`node tests/test_requirement_decision.js`，10 passed。
- 静态资源冒烟：CSS、页面 JS、vendor JS、需求页和任务计划页均返回 200。
- 计划提交信息：`style(frontend) : 迁移前端模板与静态资源`。

## 阶段 3 验证记录

- 平台壳已迁到 `backend/app/`；公共配置和平台引擎按稳妥方案整体迁到 `backend/shared/config/`、`backend/shared/engine/`；Studio 接入迁到 `backend/integrations/`。
- 根 `app.py` 保留为启动入口，实际应用在 `backend/app/main.py`。
- 所有 Python import 已切换到 `backend.*` 包路径；M1、M5 仍是独立子项目。
- 平台测试：328 passed。
- 完整门禁：平台 328 passed、M1 127 passed、M5 通过、M6 721 passed（4 skipped, 1 xfailed）。
- 根启动入口、首页、设置、测试页、任务计划页和前端静态资源均可正常访问。
- 计划提交信息：`style(backend) : 迁移后端平台壳与共享模块`。

## 阶段 4 验证记录

- M1 归位到 `backend/features/design_spec/engine/`，需求平台适配层归位到 `backend/features/design_spec/api.py`。
- M5 归位到 `backend/features/task_planning/engine/`，M5 适配层归位到 `backend/features/task_planning/adapter.py`。
- `agent_orchestrator` 归位到 `vendor/agent_orchestrator/`。
- M2/M3/M4 参考实现归位到 `reference/m2_m4/`。
- 新增 M1、M5 测试路径引导；更新测试、运行门禁、依赖引用和多个硬编码路径。
- 平台测试：328 passed；M1：127 passed；M5：通过；M6：721 passed（4 skipped, 1 xfailed）。
- 根启动入口、需求页、设置页、测试页和任务计划页可正常打开；三个演示构建脚本的 `--help` 均可执行。
- 计划提交信息：`style(features) : 按功能迁移业务模块和第三方代码`。

## 阶段 5 验证记录

- 平台测试迁到 `tests/platform/`，浏览器 JS 测试迁到 `tests/frontend/`，第三方引擎测试迁到 `tests/vendor/`。
- 原 `06testing_project/` 的质量门禁迁到 `tests/quality_gate/`，`run_all.py` 保留在新的测试目录中。
- `run_tests.bat`、GitHub CI 和 Agent 指令中的测试路径已切换到新位置。
- 质量门禁结果：平台+V5 328 passed、M1 127 passed、M5 通过、M6 721 passed（4 skipped, 1 xfailed），门禁全部通过。
- 前端 JS 测试：10 passed。
- 平台测试与第三方测试合并结果：328 passed。
- 页面自检仍显示既有的展示数字偏差：平台 318/328、M6 725/726、合计 1239/1250；本阶段未擅自改页面数字。
- 计划提交信息：`style(tests) : 整理测试与质量门禁目录`。

## 阶段 6 验证记录

- `docs/guides/` 已收纳操作流程和任务执行流程说明，`docs/images/` 已收纳截图。
- 根 README、AGENTS、结构总览、功能/模块说明和测试说明已同步新路径。
- 本地 Markdown 链接检查：0 个缺失链接。
- 最终完整门禁：平台+V5 328 passed、M1 127 passed、M5 通过、M6 721 passed（4 skipped, 1 xfailed），门禁全部通过。
- 前端 JS 测试：10 passed。
- 既有页面自检偏差仍未修改：平台 318/328、M6 725/726、合计 1239/1250。
- 计划提交信息：`docs(project) : 更新项目说明并完成结构迁移`。

## 本地提交记录

| 阶段 | Commit | 提交信息 |
| --- | --- | --- |
| 1 | `d828f85` | `docs(architecture) : 添加分层迁移说明和 Agent 指南` |
| 2 | `ec697d0` | `style(frontend) : 迁移前端模板与静态资源` |
| 3 | `693dab3` | `style(backend) : 迁移后端平台壳与共享模块` |
| 4 | `72e3e69` | `style(features) : 按功能迁移业务模块和第三方代码` |
| 5 | `ab133d7` | `style(tests) : 整理测试与质量门禁目录` |
| 6 | 本次提交 | `docs(project) : 更新项目说明并完成结构迁移` |

## 后续变化

- 前端页面迁移收口后，旧 `tests/frontend/` 浏览器 JS 测试已移除；前端测试统一由 `frontend/src/**/*.test.tsx`（Vitest）和 `frontend/e2e/`（Playwright）承担。
- 旧前端模板、旧页面 JavaScript、旧任务生成脚本和旧任务分解面板资源已清理；错误页、已确认的表单兼容响应、重定向/下载接口继续保留。
- 独立 Agent 排期报告页已迁移到 React；v1 HTML 报告 API、M5 文档产物和服务端报告渲染继续保留。
- 任务执行引擎与执行 API 已归入 `backend/features/task_execution/`；执行 URL、v1 API 别名、前端组件和业务行为保持不变。
