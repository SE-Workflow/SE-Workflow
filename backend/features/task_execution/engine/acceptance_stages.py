"""Acceptance scopes for task execution and whole-product verification."""

DELIVERY_ACCEPTANCE = [
    "工作区包含完成全部任务所需的真实交付文件，内容完整，不是占位或伪造产物。",
    "存在 README 或等效使用说明，能说明如何启动或使用交付物。",
    "可在当前工作区实际运行必要的测试、构建或验证命令，并得到通过结果。",
    "交付物满足原始需求的核心范围，关键功能不是空壳。",
]


def integration_checks(task_id, handoffs):
    checks = []
    for edge in handoffs:
        source = edge["source_task_id"]
        output = edge.get("predecessor_deliverable") or "已验收产物"
        target = edge.get("successor_input") or "下游输入"
        checks.append({
            "id": f"integration:{task_id}:{len(checks) + 1:02d}",
            "text": f"实际验证 {source} 的「{output}」能作为当前任务的「{target}」使用，记录接入结果。",
            "requires_command": True,
        })
    return checks


def delivery_task():
    return {
        "id": "__delivery__",
        "name": "整体交付验收",
        "agent": "qa",
        "agent_name": "交付验收 Agent",
        "description": "在最终工作区按原始需求验证完整产品。运行项目测试和核心用户场景，逐条提供证据。",
        "acceptance": "\n".join(DELIVERY_ACCEPTANCE),
        "acceptance_checks": [
            {"id": f"delivery:{index:02d}", "text": item, "requires_command": index >= 3}
            for index, item in enumerate(DELIVERY_ACCEPTANCE, 1)
        ],
    }
