# 后端目录

这是 SE-Workflow 的后端源码目录。当前阶段保持 Flask 单体和现有业务逻辑，只按职责分层。

## 目录

```text
backend/
├─ app/          # Flask 平台壳、路由注册、API 网关、演示案例注册
├─ shared/       # 跨功能公共层
│  ├─ config/    # .env、配置、常量、Prompt 模板
│  └─ engine/    # 当前平台共享引擎（计划、编排桥接、存储、图算法等）
└─ integrations/ # 平台接入，例如 Studio 面板
```

已按功能归位的模块位于：

```text
backend/features/
├─ design_spec/     # M1 需求到设计规格
├─ task_planning/   # M5 任务分解与编排
├─ task_execution/  # 执行 API 与 engine（模拟、HTTP、内置代码 Agent）
└─ quality/         # 测试与质量入口
```

`design_spec`、`task_planning` 和 `task_execution` 的独立引擎包保留在对应功能内。`backend/shared/engine/` 继续保留跨功能计划和编排桥接、存储、图算法等共享能力；`quality` 仍以功能边界和顶层 `tests/quality_gate/` 质量门禁为主。

## 启动

```text
python app.py
```

根目录的 `app.py` 只负责转调 `backend.app.main`。完整测试：

```text
python tests/quality_gate/run_all.py
```

## 约束

- 不改变现有 Flask 框架、接口行为和运行数据格式。
- 功能代码后续只依赖 `backend/shared/`，不直接依赖其他功能内部实现。
- 本次迁移不引入前端框架、不增加登录或多用户体系。
