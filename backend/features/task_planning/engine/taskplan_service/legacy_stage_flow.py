"""Frozen reconstruction of unversioned-schema (version=1) stage overlays for verify only."""

import re

from .stage_flow import LIFECYCLE_STAGES

# Preserve historical ordering, links and classifier independently of new projections.
_KEYS = (
    "planning",
    "experience",
    "architecture",
    "infrastructure",
    "development",
    "integration",
    "test_design",
    "functional_test",
    "security_test",
    "regression",
    "fixes",
    "release_review",
    "acceptance",
    "deployment",
    "operations",
)
_PARENTS = (
    (),
    (1,),
    (1,),
    (3,),
    (2, 4),
    (5,),
    (2, 3),
    (6, 7),
    (6, 7),
    (8, 9),
    (10,),
    (11,),
    (12,),
    (13,),
    (14,),
)
_LABELS = tuple(
    LIFECYCLE_STAGES[i - 1].label for i in (1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 10, 12, 13, 14, 15)
)
_RULES = (
    ("acceptance", r"整体验收|项目验收|最终验收|用户验收|acceptance|\buat\b"),
    ("release_review", r"发布评审|上线评审|质量报告|质量评审|release review|quality report"),
    (
        "test_design",
        r"测试(?:方案|计划|策略|设计)|用例设计|设计测试用例|test (?:plan|design|strategy)",
    ),
    ("security_test", r"安全测试|安全验证|渗透测试|漏洞扫描|security test|penetration test"),
    ("regression", r"回归测试|回归验证|复测|regression"),
    ("fixes", r"缺陷修复|修复缺陷|修复漏洞|修复故障|bug ?fix|defect fix"),
    ("operations", r"运维|上线监控|监控告警|值班|operations|monitoring|\bsre\b"),
    ("deployment", r"部署|灰度发布|上线发布|生产发布|deployment|deploy\b|^release$"),
    (
        "infrastructure",
        r"基础设施|环境(?:配置|搭建|准备|验证)|搭建环境|流水线|infrastructure|environment|ci/cd",
    ),
    ("planning", r"需求|项目规划|里程碑|requirements?|planning|product manager"),
    ("experience", r"交互设计|产品设计|体验设计|原型|设计稿|视觉设计|\b(?:ux|ui design)\b"),
    ("architecture", r"架构|技术设计|接口设计|接口契约|数据建模|architect|api design"),
    ("integration", r"联调|系统集成|集成验证|集成测试|integration"),
    ("functional_test", r"功能测试|功能验证|单元测试|functional test|unit test"),
    ("development", r"功能开发|编码实现|implementation|development|^开发$"),
)


def _stage(task):
    def norm(value):
        return re.sub(r"[-_]+", " ", value.lower()).strip()

    phase, kind, title = (norm(task[k]) for k in ("task_phase", "task_type", "task_name"))
    role = norm(task["owner_role"] + " " + task["suggested_agent"])
    for key, label in zip(_KEYS, _LABELS):
        if label in (phase, kind):
            return key
    for value in (kind, phase, title):
        for key, pattern in _RULES:
            if re.search(pattern, value):
                return key
    if re.search(
        r"测试|验证|验收|\b(test|testing|qa|verification)\b", f"{phase} {kind} {title} {role}"
    ):
        return (
            "security_test"
            if re.search(r"安全|隐私|security|privacy", f"{role} {title}")
            else "functional_test"
        )
    for value in (role, norm(" ".join(task["deliverables"])), norm(task["task_description"])):
        for key, pattern in _RULES:
            if re.search(pattern, value):
                return key
    return "development"


def legacy_flow(graph):
    tasks = [dict(kind="task", node_id=t["task_id"], stage_key=_stage(t)) for t in graph["tasks"]]
    covered = {t["stage_key"] for t in tasks}
    nodes, edges = [], []

    def link(source, target, kind, indices=None):
        edges.append(
            dict(source=source, target=target, kind=kind, dependency_indices=indices or [])
        )

    for i, (key, label, parents) in enumerate(zip(_KEYS, _LABELS, _PARENTS), 1):
        pred = [_KEYS[p - 1] for p in parents]
        nodes.append(
            dict(
                node_id="stage:" + key,
                stage_key=key,
                label=label,
                order=i,
                kind="gate" if i in (12, 13) else "stage",
                predecessors=pred,
                summary_only=key not in covered,
            )
        )
        for p in pred:
            link("stage:" + p, "stage:" + key, "template")
    for t in tasks:
        link("stage:" + t["stage_key"], t["node_id"], "contains")
    pairs = {}
    for i, e in enumerate(graph["dependencies"]):
        pairs.setdefault((e["source_task_id"], e["target_task_id"]), []).append(i)
    for (a, b), indices in pairs.items():
        link(a, b, "dependency", indices)
    return dict(version=1, nodes=nodes + tasks, edges=edges)
