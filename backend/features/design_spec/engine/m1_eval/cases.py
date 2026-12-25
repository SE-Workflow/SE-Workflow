"""Read the public GitHub distributions as data. Never import or execute a test."""
import ast
import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

METHOD = r"(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)"
PATH = r"(/[\w./{}<>:-]*)"
PAIR = re.compile(r"\b" + METHOD + r"(?:\s*\|\s*|\s+)" + PATH + r"(?!\w)", re.I)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def endpoint(method, path):
    path = re.sub(r"\{[^/}]+\}|<[^/>]+>|(?<=/):\w+", "{}", path.rstrip(".:"))
    return method.upper() + " " + (path.rstrip("/") or "/")


def endpoints(text):
    text = text.replace("`", "").replace("*", "")
    base = re.search(r"(?im)\bbase path\s*:\s*" + PATH, text)
    pairs = list(PAIR.findall(text))
    lines = [line.strip(" -\t") for line in text.splitlines() if line.strip()]
    for before, after in zip(lines, lines[1:]):
        for left, right in ((before, after), (after, before)):
            verb = re.fullmatch(r"(?:HTTP )?Method\s*:\s*" + METHOD, left, re.I)
            path = re.fullmatch(r"(?:Endpoint|Path|URL)\s*:\s*" + PATH, right, re.I)
            if verb and path:
                pairs.append((verb[1], path[1]))
    prefix = base[1].rstrip("/") if base else ""
    return sorted({endpoint(verb, path if path.startswith(prefix + "/") or path == prefix else prefix + path)
                   for verb, path in pairs})


def read(path, root):
    if not path.resolve().is_relative_to(root.resolve()) or path.is_symlink() or path.stat().st_size > 2_000_000:
        raise ValueError("评测输入越界或超出单文件限制")
    return path.read_bytes()


def test_names(path, data):
    text = data.decode("utf-8-sig")
    if path.suffix == ".java":
        return re.findall(r"@(?:Test|ParameterizedTest)\b(?:\([^)]*\))?[^{};]*?\bvoid\s+(\w+)\s*\(", text)
    tree = ast.parse(text)
    names = []
    for parent in [tree, *(n for n in tree.body if isinstance(n, ast.ClassDef))]:
        prefix = "" if parent is tree else parent.name + "::"
        names.extend(prefix + n.name for n in parent.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                     and n.name.startswith("test"))
    return names


@dataclass
class Case:
    dataset: str
    case_id: str
    idea: str
    files: dict[str, str]
    apis: list[str] = field(default_factory=list)
    requirements: dict[str, str] = field(default_factory=dict)
    tests: dict[str, str] = field(default_factory=dict)
    labels: dict[str, str] = field(default_factory=dict)

    @property
    def idea_sha256(self):
        return digest(self.idea.encode())

    def request(self):
        if not 1 <= len(self.idea) <= 20_000:
            raise ValueError("评测输入超过创建接口上限，不能截断")
        return {"idea": self.idea, "schema_version": 2, "project_kind": "new"}

    def manifest(self):
        return {"dataset": self.dataset, "case_id": self.case_id, "idea_sha256": self.idea_sha256,
                "files": self.files, "apis": self.apis, "requirement_ids": list(self.requirements),
                "test_ids": list(self.tests), "test_requirements": self.labels}


def repo_case(root, folder):
    path = folder / "README.md"
    data = read(path, root)
    text = data.decode("utf-8-sig").strip()
    case = Case("RepoGenesis", folder.name, text, {"README.md": digest(data)}, apis=endpoints(text))
    for rel, pattern in (("tests", "*.py"), ("src/test", "*.java")):
        for path in sorted((folder / rel).rglob(pattern)):
            data = read(path, root)
            name = path.relative_to(folder).as_posix()
            case.files[name] = digest(data)
            for test in test_names(path, data):
                case.tests[name + "::" + test] = ""
    if not case.apis or not case.tests:
        raise ValueError(f"{folder.name} 缺少可识别的接口或测试定义")
    return case


def e2e_case(root, path):
    data = read(path, root)
    obj = json.loads(data)
    case = Case("E2EDev", path.parent.name, "", {path.name: digest(data)})
    lines = [obj["summary"]["overview"].strip()]
    for key, item in obj["finegrained_rewith_test"].items():
        description = item["requirement"]["description"].strip()
        if not description or not item["test_cases"]:
            raise ValueError(f"{path.parent.name} 需求或场景为空")
        case.requirements[key] = description
        lines.append(f"{key}. {description}")
        for i, test in enumerate(item["test_cases"], 1):
            features = test["test_case"]
            if not isinstance(features, list) or not features:
                raise ValueError("无法识别的 BDD 用例格式")
            for j, scenario in enumerate(features, 1):
                if not isinstance(scenario, str) or not scenario.strip():
                    raise ValueError("空场景")
                test_id = f"{key}/{i}/{j}"
                case.tests[test_id] = scenario
                case.labels[test_id] = key
    if not case.requirements:
        raise ValueError("项目没有需求")
    case.idea = "\n\n".join(lines)
    return case


def load_cases(root, dataset):
    root = Path(root).resolve(strict=True)
    if dataset == "RepoGenesis":
        cases = [repo_case(root, p.parent) for p in sorted((root / "repo").glob("*/README.md"))]
    elif dataset == "E2EDev":
        cases = [e2e_case(root, p) for p in sorted((root / "E2EDev_data").glob("*/requirment_with_tests.json"))]
    else:
        raise ValueError("未知评测集")
    if not cases:
        raise ValueError("找不到评测项目，请指定公开仓库根目录")
    for case in cases:
        if not re.fullmatch(r"[\w.-]+", case.case_id) or case.case_id in (".", ".."):
            raise ValueError("项目名不安全")
        case.request()
    return cases
