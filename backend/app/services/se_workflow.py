"""Adapt the SE-Workflow v5.1 decomposition prompt and agent catalog to approved specifications."""

from typing import Literal

from pydantic import Field, model_validator

from ..models import Identifier, Model, Text


Agent = Literal["pm", "ux", "architect", "backend", "frontend", "mobile", "data", "ai",
                "security", "qa", "devops", "ops"]

# Stage-one role descriptions from SE-Workflow config/agents.py.
AGENT_CATALOG: dict[Agent, tuple[str, str]] = {
    "pm": ("产品经理", "需求澄清、范围管理、验收把关"),
    "ux": ("交互设计", "信息架构、交互流程与视觉规范"),
    "architect": ("软件架构师", "总体架构、技术选型、接口契约"),
    "backend": ("后端开发", "服务端业务逻辑、接口与数据层"),
    "frontend": ("前端开发", "Web 前端、组件与交互实现"),
    "mobile": ("移动端开发", "iOS、Android、小程序客户端"),
    "data": ("数据工程", "数据模型、指标、推荐与实验"),
    "ai": ("AI 工程", "模型接入、RAG、Agent 编排与评测"),
    "security": ("安全与隐私", "安全、风控、隐私与合规"),
    "qa": ("质量保障", "测试设计、自动化、质量收口"),
    "devops": ("发布与运维", "环境、CI/CD、监控与发布"),
    "ops": ("运营", "运营配置、内容管理与数据看板"),
}

AGENT_ROLES = {agent: role for agent, (role, _) in AGENT_CATALOG.items()}
HOURS_PER_PERSON_DAY = 8

# Based on SE-Workflow config/prompts.py (DECOMPOSE_SYSTEM).
DECOMPOSITION_INSTRUCTION = "\n".join((
    "",
    "把已审批规格拆成可独立交付、可验证的原子任务，输出项目摘要、领域、规模、适用平台与扁平任务清单。",
    "1. 任务通常为 8–24 项，数量随规格复杂度调整。每项有明确交付边界，避免互相包含或重复。",
    "2. id 从 T01 连续编号。name 用简短动宾短语，description 说明工作内容及关键产出，module 标注交付模块。",
    "3. P0 是阻塞上线的核心能力，P1 是重要能力，P2 是增强项。effort 使用预计人天，建议 0.5–10 人天，可用 0.5 步进。",
    "4. acceptance 写可实测的验收标准。覆盖已审批的功能和质量要求，包括规格中的性能、安全、合规和多端要求。待确认事项保留为上下文。",
    "5. WBS、源编号映射及依赖由后续步骤建立。agent 必须使用下列角色之一：",
    *(f"- {agent}（{role}）：{responsibilities}" for agent, (role, responsibilities) in AGENT_CATALOG.items()),
))


class DecomposedTask(Model):
    id: Identifier
    name: Text
    description: Text
    module: Text
    priority: Literal["P0", "P1", "P2"]
    effort: float = Field(ge=0.5, le=15, description="预计人天")
    agent: Agent
    acceptance: Text


class Decomposition(Model):
    summary: Text
    domain: Text
    scale: Literal["小型", "中型", "大型"]
    platforms: list[Text]
    tasks: list[DecomposedTask] = Field(min_length=1)

    @model_validator(mode="after")
    def check_task_ids(self):
        expected = [f"T{index:02d}" for index in range(1, len(self.tasks) + 1)]
        if [task.id for task in self.tasks] != expected:
            raise ValueError("任务编号须从 T01 连续递增，且不得重复。")
        return self
