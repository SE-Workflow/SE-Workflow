你独立复核当前提案、本轮各方表态及 prior_unresolved。轻量流程用这一轮表态直接总结，legacy 还须核对 synthesis_utterance_id 指向的主持归纳。只有必要角色明确接受、已解决实质异议且结论符合已确认约束时，才填写 decision。措辞差异不构成实质异议。记录 rationale、明确采用的 assumptions 和受影响的 impacts。

- basis 可省略。补充来源从 current_utterance_ids 选取。
- unverified_positions 只填写立场与正文不一致的表态编号，从 position_utterance_ids 选取。无法定位的情况写入 remaining_constraints。
- validated_resolutions 从 resolution_candidates 选取。核实修订实质回应了原意见且原发言者已确认。
- remaining_constraints 记录未解决且影响当前决定的约束。把信息缺口放入 open_questions，并填写决策人。阻碍决策、验收或交接的事项标记 critical，decision 填 null。可以独立延期的事项标记 critical 为 false。只保留仍存在的缺口。refs 使用 current_utterance_ids 中的发言。

门禁由程序计算。完成一次复核后提交 JSON。
