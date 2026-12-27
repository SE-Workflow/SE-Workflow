"""Read-only checks on the published task graph before real execution."""

from collections import defaultdict
import re


_MODULE = re.compile(r"(?<![\w-])[a-zA-Z][a-zA-Z0-9]*(?:[-_][a-zA-Z0-9]+)+(?![a-zA-Z0-9_-])")


def _ancestors(task_id, parents):
    pending = list(parents[task_id])
    seen = set()
    while pending:
        current = pending.pop()
        if current not in seen:
            seen.add(current)
            pending.extend(parents[current] - seen)
    return seen


def plan_issues(plan: dict) -> list[str]:
    tasks = {task["task_id"]: task for task in plan["tasks"]}
    parents = {key: set() for key in tasks}
    problems = []
    order = (plan.get("schedule") or {}).get("order") or []
    position = {key: index for index, key in enumerate(order)}
    for edge in plan.get("dependencies") or []:
        source, target = edge["source_task_id"], edge["target_task_id"]
        if source not in tasks or target not in tasks:
            problems.append(f"{source} → {target} 引用了不存在的任务")
            continue
        parents[target].add(source)
        if source in position and target in position and position[source] >= position[target]:
            problems.append(f"排期顺序错误，{source} 应先于 {target}")

    outputs = defaultdict(set)
    modules = defaultdict(set)
    development = set()
    for key, task in tasks.items():
        if task.get("task_type") == "implementation":
            development.add(key)
        for field in ("task_outputs", "deliverables"):
            for label in task.get(field) or []:
                label = label.strip()
                if label:
                    outputs[label].add(key)
                match = _MODULE.match(label)
                if match and key in development:
                    modules[match.group().lower()].add(key)

    for key, task in tasks.items():
        upstream = _ancestors(key, parents)
        missing = []
        for label in task.get("task_inputs") or []:
            exact = outputs.get(label.strip())
            if exact:
                if key not in exact and not upstream.intersection(exact):
                    missing.append("/".join(sorted(exact)))
                continue
            for token in _MODULE.findall(label):
                providers = modules.get(token.lower())
                if providers and key not in providers and not upstream.intersection(providers):
                    missing.append(f"{token}（{'/'.join(sorted(providers))}）")
        if missing:
            problems.append(f"{key} 缺少输入依赖：" + "、".join(dict.fromkeys(missing)))

        # Only full-product checks require every implementation. A test harness,
        # unit test or feature-specific integration can legitimately run earlier.
        name = task.get("task_name", "")
        criteria = " ".join(task.get("acceptance_criteria") or [])
        if task.get("task_type") not in {"integration", "test", "acceptance"}:
            continue
        final = re.search(r"最终验收|整体验收|全量回归|测试收口|final acceptance", name, re.I)
        if final and development - upstream:
            absent = sorted(development - upstream)
            problems.append(f"{key} 可能提前验收，尚未依赖：" + "、".join(absent))
        elif re.search(r"端到端|\bE2E\b", name, re.I) and re.search(
            r"完成.*验收|执行.*场景|运行.*测试|通过.*验收", criteria
        ):
            core = {item for item in development if tasks[item].get("task_phase") == "核心开发"}
            if core and not upstream.intersection(core):
                problems.append(f"{key} 端到端验收未依赖任何核心开发任务，请关联被测功能")
    return problems
