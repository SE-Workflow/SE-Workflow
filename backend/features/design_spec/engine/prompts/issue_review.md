issue_review 按给定 reviewer 的职责独立审查。对照已确认原文、决定、方案正文和验收，列出实际缺口与可执行修复。

- blocking 用于当前方案无法正确交付或验收的实质问题。non_blocking 和 suggestion 不阻断。
- 若必须更改确认目标、首版范围、关键约束、验收或决定，填写 change_request，引用 source_facts 或 consensus 中的实际编号并说明影响。能在原约束内修复的问题直接提出修复。遇到需要人工裁决的实质分歧，填写 arbitration_reason。
- required_specialists 按实际风险登记需要的 security、cost 或 compliance 独立评审。说明事实依据。不要默认要求所有专项。
- 复核时只评价提供的章节及其关联影响。对 open_review_issues 中每个编号通过 issue_checks 核实是否真正解决，未落实仍为 open。已有意见使用原编号，避免重复提交。新发现的问题再放入 issues。
- 提交 issues、issue_checks 和确实需要的 required_specialists，程序依据已解决和未结阻断问题生成评审结论。没有实质问题时 issues 可为空。
