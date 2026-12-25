"""Read-only inventory from browser-selected files or an in-memory ZIP. No checkout or execution."""
import io
import re
import zlib
from collections import Counter
from itertools import islice
from pathlib import PurePosixPath
from zipfile import BadZipFile, ZipFile

from .inputs import MAX_FILES, MB, SECRET, archive_entries, digest, load_input, safe_name, save_input
from .profile_router import RISKS
from .schemas import ProjectImpact

BATCH = 100
SKIP = {"node_modules", "vendor", "dist", "target", "build", "coverage", "__pycache__", "venv", "env",
        "out", "cache", "logs", "secrets", "credentials", "keys", "tmp", "data", "workspaces"}
DENY = re.compile(r"secret|credential|passwd|password|private|token|api[-_]?key|id_rsa|keystore|^config\.|^settings\.", re.I)
LANGUAGES = {
    ".py": "Python", ".tsx": "TypeScript", ".ts": "TypeScript", ".js": "JavaScript", ".jsx": "JavaScript",
    ".mjs": "JavaScript", ".vue": "Vue", ".java": "Java", ".kt": "Kotlin", ".go": "Go", ".rs": "Rust",
    ".cpp": "C++", ".c": "C", ".h": "C", ".cs": "C#", ".php": "PHP", ".rb": "Ruby", ".swift": "Swift",
    ".dart": "Dart", ".html": "HTML", ".css": "CSS", ".sql": "SQL", ".prisma": "Prisma",
}
DOCS = {".txt", ".md", ".rst", ".markdown"}
MANIFESTS = {"package.json", "requirements.txt", "pyproject.toml", "pom.xml", "cargo.toml", "go.mod",
             "openapi.yaml", "openapi.json", "swagger.json", "dockerfile"}
FRAMEWORKS = ("Flask", "Django", "FastAPI", "React", "Vue", "Express", "Spring", "SQLite", "PostgreSQL", "MySQL")
ROUTE = re.compile(r"""(?:\b(?:app|router|bp|api)\.|@)(get|post|put|delete|patch|route|requestmapping|getmapping|postmapping)\s*\(\s*['"](/[a-zA-Z0-9_./{}:<>-]{0,120})['"]""", re.I)
ENTITY = re.compile(r"\b(?:CREATE\s+TABLE(?:\s+IF\s+NOT\s+EXISTS)?|model|class|struct|interface)\s+(\w{1,64})", re.I)
IMPORT = re.compile(r"""(?:from\s+|import\s+|require\(\s*)['"]?([\w./-]{1,120})""")
ALIASES = {"用户": "user", "登录": "auth login", "课程": "course", "订单": "order", "商品": "product",
           "任务": "task", "支付": "payment", "账号": "account", "库存": "stock inventory", "学生": "student",
           "借还": "loan", "权限": "permission", "导出": "export", "搜索": "search"}


def eligible(name):
    path = PurePosixPath(name.lower())
    return (not SECRET.search(name)
            and not any(part.startswith(".") or part in SKIP or DENY.search(part) for part in path.parts)
            and not path.name.endswith((".min.js", ".min.css", ".map"))
            and (path.suffix in LANGUAGES or path.suffix in DOCS or path.name in MANIFESTS))


def describe(name, data):
    if b"\0" in data:
        return None
    try:
        body = data.decode("utf-8-sig")
    except UnicodeError:
        return None
    if SECRET.search(body):
        return None
    path = PurePosixPath(name.lower())
    kind = ("test" if re.search(r"(^|[/._-])(tests?|spec|__tests__)([/._-]|$)", str(path))
            else "manifest" if path.name in MANIFESTS else "doc" if path.suffix in DOCS else "module")
    technology = [LANGUAGES[path.suffix]] if path.suffix in LANGUAGES else []
    technology.extend(f for f in FRAMEWORKS if re.search(r"\b" + f + r"\b", body, re.I))
    routes = [m[1].upper() + " " + m[2] for m in islice(ROUTE.finditer(body), 25)]
    model = re.search(r"models?|schema|entities|entity|migration|\.sql|\.prisma", str(path)) or "CREATE TABLE" in body.upper()
    entities = [m[1] for m in islice(ENTITY.finditer(body), 25)] if model else []
    imports = sorted({PurePosixPath(m[1]).name.split(".")[-1] for m in islice(IMPORT.finditer(body), 80)
                      if m[1].strip("./")})
    signatures = " ".join([name, *routes, *entities])
    return dict(path=name, size=len(data), sha256=digest(data), kind=kind, technology=technology, routes=routes,
                entities=entities, imports=imports, risks=[k for k, v in RISKS.items() if re.search(v, signatures, re.I)])


def batches(items):
    stream = iter(items)
    while group := list(islice(stream, BATCH)):
        yield group


def inventory(root, label, source, entries, commit=None, previous_id=None):
    safe_name(label)
    if "/" in label or SECRET.search(label) or label.startswith(".") or DENY.search(label):
        raise ValueError("项目名称不正确")
    if commit and not re.fullmatch(r"[a-fA-F0-9]{40}(?:[a-fA-F0-9]{24})?", commit):
        raise ValueError("基线提交应为完整提交哈希")
    rows, seen, size, count = [], set(), 0, 0
    if previous_id:
        previous, rows = load_input(root, previous_id)
        if previous.source != "directory" or previous.name != label or previous.commit != (commit or None):
            raise ValueError("目录分批导入必须使用相同的项目和提交")
        seen = {r["path"].casefold() for r in rows}
        size, count = previous.size, previous.count + previous.skipped
    for group in batches(entries):
        for name, read in group:
            count += 1
            if count > MAX_FILES:
                raise ValueError("项目文件超过 5000 个，请按模块导入")
            safe_name(name)
            if name.casefold() in seen:
                raise ValueError("项目包含重复路径")
            seen.add(name.casefold())
            if not eligible(name):
                continue
            data = read()
            if len(data) > MB:
                continue
            size += len(data)
            if size > 64 * MB:
                raise ValueError("项目文本超过 64 MiB，请按模块导入")
            row = describe(name, data)
            if row:
                rows.append(row)
    if not rows:
        raise ValueError("未找到可分析的项目文件，请检查格式、大小和排除规则")
    rows.sort(key=lambda row: row["path"])
    fingerprint = digest("".join(r["path"] + "\0" + r["sha256"] for r in rows).encode())
    risks = sorted({risk for r in rows for risk in r["risks"]})
    return save_input(root, label, source, size, fingerprint, rows, commit=commit or None, risks=risks,
                      skipped=count - len(rows), batches=(count + BATCH - 1) // BATCH)


def import_zip(root, name, data, commit=None):
    if not name.lower().endswith(".zip"):
        raise ValueError("项目压缩包必须为 ZIP")
    try:
        with ZipFile(io.BytesIO(data)) as archive:
            infos = archive_entries(archive)
            if not commit and re.fullmatch(rb"[a-fA-F0-9]{40}(?:[a-fA-F0-9]{24})?", archive.comment):
                commit = archive.comment.decode()
            def read(info):
                with archive.open(info) as stream:
                    return stream.read(MB + 1)
            return inventory(root, name, "zip", ((i.filename, lambda i=i: read(i)) for i in infos), commit)
    except (BadZipFile, RuntimeError, OSError, EOFError, NotImplementedError, zlib.error):
        raise ValueError("ZIP 已损坏或压缩格式不支持") from None


def import_directory(root, files, commit=None, previous_id=None):
    label = safe_name(files[0].filename).split("/")[0]
    def entries():
        for file in files:
            name = safe_name(file.filename)
            if not name.startswith(label + "/"):
                raise ValueError("目录文件必须来自同一个项目根目录")
            yield name[len(label)+1:], lambda file=file: file.stream.read(MB + 1)
    return inventory(root, label, "directory", entries(), commit, previous_id)


def summary(ref, rows):
    kinds = Counter(r["kind"] for r in rows)
    tech = Counter(t for r in rows for t in r["technology"])
    folders = sorted({r["path"].split("/")[0] for r in rows if "/" in r["path"]})
    return [
        f"基线 {ref.name} · 提交 {ref.commit or '未提供'} · SHA-256 {ref.sha256}",
        f"纳入 {ref.count} 个文件，分 {ref.batches} 批分析，跳过 {ref.skipped} 项",
        "技术栈线索 · " + ("、".join(t for t, _ in tech.most_common(12)) or "未识别"),
        "目录 · " + ("、".join(folders[:10]) or "根目录"),
        f"模块文件 {kinds['module']}，接口 {sum(len(r['routes']) for r in rows)}，数据模型 "
        f"{sum(len(r['entities']) for r in rows)}，测试 {kinds['test']}，文档 {kinds['doc']}",
    ]


def assess_project(ref, rows, query):
    """Rank direct matches, then trace imports one hop. Keep the complete inventory off the model path."""
    words = set(re.findall(r"[a-z0-9_]{3,}", query.lower()))
    for chinese, aliases in ALIASES.items():
        if chinese in query:
            words.update(aliases.split())
    words.update(re.findall(r"(?=([\u4e00-\u9fff]{2}))", query))
    def score(row):
        text = " ".join([row["path"], *row["routes"], *row["entities"]]).lower()
        tokens = set(re.findall(r"[a-z0-9]{3,}", text))
        tokens.update(re.findall(r"(?=([\u4e00-\u9fff]{2}))", text))
        return len(tokens.intersection(words))
    ranked = sorted(rows, key=score, reverse=True)
    modules = [r for r in ranked if r["kind"] == "module"]
    direct = [r for r in modules if score(r)]
    seeds = direct[:8] or modules[:3]
    names = {PurePosixPath(r["path"]).stem for r in seeds}
    imports = {key for r in seeds for key in r["imports"]}
    related = [r for r in modules if r not in seeds and
               (names.intersection(r["imports"]) or PurePosixPath(r["path"]).stem in imports)]
    candidates = (seeds + related)[:12]
    tests = [r["path"] for r in ranked if r["kind"] == "test" and (score(r) or names.intersection(r["imports"]))]
    routes = [route + " @ " + r["path"] for r in candidates for route in r["routes"]]
    entities = [e + " @ " + r["path"] for r in candidates for e in r["entities"]]
    modules_text = "、".join(r["path"] for r in candidates) or "未识别，请人工补充模块"
    reason = ("按需求关键词和直接依赖推断，需人工核对" if direct else
              "未找到直接匹配，仅列出候选入口，需人工确认影响边界")
    return ProjectImpact(status="assessed", reason=reason, baseline=summary(ref, rows), impact=[
        "候选模块 · " + modules_text,
        "接口 · " + ("、".join(routes[:8]) or "未识别直接受影响的接口，需核对调用方"),
        "数据模型 · " + ("、".join(entities[:8]) or "未识别直接受影响的数据模型，需核对持久化边界"),
        "兼容约束 · 保持现有调用方式、返回结构及存量数据可读" + ("，先扩展字段再迁移，保留回滚路径" if entities else ""),
        "回归范围 · " + ("、".join(tests[:8]) or "补充受影响模块的原有行为与新增场景测试"),
        "变更风险 · " + ("接口调用方不兼容；" if routes else "") + ("历史记录迁移失败；" if entities else "")
        + "静态分析可能遗漏动态依赖",
        "增量设计 · " + ("优先扩展 " + seeds[0]["path"] + " 的现有职责" if direct else "先确认改动入口")
        + ("，新增可选参数并复用 " + routes[0] if routes else "") + "，逐项验证原有行为后再替换调用方",
    ])
