"""WBS 质量校验：按 PMI 实践标准自动检查任务分解的合规性。

输出分级诊断（``error`` 阻断级 / ``warning`` 提示级），覆盖：

- 100% 规则：任务数与预期范围基线比对，检测遗漏 / 超范围；
- 互斥：重复 WBS 编码、同名任务（潜在重复工作）；
- 单一责任人：每个工作包必须有单一明确负责人；
- 分解粒度：工作量是否落在可管理区间（8/80 启发，阈值可配）；
- 字段完整性与可度量验收标准（主观模糊词告警）。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .models import TaskSpec


# 不可度量 / 主观的验收词
_SUBJECTIVE_WORDS: tuple[str, ...] = (
    "满意", "尽量", "大概", "差不多", "良好", "较好", "合适",
    "尽快", "待定", "tbd",
)
# 非单一责任人的表述
_NON_SINGLE_OWNER: tuple[str, ...] = (
    "团队", "大家", "所有人", "全员", "待定", "tbd",
)


@dataclass
class QualityIssue:
    """一条 WBS 质量问题。"""

    rule: str
    severity: str          # error / warning
    task_id: str
    message: str


@dataclass
class WbsQualityReport:
    """WBS 质量校验报告。"""

    issues: list[QualityIssue] = field(default_factory=list)
    score: float = 100.0
    passed: bool = True

    @property
    def errors(self) -> list[QualityIssue]:
        return [i for i in self.issues if i.severity == "error"]

    @property
    def warnings(self) -> list[QualityIssue]:
        return [i for i in self.issues if i.severity == "warning"]

    def to_dict(self) -> dict:
        return {
            "passed": self.passed,
            "score": self.score,
            "issues": [
                {
                    "rule": i.rule, "severity": i.severity,
                    "task_id": i.task_id, "message": i.message,
                }
                for i in self.issues
            ],
        }


# ----------------------------------------------------------------------
def _check_identity(tasks: list[TaskSpec], issues: list[QualityIssue]) -> None:
    seen_codes: dict[str, str] = {}
    seen_names: dict[str, str] = {}
    for task in tasks:
        if task.wbs_code:
            if task.wbs_code in seen_codes:
                issues.append(QualityIssue(
                    "互斥", "error", task.id,
                    f"WBS 编码 {task.wbs_code} 与任务 "
                    f"{seen_codes[task.wbs_code]} 重复，违反互斥原则。"))
            else:
                seen_codes[task.wbs_code] = task.id

        normalized = task.name.strip()
        if normalized in seen_names:
            issues.append(QualityIssue(
                "互斥", "warning", task.id,
                f"任务名称「{normalized}」与 {seen_names[normalized]} "
                "相同，可能存在重复工作。"))
        else:
            seen_names[normalized] = task.id


def _check_responsibility(
    tasks: list[TaskSpec], issues: list[QualityIssue]
) -> None:
    for task in tasks:
        owner = (task.suggested_agent or "").strip()
        if not owner:
            issues.append(QualityIssue(
                "单一责任人", "error", task.id,
                "工作包缺少明确责任人，违反单一责任人原则。"))
        elif owner.lower() in _NON_SINGLE_OWNER:
            issues.append(QualityIssue(
                "单一责任人", "error", task.id,
                f"责任人「{owner}」不是单一明确负责人。"))


def _check_granularity(
    tasks: list[TaskSpec],
    issues: list[QualityIssue],
    min_effort: float,
    max_effort: float,
) -> None:
    for task in tasks:
        if task.effort > max_effort:
            issues.append(QualityIssue(
                "分解粒度", "warning", task.id,
                f"工作量 {task.effort} 超过上限 {max_effort}，"
                "可能过粗、难以追踪。"))
        elif task.effort < min_effort:
            issues.append(QualityIssue(
                "分解粒度", "warning", task.id,
                f"工作量 {task.effort} 低于下限 {min_effort}，"
                "可能过细、管理成本高。"))


def _check_completeness(
    tasks: list[TaskSpec], issues: list[QualityIssue]
) -> None:
    for task in tasks:
        if not task.name.strip():
            issues.append(QualityIssue(
                "字段完整", "error", task.id, "缺少任务名称。"))
        if not task.acceptance.strip():
            issues.append(QualityIssue(
                "字段完整", "warning", task.id, "缺少验收标准。"))
        elif any(word in task.acceptance for word in _SUBJECTIVE_WORDS):
            issues.append(QualityIssue(
                "可度量验收", "warning", task.id,
                "验收标准含主观/模糊表述，建议改为可度量、可验证的条件。"))


def validate_wbs(
    tasks: list[TaskSpec],
    *,
    min_effort: float = 1.0,
    max_effort: float = 10.0,
    expected_count: int | None = None,
) -> WbsQualityReport:
    """校验 WBS 是否符合 PMI 实践标准，返回质量报告。

    ``expected_count`` 为范围基线（如需求拆解出的预期工作包数），提供时
    用于 100% 规则检查：实际数量不符意味着遗漏或超范围。
    """
    issues: list[QualityIssue] = []

    # 100% 规则（范围基线比对）
    if expected_count is not None and expected_count != len(tasks):
        issues.append(QualityIssue(
            "100%规则", "error", "-",
            f"实际工作包 {len(tasks)} 个与范围基线 {expected_count} 个不符，"
            "可能遗漏工作或超出范围，违反 100% 规则。"))

    _check_identity(tasks, issues)
    _check_responsibility(tasks, issues)
    _check_granularity(tasks, issues, min_effort, max_effort)
    _check_completeness(tasks, issues)

    # 合规分：error 重罚、warning 轻扣
    score = 100.0
    for issue in issues:
        score -= 15 if issue.severity == "error" else 5
    score = max(0.0, round(score, 1))

    return WbsQualityReport(
        issues=issues,
        score=score,
        passed=not any(i.severity == "error" for i in issues),
    )
