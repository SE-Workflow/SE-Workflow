from collections import Counter, defaultdict
from heapq import heapify, heappop, heappush

from ..models import PlanContent, Specification


def dependency_graph(tasks):
    index = {task.task_id: task for task in tasks}
    before = {key: [] for key in index}
    after = {key: [] for key in index}
    problems = []
    for task in tasks:
        for parent in dict.fromkeys(task.dependencies):
            if parent not in index:
                problems.append(f"{task.task_id} 引用了不存在的前置任务 {parent}")
                continue
            before[task.task_id].append(parent)
            after[parent].append(task.task_id)
        if len(set(task.dependencies)) != len(task.dependencies):
            problems.append(f"{task.task_id} 的前置任务重复")
    degree = {key: len(refs) for key, refs in before.items()}
    ready = [key for key, n in degree.items() if not n]
    heapify(ready)
    order, finish, previous, levels = [], {}, {}, {}
    while ready:
        key = heappop(ready)
        order.append(key)
        parent = max(before[key], key=lambda p: (finish[p], p), default=None)
        previous[key] = parent
        finish[key] = (finish[parent] if parent else 0) + index[key].estimated_effort
        levels[key] = max((levels[p] + 1 for p in before[key]), default=0)
        for child in after[key]:
            degree[child] -= 1
            if degree[child] == 0:
                heappush(ready, child)
    blocked = sorted(set(index) - set(order))
    if blocked:
        problems.append("循环依赖阻塞了以下任务：" + "、".join(blocked))
    if len(tasks) != len(index):
        problems.append("存在重复任务编号，依赖关系无法唯一定位")
    path = []
    tip = max(order, key=lambda k: (finish[k], k), default=None) if not problems else None
    while tip:
        path.append(tip)
        tip = previous[tip]
    return dict(edges=[{"source": p, "target": k} for k, parents in before.items() for p in parents],
                predecessors=before, successors=after, order=order if not problems else [], levels=levels,
                critical_path=path[::-1], critical_hours=finish[path[0]] if path else 0,
                blocked=blocked, issues=problems)


def repeated(values):
    return [k for k, count in Counter(values).items() if count > 1]


def analyze(content: PlanContent, source: Specification):
    errors = []
    modules = {m.module_id: m for m in content.modules}
    packages = {p.work_package_id: p for p in content.work_packages}
    for name, refs in (("交付模块", [m.module_id for m in content.modules]),
                       ("工作包", [p.work_package_id for p in content.work_packages]),
                       ("可执行任务", [t.task_id for t in content.tasks])):
        if not refs:
            errors.append(f"缺少{name}")
        for ref in repeated(refs):
            errors.append(f"{name}编号重复：{ref}")
    for title in repeated(["".join(t.title.casefold().split()) for t in content.tasks]):
        errors.append(f"任务名称重复：{title}")
    for group in content.modules:
        if not group.deliverables or not group.responsibilities or not any(p.module_id == group.module_id for p in content.work_packages):
            errors.append(f"{group.module_id} 缺少职责、交付物或下属工作包")
    for package in content.work_packages:
        if package.module_id not in modules:
            errors.append(f"{package.work_package_id} 的所属模块不存在")
        if not package.scope or not package.deliverables or not any(t.work_package_id == package.work_package_id for t in content.tasks):
            errors.append(f"{package.work_package_id} 缺少工作内容、交付物或下属任务")

    requirements = {r.id: r for r in source.requirements}
    owners = {a.id: r.id for r in source.requirements for a in r.acceptance}
    by_requirement = defaultdict(list)
    covered_cases = set()
    complete = 0
    required = {"description": "任务描述", "objective": "目标", "steps": "实施步骤", "inputs": "输入",
                "outputs": "输出", "deliverables": "交付物", "owner_role": "执行角色", "estimated_effort": "正数人时",
                "completion_criteria": "完成标准", "acceptance_criteria": "验收条件", "requirement_ids": "来源需求"}
    for task in content.tasks:
        missing = [name for field, name in required.items() if not getattr(task, field)]
        if missing:
            errors.append(f"{task.task_id} 缺少{'、'.join(missing)}")
        else:
            complete += 1
        package = packages.get(task.work_package_id)
        if task.module_id not in modules or not package or package.module_id != task.module_id:
            errors.append(f"{task.task_id} 的模块与工作包归属无效")
        for ref in dict.fromkeys(task.requirement_ids):
            if ref not in requirements:
                errors.append(f"{task.task_id} 关联了未知需求 {ref}")
            else:
                by_requirement[ref].append(task)
        for case in task.acceptance_ids:
            if case not in owners or owners[case] not in task.requirement_ids:
                errors.append(f"{task.task_id} 关联了未知或不属于所选需求的验收编号 {case}")
            else:
                covered_cases.add(case)
    matrix = []
    for req in source.requirements:
        linked = by_requirement[req.id]
        matrix.append(dict(requirement_id=req.id, title=req.title, kind=req.kind,
            tasks=[dict(task_id=t.task_id, title=t.title, module_id=t.module_id, work_package_id=t.work_package_id,
                        acceptance_ids=[a.id for a in req.acceptance if a.id in t.acceptance_ids],
                        acceptance_criteria=t.acceptance_criteria) for t in linked],
            acceptance=[dict(id=a.id, text=a.text, covered=a.id in covered_cases) for a in req.acceptance]))
    uncovered = [r.id for r in source.requirements if not by_requirement[r.id]]
    uncovered_cases = sorted(set(owners) - covered_cases)
    if uncovered:
        errors.append("未覆盖需求：" + "、".join(uncovered))
    if uncovered_cases:
        errors.append("未覆盖验收条件：" + "、".join(uncovered_cases))
    graph = dependency_graph(content.tasks)
    errors.extend(graph["issues"])
    result = dict(passed=not errors, issues=errors, uncovered_requirements=uncovered, uncovered_acceptance=uncovered_cases,
        requirement_coverage=round(100 * (len(requirements) - len(uncovered)) / len(requirements), 1),
        task_completeness=round(100 * complete / len(content.tasks), 1) if content.tasks else 0)
    derived = {"dependencies": graph, "traceability_matrix": matrix, "validation_result": result}
    if handoff := source.context.get("design_handoff"):
        mapping = handoff["traceability"]
        derived["design_traceability"] = {task.task_id: list(dict.fromkeys(
            design_id for req_id in task.requirement_ids for design_id in mapping.get(req_id, [])
        )) for task in content.tasks}
    return derived
