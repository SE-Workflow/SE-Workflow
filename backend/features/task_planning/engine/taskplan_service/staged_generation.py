"""Staged module-by-module task graph generation for large SDD specifications.

Pipeline:
1. Skeleton: generate modules, work packages, and requirement/design ownership per module.
2. Module slices: generate tasks and intra-module dependencies one module at a time.
3. Cross-module edges: connect deliverables and inputs across modules (skipped when only 1 module).
4. Merge: assemble a standard Graph dict that proceeds through the normal deterministic gates.
"""

from __future__ import annotations

from typing import Annotated

from pydantic import Field

from .design_input import require
from .graph_contract import Contract, Edge, Key, Module, Package, Task, Texts, parse


class ModuleScope(Contract):
    module_id: Key
    requirement_ids: Texts
    design_ids: Texts


class GraphSkeleton(Contract):
    modules: Annotated[list[Module], Field(min_length=1, max_length=64)]
    work_packages: Annotated[list[Package], Field(min_length=1, max_length=256)]
    module_scopes: Annotated[list[ModuleScope], Field(min_length=1, max_length=64)]


class ModuleTaskSlice(Contract):
    module_id: Key
    tasks: Annotated[list[Task], Field(min_length=1, max_length=200)]
    dependencies: Annotated[list[Edge], Field(max_length=1000)] = Field(default_factory=list)


class CrossModuleEdges(Contract):
    dependencies: Annotated[list[Edge], Field(max_length=2000)] = Field(default_factory=list)


SKELETON_PROMPT = """你是软件项目规划师。当前为大型规格分阶段生成第 1 步（骨架划分）。
请基于规格原文、需求和设计映射，只输出 modules、work_packages 和 module_scopes（每个模块负责的 requirement_ids 与 design_ids），不要输出具体任务或依赖。
约束：
1. 新建的 module_id、work_package_id 必须以英文字母开头，仅含英文字母、数字、下划线或短横线。
2. 每个模块至少包含 1 个工作包，每个工作包的 module_id 必须存在于 modules 中。
3. 所有 requirement_ids 的并集必须 100% 覆盖输入中的全部需求；每个模块的 design_ids 必须与其 requirement_ids 对应的 design_links 一致。
4. 用中文填写模块和工作包名称，避免过碎拆分。"""

MODULE_SLICE_PROMPT = """你是软件项目规划师。当前为大型规格分阶段生成第 2 步（单模块任务生成）。
请仅为 staged_context.target_module 指定的单个模块生成 tasks 和模块内部 dependencies（FS 交接边）。
约束：
1. 所有任务的 module_id 必须等于 target_module.module_id，work_package_id 必须取自 staged_context.work_packages，且该模块的每个工作包至少分配 1 个任务。
2. 任务 task_id 不得与 staged_context.reserved_task_ids 重复，须以英文字母开头，仅含英文字母、数字、下划线或短横线。
3. 覆盖 target_module.requirement_ids 中的全部需求及其对应验收编号，design_ids 仅含对应设计编号。
4. dependencies 仅包含本模块内部任务之间的真实交付物交接边，不要引用模块外的 task_id。
5. 每个任务与依赖的 source_refs 必须逐字摘取 originals 对应文件中的唯一连续原文，并精简字段长度避免截断。"""

CROSS_EDGES_PROMPT = """你是软件项目规划师。当前为大型规格分阶段生成第 3 步（跨模块交接依赖对齐）。
请根据 staged_context.module_tasks 中各模块已生成的任务（含 task_inputs、deliverables、task_outputs）和 originals 原文，只输出跨模块之间真实需要的 FS 交付物交接边 dependencies。
约束：
1. source_task_id 和 target_task_id 必须分别属于不同模块，且不得形成依赖环。
2. predecessor_deliverable 必须逐字匹配前置任务的 deliverables，successor_input 必须逐字匹配后置任务的 task_inputs。
3. 若交付物与输入字面不同且未命中前置 task_outputs，必须填写 handoff_mapping 说明转换或聚合依据。
4. 每条依赖的 source_refs 必须逐字摘取 originals 对应文件中的唯一连续原文；不要重复输出模块内部已有的边。"""


def validate_skeleton(raw: dict, source: dict) -> dict:
    skeleton = parse(GraphSkeleton, raw)
    module_ids = [m["module_id"] for m in skeleton["modules"]]
    require(len(set(module_ids)) == len(module_ids), "骨架中存在重复 module_id")
    module_set = set(module_ids)

    wp_ids = [wp["work_package_id"] for wp in skeleton["work_packages"]]
    require(len(set(wp_ids)) == len(wp_ids), "骨架中存在重复 work_package_id")
    used_modules = set()
    for wp in skeleton["work_packages"]:
        require(wp["module_id"] in module_set, f"工作包 {wp['work_package_id']} 引用未知模块")
        used_modules.add(wp["module_id"])
    require(used_modules == module_set, "骨架中存在缺少工作包的模块")

    scope_ids = [sc["module_id"] for sc in skeleton["module_scopes"]]
    require(
        len(set(scope_ids)) == len(scope_ids) and set(scope_ids) == module_set,
        "骨架 module_scopes 必须与 modules 一一对应",
    )
    expected_reqs = set(source["requirements"])
    covered_reqs = set()
    for sc in skeleton["module_scopes"]:
        unknown_reqs = set(sc["requirement_ids"]) - expected_reqs
        require(not unknown_reqs, f"模块 {sc['module_id']} 引用未知需求 {sorted(unknown_reqs)}")
        covered_reqs.update(sc["requirement_ids"])
    missing_reqs = sorted(expected_reqs - covered_reqs)
    require(not missing_reqs, f"骨架未覆盖全部需求：{missing_reqs}")
    return skeleton


def generate_staged_graph(state: dict, model, *, progress, feedback: str = "") -> dict:
    """Execute skeleton -> per-module slice -> cross-module edges generation."""
    source = state["source"]
    raw_skeleton = model.request(
        state,
        "task_graph_generation",
        feedback=feedback,
        staged_mode="skeleton",
        staged_context={"stage": "skeleton"},
        progress=progress,
    )
    skeleton = validate_skeleton(raw_skeleton, source)

    modules_by_id = {m["module_id"]: m for m in skeleton["modules"]}
    packages_by_module: dict[str, list[dict]] = {m["module_id"]: [] for m in skeleton["modules"]}
    for wp in skeleton["work_packages"]:
        packages_by_module[wp["module_id"]].append(wp)

    all_tasks: list[dict] = []
    all_dependencies: list[dict] = []
    reserved_ids: list[str] = []
    task_module_map: dict[str, str] = {}

    for scope in skeleton["module_scopes"]:
        mid = scope["module_id"]
        target_reqs = {
            rid: source["requirements"][rid]
            for rid in scope["requirement_ids"]
            if rid in source["requirements"]
        }
        raw_slice = model.request(
            state,
            "task_graph_generation",
            feedback=feedback,
            staged_mode="module_slice",
            staged_context={
                "stage": "module_slice",
                "target_module": modules_by_id[mid],
                "module_scope": scope,
                "work_packages": packages_by_module[mid],
                "target_requirements": target_reqs,
                "reserved_task_ids": list(reserved_ids),
            },
            progress=progress,
        )
        parsed = parse(ModuleTaskSlice, raw_slice)
        require(parsed["module_id"] == mid, f"分模块生成返回的 module_id 与 {mid} 不一致")
        slice_ids = set()
        for task in parsed["tasks"]:
            tid = task["task_id"]
            require(tid not in task_module_map, f"分模块生成出现重复任务编号 {tid}")
            require(task["module_id"] == mid, f"任务 {tid} 的 module_id 必须为 {mid}")
            slice_ids.add(tid)
            reserved_ids.append(tid)
            task_module_map[tid] = mid
        for edge in parsed["dependencies"]:
            require(
                edge["source_task_id"] in slice_ids and edge["target_task_id"] in slice_ids,
                f"模块 {mid} 内部依赖只能连接本模块任务",
            )
        all_tasks.extend(parsed["tasks"])
        all_dependencies.extend(parsed["dependencies"])

    if len(skeleton["modules"]) > 1:
        summaries = [
            {
                "task_id": t["task_id"],
                "module_id": t["module_id"],
                "task_name": t["task_name"],
                "task_inputs": t["task_inputs"],
                "deliverables": t["deliverables"],
                "task_outputs": t["task_outputs"],
            }
            for t in all_tasks
        ]
        raw_cross = model.request(
            state,
            "task_graph_generation",
            feedback=feedback,
            staged_mode="cross_edges",
            staged_context={
                "stage": "cross_edges",
                "modules": skeleton["modules"],
                "module_tasks": summaries,
            },
            progress=progress,
        )
        cross = parse(CrossModuleEdges, raw_cross)
        existing = {
            (
                e["source_task_id"],
                e["target_task_id"],
                e["predecessor_deliverable"],
                e["successor_input"],
            )
            for e in all_dependencies
        }
        for edge in cross["dependencies"]:
            a, b = edge["source_task_id"], edge["target_task_id"]
            require(a in task_module_map and b in task_module_map, f"跨模块依赖引用未知任务 {a} → {b}")
            key = (a, b, edge["predecessor_deliverable"], edge["successor_input"])
            if key not in existing:
                existing.add(key)
                all_dependencies.append(edge)

    return {
        "modules": skeleton["modules"],
        "work_packages": skeleton["work_packages"],
        "tasks": all_tasks,
        "dependencies": all_dependencies,
    }
