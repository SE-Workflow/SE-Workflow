# M6 · 多 Agent 测试与端到端质量（章煜晨）

对已集成的 M1 需求分析、平台 API、V5 任务分解/编排引擎做契约测试、边界测试和跨模块端到端门禁；并为尚未提交的 M2 任务文档、M3 分配算法、M4 执行+可视化提供**参考实现**，先建立可运行的全链路契约，组员真实代码到位后直接替换实现即可。全部用例基于 Mock 离线运行，不消耗 API 额度。

## 使用

把本目录与 `02taskdoc_project`／`03assignment_project`／`04execution_project` 一起放到仓库根，在仓库根执行：

```powershell
python -m pytest 06testing_project/tests -q      # 409 个用例
python 06testing_project/run_all.py              # 全仓质量门禁（含 M1 与平台自带测试）
```

依赖与主仓库相同（`pip install -r requirements.txt`），Python 3.11+。

## 测试套件

| 文件 | 用例 | 钉住的契约 |
| --- | --- | --- |
| `tests/test_state_machine_boundary.py` | 309 | 17 状态 × 17 转移全矩阵：24 条合法边、非法转移零副作用、FAILED/CANCELLED 特殊规则、自环禁止、状态三分完备、人工等待态出口、全状态可达 |
| `tests/test_platform_api_contract.py` | 64 | 创建输入边界（含 20000 字上界）、404/409/500 映射、500 与后台异常不泄露上游内容、人工节点 12 种非法提交零改动、审批版本精确匹配、reject-spec / reject-solution 退回重生成、失败恢复续跑、导出 ZIP 与 spec.json 逐字节一致 |
| `tests/test_e2e_pipeline.py` | 19 | M1 冻结 SRS 原文直接作为 V5 分解输入；生成图满足任务数区间、拓扑无环、阶段全覆盖、关键路径合法、统计一致；保存接口自动修复悬空引用、拒绝空节点；追溯矩阵覆盖率 100%；SRS→分解→文档→分配→执行全链路任务集一致 |
| `tests/test_m2_taskdoc.py` | 5 | 逐任务文档一一对应、必填字段、依赖引用合法、叠加 SRS 时需求全覆盖、Markdown 含全部编号 |
| `tests/test_m3_assignment.py` | 6 | 每任务恰好分配一次、波次拓扑正确、Agent 属目录、确定性、负载均衡与角色匹配阈值、成环拒绝 |
| `tests/test_m4_execution.py` | 6 | 默认全成功、执行序尊重依赖、确定性、故障只跳过下游、blocked_by 记录、时间线仅含成功任务且有序 |

`tests/conftest.py` 把 `01idea2req_project`、仓库根与三个参考模块目录加入 `sys.path`，整套可独立运行。

## 参考实现（待真实代码替换）

| 目录 | 对应模块 | API |
| --- | --- | --- |
| `../02taskdoc_project/taskdoc/` | M2 任务文档（吴文儒） | `build_task_docs(plan, spec=None)`、`render_markdown(result)` |
| `../03assignment_project/assign/` | M3 分配算法（王硕） | `assign(plan, agents=None, preferred_bonus=0.5)` |
| `../04execution_project/executor/` | M4 执行+可视化（倪宇铮） | `run(plan, assignment, runner=None)`、`build_timeline(result)` |

三者都是纯函数、输入为 V5 方案 dict、输出为 JSON 可序列化结构，文件顶部已标注占位用途。替换实现时保持上述函数签名与返回字段，本套测试即为验收门禁。

## 已发现的上游小问题

- `platform_a.py` 后台失败时把 `state.stage` 赋为字符串 `"FAILED"` 而非 `Stage.FAILED`，触发一条 Pydantic 序列化警告；因 StrEnum 行为不受影响。
- 保存方案接口对重复节点编号、自环、悬空引用采取静默修复而非报错，跨模块集成时建议以返回体中的规范化 plan 为准。
