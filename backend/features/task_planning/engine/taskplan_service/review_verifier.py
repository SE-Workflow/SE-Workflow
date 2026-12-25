"""Reconcile independent model feedback against the validated business graph."""

import re
from copy import deepcopy

from .graph_contract import Review, ReviewDecisionItem, ReviewItem, parse
from .graph_diagnostics import GraphIndex, REVISION_BLOCKERS, diagnose_graph, qa_evidence
from .design_input import require

CYCLE_REASON = "程序拓扑排序确认当前任务图无环（DAG 合法），已自动过滤模型误报的循环依赖"
DIRECT_REASON = "该直接依赖为 dag() 交付物逐字交接必需边，保留属合规设计，已自动降级为提醒"
INVARIANTS = [
    "拓扑排序严格无环，三角依赖和传递依赖合法，不是环。",
    "依赖两端分别通过交付物和输入字段核验。逐字引用的前置交付物必须保留直接边，非逐字交接仍需独立核对。",
    "需求与验收编号覆盖率 100%，设计绑定、逐字引文定位均已通过校验。",
    "角色与三点估算均合法。",
]
_ARROW = re.compile(
    r"(?<![A-Za-z0-9_-])([A-Za-z][A-Za-z0-9_-]*?)\s*(?:→|->)\s*([A-Za-z][A-Za-z0-9_-]*)"
)
_CYCLE = re.compile(
    r"^(?:循环依赖|依赖环路?|环路|dependency cycle|circular dependency)(?:[：:，。！\s]|$)"
    r"|(?:存在|形成|构成|出现|检测到)(?:了|一个)?(?:循环依赖|依赖环路?|环路)(?=[：:，。！；\s]|$)",
    re.I,
)


def _legacy_cycle(text):
    # Only dismiss a positive claim about the current graph. In particular, a missing
    # cycle check or a possible future cycle is not such a claim.
    claim = re.split(r"[。；\n]", text.strip(), maxsplit=1)[0]
    return _CYCLE.search(claim) and not re.search(
        r"未|无环|不(?:存在|形成|构成)|避免|防止|是否|可能|风险|假设|如果|检查缺失|缺少", claim
    )


def _task_diff(before, after):
    a, b = ({t["task_id"]: t for t in g["tasks"]} for g in (before, after))
    modified = []
    for tid in sorted(a.keys() & b.keys()):
        fields = sorted(k for k in a[tid] if a[tid][k] != b[tid][k])
        if fields:
            modified.append(
                dict(
                    task_id=tid,
                    fields=fields,
                    changes={
                        k: {"before": a[tid][k], "after": b[tid][k]}
                        for k in fields
                        if k
                        in (
                            "verification_method",
                            "acceptance_criteria",
                            "task_description",
                            "task_inputs",
                            "task_outputs",
                            "deliverables",
                            "task_name",
                        )
                    },
                )
            )

    # A renamed handoff changes an existing task pair. It does not add/remove precedence.
    def links(g):
        pairs = {}
        for e in g["dependencies"]:
            pair = (e["source_task_id"], e["target_task_id"])
            pairs.setdefault(pair, []).append(
                {
                    k: e.get(k)
                    for k in (
                        "predecessor_deliverable",
                        "successor_input",
                        "handoff_mapping",
                        "dependency_reason",
                        "dependency_type",
                    )
                }
            )
        # The DAG allows several distinct handoffs between the same two tasks.
        for handoffs in pairs.values():
            handoffs.sort(key=lambda h: (h["predecessor_deliverable"], h["successor_input"]))
        return pairs

    def edge(pair):
        return dict(source_task_id=pair[0], target_task_id=pair[1])

    old, new = links(before), links(after)
    return dict(
        added_tasks=sorted(b.keys() - a.keys()),
        removed_tasks=sorted(a.keys() - b.keys()),
        modified_tasks=modified,
        added_edges=[edge(k) for k in sorted(new.keys() - old.keys())],
        removed_edges=[edge(k) for k in sorted(old.keys() - new.keys())],
        modified_edges=[
            dict(**edge(k), before=old[k], after=new[k])
            for k in sorted(old.keys() & new.keys())
            if old[k] != new[k]
        ],
    )


def review_context(
    base, graph, source=None, *, stage_flow=None, diagnostics=None, allow_lifecycle_blockers=False
):
    if not diagnostics or (
        diagnostics["passed"]
        and (
            diagnostics.get("handoff_audit") is None
            or diagnostics["metrics"].get("independent_qa_effort_ratio") is None
            or (source and diagnostics["metrics"].get("acceptance_scenario_coverage") is None)
        )
    ):
        diagnostics = diagnose_graph(graph, stage_flow=stage_flow, source=source)
    require(
        diagnostics["passed"]
        or (
            allow_lifecycle_blockers
            and diagnostics["blockers"]
            and all(i["code"] in REVISION_BLOCKERS for i in diagnostics["blockers"])
        ),
        "任务图存在未通过的确定性诊断",
    )
    context = dict(review_mode="full", verified_invariants=INVARIANTS.copy())
    context["diagnostics"] = {k: diagnostics[k] for k in ("metrics", "warnings", "blockers")}
    if stage_flow and any(i["code"] == "LOW_QA_EFFORT_RATIO" for i in diagnostics["warnings"]):
        context["qa_evidence"] = qa_evidence(graph, stage_flow)
    context["handoff_audit"] = diagnostics["handoff_audit"]
    if (
        source
        and source.get("designs")
        and set(source["designs"]) <= {d for t in graph["tasks"] for d in t["design_ids"]}
    ):
        context["verified_invariants"][2] = "需求、设计、验收编号覆盖率 100%，逐字引文定位通过。"
    if base and base.get("graph") and base.get("review"):
        previous = base["review"]
        old = base.get("diagnostics")
        if (
            not old
            or old.get("handoff_audit") is None
            or old["metrics"].get("independent_qa_effort_ratio") is None
        ):
            old = diagnose_graph(
                base["graph"], stage_flow=base.get("stage_flow"), source=base.get("source")
            )
        before = {i["fingerprint"]: i for i in old["warnings"] + old["blockers"]}
        after = {i["fingerprint"] for i in diagnostics["warnings"] + diagnostics["blockers"]}
        context["diagnostic_changes"] = dict(
            recurring=sorted(before.keys() & after),
            resolved=[before[k] for k in sorted(before.keys() - after)],
            added=sorted(after - before.keys()),
        )
        context.update(
            review_mode="incremental",
            previous_revision=base["revision"],
            graph_diff=_task_diff(base["graph"], graph),
            previous_review=deepcopy(
                dict(
                    blockers=previous["blockers"],
                    warnings=previous["warnings"],
                    items=previous.get("items", []),
                    adjudication=previous.get("adjudication"),
                )
            ),
        )
    return context


def _reversal(item, context):
    if not context or context.get("review_mode") != "incremental":
        return ""
    text = item["message"] + " " + (item["fix_suggestion"] or "")
    undo = re.search(
        r"删除|移除|取消|回退|回滚|撤销|不应|改由|剔除|冗余|越界|remove|revert|delete", text, re.I
    )
    restore = re.search(r"补回|恢复|重新增加|重新添加|restore|reintroduce", text, re.I)
    diff = context["graph_diff"]
    changes = context.get("diagnostic_changes", {})
    if item["type"] == "missing_dependency" or restore:
        pairs = set(_pairs(item))
        for edge in diff["removed_edges"]:
            a, b = edge["source_task_id"], edge["target_task_id"]
            if (a, b) not in pairs:
                continue
            for finding in changes.get("resolved", []):
                if finding["code"] == "REDUNDANT_TRANSITIVE_EDGE" and finding["nodes"] == sorted(
                    [a, b]
                ):
                    return f" 反向修改：上轮已移除冗余边 {a} → {b}（{finding['fingerprint']}），请核对替代路径。"
    if not undo and not restore:
        return ""
    prior = context["previous_review"]
    old = [*prior["blockers"], *(prior.get("warnings") or [])]
    old.extend(
        " ".join([*i["nodes"], i["message"], i.get("fix_suggestion") or ""])
        for i in prior.get("items") or []
    )
    edges = diff["added_edges"] if undo else diff["removed_edges"]
    tasks = diff["added_tasks"] if undo else diff["removed_tasks"]
    targets = [(e["source_task_id"], e["target_task_id"]) for e in edges]
    targets += [(t["task_id"],) for t in diff["modified_tasks"]] + [(t,) for t in tasks]
    # A suggestion may mention several neighbouring tasks as context. Prefer the
    # explicit subject(s) over incidental names when identifying a reversal.
    subjects = set(item["nodes"]) or set(re.findall(r"[A-Za-z][A-Za-z0-9_-]*", text))
    for ids in targets:
        if subjects.issuperset(ids) and any(all(k in p for k in ids) for p in old):
            return (
                " 疑似反向修改上轮审查涉及且本轮已变更的 " + " → ".join(ids) + "，请核对规格依据。"
            )
    return ""


def _pairs(item):
    nodes = item["nodes"]
    explicit = _ARROW.findall(item["message"])
    if explicit and set(nodes) <= {k for pair in explicit for k in pair}:
        return explicit
    return list(dict.fromkeys([*explicit, *[(k, nodes[-1]) for k in nodes[:-1]]]))


def revision_items(review, graph):
    """Keep ambiguous dependency claims for humans even when they cannot be disproved."""
    tasks = {t["task_id"] for t in graph["tasks"]}
    for item in review["items"]:
        if item["severity"] != "blocker" or item["verification_status"] != "confirmed":
            continue
        if item["type"] in {"logic_gap", "responsibility_overlap"}:
            yield item
        elif item["type"] == "missing_dependency":
            pairs = _pairs(item)
            if pairs and all(a != b and a in tasks and b in tasks for a, b in pairs):
                yield item


def _check(item, index):
    kind = item["type"]
    if kind == "cycle":
        return "dismissed", CYCLE_REASON
    if kind == "responsibility_overlap":
        nodes = set(item["nodes"])
        missing = sorted(nodes - index.tasks.keys())
        if missing:
            return (
                "unverified",
                f"职责重叠引用了不存在的任务 {', '.join(missing)}，请核查任务编号。",
            )
        if len(nodes) < 2:
            return "unverified", "职责重叠需至少两个不同的任务，请核查涉及的任务编号。"
        return "confirmed", "涉及的任务均存在，保留独立审查对职责重叠的严重性判定。"
    if kind in {"redundancy", "optimization"}:
        ids = set(item["nodes"]) | {k for pair in _ARROW.findall(item["message"]) for k in pair}
        for src in sorted(ids & index.succ.keys()):
            for dst in index.succ[src]:
                if dst in ids and (src, dst) in index.required:
                    return "downgraded", DIRECT_REASON
                if dst in ids and (src, dst) in index.explained:
                    return (
                        "downgraded",
                        f"{src} → {dst} 有具体输出或显式映射支持，不能仅凭传递可达判为冗余。",
                    )
        for src, dst in _pairs(item):
            if src in index.tasks and dst in index.succ[src]:
                path = index.redundant_path(src, dst)
                if path:
                    witness = " → ".join(path)
                    return (
                        "downgraded",
                        f"存在 {len(path) - 1} 跳产物传递路径 {witness}，冗余边仅作提醒。",
                    )
        return "downgraded", "冗余或优化建议仅作为提醒，不阻塞排期。"
    if kind == "missing_dependency":
        paths = []
        for src, dst in _pairs(item):
            path = index.path(src, dst)
            if not path:
                return "confirmed", f"无法确认 {src} → {dst} 可达，保留原审查意见。"
            paths.append(" → ".join(path))
        if paths:
            return "downgraded", "、".join(paths) + " 已直接或传递可达，无需强行补直接边。"
        return "confirmed", "未明确前置和目标任务，无法证伪，保留原审查意见。"
    return "confirmed", "逻辑或验收缺口需结合规格实证核对，保留原审查意见。"


def verify_graph_review(review, graph, *, previous_context=None):
    index = GraphIndex(graph)
    index.validate()
    result = parse(Review, review)
    items = result["items"]
    require(len({i["item_id"] for i in items}) == len(items), "审查项编号重复")
    result.update(
        review_mode=(previous_context or {}).get("review_mode", "full"),
        items=[],
        filtered_items=[],
        adjudication=None,
        blockers=[],
    )
    if not items:
        for n, text in enumerate(review["blockers"], 1):
            if _legacy_cycle(text):
                result["filtered_items"].append(
                    parse(
                        ReviewItem,
                        dict(
                            item_id=f"Cycle{n}",
                            type="cycle",
                            severity="blocker",
                            message=text,
                            verification_status="dismissed",
                            verification_reason=CYCLE_REASON,
                        ),
                    )
                )
            else:
                result["blockers"].append(text)
    for item in items:
        status, reason = _check(item, index)
        if item["type"] != "cycle":
            reason += _reversal(item, previous_context)
            if item["type"] in {"redundancy", "optimization"} and previous_context:
                changes = previous_context.get("diagnostic_changes", {})
                for finding in previous_context.get("diagnostics", {}).get("warnings", []):
                    if (
                        finding["type"] == "redundancy"
                        and finding["nodes"] == sorted(set(item["nodes"]))
                        and finding["fingerprint"] in changes.get("recurring", [])
                    ):
                        reason += f" 已记录同一结构提醒 {finding['fingerprint']}，无需重复修订。"
                        break
        item.update(verification_status=status, verification_reason=reason[:5000])
        if status == "downgraded":
            item["severity"] = "warning"
        if status in ("downgraded", "dismissed"):
            result["filtered_items"].append(item.copy())
        if status != "dismissed":
            result["items"].append(item)
            result[item["severity"] + "s"].append(item["message"])
    result["warnings"] = list(dict.fromkeys(result["warnings"]))
    result["passed"] = not result["blockers"]
    return result


def pending_items(review):
    if review.get("items"):
        return [i for i in review["items"] if i["severity"] == "blocker"]
    return [
        parse(ReviewItem, dict(item_id=f"B{n}", type="logic_gap", severity="blocker", message=text))
        for n, text in enumerate(review["blockers"], 1)
    ]


def check_decisions(review, decisions):
    require(isinstance(decisions, list) and decisions, "请逐项填写裁决")
    ids = [parse(ReviewDecisionItem, d)["item_id"] for d in decisions]
    expected = [i["item_id"] for i in pending_items(review)]
    require(
        len(set(ids)) == len(ids) and sorted(ids) == sorted(expected),
        "请对全部未决阻塞项各裁决一次",
    )


def adjudicated_review(review, decision):
    check_decisions(review, decision["decisions"])
    result = parse(Review, review)
    decisions = {d["item_id"]: d for d in decision["decisions"]}
    kept = [i for i in result["items"] if i["severity"] == "warning"]
    for item in pending_items(result):
        d = decisions[item["item_id"]]
        status = {
            "downgrade_to_warning": "downgraded",
            "dismiss": "dismissed",
            "accept_risk": "waived",
        }[d["disposition"]]
        item.update(verification_status=status, verification_reason=d["rationale"])
        if status == "dismissed":
            result["filtered_items"].append(item)
        else:
            item["severity"] = "warning"
            kept.append(item)
            result["warnings"].append(f"[人工裁决] [{item['item_id']}] {item['message']}"[:5000])
    result.update(items=kept, adjudication=decision, passed=True, blockers=[])
    return result
