# TaskPlan 与文档格式

## 数据与来源

plan_id 标识一个计划版本。project_id 是 B 的本地项目标识，source_project_id 是外部项目 ID。snapshot_id 关联保存的原文件，source_requirement_id、source_requirement_version 和 source_requirement_hash 标明生成依据。plan_version 在同一项目内递增。revision 随当前计划的审核状态变化递增。

content 包含 summary、modules、work_packages、tasks、assumptions 和 risks，是人工编辑时可提交的部分。服务端根据原始快照重新计算 dependencies、traceability_matrix、validation_result，并附上 history、events、created_at、updated_at。发布状态和校验结果只能由服务端维护。

## 工作分解及校验

| 层级 | 主要内容 |
| --- | --- |
| 交付模块 | module_id、名称、目标、职责、最终交付成果 |
| 工作包 | work_package_id、module_id、名称、目标、scope 和交付物 |
| 可执行任务 | task_id、title、description、objective、module_id、work_package_id |
| 任务实施 | steps、inputs、outputs、deliverables、dependencies |
| 任务管理 | owner_role、priority（P0 至 P3）、estimated_effort（人时）、status |
| 任务验收 | requirement_ids、acceptance_ids、completion_criteria、acceptance_criteria、risks |

任务状态可为 todo、in_progress、done 或 blocked。依赖边从前置任务指向后续任务。有效图使用拓扑排序计算执行顺序，并按任务预计人时求累计时间最长的依赖链。图存在无效依赖或循环时返回问题清单。

需求覆盖率为具有任务映射的原始需求占比。完整度为必需实施信息齐全的任务占比。审核还会核对编号唯一性、模块和工作包归属、重复任务、合法依赖、未覆盖的需求或验收条件。矩阵保留未覆盖的原始行，支持反查每条任务的来源。

## Markdown

每个计划包含 11 章，依次为基本信息、概述、WBS、模块、工作包、逐项任务说明、依赖分析、追溯矩阵、验收清单、风险与待确认事项、版本记录。每项任务保留具体步骤、交付物、前置依赖、完成及验收标准。文档目录按章节定位，任务选择器定位至第六章对应任务。在线预览和下载读取相同的 Markdown 修订。
