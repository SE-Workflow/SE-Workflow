# 架构与来源适配

## 服务边界

浏览器 → B 前端同源代理 → B 的 FastAPI → 独立数据库。同步时 B 的 RequirementSourceClient 以 GET 请求访问来源侧只读网关。生成时 B 只读取已经持久化的规格快照，将原始需求、验收编号和相关上下文提交给配置的 LLM。浏览器不接收模型凭据。B 启动时不连接 A。

## idea2req 的实际数据

原项目使用 Flask、Pydantic 和 SQLite。其网页提供项目、需求审批和已有的计划操作。检查到的路由没有返回已审批规格的只读 JSON 接口。该项目把每次运行的文件写入 outputs/{run_id}。本项目提供可单独部署的 source_gateway，读取 A 已生成的文件，无需修改 A 的代码或数据库。

| 来源字段或文件 | 用途 |
| --- | --- |
| Run.json 的 run_id、mode、stage、specs | 项目身份、运行模式、流程阶段与版本清单 |
| IdeaBrief.json 的 fields.title | 项目列表名称，缺少标题时显示运行编号 |
| RequirementsSpec-vNNN.json | 对应版本的完整规格和文件哈希 |
| overview.product_name、core_value | 规格的项目名称和摘要 |
| requirements[].requirement_id，details.kind、name、description | FR/NFR 的原始编号、类型与内容 |
| requirements[].tests[].test_id、criterion | 原始验收编号及标准 |
| status、approval_id、run_mode | 冻结、审批和真实运行资格 |

网关核对清单和文件的版本、审批编号与状态；B 再核对请求的项目、版本及文件哈希。A 的模拟模式和未审批草稿可在版本列表中识别。文件内容变化时保存新快照，相同版本、相同内容重复同步仅更新同步时间。

## 生成与持久化

生成先按 SE-Workflow v5.1 阶段一的原子任务规则和 Agent 职责，从结构化的已审批规格拆出扁平任务清单。工作区使用现有模型配置直接运行这一步，部署时仅需工作区代码和依赖。

第二步以分解清单为基础建立模块、工作包、来源映射和前置依赖，保留原有的任务编号和名称。随后按最多三个任务一批细化步骤、交付物和验收条件。角色、优先级和预计人时以分解清单为准，每人天折算为 8 人时。结构校验失败会有限重试，超时、供应商错误或结构不合格会返回明确错误。生成步骤全部成功才创建版本。质量有缺陷的计划保留草稿，可查看问题并修改。

数据库按连接和来源项目建立本地项目。版本分配与新版本写入在同一事务中串行化。审核和发布使用修订号进行并发检查。计划与对应修订的 Markdown 在同一事务提交。历史文档读取对应修订的快照；每次生成或编辑均保留旧版本。原始文件、模型生成的计划和渲染后的 Markdown 均保存在独立数据库里。

## 代码入口

- source_gateway/main.py 实现来源端四个只读端点。
- backend/app/integrations/source.py 实现源端校验、字段转换和文件哈希。
- backend/app/services/se_workflow.py 定义阶段一的分解规则、角色职责和输出格式。
- backend/app/services/llm.py 调用模型并将分解结果转为现有 TaskPlan。
- backend/app/services/analysis.py 构建图、覆盖矩阵与质量报告。
- backend/app/database.py 管理快照、版本、审核事务和文档历史。
- backend/app/documents/markdown.py 渲染详细计划。
- frontend/src/pages 提供连接、总览、WBS、图、追溯和文档视图。
