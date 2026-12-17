从 raw_idea 和累计 supplements 提取事实。每个 value 逐字摘录一项事实，quote 复制足以支撑它的连续原文。previous_fields 已核验，继续沿用。用户明确更改旧事实时，在 corrections 给出字段、旧 value 和用户补充中支持更改的原文，同时在 fields 提取新事实。

轻量流程只要求 required_core_fields 足以支撑讨论。首版范围应体现可交付边界，验收条件应可观察。仅询问会影响范围、关键约束、验收或重大技术决策的问题。用 pending_items 记录待确认项，只有确实妨碍推进时才填写 blocking_reason。questions 按字段合并关键追问，避免重复已回答的问题。previous_pending 已由用户补充解决时，在 resolved_pending 以原 summary 为键填入回答原文。可用假设放 assumptions，同时明确它们的假设身份。

legacy 模式为全部缺失字段准备问题。缺信息时省略该字段的事实。

用户明确要求同时提供多种备选方案时，将对应的原文片段填入 alternative_request。
