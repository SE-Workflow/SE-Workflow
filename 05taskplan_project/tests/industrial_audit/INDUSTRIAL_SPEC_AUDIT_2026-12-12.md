# M5 任务分解与编排：57 份真实工业设计规格复审（修复后）

- 复审时间：2026-12-12
- 语料：`05taskplan_project/tests/fixtures/industrial_specs`，57 份，3,212,750 B
- 语料来源与固定 revision：`sources.json`（K8s KEP 15、PEP 9、Rust RFC 8、React RFC 7、Go design 6、OTel OTEP 8、IETF RFC 4）
- 复现命令：
  ```powershell
  cd D:\SE\SE-Workflow
  & 'D:\Python\python.exe' 05taskplan_project\tests\industrial_audit\run_audit.py
  ```
- 原始结果：`05taskplan_project/tests/industrial_audit/results/audit.json`

## 结论先说

这轮修复把“看起来通过”的虚假追溯改成了“通过就通过、缺口就阻断”的真实状态：

- 57/57 规格都能生成计划，共 1,046 个任务、389 条解析需求。
- **合成来源章节 0 个**；此前 174 个任务引用模块自己生成的“软件设计规格”，现在已由原始正文重锚定或显式清空，不再冒充原文。
- 来源引文不在原文的任务从 285 个降到 **1 个任务（2 条 ref）**；无来源任务 182 个（17.4%），全部被标记为 `needs-review/no-source`，没有用第一条原文或模板句补齐。
- 需求标题的半句、代码片段、开放问题基本清掉；当前审计为 0 条需求质量问题。
- 但这不等于“57 份规格都可以直接执行”：**57/57 的 `acceptance_total=0`、`execution_ready=false`，55 份 release blocked，2 份 undetermined**。原因是这批真实设计规格本身没有逐需求验收契约，模块按既定原则不补造验收，因此发布门禁保持阻断。
- 结论：**追溯与门禁语义已修正，真实语料仍不能宣称可执行；“零验收”是输入缺口，不是生成器可以通过调参解决的指标。**

## 分类汇总

| 语料 | 规格 | 解析需求 | 任务 | 需求验收 | 来源 refs | 无来源任务 | 引文/合成问题任务 |
|---|---:|---:|---:|---:|---:|---:|---:|
| K8s KEP | 15 | 63 | 276 | 0 | 225 | 55 | 1 |
| PEP | 9 | 116 | 165 | 0 | 130 | 53 | 0 |
| Rust RFC | 8 | 23 | 76 | 0 | 58 | 21 | 0 |
| React RFC | 7 | 13 | 52 | 0 | 40 | 14 | 0 |
| Go design | 6 | 44 | 69 | 0 | 45 | 27 | 0 |
| OTel OTEP | 8 | 33 | 164 | 0 | 161 | 12 | 0 |
| IETF RFC | 4 | 97 | 244 | 0 | 271 | 0 | 0 |
| **合计** | **57** | **389** | **1,046** | **0** | **930** | **182** | **1** |

> “引文/合成问题任务”只统计 `quote_not_in_source` 或 `synthetic_section`；`no_source_refs` 单列为缺口，不和伪造混在一起。

## 本轮修复的关键点

1. **主生成路径也做来源重锚定**
   之前只有 fallback 路径调用 `_replace_task_sources_from_original()`，普通解析路径仍把 `compose_spec()` 生成的“3. 设计概要 / 2. 需求条目”当成原文。现在普通路径在 `_finish()` 前同样重锚定到用户输入正文。

2. **找不到原文时清空，而不是补造**
   重锚定失败的任务清空 `source_refs`，加 `needs-review`、`no-source` 标签，由校验和审计显式阻断。不再用“设计规格第 1 行”或第一条无关原文兜底。

3. **派生任务不再把派生说明当原文**
   文档、发布等派生任务保留 `derived=True`，但 `quote` 改为原始规格中真实存在的标题/首行；没有真实标题的纯文本 RFC 退到真实首行。

4. **章节名改成叶子标题**
   `SourceRef.section` 只放章节标题，完整路径放 `heading_path`，避免“KEP / Design Details / Test Plan / ...”这种拼接路径被判为合成章节。

5. **硬换行与列表续行合并**
   `_logical_lines()` 把 80 列硬换行重新拼成逻辑行；需求不再从句子中间开始。开放问题、Option/Pros/Cons、决策待定条目不再升格为 REQ。

6. **需求标题可读但不伪造**
   `name` 用首句标签；原始行从小写/代码片段开始时加“需求：”前缀，重复标题加需求 ID 后缀；任务标题不再被 `name[:60]` 截断，`full_title` 保留原文。

7. **审计规则同步修正**
   Markdown 链接的显示文本与 URL 不再被误判为“引文不在原文”；审计仍保留 `no_source_refs` 作为缺口，不把空来源算成通过。

## 仍未关闭的工业问题

### 1. 需求验收为 0（P0，输入契约缺口）

57 份规格没有逐需求“验收：”小节或验收语句，因此：

- `acceptance_total=0`，`requirements_without_acceptance` 覆盖全部解析需求；
- `structural_passed=false`，`execution_ready=false`；
- release gate 保持 `blocked` 或 `undetermined`。

这是正确行为：没有验收契约就不能宣称可执行。要提升这个数字，必须增加“人工验证契约映射输入”（逐需求 ID + 验收语句/命令/探针），不能靠规则从 Test Plan 或 Summary 凭空生成验收。

### 2. 17.4% 任务无来源（P1，可追溯缺口）

182/1,046 个任务没有可定位来源，主要集中在从通用设计章节生成、但标题无法与原文任何行匹配的 design 任务。当前处理是清空并标记，不是伪造。后续应优先把设计单元的原始 `source_refs` 贯穿到 `compose_spec`，而不是在 TaskPlan 阶段做启发式回填。

### 3. 超长标题仍多（P1，展示质量）

249/1,046 个任务标题长度 ≥60 字符。它们不是被截断的半句（`full_title` 完整），但阅读成本高。后续应把任务标题生成策略从“取需求首句”改为“动作 + 对象 + 需求 ID”的短标签，完整原文放描述/来源。

### 4. 任务规模与并行度（P2）

- 最大单份计划 159 个任务（`ietf-9000`，97 条需求）；中位数 12 个任务。
- 57 份中大量 `avg_parallelism=1.0`，最大 1.376；当前依赖图仍偏线性。`max_tasks` 是“保追溯不截断”的软预算，超限会显式 warning，不会静默丢需求；但还没有真正的硬预算合并策略。

### 5. 2 份零需求规格（P2）

`react-0030`、`react-0068` 没有可识别规范需求，模块保留空需求计划并阻断；这是输入类型限制，不是伪造需求可以解决的问题。

## 验收口径

本轮全量回归：

```powershell
cd D:\SE\SE-Workflow
& 'D:\Python\python.exe' -m pytest tests 05taskplan_project\tests -q --tb=short
```

当前结果：全绿。新增回归 `test_generic_spec_never_echoes_composed_design_tables_as_source` 覆盖“通用规格不得把合成设计表当来源”。

## 最终判断

- **可以确认修复的**：虚假来源、合成章节、派生说明冒充原文、半句需求、问句需求、标题静默截断、编辑后来源丢失路径、发布门禁与 `passed` 脱节。
- **不能确认的**：57 份真实规格“可执行”。它们没有验收契约，`execution_ready=false` 是正确结果；要让真实工业规格进入执行，需要补充逐需求验收映射，而不是继续调生成规则。
- **下一步建议**：在 Web/API 增加“验收契约”输入（需求 ID → 验收语句/命令/探针），并保留当前 `blocked` 门禁；同时把设计单元原始来源贯穿到 compose，以降低 182 个无来源任务。
