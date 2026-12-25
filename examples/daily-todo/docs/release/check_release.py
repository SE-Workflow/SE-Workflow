"""T11 发布文档自检脚本。

校验 `docs/release/` 下 3 份发布文档是否满足 T11 验收标准：

1. 发布检查清单（`release-checklist.md`）包含：门禁表、发布物清单、环境/配置/数据/接口/
   限制/文档检查项、集成验证记录、需求覆盖核对、缺口登记、发布步骤、发布后检查；
2. 版本与兼容性说明（`version-and-compatibility.md`）包含：版本标识、环境兼容矩阵、
   数据/契约兼容性、已知限制、升级与降级路径；
3. 验收与回滚记录（`acceptance-and-rollback-record.md`）包含：验收基线、集成验证记录、
   需求覆盖核对、回滚触发条件与步骤、验收签字；
4. 三份文档中引用的仓库内路径真实存在（防止文档与代码脱节）；
5. 覆盖 6 条需求（FR-001~FR-005、NFR-001）、13 项门禁、9 条回滚触发条件、5 个签字角色。

用法（仓库根目录）：
    python docs/release/check_release.py
退出码 0 表示全部检查通过。
"""

from __future__ import annotations

import os
import re
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RELEASE_DIR = os.path.join(BASE_DIR, "docs", "release")

CHECKLIST = os.path.join(RELEASE_DIR, "release-checklist.md")
VERSION = os.path.join(RELEASE_DIR, "version-and-compatibility.md")
RECORD = os.path.join(RELEASE_DIR, "acceptance-and-rollback-record.md")

DOCS = (CHECKLIST, VERSION, RECORD)

REQUIREMENTS = ("FR-001", "FR-002", "FR-003", "FR-004", "FR-005", "NFR-001")

# 发布检查清单必备章节关键字
CHECKLIST_SECTIONS = (
    "发布门禁",
    "发布前检查清单",
    "集成验证记录",
    "需求覆盖核对",
    "发布步骤",
    "发布后检查",
    "交接说明",
)

# 版本与兼容性说明必备章节关键字
VERSION_SECTIONS = (
    "版本标识",
    "运行环境兼容性",
    "数据格式与契约兼容性",
    "已知限制",
    "升级与降级路径",
    "兼容性验证证据",
)

# 验收与回滚记录必备章节关键字
RECORD_SECTIONS = (
    "验收基线",
    "集成验证记录",
    "需求覆盖核对",
    "回滚",
    "验收签字",
)

# 发布门禁编号（13 项）
GATES = tuple("G-%d" % i for i in range(1, 14))

# 回滚触发条件编号（9 条）
ROLLBACK_TRIGGERS = tuple("R-%02d" % i for i in range(1, 10))

# 签字角色
SIGN_ROLES = ("Backend Agent", "Data Agent", "QA Agent", "PM Agent", "DevOps Agent")

# 门禁命令（必须出现在发布检查清单中）
GATE_COMMANDS = (
    "python -m pytest -q",
    "python tests/qa_startup_check.py",
    "python tests/smoke_server.py",
    "node tests/js/reminder_harness.js",
    "python docs/delivery/check_delivery.py",
    "python docs/design/check_design.py",
)

# 已知限制编号（L-01~L-08）
LIMITATIONS = tuple("L-%02d" % i for i in range(1, 9))

# 文档中引用的仓库路径（反引号包裹、含 / 或 .py/.md/.js/.css/.html/.txt 的片段）
PATH_RE = re.compile(r"`([A-Za-z0-9_./\-]+\.(?:py|md|js|css|html|txt|sql))`")
DIR_RE = re.compile(r"`((?:docs|tests|todo|static|templates|data)/[A-Za-z0-9_./\-]*)`")

# 运行时/备份产物：文档中作为「操作对象」出现，发布基线中不一定存在，跳过存在性校验
RUNTIME_ARTIFACTS = ("data/todo.db", "data/todo.db.bak")

# 文档中只写文件名（不带目录）时，按这些目录补全后再校验
SEARCH_DIRS = ("", "docs/release", "docs/delivery", "docs/design", "docs/evidence",
               "tests", "tests/js", "todo", "static", "templates", "data")


def resolve_repo_path(rel: str):
    """把文档中引用的路径解析为仓库内真实路径；找不到返回 None。"""
    rel = rel.replace("\\", "/").rstrip("/")
    if rel in RUNTIME_ARTIFACTS:
        return rel  # 运行时产物，视为合法引用
    candidates = [rel]
    if "/" not in rel:
        candidates += [d + "/" + rel if d else rel for d in SEARCH_DIRS if d]
    for cand in candidates:
        if os.path.exists(os.path.join(BASE_DIR, cand.replace("/", os.sep))):
            return cand
    return None


def read(path: str) -> str:
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


def check_sections(text: str, keywords, label: str, errors: list) -> None:
    for kw in keywords:
        if kw not in text:
            errors.append("%s 缺少必备章节/关键字：%s" % (label, kw))


def check_tokens(text: str, tokens, label: str, errors: list) -> None:
    for token in tokens:
        if token not in text:
            errors.append("%s 缺少：%s" % (label, token))


def collect_paths(text: str):
    paths = set()
    for m in PATH_RE.finditer(text):
        paths.add(m.group(1))
    for m in DIR_RE.finditer(text):
        paths.add(m.group(1).rstrip("/"))
    return paths


def main() -> int:
    errors: list = []
    infos: list = []

    for path in DOCS:
        if not os.path.isfile(path):
            errors.append("缺少发布文档：%s" % os.path.relpath(path, BASE_DIR))
    if errors:
        for e in errors:
            print("FAIL | %s" % e)
        return 1

    checklist = read(CHECKLIST)
    version = read(VERSION)
    record = read(RECORD)

    total_chars = len(checklist) + len(version) + len(record)
    infos.append("发布文档 3 份，合计 %d 字符" % total_chars)

    # 1) 必备章节
    check_sections(checklist, CHECKLIST_SECTIONS, "release-checklist.md", errors)
    check_sections(version, VERSION_SECTIONS, "version-and-compatibility.md", errors)
    check_sections(record, RECORD_SECTIONS, "acceptance-and-rollback-record.md", errors)

    # 2) 门禁编号与门禁命令
    check_tokens(checklist, GATES, "release-checklist.md", errors)
    check_tokens(checklist, GATE_COMMANDS, "release-checklist.md", errors)

    # 3) 回滚触发条件
    check_tokens(record, ROLLBACK_TRIGGERS, "acceptance-and-rollback-record.md", errors)

    # 4) 已知限制
    check_tokens(version, LIMITATIONS, "version-and-compatibility.md", errors)

    # 5) 需求覆盖（三份文档合计必须覆盖 6 条需求）
    combined = checklist + version + record
    for req in REQUIREMENTS:
        if req not in combined:
            errors.append("发布文档未覆盖需求：%s" % req)

    # 6) 签字角色
    for role in SIGN_ROLES:
        if role not in record:
            errors.append("验收记录缺少签字角色：%s" % role)

    # 7) 版本号一致
    for name, text in (("release-checklist.md", checklist),
                       ("version-and-compatibility.md", version),
                       ("acceptance-and-rollback-record.md", record)):
        if "v1.0.0" not in text:
            errors.append("%s 未标注版本号 v1.0.0" % name)

    # 8) 引用的仓库路径存在性
    all_paths = set()
    for text in (checklist, version, record):
        all_paths |= collect_paths(text)
    missing = []
    for rel in sorted(all_paths):
        if resolve_repo_path(rel) is None:
            missing.append(rel)
    if missing:
        errors.append("文档引用了不存在的仓库路径：%s" % ", ".join(missing))
    infos.append("校验仓库路径 %d 个，校验门禁命令 %d 条" % (len(all_paths), len(GATE_COMMANDS)))

    # 9) 关键结论关键字
    for kw in ("GO", "未关闭 P0", "未关闭验证缺口", "回滚"):
        if kw not in combined:
            errors.append("发布文档缺少关键结论关键字：%s" % kw)

    infos.append(
        "覆盖需求 %d 条，回滚触发条件 %d 条，签字角色 %d 个"
        % (len(REQUIREMENTS), len(ROLLBACK_TRIGGERS), len(SIGN_ROLES))
    )

    for line in infos:
        print("INFO | %s" % line)

    if errors:
        for e in errors:
            print("FAIL | %s" % e)
        print("发布文档自检失败：%d 项问题。" % len(errors))
        return 1

    print(
        "发布文档自检通过：3 份文档，%d 条需求，%d 项门禁，%d 条回滚触发条件，%d 个签字角色。"
        % (len(REQUIREMENTS), len(GATES), len(ROLLBACK_TRIGGERS), len(SIGN_ROLES))
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
