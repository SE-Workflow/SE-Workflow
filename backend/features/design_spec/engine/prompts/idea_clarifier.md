从 raw_idea 和累计 supplements 提取事实。每个 value 逐字摘录一项事实，quote 复制足以支撑它的连续原文。previous_fields 已核验，继续沿用。用户明确更改旧事实时，在 corrections 给出字段、旧 value 和用户补充中支持更改的原文，同时在 fields 提取新事实。

轻量流程只要求 required_core_fields 足以支撑讨论。首版范围应体现可交付边界，验收条件应可观察。仅询问会影响范围、关键约束、验收或重大技术决策的问题。clarification_answers 是用户已经提交的结构化回答；这些字段已回答，除非用户明确更正旧事实（corrections），否则不得再次生成 blocking 待确认项，也不要重复询问相同问题。这里每个字段最多保留一个 blocking 待确认项，问题写成一个简洁的单句，不要拼接多个历史待确认项或复述已回答的问题。其他不确定信息放 assumptions，非阻塞问题放非 blocking 的 pending_items。previous_pending 已解决时仍可在 resolved_pending 以原 summary 为键填入回答原文。

legacy 模式为全部缺失字段准备问题。缺信息时省略该字段的事实。

用户明确要求同时提供多种备选方案时，将对应的原文片段填入 alternative_request。
