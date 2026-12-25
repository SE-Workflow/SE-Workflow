"""Evaluate exported, approved M1 artifacts. No workflow, network, or repository execution."""
import json
import re
from pathlib import Path

from idea2req.approval import frozen_spec_errors
from idea2req.artifacts import fingerprint
from idea2req.design import design_errors
from idea2req.schemas import DesignHandoffV2, RequirementsSpecV2
from idea2req.state_machine import STAGE_GROUPS

from .cases import digest, endpoints

FILES = {"Run", "StageMetrics", "Metrics", "artifacts", "requirements", "design", "handoff",
         "IssueLedger", "HumanDecisions", "DesignReviews"}


def read_result(root, name):
    path = root / (name + ".json")
    if path.is_symlink() or path.stat().st_size > 32 * 1024 * 1024:
        raise ValueError("评测产物不是普通的小型文件")
    return path.read_bytes()


def checked_export(case, folder):
    root = Path(folder)
    manifest = json.loads(read_result(root, "M1Evidence"))
    if manifest.get("format") != 1 or set(manifest["sha256"]) != {key + ".json" for key in FILES}:
        raise ValueError("M1 导出清单格式不完整")
    parts = {}
    for key in FILES:
        data = read_result(root, key)
        if digest(data) != manifest["sha256"][key + ".json"]:
            raise ValueError("导出文件指纹不一致 " + key)
        parts[key] = json.loads(data)
    run = parts["Run"]
    if (run["stage"] != "COMPLETED" or run["schema_version"] != 2 or run["idea_sha256"] != case.idea_sha256
            or manifest["revision"] != run["revision"] or manifest["run_id"] != run["run_id"]):
        raise ValueError("样本或运行版本不一致")
    spec = RequirementsSpecV2.model_validate(parts["requirements"])
    bundle = DesignHandoffV2.model_validate(parts["handoff"])
    design = bundle.design_contracts
    stages = parts["StageMetrics"]
    artifacts = {a["kind"]: a for a in parts["artifacts"]}
    if (set(stages) != set(STAGE_GROUPS) or stages != parts["Metrics"]["stages"]
            or any(stages[key]["digest"] != artifacts[key]["digest"] or artifacts[key]["status"] != "approved"
                   for key in STAGE_GROUPS)):
        raise ValueError("阶段指标缺失或与工件不一致")
    if (bundle.workflow_id != run["run_id"] or run["mode"] != bundle.run_mode or run["mode"] != spec.run_mode
            or frozen_spec_errors(spec, run["run_id"], allow_mock=True) or design_errors(design, spec)
            or spec.validation_digest != bundle.requirements_digest or spec.approval_id != bundle.requirements_approval_id
            or bundle.requirements_digest != stages["requirements"]["digest"]
            or spec.version != bundle.requirements_version or design.version != bundle.design_version
            or parts["design"] != parts["handoff"]["design_contracts"]
            or fingerprint(parts["design"]) != bundle.design_digest or bundle.design_digest != stages["design"]["digest"]
            or parts["DesignReviews"].get(bundle.design_digest, {}).get("findings") != []
            or bundle.traceability != design.traceability or bundle.verification_plan != design.verification_plan
            or artifacts["handoff"]["status"] != "approved" or artifacts["handoff"]["digest"] != manifest["handoff_digest"]
            or fingerprint(parts["handoff"]) != manifest["handoff_digest"]):
        raise ValueError("审批、校验或交接指纹不一致")
    return run, stages, spec, bundle


def coverage(expected, observed):
    target = set(expected)
    matched = target.intersection(observed)
    return {"matched": len(matched), "total": len(target), "missing": sorted(target - matched),
            "ratio": len(matched) / len(target) if target else None}


def words(text):
    return set(re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]", text.casefold())) - {
        "a", "the", "user", "and", "of", "to", "when", "given", "then", "is", "should", "in", "on", "with"}


def matches(reference, candidate):
    # Both recall and precision matter. Pasting a full README into one field must not cover every item.
    a, b = words(reference), words(candidate)
    return bool(a and b) and len(a & b) >= 0.65 * len(a) and len(a & b) >= 0.35 * len(b)


def evaluate_bdd(case, spec):
    links = {}
    for key, description in case.requirements.items():
        links[key] = [r.requirement_id for r in spec.requirements if r.details.kind == "FR"
                      and matches(description, r.details.description + " " + r.details.name)]
    assertions = {}
    for key, feature in case.tests.items():
        steps = re.findall(r"(?im)^\s*(Given|When|Then|And|But)\s+([^\n]+)", feature)
        if not any(step.lower() == "then" for step, _ in steps):
            continue
        for row in spec.requirements:
            if row.requirement_id not in links[case.labels[key]]:
                continue
            for test in row.tests:
                if matches(" ".join(value for _, value in steps), test.criterion):
                    assertions[key] = test.test_id
                    break
            if key in assertions:
                break
    links = {key: ids for key, ids in links.items() if ids}
    return {"requirements": coverage(case.requirements, links), "bdd": coverage(case.tests, assertions)}, {
        "requirements": links, "bdd": assertions}


def evaluate_apis(case, design):
    links = {}
    for contract in design.interfaces:
        names = endpoints(contract.kind + " " + contract.name)
        if not names:
            names = endpoints(contract.description)
        if len(names) == 1 and names[0] in case.apis:
            links.setdefault(names[0], []).append(contract.interface_id)
    return {"interfaces": coverage(case.apis, links)}, {"interfaces": links}


def downstream(case, bundle, runner):
    if runner is None:
        return None
    if (runner["case_id"] != case.case_id or runner["dataset"] != case.dataset
            or runner["run_id"] != bundle.workflow_id or runner["design_digest"] != bundle.design_digest):
        raise ValueError("下游结果未绑定当前样本和设计版本")
    result = {}
    if "nodes" in runner:
        nodes = runner["nodes"]
        ids = {k for node in nodes for k in node.get("design_ids", [])}
        result["designs_scheduled"] = coverage([m.design_id for m in bundle.design_modules], ids)
        result["requirements_scheduled"] = coverage(bundle.requirement_ids, [
            k for k, modules in bundle.traceability.items() if modules and set(modules) <= ids])
    if "passed_tests" in runner:
        passed = runner["passed_tests"]
        if not isinstance(passed, list) or set(passed) - case.tests.keys():
            raise ValueError("下游测试编号不属于当前样本")
        result["delivery"] = coverage(case.tests, passed)
    if "evaluation" in runner:
        raw = runner["evaluation"]
        if raw.get("repo_name", case.case_id) != case.case_id:
            raise ValueError("端到端报告不属于当前样本")
        scores = {}
        for key in ("pass_at_1", "api_coverage"):
            if key in raw:
                score = raw[key]["score"]
                if type(score) not in (int, float) or not 0 <= score <= 1:
                    raise ValueError("端到端指标须在 0 到 1 之间")
                scores[key] = score
        if "dsr" in raw:
            if type(raw["dsr"]["success"]) is not bool:
                raise ValueError("部署结果必须是布尔值")
            scores["dsr"] = raw["dsr"]["success"]
        result["runner_metrics"] = scores
    return result


def score(case, folder, runner=None):
    run, stages, spec, handoff = checked_export(case, folder)
    if case.dataset == "RepoGenesis":
        metrics, links = evaluate_apis(case, handoff.design_contracts)
    else:
        metrics, links = evaluate_bdd(case, spec)
    return {"dataset": case.dataset, "case_id": case.case_id, "idea_sha256": case.idea_sha256,
            "run_id": run["run_id"], "mode": run["mode"], "design_digest": handoff.design_digest,
            "stages": stages, "metrics": metrics, "links": links,
            "downstream": downstream(case, handoff, runner)}
