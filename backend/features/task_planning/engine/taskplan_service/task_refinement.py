"""Apply a model-produced local replacement only if it preserves the original boundaries."""

from typing import Annotated

from pydantic import Field

from .graph_contract import (
    Contract,
    Edge,
    Key,
    Task,
    Text,
    allowed_designs,
    structure,
    parse,
    repair_reference_line_detail,
    reference_position,
    EdgeRefRepairBatch,
)
from .design_input import require


class Split(Contract):
    original_task_id: Key
    reason: Text
    tasks: Annotated[list[Task], Field(min_length=2, max_length=500)]


class Refinement(Contract):
    splits: Annotated[list[Split], Field(min_length=1, max_length=250)]
    dependencies: Annotated[list[Edge], Field(max_length=5000)]


def touches(edge, ids):
    return edge["source_task_id"] in ids or edge["target_task_id"] in ids


def local_context(graph, report, reserved):
    targets = {x["task_id"]: x["message"] for x in report["findings"] if x["eligible"]}
    return dict(
        targets=targets,
        limits=report["limits"],
        reserved_ids=sorted(reserved),
        tasks=[t for t in graph["tasks"] if t["task_id"] in targets],
        dependencies=[e for e in graph["dependencies"] if touches(e, targets)],
    )


def _handoffs(edges, origins):
    """Collapse child endpoints. Internal edges disappear, external contracts must match."""
    result = set()
    for edge in edges:
        a, b = edge["source_task_id"], edge["target_task_id"]
        a, b = origins.get(a, a), origins.get(b, b)
        if a != b:
            result.add((a, b, edge["predecessor_deliverable"], edge["successor_input"]))
    return result


def merge(graph, context, raw):
    patch = parse(Refinement, raw)
    targets = context["targets"]
    groups = {x["original_task_id"]: x for x in patch["splits"]}
    require(
        len(groups) == len(patch["splits"]) and groups.keys() == targets.keys(),
        "拆分必须逐一对应本轮超限任务，不得遗漏、重复或修改其他任务",
    )
    origins, tasks, changes = {}, [], []
    reserved = set(context["reserved_ids"])
    for old in graph["tasks"]:
        tid = old["task_id"]
        if tid not in groups:
            tasks.append(old)
            continue
        split = groups[tid]
        children = split["tasks"]
        for child in children:
            cid = child["task_id"]
            require(cid not in reserved and cid not in origins, f"{tid} 子任务编号冲突 {cid}")
            origins[cid] = tid
            for key in ("module_id", "work_package_id", "parent_task_id"):
                require(child[key] == old[key], f"{cid} 不得改变原任务 {tid} 的 {key}")
        for field in ("requirement_ids", "design_ids", "acceptance_ids"):
            combined = {v for t in children for v in t[field]}
            require(combined == set(old[field]), f"{tid} 拆分后 {field} 覆盖发生变化")
        if len(old["acceptance_ids"]) > 1:
            require(
                any(len(c["acceptance_ids"]) < len(old["acceptance_ids"]) for c in children),
                f"{tid} 不得向全部子任务照搬所有验收编号",
            )
        for field in ("task_inputs", "deliverables"):
            combined = {v for t in children for v in t[field]}
            require(set(old[field]) <= combined, f"{tid} 拆分丢失原 {field}")
        exclusive = {r for r in old["resource_requirements"] if r.startswith("exclusive:")}
        assigned = {r for t in children for r in t["resource_requirements"]}
        require(exclusive <= assigned, f"{tid} 拆分丢失独占资源 {sorted(exclusive - assigned)}")
        tasks.extend(children)
        changes.append(
            dict(
                original_task_id=tid,
                child_ids=[t["task_id"] for t in children],
                reason=split["reason"],
                before_days=old["estimated_effort_person_days"],
                after_days=round(sum(t["estimated_effort_person_days"] for t in children), 8),
            )
        )
    edges = patch["dependencies"]
    require(all(touches(e, origins) for e in edges), "拆分不得改写无关依赖")
    require(
        _handoffs(edges, origins) == _handoffs(context["dependencies"], {}),
        "拆分前后跨任务交接不一致，请保留前置交付物及后续输入",
    )
    retained = [e for e in graph["dependencies"] if not touches(e, targets)]
    return structure(dict(graph, tasks=tasks, dependencies=retained + edges)), changes


class LocalSplit(Split):
    """Only the parent owns its internal edges. External handoffs stay on the server."""

    internal_dependencies: Annotated[list[Edge], Field(max_length=5000)]


class Batch(Contract):
    splits: Annotated[list[LocalSplit], Field(min_length=1, max_length=2)]


def inherit(parent, split, edges):
    """Reattach an existing contract. Never guess between parallel owners."""
    children = split["tasks"]
    ids = {c["task_id"] for c in children}
    require(
        all({e["source_task_id"], e["target_task_id"]} <= ids for e in edges),
        f"{parent['task_id']} 内部依赖不能指向外部任务",
    )
    restored = []
    for key, endpoint in (("task_inputs", "target_task_id"), ("deliverables", "source_task_id")):
        terminals = ids - {e[endpoint] for e in edges}
        for item in parent[key]:
            if any(item in c[key] for c in children):
                continue
            owners = [c for c in children if key == "deliverables" and item in c["task_outputs"]]
            if not owners:
                owners = [c for c in children if c["task_id"] in terminals]
            require(
                len(owners) == 1,
                f"{parent['task_id']} {key} 的归属不明确，请指定负责「{item}」的子任务",
            )
            owners[0][key].append(item)
            restored.append(dict(task_id=owners[0]["task_id"], field=key, item=item))
    return restored


def local_patch(graph, context, raw):
    """Apply one independent split against the latest in-round graph."""
    split = raw
    tid = split["original_task_id"]
    require(list(context["targets"]) == [tid], "拆分目标不匹配")
    internal = split.pop("internal_dependencies")
    restored = inherit(context["tasks"][0], split, internal)
    external = []
    for edge in context["dependencies"]:
        src = edge["source_task_id"] == tid
        field = "deliverables" if src else "task_inputs"
        endpoint = "source_task_id" if src else "target_task_id"
        item = edge["predecessor_deliverable" if src else "successor_input"]
        owners = [c["task_id"] for c in split["tasks"] if item in c[field]]
        require(
            owners and (not src or len(owners) == 1), f"{tid} 外部交付物「{item}」须有唯一提供方"
        )
        external.extend({**edge, endpoint: cid} for cid in owners)
    result, changes = merge(graph, context, dict(splits=[split], dependencies=internal + external))
    changes[0].update(inherited=restored, reconnected=len(external))
    return result, changes


def repair_refs(owner, refs, source):
    labels = {
        "L1_unique_quote": "L1 全文唯一引文",
        "L1_normalized_quote": "L1 规范化唯一引文",
        "L1_full_heading_path": "L1 完整标题路径",
        "L2_heading_prefix": "L2 标题路径前缀或有序子路径",
        "L2_section_unique": "L2 章节唯一引文",
    }
    fixes = []
    for ref in refs:
        line, method = repair_reference_line_detail(ref, source)
        if line:
            fixes.append(f"{owner} 按 {labels[method]}定位 {ref['source_file']} 第 {line} 行")
    return fixes


def restore_bindings(tasks, source):
    """Restore only bindings supported by an unambiguous source index."""
    owners = {}
    for rid, req in source["requirements"].items():
        for case in req["acceptance"]:
            owners.setdefault(case, set()).add(rid)
    fixes = []
    links = source["design_links"]
    for task in tasks:
        tid = task["task_id"]
        for case in task["acceptance_ids"]:
            matches = owners.get(case, set())
            if len(matches) == 1 and matches.isdisjoint(task["requirement_ids"]):
                rid = next(iter(matches))
                task["requirement_ids"].append(rid)
                fixes.append(f"{tid} 按 {case} 补齐需求 {rid}")
        if links:
            allowed = allowed_designs(source, task["requirement_ids"])
            designs = task["design_ids"]
            unrelated = set(designs) - allowed
            if unrelated:
                designs[:] = [d for d in designs if d in allowed]
                fixes.append(f"{tid} 移除无关设计 {sorted(unrelated)}")
            for rid in task["requirement_ids"]:
                candidates = links.get(rid, [])
                if len(candidates) == 1 and candidates[0] not in designs:
                    designs.append(candidates[0])
                    fixes.append(f"{tid} 按 {rid} 补齐唯一设计 {candidates[0]}")
        fixes.extend(repair_refs(tid, task["source_refs"], source))
    return fixes


def repair_exact(graph, source, *, references_only=False):
    """Do not infer control flow from prose. Only use exact, unique data transfers."""
    draft = structure(graph)
    if references_only:
        fixes = []
        for task in draft["tasks"]:
            fixes.extend(repair_refs(task["task_id"], task["source_refs"], source))
    else:
        fixes = restore_bindings(draft["tasks"], source)
    for edge in draft["dependencies"]:
        owner = f"{edge['source_task_id']} → {edge['target_task_id']}"
        fixes.extend(repair_refs(owner, edge["source_refs"], source))
    if references_only:
        return draft, fixes
    producers = {}
    for task in draft["tasks"]:
        for value in set(task["deliverables"]):
            producers.setdefault(value, []).append(task)
    received = {
        (e["source_task_id"], e["target_task_id"], e["successor_input"])
        for e in draft["dependencies"]
    }
    for task in draft["tasks"]:
        b = task["task_id"]
        for item in task["task_inputs"]:
            matches = producers.get(item, [])
            if len(matches) != 1:
                continue
            producer = matches[0]
            a = producer["task_id"]
            if a == b or (a, b, item) in received:
                continue
            received.add((a, b, item))
            draft["dependencies"].append(
                dict(
                    source_task_id=a,
                    target_task_id=b,
                    dependency_type="FS",
                    predecessor_deliverable=item,
                    successor_input=item,
                    dependency_reason=f"{b} 的输入与 {a} 的交付物逐字匹配：{item}"[:5000],
                    source_refs=[producer["source_refs"][0].copy(), task["source_refs"][0].copy()],
                )
            )
            fixes.append(f"{a} → {b} 补齐交接「{item}」")
    # An empty design list after pruning needs trace review before final structure validation.
    return draft, fixes


def edge_ref_batches(graph, errors):
    tasks = {
        t["task_id"]: dict(
            task_name=t["task_name"][:160], task_description=t["task_description"][:400]
        )
        for t in graph["tasks"]
    }
    pending = {}
    for error in errors:
        index = error["edge_index"]
        edge = graph["dependencies"][index]
        if index not in pending:
            a, b = edge["source_task_id"], edge["target_task_id"]
            pending[index] = dict(
                edge_index=index,
                source_task_id=a,
                target_task_id=b,
                predecessor_deliverable=edge["predecessor_deliverable"],
                successor_input=edge["successor_input"],
                dependency_reason=edge["dependency_reason"],
                predecessor=tasks[a],
                successor=tasks[b],
                source_refs=[],
                errors=[],
            )
        pending[index]["source_refs"].append(edge["source_refs"][error["ref_index"]].copy())
        pending[index]["errors"].append(error)
    batch = []
    size = 0
    for row in pending.values():
        cost = len(str(row))
        if batch and (len(batch) == 100 or size + cost > 48000):
            yield batch
            batch, size = [], 0
        batch.append(row)
        size += cost
    if batch:
        yield batch


def apply_edge_refs(graph, batch, raw, source):
    """Validate the whole response before writing even one reference."""
    patches = parse(EdgeRefRepairBatch, raw)["edges"]
    expected = {row["edge_index"]: row for row in batch}
    require(len(patches) == len(expected), "L3 依赖边补丁数量不匹配")
    updates, fixes = [], []
    for patch in patches:
        index = patch["edge_index"]
        row = expected.pop(index, None)
        require(row is not None, f"L3 重复或多余依赖边 {index}")
        edge = graph["dependencies"][index]
        for key in ("source_task_id", "target_task_id"):
            require(edge[key] == patch[key], f"L3 依赖边 {index} 的 {key} 不匹配")
        owner = f"{edge['source_task_id']} → {edge['target_task_id']}"
        refs = edge["source_refs"].copy()
        require(len(patch["source_refs"]) == len(row["errors"]), f"{owner} L3 引文数量不匹配")
        fixes.extend(repair_refs(owner, patch["source_refs"], source))
        for error, ref in zip(row["errors"], patch["source_refs"]):
            i = error["ref_index"]
            require(
                ref["source_file"] == refs[i]["source_file"]
                and (
                    not error["candidates"]
                    or any(
                        ref["quote"] in c["excerpt"] and abs(c["line"] - ref["line"]) <= 2
                        for c in error["candidates"]
                    )
                ),
                f"{owner} L3 引文超出候选原文范围或无法唯一定位",
            )
            reference_position(ref, source, owner)
            refs[i] = ref
        updates.append((edge, refs))
        fixes.append(f"{owner} 按 L3 批量定向修复引文")
    for edge, refs in updates:
        edge["source_refs"] = refs
    return fixes
