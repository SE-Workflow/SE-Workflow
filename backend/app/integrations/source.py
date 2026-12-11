import json
from hashlib import sha256
from string import Formatter
from urllib.parse import quote, urlsplit

import httpx
from fastapi import HTTPException
from pydantic import ValidationError

from source_gateway.contract import read_approved_spec, read_design_handoff

from ..models import ConnectionInput, Specification


def mapped(data, mapping, field, default):
    path = mapping.get(field)
    if not path:
        return default
    value = data
    for key in path.split("."):
        if not isinstance(value, dict) or key not in value:
            raise HTTPException(502, f"来源字段映射 {field} 未找到 {path}。")
        value = value[key]
    return value


def mapped_object(data, mapping, namespace, fields):
    if not isinstance(data, dict):
        raise HTTPException(502, "来源列表项必须是 JSON 对象。")
    return {k: mapped(data, mapping, namespace + "." + k, data.get(k))
            for k in fields if k in data or namespace + "." + k in mapping}


def safe_endpoint(config: ConnectionInput, settings):
    try:
        parsed = urlsplit(config.base_url)
        parsed.port
    except ValueError:
        raise HTTPException(422, "来源主机或端口无效。")
    if (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password
            or parsed.query or parsed.fragment or "\\" in config.base_url):
        raise HTTPException(422, "请填写有效的 HTTP(S) 服务地址。")
    origin = f"{parsed.scheme}://{parsed.netloc}"
    if settings.production and (parsed.scheme != "https" or origin not in settings.origins):
        raise HTTPException(422, "生产来源必须使用 HTTPS，且位于 SOURCE_ALLOWED_ORIGINS。")
    if settings.origins and origin not in settings.origins:
        raise HTTPException(422, "此来源不在允许的地址列表中。")
    for field, keys in {"projects_path": set(), "versions_path": {"project_id"},
                        "latest_path": {"project_id"}, "version_path": {"project_id", "version"}}.items():
        path = getattr(config, field)
        if not path and field in {"versions_path", "version_path"}:
            continue
        try:
            parts = list(Formatter().parse(path))
        except ValueError:
            raise HTTPException(422, f"{field} 路径模板格式无效。")
        if (not path.startswith("/") or path.startswith("//") or any(x in path for x in ("\\", "?", "#", ".."))
                or {k for _, k, _, _ in parts if k is not None} != keys or any(s or c for _, _, s, c in parts)):
            raise HTTPException(422, f"{field} 须为本服务内的路径并含正确的占位符。")


def normalize_idea2req(data: dict, project_id: str, filename: str) -> dict:
    try:
        handoff_data = data.get("design_handoff")
        spec = read_approved_spec({key: value for key, value in data.items() if key != "design_handoff"}, project_id)
        handoff = read_design_handoff(handoff_data, spec) if spec.workflow_profile == "core" else None
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    context = spec.model_dump(mode="json", include={
        "overview", "background", "constraints", "assumptions", "risks", "open_issues",
        "technical", "interaction", "dissent", "confirmed_sources",
    })
    if handoff is not None:
        context["design_handoff"] = handoff.model_dump(mode="json")
        context.update(spec.model_dump(mode="json", include={"business_rules", "data_requirements", "external_interfaces"}))
    return dict(
        project_id=project_id, project_name=spec.overview.product_name, document_id=filename, filename=filename,
        version=str(spec.version), status="approved", approval_id=spec.approval_id, summary=spec.overview.core_value,
        context=context, requirements=[
            dict(id=item.requirement_id, title=item.details.name, kind=item.details.kind,
                 description=item.details.description, details=item.details.model_dump(mode="json"),
                 acceptance=[dict(id=test.test_id, text=test.criterion) for test in item.tests])
            for item in spec.requirements
        ],
    )


def validated_snapshot(snapshot: dict, mapping: dict) -> Specification:
    """Reject a stale or edited Idea2Req snapshot before generating another plan."""
    try:
        raw = snapshot["original"]
        if sha256(raw.encode("utf-8")).hexdigest() != snapshot["hash"]:
            raise ValueError("已同步规格的原始内容已变更")
        source = Specification.model_validate(snapshot["spec"])
        document = json.loads(raw)
        data = mapped(document, mapping, "spec.root", document)
        if not isinstance(data, dict):
            raise ValueError("原始规格须为 JSON 对象")
        if "run_mode" not in data:
            raise ValueError("来源规格缺少冻结版本及内容绑定的审批记录")
        if normalize_idea2req(data, source.project_id, source.filename) != source.model_dump(mode="json"):
            raise ValueError("已同步的需求版本或内容与审批来源不一致")
        return source
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(409, "已同步规格不满足正式交接条件，请重新同步已审批版本。") from exc


class RequirementSourceClient:
    def __init__(self, config: ConnectionInput, settings, transport=None):
        safe_endpoint(config, settings)
        self.config = config
        self.mapping = config.field_map
        self.timeout = settings.timeout
        self.transport = transport

    def get(self, path, **params):
        if not path:
            raise HTTPException(422, "此来源未配置指定版本接口。")
        if any(str(v) in {".", ".."} for v in params.values()):
            raise HTTPException(422, "来源标识无效。")
        url = self.config.base_url.rstrip("/") + path.format(**{k: quote(str(v), safe="") for k, v in params.items()})
        headers = {"Accept": "application/json"}
        if self.config.token:
            headers["Authorization"] = f"Bearer {self.config.token}"
        try:
            with httpx.Client(timeout=self.timeout, follow_redirects=False, transport=self.transport, trust_env=False) as client:
                response = client.get(url, headers=headers)
            if not response.is_success:
                status = response.status_code
                hints = {401: "请检查来源 Token。", 403: "来源拒绝读取。", 404: "接口或指定版本不存在。",
                         409: "来源暂无符合条件的已审批规格，或导出尚未完成。"}
                raise HTTPException(409 if status == 409 else 502, f"来源返回 HTTP {status}。{hints.get(status, '请检查只读服务。')}")
            return response, response.json()
        except httpx.TimeoutException:
            raise HTTPException(504, "读取来源超时。")
        except (httpx.RequestError, httpx.InvalidURL, ValueError):
            raise HTTPException(502, "无法读取来源 JSON，请检查来源地址、网络和接口格式。")

    def projects(self):
        _, result = self.get(self.config.projects_path)
        result = mapped(result, self.mapping, "projects.root", result)
        if isinstance(result, list):
            result = [mapped_object(r, self.mapping, "projects", ("id", "name", "mode", "stage", "version_count")) for r in result]
        if not isinstance(result, list) or any(not isinstance(p, dict) or not isinstance(p.get("id"), str)
                                                or not isinstance(p.get("name"), str) for p in result):
            raise HTTPException(502, "项目列表须为含 id、name 的 JSON 数组。")
        return [{k: v for k, v in p.items() if k in {"id", "name", "mode", "stage", "version_count"}} for p in result]

    def versions(self, project_id):
        if not self.config.versions_path:
            return []
        _, rows = self.get(self.config.versions_path, project_id=project_id)
        rows = mapped(rows, self.mapping, "versions.root", rows)
        if isinstance(rows, list):
            rows = [mapped_object(r, self.mapping, "versions", ("version", "status", "mode", "approval_id", "eligible")) for r in rows]
        if not isinstance(rows, list) or any(not isinstance(r, dict) or "version" not in r or "status" not in r for r in rows):
            raise HTTPException(502, "版本列表须包含 version、status。")
        return [{**{k: r.get(k) for k in ("version", "status", "approval_id", "mode")},
                 "eligible": r.get("eligible", True) is True and r.get("mode") != "mock"
                 and r["status"] == "frozen" and bool(r.get("approval_id"))} for r in rows]

    def fetch(self, project_id, version, design_version=None):
        if version is None:
            response, data = self.get(self.config.latest_path, project_id=project_id)
        else:
            response, data = self.get(self.config.version_path, project_id=project_id, version=version)
        data = mapped(data, self.mapping, "spec.root", data)
        if not isinstance(data, dict):
            raise HTTPException(502, "规格接口必须返回 JSON 对象。")
        digest = sha256(response.content).hexdigest()
        if response.headers.get("X-Content-SHA256", digest) != digest:
            raise HTTPException(502, "来源文件传输哈希不一致。")
        if data.get("run_mode") == "mock" or data.get("mode") == "mock":
            raise HTTPException(409, "模拟运行产生的规格不能用于正式分解。")
        try:
            if "run_mode" in data or "overview" in data:
                canonical = normalize_idea2req(data, project_id, response.headers.get("X-Source-File", "RequirementsSpec.json"))
                if response.headers.get("X-Source-Project") != project_id:
                    raise HTTPException(502, "来源项目标识不匹配。")
            else:
                canonical = mapped_object(data, self.mapping, "spec", Specification.model_fields)
                if canonical.get("status") != "approved":
                    raise HTTPException(409, "来源未明确确认此规格已审批。")
                normalized = []
                for item in canonical.get("requirements", []):
                    req = mapped_object(item, self.mapping, "requirement", ("id", "title", "kind", "description", "acceptance", "details"))
                    req["acceptance"] = [mapped_object(a, self.mapping, "acceptance", ("id", "text")) for a in req["acceptance"]]
                    normalized.append(req)
                canonical["requirements"] = normalized
                canonical.setdefault("version", None)
                canonical.setdefault("approval_id", None)
            spec = Specification.model_validate(canonical)
            if spec.project_id != project_id or (version is not None and spec.version != version):
                raise HTTPException(409, "返回的项目或需求版本与请求不一致。")
            if design_version is not None and spec.context.get("design_handoff", {}).get("design_version") != design_version:
                raise HTTPException(409, "返回的设计版本与请求不一致，请重新打开交接入口。")
            reqs = [r.id for r in spec.requirements]
            cases = [a.id for r in spec.requirements for a in r.acceptance]
            if len(set(reqs)) != len(reqs) or len(set(cases)) != len(cases):
                raise HTTPException(422, "来源存在重复的需求或验收编号。")
            return spec, digest, response.content.decode("utf-8")
        except (KeyError, TypeError, UnicodeError, ValidationError):
            raise HTTPException(502, "规格字段格式无法解析，请核对需求编号、验收编号和来源协议。")
