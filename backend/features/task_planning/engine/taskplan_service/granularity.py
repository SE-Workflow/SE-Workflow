"""Task size limits and scheduling policy for M5."""

PRESETS = {
    "coarse": dict(label="粗粒度", minimum=3, maximum=10, requirements=8),
    "medium": dict(label="中粒度", minimum=1, maximum=5, requirements=4),
    "fine": dict(label="细粒度", minimum=0.5, maximum=2, requirements=2),
}
MAX_ROUNDS = 2
MODES = {"advisory": "仅提示", "auto": "自动拆分", "strict": "严格模式"}


def mode_for(options):
    return options.get("granularity_mode", "auto" if options.get("auto_refine") else "advisory")


def check_options(payload):
    level = payload.get("granularity", "medium")
    if not isinstance(level, str) or level not in PRESETS:
        raise ValueError("granularity 必须是 coarse、medium 或 fine")
    if not isinstance(payload.get("auto_refine", False), bool):
        raise ValueError("auto_refine 必须为布尔值")
    mode = mode_for(payload)
    if not isinstance(mode, str) or mode not in MODES:
        raise ValueError("granularity_mode 必须是 advisory、auto 或 strict")


def inspect_tasks(graph, options):
    level = options.get("granularity", "medium")
    limits = PRESETS[level]
    parents = {task["parent_task_id"] for task in graph["tasks"]}
    findings = []
    for task in graph["tasks"]:
        tid = task["task_id"]
        days = task["estimated_effort_person_days"]
        count = len(task["requirement_ids"])
        reasons = []
        if days > limits["maximum"]:
            reasons.append(f"{days:g} 人日超过 {limits['maximum']} 人日")
        if count > limits["requirements"]:
            reasons.append(f"关联 {count} 条需求超过 {limits['requirements']} 条")
        oversized = bool(reasons)
        if days < limits["minimum"]:
            reasons.append(f"{days:g} 人日低于 {limits['minimum']} 人日")
        if not reasons:
            continue
        if not oversized:
            advice = "可评估与同职责、同交付目标的任务合并"
        elif tid in parents:
            advice = "已有下级任务，请人工核对父子职责和重复估算"
        else:
            advice = "建议按独立交付物或验收场景拆分"
        findings.append(
            dict(
                task_id=tid,
                oversized=oversized,
                eligible=oversized and tid not in parents,
                message=f"{tid} {'，'.join(reasons)}，{advice}",
            )
        )
    mode = mode_for(options)
    oversized_count = sum(x["oversized"] for x in findings)
    return dict(
        level=level,
        limits=dict(limits),
        findings=findings,
        configured_auto_refine=mode != "advisory",
        granularity_mode=mode,
        total_tasks=len(graph["tasks"]),
        oversized_count=oversized_count,
        eligible_count=sum(x["eligible"] for x in findings),
        remaining_oversized=oversized_count,
    )
