# M1 公开数据集评测报告

**本轮结论**　76 个公开项目均完成 Mock 六阶段流程并通过 v2 导出校验。内容覆盖三项均为零。本轮验证了输入适配、版本绑定、审批记录、导出与评分链路。尚无真实模型、代码交付或部署质量结论。

## 输入与结果

| 公开数据源与固定版本 | 通过导出校验 | 内容命中 | 测试索引 |
| --- | ---: | --- | ---: |
| [RepoGenesis](https://github.com/pzy2000/RepoGenesis/tree/54a1dd49a51eb12666f7c394f1879c02df5b91b8/repo) | 30 / 30 | 设计接口 0 / 288 | 787 个 Python 或 Java 测试定义 |
| [E2EDev](https://github.com/SCUNLP/E2EDev/tree/d280dd144fbff30c237af26c1a76948e2f8857fa/E2EDev_data) | 46 / 46 | 功能需求 0 / 244，验收条件 0 / 703 | 703 个 BDD 场景 |

对照上游 Git 树核对了 RepoGenesis 的 125 个文件和 E2EDev 的 46 个文件。测试索引按静态定义计数，未展开参数化实例。未运行上游代码。输入和逐项报告留在本地 `data/m1-public/` 下。

Mock 使用固定规则提取信息。此次英文项目说明均生成了两条通用需求和一份接口契约，未保留可匹配的具体 API、功能名称或场景细节。用测试代码模拟确认可以完成冻结，但不能证明这些内容满足项目目标。不能据此估计真实模型的覆盖率。

### 六阶段累计指标

每格依次列出模拟调用次数、输入 Token、输出 Token、活动秒数。时间随机器变化，模拟计数不能估算真实服务费用。

| 阶段 | RepoGenesis | E2EDev |
| --- | ---: | ---: |
| 想法 | 30 / 43,089 / 240 / 0.434 | 46 / 53,066 / 368 / 0.656 |
| 多方讨论 | 270 / 48,696 / 11,310 / 7.434 | 412 / 74,104 / 17,249 / 10.859 |
| 建设方案 | 60 / 20,400 / 6,510 / 1.078 | 92 / 31,206 / 9,973 / 1.641 |
| 多方评审 | 60 / 33,990 / 480 / 1.347 | 92 / 52,003 / 736 / 2.108 |
| 需求规格 | 120 / 52,830 / 9,120 / 2.674 | 183 / 80,246 / 13,979 / 3.882 |
| 设计规格 | 330 / 155,760 / 11,580 / 7.098 | 506 / 238,756 / 17,756 / 11.096 |
| 合计 | 870 / 354,765 / 39,240 / 20.065 | 1,331 / 529,381 / 60,061 / 30.242 |

两组的账本问题、未关闭问题、带证据关闭和自动修订计数均为 0。没有收到下游运行报告，`downstream` 为 `null`。任务覆盖、交付测试通过率、Pass@1、部署成功和 API 执行覆盖均未测量。

## 评分口径

- **RepoGenesis** 将 README 作为输入。按 HTTP 方法与规范化路径提取参考接口，统一路径参数名称。逐条比对设计接口的类型和名称，未提取到时再读取描述。只接受能唯一识别的接口，重复命中只计一次。README 解析可能漏掉非标准写法。
- **E2EDev** 只将概述和逐条需求描述送入 M1。场景与步骤代码留在评测侧。需求比对功能需求的名称和描述，场景比对同一需求下的验收条件。仅处理含 Then 的场景，合并 Given、When、Then、And、But 的步骤正文。按英文小写词、数字和中文单字去重并去除常见停用词，要求参考词集命中至少 65%，候选词集命中至少 35%。该方法会漏掉同义改写与跨语言表达，也不能验证步骤的执行结果。
- **汇总** 按各项目的命中数之和除以参考条目数之和。分母为零时返回空值。Mock 和真实模型结果分开汇总。逐项 `report.json` 给出命中关联、缺失编号和阶段明细。

## 从仓库根目录复现 Mock 基线

将两个固定版本的数据放在同一输入根目录下，保留 `repo/<项目>/README.md`、`tests/**/*.py` 或 `src/test/**/*.java`（测试目录位于各项目内），以及 `E2EDev_data/<项目>/requirment_with_tests.json`（上游文件名原样保留）。在已安装项目测试依赖的 PowerShell 环境执行以下命令。

```powershell
$engine = "backend/features/design_spec/engine"
$env:PYTHONPATH = $engine
$source = "data/m1-public"
$out = "$source/replay-$([guid]::NewGuid())"
foreach ($suite in @("RepoGenesis", "E2EDev")) {
    python -m m1_eval prepare $suite $source "$out/prepared"
    if ($LASTEXITCODE) { throw "输入准备失败" }
    python "$engine/tests/offline_m1_smoke.py" $suite $source "$out/runs"
    if ($LASTEXITCODE) { throw "Mock 回放失败" }
    python -m m1_eval score $suite $source "$out/results" --runs "$out/runs"
    if ($LASTEXITCODE) { throw "评分失败" }
    Get-Content "$out/results/$suite/summary.json" -Encoding UTF8
}
```

三条命令均可附加 `--case <项目名>` 选择同一项目，此时汇总写入项目子目录。测试脚本仅使用隔离数据库、Mock 客户端和回归测试的确认操作，拒绝覆盖已有项目输出。评测包与测试脚本独立于产品工作流。

## 测试板块接入

1. `prepare` 为每个项目输出 `request.json` 与 `manifest.json`。仅把 request 作为创建请求，显式补充 `mode` 后提交到 `POST /api/requirements/runs`。manifest 保存源文件摘要、接口、需求及测试编号，留给测试板块。
2. 真实运行按返回的人工确认点处理。完成后从 `GET /api/requirements/runs/<run_id>/artifacts.zip` 获取包，检查路径并解压至 `<runs>/<数据集>/<项目>/`。评分前核对原输入摘要、运行与修订号、十个文件的摘要、六阶段记录、冻结规格及交接追溯。清单提供一致性检查，不提供签名认证。
3. 如有下游报告，给 `score` 添加 `--runner <目录>`。每个项目应提供 `<目录>/<数据集>/<项目>/results.json`。必填字段为 `dataset`、`case_id`、`run_id`、`design_digest`，后两项可从同一项目的初次评分报告读取。可选字段见下表。
4. 测试板块也可直接导入 [m1_eval](../../backend/features/design_spec/engine/m1_eval/__init__.py)，使用 `load_cases(source, dataset)` 和 `score(case, folder, runner)`。执行测试、部署和生成端到端总报告由测试板块负责。

| 可选字段 | 输入及用途 |
| --- | --- |
| `nodes` | 节点列表，每项的 `design_ids` 对应设计模块。仅当某条需求关联的全部设计模块均已排入任务时，该需求才计入覆盖。 |
| `passed_tests` | 当前 manifest 中已通过的测试编号列表。交付覆盖按通过的唯一编号计数。 |
| `evaluation` | 可包含 `repo_name`、`pass_at_1.score`、`api_coverage.score`、`dsr.success`。两项分数取 0 到 1，部署成功为布尔值。 |
