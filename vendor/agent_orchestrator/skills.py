"""技能目录与技能匹配。

工业界调度器（如 K8s 的 device/skill 调度、Mesos 的 role 匹配）都会把
"能不能做" 建模成显式的能力匹配。本模块：

- 维护标准化技能 token 目录与 Agent 角色的技能映射；
- 从任务的模块 / 名称 / 显式字段推断所需技能；
- 计算任务与 Agent 的技能匹配度（[0,1]），作为 Filter 准入与 Score 依据。
"""

from __future__ import annotations

from dataclasses import dataclass

from .models import AgentProfile, TaskSpec


# 标准化技能 token（英文，便于跨宿主统一）
SKILL_CATALOG: tuple[str, ...] = (
    "project-management", "requirements", "acceptance-gate",
    "ux-design", "interaction-design", "visual-design",
    "architecture", "api-contract", "tech-selection",
    "backend", "business-logic", "database", "api",
    "frontend", "web-ui", "components",
    "mobile", "ios", "android", "miniprogram",
    "data-modeling", "analytics", "metrics", "recommendation",
    "ml", "rag", "model-integration",
    "security", "risk-control", "compliance", "privacy",
    "testing", "test-automation", "quality",
    "devops", "ci-cd", "monitoring", "release",
    "operations", "content-management", "dashboard",
)

# 原项目 Agent 角色 → 标准技能集合
AGENT_DEFAULT_SKILLS: dict[str, tuple[str, ...]] = {
    "pm": ("project-management", "requirements", "acceptance-gate"),
    "ux": ("ux-design", "interaction-design", "visual-design"),
    "architect": ("architecture", "api-contract", "tech-selection"),
    "backend": ("backend", "business-logic", "database", "api"),
    "frontend": ("frontend", "web-ui", "components"),
    "mobile": ("mobile", "ios", "android", "miniprogram"),
    "data": ("data-modeling", "analytics", "metrics", "recommendation"),
    "ai": ("ml", "rag", "model-integration"),
    "security": ("security", "risk-control", "compliance", "privacy"),
    "qa": ("testing", "test-automation", "quality"),
    "devops": ("devops", "ci-cd", "monitoring", "release"),
    "ops": ("operations", "content-management", "dashboard"),
}

# 模块 / 名称关键词 → 主技能（按顺序匹配，命中即停）
_KEYWORD_RULES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("需求", "验收", "范围", "里程碑", "项目", "分解", "wbs", "排期", "规划"), "project-management"),
    (("交互", "视觉", "体验", "信息架构", "ui"), "ux-design"),
    (("架构", "选型", "契约", "集成", "拼装", "组装", "整合"), "architecture"),
    (("支付", "结算", "退款", "对账", "订单", "交易", "接口", "服务", "后端"), "backend"),
    (("页面", "组件", "前端", "web", "可视化", "图表"), "frontend"),
    (("小程序", "客户端", "ios", "android", "移动", "app"), "mobile"),
    (("推荐", "指标", "报表", "埋点", "数据", "分析", "实验"), "data-modeling"),
    (("ai", "大模型", "rag", "智能", "知识库", "模型", "算法", "heft", "llm"), "ml"),
    (("风控", "合规", "隐私", "安全", "加密", "权限"), "security"),
    (("测试", "质量", "qa", "联调"), "testing"),
    (("部署", "运维", "ci", "cd", "监控", "发布", "交付", "演示", "上线"), "devops"),
    (("运营", "看板", "内容", "后台管理"), "operations"),
)

# 业务先验软保底分：纯推断技能时，让先验 Agent 一定能进入候选，
# 但不掩盖真实技能差距，真正高匹配者仍可在打分阶段覆盖。
PRIOR_SOFT_FLOOR = 0.6

# 相关技能族：主技能未命中时，同族技能给部分匹配分
SKILL_FAMILY: dict[str, tuple[str, ...]] = {
    "backend": ("api", "database", "business-logic", "architecture"),
    "frontend": ("components", "web-ui", "ux-design"),
    "mobile": ("miniprogram", "frontend", "components"),
    "data-modeling": ("analytics", "metrics", "database", "recommendation"),
    "ml": ("rag", "model-integration", "data-modeling"),
    "testing": ("quality", "test-automation", "acceptance-gate"),
    "security": ("risk-control", "compliance", "privacy"),
    "devops": ("release", "monitoring", "ci-cd"),
}


@dataclass
class SkillMatch:
    """技能匹配结果。"""

    score: float
    matched: list[str]
    missing: list[str]


def infer_skills(task: TaskSpec) -> list[str]:
    """推断任务所需技能：显式字段优先，否则按模块 / 名称关键词推断。"""
    if task.required_skills:
        return list(dict.fromkeys(task.required_skills))

    haystack = f"{task.module} {task.name} {task.description}".lower()
    found: list[str] = []
    for keywords, skill in _KEYWORD_RULES:
        if any(keyword.lower() in haystack for keyword in keywords):
            found.append(skill)
    return found or ["backend"]


def _agent_skill_set(agent: AgentProfile) -> set[str]:
    skills = {str(skill).strip() for skill in agent.skills if str(skill).strip()}
    # 别名是 AgentProfile 的公开配置项，必须参与技能集合；
    # 只读 skills 会让配置了“front-end / 前端”等别名的 Agent 永远匹配失败。
    skills.update(
        str(alias).strip()
        for alias in agent.skill_aliases
        if str(alias).strip()
    )
    # 允许用 Agent 自身 id 对应的默认技能兜底
    skills.update(AGENT_DEFAULT_SKILLS.get(agent.id, ()))
    return skills


def skill_match(
    task: TaskSpec,
    agent: AgentProfile,
    *,
    prior_agent: str | None = None,
) -> SkillMatch:
    """计算任务与 Agent 的技能匹配度。

    规则：
    - 显式所需技能按覆盖率评分（命中数 / 需求数），全部命中为 1.0；
    - 主技能未直接命中但属于同族，给 0.55 的相关分；
    - 当技能为**推断**（任务未显式声明 required_skills）且该 Agent 是
      业务先验（LLM 偏好或任务分解建议）时，给予软保底分 0.6，
      保证先验 Agent 进入候选；显式硬技能不享受保底，先验不能绕过。
    """
    required = infer_skills(task)
    explicit = bool(task.required_skills)
    agent_skills = _agent_skill_set(agent)
    matched = [skill for skill in required if skill in agent_skills]
    missing = [skill for skill in required if skill not in agent_skills]

    if required:
        score = len(matched) / len(required)
    else:
        score = 0.0

    if score < 1.0 and required:
        primary = required[0]
        family = SKILL_FAMILY.get(primary, ())
        if any(skill in agent_skills for skill in family):
            score = max(score, 0.55)

    if not explicit and prior_agent and agent.id == prior_agent:
        score = max(score, PRIOR_SOFT_FLOOR)

    return SkillMatch(score=round(score, 3), matched=matched, missing=missing)
