from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Identifier = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[\w.:-]{1,100}$")]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


class ConnectionInput(Model):
    name: Text = "idea2req"
    base_url: Text
    token: str = Field(default="", max_length=8192, repr=False)
    projects_path: Text = "/api/integration/projects"
    versions_path: str = "/api/integration/projects/{project_id}/requirements/versions"
    latest_path: Text = "/api/integration/projects/{project_id}/requirements/latest-approved"
    version_path: str = "/api/integration/projects/{project_id}/requirements/{version}"
    field_map: dict[str, Text] = {}


class Acceptance(Model):
    id: Text
    text: Text


class Requirement(Model):
    id: Text
    title: Text
    kind: Text
    description: Text
    acceptance: list[Acceptance]
    details: dict[str, Any] = {}


class Specification(Model):
    project_id: Text
    project_name: Text
    document_id: Text
    filename: Text
    version: str | None
    status: Literal["approved"]
    approval_id: str | None
    summary: str
    requirements: list[Requirement] = Field(min_length=1)
    context: dict[str, Any] = {}


class Module(Model):
    module_id: Identifier
    title: Text
    objective: Text
    responsibilities: list[Text]
    deliverables: list[Text]


class WorkPackage(Model):
    work_package_id: Identifier
    module_id: Identifier
    title: Text
    objective: Text
    scope: list[Text]
    deliverables: list[Text]


class Task(Model):
    task_id: Identifier
    module_id: Identifier
    work_package_id: Identifier
    title: Text
    description: str
    objective: str
    requirement_ids: list[Text]
    acceptance_ids: list[Text]
    steps: list[Text]
    inputs: list[Text]
    outputs: list[Text]
    deliverables: list[Text]
    dependencies: list[Identifier]
    owner_role: str
    priority: Literal["P0", "P1", "P2", "P3"]
    estimated_effort: float = Field(ge=0, description="预计人时")
    completion_criteria: list[Text]
    acceptance_criteria: list[Text]
    risks: list[Text]
    status: Literal["todo", "in_progress", "done", "blocked"]


class PlanContent(Model):
    summary: Text
    modules: list[Module]
    work_packages: list[WorkPackage]
    tasks: list[Task]
    assumptions: list[Text]
    risks: list[Text]


class SourceRequest(Model):
    connection_id: Text
    project_id: Text
    version: str | None = None
    design_version: int | None = Field(default=None, ge=1, strict=True)


class GenerateRequest(Model):
    snapshot_id: Text
    reason: Text = "根据已同步规格生成"
    request_id: Identifier | None = None


class EditRequest(Model):
    revision: int = Field(ge=1)
    reason: Text
    content: PlanContent


class ReviewRequest(Model):
    revision: int = Field(ge=1)
    actor: Text
    note: Text
    decision: Literal["approve", "return"] = "approve"


class PublishRequest(Model):
    revision: int = Field(ge=1)
    actor: Text
    note: Text = "确认发布"
