# M1 改造基线

起点为 `92e2cfd`。使用仓库虚拟环境及独立可写临时目录。系统 Python 缺少 AutoGen 和 OpenAI 依赖。

```powershell
./.venv/Scripts/python.exe -m pytest backend/features/design_spec/engine/tests tests/platform/test_taskplan.py tests/platform/test_api_v1.py tests/quality_gate/test_platform_core_flow.py -q --basetemp=".pytest_cache/m1-$([guid]::NewGuid())"
```

- 改动前 M1 的 127 项通过。合计 183 通过、3 失败、1 预期失败。任务分解页列举本地运行时，部分历史 Studio 快照的扩展字段触发严格校验错误。
- Phase 0 保留已知历史字段和配置，未知字段仍报错。项目配置保留 core，旧运行按快照模式恢复。规格仍为 v1，新增字段只提供默认值。
- Phase 0 复测新增兼容测试、旧数据库、三种完整流程和上述平台与质量测试，65 通过、1 预期失败。
