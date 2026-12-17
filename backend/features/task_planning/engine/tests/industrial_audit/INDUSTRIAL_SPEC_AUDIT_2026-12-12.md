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
- 修复前基线：`05taskplan_project/tests/industrial_audit/results/audit_before_fix.json`

## 结论先说

这轮修复把“看起来通过”的虚假追溯改成了“通过就通过、缺口就阻断”的真实状态：

- 57/57 规格都能生成计划，共 1,007 个任务、389 条解析需求。
- **合成来源章节 0 个**；此前 174 个任务引用模块自己生成的“软件设计规格”，现在已由原始正文重锚定或显式清空，不再冒充原文。
- 无来源任务从 182 个降到 **3 个（0.3%）**，全部保留为空来源缺口，没有用第一条原文或模板句补齐。
- 引文不在原文的任务从 285 个降到 **1 个任务**；审计中 `source_ref_issues` 只剩 4 份规格，且均为显式留缺口或单条引文问题。
- 任务标题 ≥60 字符从 249 个降到 **0 个**；标题统一压到 56 字符以内，完整需求仍保存在 `description`、`requirement_ids`、`source_refs`。
- 大型计划已有硬预算：`ietf-9000` 从 159 个任务压到 **120 个任务**，保留需求、验收和来源并集，不再线性膨胀。
- 但这不等于“57 份规格都可以直接执行”：**57/57 的 `acceptance_total=0`、`execution_ready=false`；审计 57/57 blocked，release 55 blocked、2 undetermined**。原因是这批真实设计规格本身没有逐需求验收契约，模块按既定原则不补造验收，因此执行就绪门禁保持阻断。
- 结论：**追溯、预算与门禁语义已修正，真实语料仍不能宣称可执行；“零验收”是输入缺口，不是生成器可以通过调参解决的指标。**

## 分类汇总

| 语料 | 规格 | 解析需求 | 任务 | 需求验收 | 来源 refs | 无来源任务 | 引文/合成问题任务 |
|---|---:|---:|---:|---:|---:|---:|---:|
| K8s KEP | 15 | 63 | 276 | 0 | 276 | 0 | 1 |
| PEP | 9 | 116 | 165 | 0 | 165 | 0 | 0 |
| Rust RFC | 8 | 23 | 76 | 0 | 76 | 0 | 0 |
| React RFC | 7 | 13 | 52 | 0 | 49 | 3 | 0 |
| Go design | 6 | 44 | 69 | 0 | 69 | 0 | 0 |
| OTel OTEP | 8 | 33 | 164 | 0 | 164 | 0 | 0 |
| IETF RFC | 4 | 97 | 205 | 0 | 240 | 0 | 0 |
| **合计** | **57** | **389** | **1,007** | **0** | **1,039** | **3** | **1** |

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

5. **RST / PEP 标题也能重锚定**
   除 Markdown `#` 标题外，新增“标题行 + 等长 `===/---/~~~` 下划线”的识别；PEP 与 RST 任务的来源缺口因此显著下降。

6. **任务标题改成短标签**
   TaskPlan 层统一 `_short_title(..., 56)`，任务标题用“动作 + 对象 + 需求 ID”的短标签；完整需求文本仍保留在描述、需求 ID 与来源引用中。

7. **大型计划硬预算**
   `GenerationOptions.max_tasks` 默认 120；超预算时按相邻/同类工作单元合并且保留需求、验收、来源并集，显式 0 才表示不限。`taskplan._orchestration_payload` 增加 `parallelization` 块，暴露波次数与最大并行度。

8. **审计规则同步修正**
   Markdown 链接的显示文本与 URL 不再被误判为“引文不在原文”；审计仍保留 `no_source_refs` 作为缺口，不把空来源算成通过。

## 仍未关闭的工业问题

### 1. 需求验收为 0（P0，输入契约缺口）

57 份规格没有逐需求“验收：”小节或验收语句，因此：

- `acceptance_total=0`，`requirements_without_acceptance` 覆盖全部解析需求；
- `structural_passed=false`，`execution_ready=false`；
- audit 全部 blocked，release 55 blocked、2 undetermined。

这是正确行为：没有验收契约就不能宣称可执行。要提升这个数字，必须增加“人工验收契约映射输入”（逐需求 ID + 验收语句/命令/探针），不能靠规则从 Test Plan 或 Summary 凭空生成验收。

### 2. 3 个任务仍无来源（P1，可追溯缺口）

3/1,007 个任务没有可定位来源，集中在 React RFC 的零需求/派生交付路径。当前处理是清空并标记，不是伪造；后续可在模块 1 handoff 中把设计单元原始 `source_refs` 继续贯穿，而不是在 TaskPlan 阶段做启发式回填。

### 3. 1 个任务引文不在原文（P1，来源精确性）

`k8s-4444` T06 的章节级 ref 在审计归一化后仍无法匹配原文。它不会被判为“通过”，而是进入 `source_ref_issues` 显式留缺口；后续应优先使用逐字正文锚点，而不是章节标题兜底。

### 4. 2 份零需求规格（P2）

`react-0030`、`react-0068` 没有可识别规范需求，模块保留空需求计划并阻断；这是输入类型限制，不是伪造需求可以解决的问题。

## 验收口径

本轮全量回归：

```powershell
cd D:\SE\SE-Workflow
& 'D:\Python\python.exe' -m pytest tests 05taskplan_project\tests -q --tb=short -o addopts=''
```

- 平台 + M5：**362 passed**
- M5 独立包（在临时 venv 中仅安装 `05taskplan_project[api,dev]`）：**3 passed**
- `ruff check 05taskplan_project`：通过
- `compileall`：通过

## 最终判断

- **可以确认修复的**：虚假来源、合成章节、派生说明冒充原文、半句需求、问句需求、标题静默截断、编辑后来源丢失、执行门禁、`passed` 与审计/发布脱节、下游覆盖假阳性、条件计划人工放行、独立部署与代理鉴权、大型计划硬预算。
- **不能确认的**：57 份真实规格“可执行”。它们没有验收契约，`execution_ready=false` 是正确结果；要让真实工业规格进入执行，需要补充逐需求验收映射，而不是继续调生成规则。
- **下一步建议**：在 Web/API 增加“验收契约”输入（需求 ID → 验收语句/命令/探针），并保留当前 blocked 门禁；同时把设计单元原始来源贯穿到 compose，以关闭剩余 3 个无来源任务。

## 2026-12-13 工业级加固复核

本轮按 P0→P1→P2 清单完成加固（导入/冻结服务端重算、保存锚定服务端 context、
meta 门禁同源、审批 revision/frozen/审计 trail、节点编辑不被基线回退、代理感知鉴权与
Web 数据接口鉴权、模拟执行显式未验证、存储锁内乐观锁、硬预算亲和合并与并行化指标、
CI 根集成面 lint 与覆盖率棘轮），并重跑同一语料复核：

- 57/57 生成成功、0 失败；**1,007 任务、389 需求、无来源 3、引文问题 1**，与 12-12
  修复后基线完全一致——加固没有改变语料上的追溯与预算结论。
- 57/57 仍 `acceptance_total=0`、`execution_ready=false`、audit blocked：零验收是输入
  缺口，门禁保持阻断，符合“不补造验收”的既定原则。
- 新增编排指标：`serialized_waves` / `parallelizable_waves` 与并行化策略警告进入
  orchestration metrics；硬预算合并改为需求亲和优先（同需求集合 > 同工作流同阶段 >
  同类同阶段 > 同类 > 同阶段），跨需求合并显式计数并警告。
- 回归口径更新：平台 + M5 **387 passed**（含新增加固回归 17 + 5），覆盖率
  `--cov=spec2plan` 实测 **64.42%**，CI 棘轮 `--cov-fail-under=60`；M6 **633 passed,
  4 skipped**；独立包 **3 passed**；`ruff` 双面与 `compileall` 通过。
- 新增加固不变量测试：`tests/test_hardening_regressions.py`（平台侧 17 项）与
  `05taskplan_project/tests/test_hardening_api.py`（独立 API 侧 5 项），覆盖导入伪造、
  保存篡改、meta 同步、审批 revision/frozen/trail、验收编辑保留、并发 CAS、代理与 Web
  鉴权、模拟执行语义、legacy 契约。
