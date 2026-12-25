"""Deterministic diagnostics over business dependencies only, never template edges."""

import re
from collections import defaultdict, deque
from graphlib import CycleError, TopologicalSorter
from math import fsum

from .design_input import digest, requires_release
from .stage_flow import CLOSING, map_task_stages

QA = CLOSING | {"test_plan_design"}
MERGES = CLOSING | {"system_integration", "deployment_release"}
GATES = {"deployment_release", "project_acceptance"}
REVISION_BLOCKERS = {
    "MISSING_RELEASE_GATE",
    "MISSING_QA_CLOSURE",
    "INCOMPLETE_RELEASE_COVERAGE",
    "PREMATURE_RELEASE",
}
_EMBEDDED_TEST = re.compile(
    r"单元测试|自动化?测试|测试报告|\b(?:unit|automated)[ -]tests?\b|\btest reports?\b", re.I
)
_NO_TEST = re.compile(r"(?:无[需须]?|不含|[不未](?:提供|执行)|缺少|\bno)\s*$", re.I)
_INTEGRATION = re.compile(r"集成|端到端|联调|全链路|integration|end.to.end|e2e", re.I)
_REGRESSION = re.compile(r"回归|整体验收|项目验收|终验|regression|final acceptance", re.I)
_PLACEHOLDER = re.compile(r"(?:待定|待补充|待确认|无|暂无|TBD|TODO|N/A|none|[-—]+)[。.]?", re.I)


class GraphIndex:
    """Shared DAG, reachability and handoff checks. Preserve scheduler input order."""

    def __init__(self, graph, *, canonical=False):
        self.tasks = {t["task_id"]: t for t in graph["tasks"]}
        self.pred = {k: [] for k in self.tasks}
        self.errors = []
        seen = {}
        edges = graph.get("dependencies", [])
        for edge in edges:
            a, b = edge["source_task_id"], edge["target_task_id"]
            if a not in self.tasks or b not in self.tasks:
                self.errors.append(
                    ("BROKEN_REFERENCE", "reference", [a, b], f"悬空依赖 {a} → {b}", ["edge", a, b])
                )
                continue
            if a == b:
                self.errors.append(("GRAPH_CYCLE", "cycle", [a], f"自依赖 {a} → {b}", ["self", a]))
                continue
            key = a, b, edge.get("predecessor_deliverable"), edge.get("successor_input")
            if key in seen:
                self.errors.append(
                    ("INVALID_HANDOFF", "handoff", [a, b], f"重复边 {a} → {b}", ["duplicate", *key])
                )
            seen[key] = edge.get("handoff_mapping")
            if a not in self.pred[b]:
                self.pred[b].append(a)
        self.succ = {k: [] for k in self.tasks}
        for b in sorted(self.pred):
            for a in self.pred[b]:
                self.succ[a].append(b)
        # Canonical order for cycle evidence, original order for historical schedules.
        pred = {k: sorted(self.pred[k]) for k in sorted(self.pred)} if canonical else self.pred
        try:
            self.order = list(TopologicalSorter(pred).static_order())
        except CycleError as exc:
            cycle = exc.args[1]
            self.errors.append(
                ("GRAPH_CYCLE", "cycle", cycle, "依赖环 " + " → ".join(cycle), ["edge", cycle])
            )
            self.order = []
        self._check_handoffs(seen)

    def _check_handoffs(self, seen):
        self.required = defaultdict(set)
        self.explained = defaultdict(set)
        self.unexplained = defaultdict(set)
        self.direct_count = 0
        self.handoff_audit = dict(output_match=[], explicit_mapping=[], unexplained=[])
        producers = defaultdict(list)
        for tid, task in self.tasks.items():
            for output in task.get("deliverables", []):
                producers[output].append(tid)
        for b, task in self.tasks.items():
            for item in task.get("task_inputs", []):
                for a in producers[item]:
                    if a != b:
                        self.required[a, b].add(item)
        for key in sorted(seen, key=lambda x: tuple(v or "" for v in x)):
            a, b, output, item = key
            pred_deliverables = self.tasks[a].get("deliverables", [])
            succ_inputs = self.tasks[b].get("task_inputs", [])
            missing_output = output not in pred_deliverables
            missing_input = item not in succ_inputs
            if missing_output or missing_input:
                reasons = []
                if missing_output:
                    in_outputs = output in self.tasks[a].get("task_outputs", [])
                    hint = "（仅出现在 task_outputs，须改用 deliverables 逐字元素）" if in_outputs else ""
                    avail = "、".join(pred_deliverables[:6]) or "无"
                    reasons.append(
                        f"predecessor_deliverable「{output}」不在 {a}.deliverables 中{hint}（可选：{avail}）"
                    )
                if missing_input:
                    avail_in = "、".join(succ_inputs[:6]) or "无"
                    reasons.append(
                        f"successor_input「{item}」不在 {b}.task_inputs 中（可选：{avail_in}）"
                    )
                self.errors.append(
                    (
                        "INVALID_HANDOFF",
                        "handoff",
                        [a, b],
                        f"{a} → {b} 方向或交接错误，交付物 {output} 与输入 {item} 须分别逐字存在："
                        + "；".join(reasons),
                        ["mismatch", a, b, output, item],
                    )
                )
                continue
            if output == item:
                self.direct_count += 1
                self.explained[a, b].add((output, item))
                continue
            mapping = seen[key]
            if item in self.tasks[a].get("task_outputs", []):
                level = "output_match"
            elif mapping and len(mapping.strip()) >= 4:
                level = "explicit_mapping"
            else:
                level = "unexplained"
            transfers = self.unexplained if level == "unexplained" else self.explained
            transfers[a, b].add((output, item))
            self.handoff_audit[level].append(
                dict(
                    source_task_id=a,
                    target_task_id=b,
                    predecessor_deliverable=output,
                    successor_input=item,
                    handoff_mapping=mapping,
                )
            )
        received = {(a, b, item) for a, b, _, item in seen}
        for (a, b), items in self.required.items():
            for item in sorted(items):
                if (a, b, item) not in received:
                    self.errors.append(
                        (
                            "INVALID_HANDOFF",
                            "handoff",
                            [a, b],
                            f"{b} 缺少前置交付物 {a} → {b} · {item}",
                            ["missing", a, b, item],
                        )
                    )

    def format_errors(self, limit=20):
        if not self.errors:
            return ""
        if len(self.errors) == 1:
            return self.errors[0][3]
        shown = self.errors[:limit]
        lines = [f"{idx}. {err[3]}" for idx, err in enumerate(shown, 1)]
        rest = len(self.errors) - len(shown)
        suffix = f"\n…另有 {rest} 项错误" if rest > 0 else ""
        return f"共 {len(self.errors)} 项依赖与交接错误：\n" + "\n".join(lines) + suffix

    def validate(self):
        if self.errors:
            raise ValueError(self.format_errors())
        return self.order, self.pred

    def path(self, src, dst, *, indirect=False):
        """Shortest directed witness, with stable lexicographic tie breaking."""
        targets = {dst} if isinstance(dst, str) else dst
        if src not in self.succ or not targets:
            return []
        queue = deque([src])
        parent = {src: None}
        while queue:
            node = queue.popleft()
            for child in self.succ[node]:
                if child in parent or (indirect and node == src and child in targets):
                    continue
                parent[child] = node
                if child in targets:
                    route = [child]
                    while route[-1] != src:
                        route.append(parent[route[-1]])
                    return route[::-1]
                queue.append(child)
        return []

    def _shortest_alternatives(self, src, dst):
        """Enumerate only the shortest layer, without expanding paths beyond three hops."""
        last = set(self.pred[dst]) - {src}
        middle = last.intersection(self.succ[src])
        if middle:
            for via in sorted(middle):
                yield [src, via, dst]
            return
        for first in self.succ[src]:
            if first != dst:
                for second in self.succ[first]:
                    if second in last:
                        yield [src, first, second, dst]

    def redundant_path(self, src, dst):
        # Removing a precedence pair removes every parallel handoff. Preserve the pair
        # if even one direct, concrete-output or declared transfer depends on it.
        pair = src, dst
        if pair in self.required or pair in self.explained or pair not in self.unexplained:
            return []
        if len(self.pred[dst]) < 2:
            return []
        for path in self._shortest_alternatives(src, dst):
            # Every leg must have an L1/L2/L3 transfer. The same route must consume
            # the original deliverable and actually supply each required target input.
            legs = [self.explained.get(edge) for edge in zip(path, path[1:])]
            if not all(legs):
                continue
            sent = {output for output, _ in legs[0]}
            received = {item for _, item in legs[-1]}
            if all(output in sent and item in received for output, item in self.unexplained[pair]):
                return path
        return []


def _references(graph, tasks):
    modules = {m["module_id"] for m in graph.get("modules", [])}
    packages = {w["work_package_id"]: w["module_id"] for w in graph.get("work_packages", [])}
    for tid, task in tasks.items():
        parent = task.get("parent_task_id")
        if parent and parent not in tasks:
            yield [tid, parent], f"{tid} 未知父任务 {parent}", ["parent", tid, parent]
        module, package = task.get("module_id"), task.get("work_package_id")
        if module is not None and module not in modules:
            yield [tid], f"{tid} 未知模块 module_id {module}", ["module", module]
        if package is not None and packages.get(package) != module:
            yield (
                [tid],
                f"{tid} 未知工作包或模块不一致 work_package_id {package}",
                ["package", package, module],
            )
    for package, module in packages.items():
        if module not in modules:
            yield [], f"工作包 {package} 引用未知模块 {module}", ["package_module", package, module]


def _micro_chains(index, micro):
    # One longest witness per terminal micro task, avoiding exponential path enumeration.
    chains = {}
    for tid in index.order:
        if tid in micro:
            prefix = min(
                (chains[p] for p in index.pred[tid] if p in micro),
                key=lambda path: (-len(path), path),
                default=[],
            )
            chains[tid] = prefix + [tid]
    for tid, path in chains.items():
        if len(path) >= 3 and micro.isdisjoint(index.succ[tid]):
            yield path


def _test_kinds(task, stage):
    """Classify independent responsibilities, not incidental tests in a developer's method."""
    kinds = set()
    title = " ".join(task.get(k, "") for k in ("task_name", "task_phase", "task_type"))
    if stage == "system_integration" or (stage in CLOSING and _INTEGRATION.search(title)):
        kinds.add("integration")
    if stage in {"regression_testing", "project_acceptance"} or (
        stage in CLOSING and _REGRESSION.search(title)
    ):
        kinds.add("regression")
    return kinds


def _has_method(task):
    method = (task.get("verification_method") or "").strip()
    return bool(method and not _PLACEHOLDER.fullmatch(method))


def _scenario_coverage(tasks, source):
    expected = {
        case
        for req in (source or {}).get("requirements", {}).values()
        for case in req.get("acceptance", {})
    }
    if not expected:
        return None
    bound = {case for t in tasks if _has_method(t) for case in t.get("acceptance_ids", [])}
    return len(bound & expected) / len(expected)


def _embedded_tests(task):
    for text in [*task.get("deliverables", []), task.get("verification_method") or ""]:
        for match in _EMBEDDED_TEST.finditer(text):
            if not _NO_TEST.search(text, 0, match.start()):
                return True
    return False


def _testing_metrics(tasks, stages, source, qa_days, total, qa_ratio):
    development = [
        t for tid, t in tasks.items() if stages.get(tid) in {"feature_development", "defect_fixing"}
    ]
    embedded = sum(_embedded_tests(t) for t in development)
    kinds = {kind for tid, t in tasks.items() for kind in _test_kinds(t, stages.get(tid))}
    dev_ratio = embedded / len(development) if development else None
    metrics = dict(
        independent_qa_effort_person_days=qa_days,
        independent_qa_effort_ratio=qa_ratio,
        dev_tasks_with_test_deliverable_ratio=dev_ratio,
        acceptance_scenario_coverage=_scenario_coverage(tasks.values(), source),
        has_integration_testing="integration" in kinds,
        has_regression_testing="regression" in kinds,
    )
    dev_text = (
        f"{dev_ratio:.2%}（{embedded}/{len(development)}）"
        if development
        else "不适用（无开发任务）"
    )
    evidence = (
        f"独立测试验收阶段占比 {qa_ratio:.2%}（{qa_days:g}/{total:g} 人日），低于 12%。"
        f"开发任务内嵌测试报告占比 {dev_text}。"
        f"跨模块集成或端到端测试：{'有' if metrics['has_integration_testing'] else '无'}，"
        f"回归或整体验收测试：{'有' if metrics['has_regression_testing'] else '无'}。"
    )
    return metrics, evidence


def qa_evidence(graph, stage_flow):
    """Show which acceptance scenarios have a separately assigned integration or test task."""
    stages = {
        tid: stage["stage_key"] for stage in stage_flow["stages"] for tid in stage["task_ids"]
    }

    cases = {case for t in graph["tasks"] for case in t["acceptance_ids"]}
    coverage = {
        t["task_id"]: sorted(t["acceptance_ids"])
        for t in graph["tasks"]
        if _test_kinds(t, stages[t["task_id"]]) and _has_method(t) and t["acceptance_criteria"]
    }
    covered = {case for ids in coverage.values() for case in ids}
    return dict(tasks=coverage, covered=sorted(covered), uncovered=sorted(cases - covered))


def _release_checks(index, stages, add):
    gates = {k for k, stage in stages.items() if stage == "deployment_release"}
    closure = {k for k, stage in stages.items() if stage in CLOSING}
    delivery = {
        k
        for k, stage in stages.items()
        if stage in {"feature_development", "system_integration", "defect_fixing"}
    }
    if not gates:
        add(
            "MISSING_RELEASE_GATE",
            "lifecycle_order",
            sorted(delivery),
            "交付范围要求发布，缺少最终部署发布门禁。",
            "deployment_release",
            hard=True,
        )
    if not closure:
        add(
            "MISSING_QA_CLOSURE",
            "qa_coverage",
            sorted(delivery),
            "发布前缺少独立测试、质量评审或整体验收收口任务。",
            "qa_closure",
            hard=True,
        )
    if not gates:
        return
    # Propagate actual predecessors only. Template stage order cannot prove coverage.
    covered = set(gates)
    for tid in reversed(index.order):
        if tid in covered:
            covered.update(index.pred[tid])
    missing = sorted((delivery | closure) - covered)
    if missing:
        add(
            "INCOMPLETE_RELEASE_COVERAGE",
            "lifecycle_order",
            sorted(gates) + missing,
            f"任务 {', '.join(missing)} 无业务依赖路径通向发布门禁 {', '.join(sorted(gates))}。",
            [sorted(gates), missing],
            hard=True,
        )


def diagnose_graph(
    graph, *, stage_flow=None, schedule=None, source=None, _legacy_metrics=False
) -> dict:
    """Use actual dependency paths, never incidental task order or a resource schedule."""
    index = GraphIndex(graph, canonical=True)
    tasks = index.tasks
    findings = {}

    def add(code, kind, nodes, evidence, feature, *, hard=False):
        ids = nodes if code == "HANDOFF_UNEXPLAINED" else sorted(set(nodes))
        fingerprint = digest([code, ids, feature])[:24]
        findings[fingerprint] = dict(
            code=code,
            type=kind,
            severity="blocker" if hard else "warning",
            nodes=ids,
            evidence=evidence[:5000],
            fingerprint=fingerprint,
        )

    for error in index.errors:
        add(*error, hard=True)
    audit = index.handoff_audit
    for edge in audit["unexplained"]:
        a, b = edge["source_task_id"], edge["target_task_id"]
        output, item = edge["predecessor_deliverable"], edge["successor_input"]
        add(
            "HANDOFF_UNEXPLAINED",
            "handoff",
            [a, b],
            f"{a} → {b} 交接依据待核查：{output[:2400]} -> {item[:2400]}",
            [a, b, output, item],
        )
    for error in _references(graph, tasks):
        add("BROKEN_REFERENCE", "reference", *error, hard=True)

    parents = {
        k: [t["parent_task_id"]] if t.get("parent_task_id") in tasks else []
        for k, t in sorted(tasks.items())
    }
    try:
        TopologicalSorter(parents).prepare()
    except CycleError as exc:
        cycle = exc.args[1]
        add(
            "GRAPH_CYCLE",
            "cycle",
            cycle,
            "父任务依赖环 " + " → ".join(cycle),
            ["parent", cycle],
            hard=True,
        )

    stages = {
        tid: s["stage_key"] for s in (stage_flow or {}).get("stages", []) for tid in s["task_ids"]
    }
    pairs = sorted((a, b) for b in tasks for a in index.pred[b])
    if set(stages) != set(tasks) and index.order:
        mapped = map_task_stages(tasks, pairs, index.order)
        stages = {tid: key for tid, (key, _) in mapped.items()}

    source = source or graph.get("source")
    # Scope requires a gate; an actual gate always requires upstream evidence.
    if index.order and ("deployment_release" in stages.values() or requires_release(source or {})):
        _release_checks(index, stages, add)

    if index.order and "feature_development" in stages.values():
        for gate, stage in sorted(stages.items()):
            if stage not in GATES:
                continue
            forbidden = (CLOSING | {"feature_development"}) - {stage}
            targets = {tid for tid, key in stages.items() if key in forbidden}
            path = index.path(gate, targets)
            if path:
                target = stages[path[-1]]
                add(
                    "PREMATURE_RELEASE",
                    "lifecycle_order",
                    path,
                    f"{stage} 早于 {target}，反向依赖路径 " + " → ".join(path),
                    [stage, target, path],
                    hard=True,
                )

    n = len(tasks)
    effort = {k: t["estimated_effort_person_days"] for k, t in tasks.items()}
    micro = {k for k, v in effort.items() if v <= 0.5}
    ratio = len(micro) / n if n else 0
    limit = 0.50 if n < 12 else 0.35
    if n >= 6 and ratio > limit:
        add(
            "MICRO_TASK_RATIO_HIGH",
            "granularity",
            micro,
            f"不超过 0.5 人日的任务 {len(micro)}/{n}（{ratio:.2%}），超过 {limit:.0%}",
            [n, limit],
        )
    for chain in _micro_chains(index, micro):
        add(
            "MICRO_TASK_CHAIN",
            "granularity",
            chain,
            f"连续 {len(chain)} 项微任务（各 ≤ 0.5 人日）：" + " → ".join(chain),
            chain,
        )
    if index.order:
        for a, b in pairs:
            if _legacy_metrics:
                # Only historical plan verification replays the old reachability-only rule.
                path = [] if (a, b) in index.required else index.path(a, b, indirect=True)
            else:
                path = index.redundant_path(a, b)
            if path:
                detail = (
                    f"{a} → {b} 无逐字交付物直连要求，替代路径 "
                    if _legacy_metrics
                    else f"{a} → {b} 无独立交接依据，产物可沿 {len(path) - 1} 跳替代路径传递："
                )
                add(
                    "REDUNDANT_TRANSITIVE_EDGE",
                    "redundancy",
                    [a, b],
                    detail + " → ".join(path),
                    path,
                )
    qa = {k for k in tasks if stages.get(k) in QA}
    qa_days, total = fsum(effort[k] for k in sorted(qa)), fsum(effort.values())
    qa_ratio = qa_days / total if total else 0
    testing, evidence = _testing_metrics(tasks, stages, source, qa_days, total, qa_ratio)
    if n >= 6 and index.order and qa_ratio < 0.12:
        add(
            "LOW_QA_EFFORT_RATIO",
            "qa_coverage",
            qa,
            f"测试与验收 {qa_days}/{total} 人日（{qa_ratio:.2%}），低于 12%"
            if _legacy_metrics
            else evidence,
            [qa_days, total] if _legacy_metrics else [qa_days, total, evidence],
        )
    for tid, parents in index.pred.items():
        if index.order and len(parents) >= 5 and stages.get(tid) not in MERGES:
            add(
                "HIGH_FAN_IN",
                "fan_in",
                [tid, *parents],
                f"{tid} 有 {len(parents)} 个直接前驱：" + "、".join(sorted(parents)),
                tid,
            )

    items = sorted(findings.values(), key=lambda i: (i["code"], i["nodes"], i["fingerprint"]))
    blockers = [i for i in items if i["severity"] == "blocker"]
    warnings = [i for i in items if i["severity"] == "warning"]

    def count(code):
        return sum(i["code"] == code for i in warnings)

    metrics = dict(
        task_count=n,
        edge_count=len(graph.get("dependencies", [])),
        handoff_direct_count=index.direct_count,
        handoff_output_match_count=len(audit["output_match"]),
        handoff_mapped_count=len(audit["explicit_mapping"]),
        handoff_unexplained_count=len(audit["unexplained"]),
        micro_task_count=len(micro),
        micro_task_ratio=ratio,
        micro_task_chain_count=count("MICRO_TASK_CHAIN"),
        redundant_transitive_edge_count=count("REDUNDANT_TRANSITIVE_EDGE"),
        qa_effort_person_days=qa_days,
        qa_effort_ratio=qa_ratio,
        high_fan_in_count=count("HIGH_FAN_IN"),
    )
    if not _legacy_metrics:
        metrics.update(testing)
    return dict(
        schema_version="1.0.0",
        passed=not blockers,
        blockers=blockers,
        warnings=warnings,
        metrics=metrics,
        handoff_audit=audit,
    )
