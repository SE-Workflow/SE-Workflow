"""T10 交付文档自检脚本。

校验 `docs/delivery/README.md`（交付文档）与
`docs/delivery/requirements-traceability.md`（需求追溯索引）是否满足 T10 验收标准：

1. 交付文档已写入工作区，且包含 6 个必备章节：
   安装/构建、配置项、外部接口、运行限制、错误处理、验证入口；
2. 需求追溯索引覆盖 6 条需求（FR-001~FR-005、NFR-001）与 15 条验收标准；
3. 两份文档中引用的仓库内路径真实存在（防止文档与代码脱节）；
4. 追溯索引中引用的测试用例方法名真实存在于 `tests/` 中（防止追溯失真）。

用法（仓库根目录）：
    python docs/delivery/check_delivery.py
退出码 0 表示全部检查通过。
"""

from __future__ import annotations

import os
import re
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DELIVERY_DIR = os.path.join(BASE_DIR, "docs", "delivery")
README = os.path.join(DELIVERY_DIR, "README.md")
TRACE = os.path.join(DELIVERY_DIR, "requirements-traceability.md")

REQUIREMENTS = ("FR-001", "FR-002", "FR-003", "FR-004", "FR-005", "NFR-001")

# 交付文档必备章节（标题关键字）
REQUIRED_SECTIONS = (
    "安装与构建",
    "配置项",
    "外部接口",
    "运行限制",
    "错误处理",
    "验证入口",
)

# 交付文档必须出现的可执行命令（未参与开发的人按此复现）
REQUIRED_COMMANDS = (
    "python app.py",
    "pip install -r requirements.txt",
    "python -m pytest -q",
    "python tests/qa_startup_check.py",
    "python tests/smoke_server.py",
    "node tests/js/reminder_harness.js",
    "python docs/delivery/check_delivery.py",
)

# 交付文档必须说明的配置项
REQUIRED_CONFIG = ("TODO_DB_PATH", "TODO_HOST", "TODO_PORT", "data/todo.db", "reminderPollMs")

# 交付文档必须说明的接口路径
REQUIRED_ENDPOINTS = (
    "/api/tasks",
    "/api/tasks/<id>",
    "/api/tasks/<id>/completion",
    "/api/reminders/due",
    "/api/tasks/<id>/remind-ack",
    "/api/reminders/consume-expired",
)

# 交付文档必须说明的错误码
REQUIRED_ERROR_CODES = (
    "VALIDATION_ERROR",
    "BAD_REQUEST",
    "NOT_FOUND",
    "METHOD_NOT_ALLOWED",
    "STORAGE_ERROR",
)

# 追溯索引必须引用的证据文档
REQUIRED_EVIDENCE = (
    "docs/evidence/T02-fr001-evidence.md",
    "docs/evidence/T03-fr002-evidence.md",
    "docs/evidence/T04-fr003-evidence.md",
    "docs/evidence/T05-fr004-evidence.md",
    "docs/evidence/T07-fr005-evidence.md",
    "docs/evidence/T08-fr005-test-report.md",
    "docs/evidence/T09-acceptance-cases.md",
    "docs/evidence/T09-verification-report.md",
)

# 追溯索引必须引用的测试文件
REQUIRED_TEST_FILES = (
    "tests/test_tasks_api.py",
    "tests/test_completion.py",
    "tests/test_reminders.py",
    "tests/test_reminder_frontend.py",
    "tests/test_persistence.py",
    "tests/test_fr004_persistence.py",
    "tests/test_nfr001_stack.py",
    "tests/test_page.py",
    "tests/test_readme.py",
    "tests/test_qa_acceptance.py",
)

# 追溯索引必须覆盖的验收标准编号（AC-01 ~ AC-34，含 AC-03b）
REQUIRED_AC = tuple(
    ["AC-01", "AC-02", "AC-03", "AC-03b", "AC-04", "AC-05", "AC-06", "AC-07", "AC-08",
     "AC-09", "AC-10", "AC-11", "AC-12", "AC-13", "AC-14", "AC-15", "AC-16", "AC-17",
     "AC-18", "AC-19", "AC-20", "AC-21", "AC-22", "AC-23", "AC-24", "AC-25", "AC-26",
     "AC-27", "AC-28", "AC-29", "AC-30", "AC-31", "AC-32", "AC-33", "AC-34"]
)

# 追溯索引必须覆盖的 TC 编号（DD-02 §6）
REQUIRED_TC = tuple(f"TC-{i:02d}" for i in range(1, 20))

# 文档中出现的仓库内路径（反引号包裹）——用于存在性校验
PATH_RE = re.compile(r"`([A-Za-z0-9_./-]+\.(?:py|md|js|css|html|sql|txt|db))`")
# 追溯索引中引用的测试方法名
TEST_METHOD_RE = re.compile(r"`(test_[a-z0-9_]+)`")


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def _check(condition: bool, message: str, failures: list[str]) -> None:
    if not condition:
        failures.append(message)


def _check_paths(text: str, label: str, failures: list[str]) -> int:
    """文档中反引号包裹的仓库内路径必须真实存在。返回检查的路径数。"""
    checked = 0
    for rel in sorted(set(PATH_RE.findall(text))):
        # 跳过明显是示例/占位/运行期生成的路径
        if rel.startswith(("data/", "D:", "/tmp")) or rel.endswith(".bak"):
            continue
        if rel in ("data/todo.db",):
            continue
        # 文档中可能只写文件名（如 `app.js`），此时按 static/ 下的静态资源解析
        if "/" not in rel and os.path.exists(os.path.join(BASE_DIR, "static", rel)):
            continue
        checked += 1
        if not os.path.exists(os.path.join(BASE_DIR, rel)):
            failures.append(f"{label} 引用的路径不存在：{rel}")
    return checked


def _collect_test_methods() -> set[str]:
    """收集 tests/ 下所有 test_ 方法名（含 Node 夹具中的断言名不参与）。"""
    names: set[str] = set()
    tests_dir = os.path.join(BASE_DIR, "tests")
    for root, _dirs, files in os.walk(tests_dir):
        for name in files:
            if not name.endswith(".py"):
                continue
            with open(os.path.join(root, name), encoding="utf-8") as fh:
                names.update(re.findall(r"def (test_[A-Za-z0-9_]+)", fh.read()))
    return names


def main() -> int:
    failures: list[str] = []
    notes: list[str] = []

    for path in (README, TRACE):
        if not os.path.isfile(path):
            print(f"FAIL | 缺少交付文档：{os.path.relpath(path, BASE_DIR)}")
            return 1

    readme = _read(README)
    trace = _read(TRACE)

    # ---------- 1. 交付文档必备章节 ----------
    headings = re.findall(r"^#{1,3} .*$", readme, flags=re.MULTILINE)
    for section in REQUIRED_SECTIONS:
        _check(
            any(section in h for h in headings),
            f"交付文档缺少章节：{section}",
            failures,
        )

    # ---------- 2. 可执行命令 ----------
    for cmd in REQUIRED_COMMANDS:
        _check(cmd in readme, f"交付文档缺少可执行命令：{cmd}", failures)

    # ---------- 3. 配置项 / 接口 / 错误码 ----------
    for item in REQUIRED_CONFIG:
        _check(item in readme, f"交付文档缺少配置项说明：{item}", failures)
    for item in REQUIRED_ENDPOINTS:
        _check(item in readme, f"交付文档缺少接口说明：{item}", failures)
    for item in REQUIRED_ERROR_CODES:
        _check(item in readme, f"交付文档缺少错误码说明：{item}", failures)

    # ---------- 4. 需求覆盖 ----------
    for req in REQUIREMENTS:
        _check(req in readme, f"交付文档未提及需求 {req}", failures)
        _check(req in trace, f"追溯索引未覆盖需求 {req}", failures)

    # ---------- 5. 追溯索引：证据文档 / 测试文件 / AC / TC ----------
    for rel in REQUIRED_EVIDENCE:
        _check(rel in trace, f"追溯索引未引用证据文档：{rel}", failures)
        _check(os.path.exists(os.path.join(BASE_DIR, rel)), f"证据文档不存在：{rel}", failures)
    for rel in REQUIRED_TEST_FILES:
        _check(rel in trace, f"追溯索引未引用测试文件：{rel}", failures)
        _check(os.path.exists(os.path.join(BASE_DIR, rel)), f"测试文件不存在：{rel}", failures)
    for ac in REQUIRED_AC:
        _check(ac in trace, f"追溯索引未覆盖验收用例 {ac}", failures)
    for tc in REQUIRED_TC:
        _check(tc in trace, f"追溯索引未覆盖测试用例编号 {tc}", failures)

    # ---------- 6. 引用的仓库路径真实存在 ----------
    checked_paths = _check_paths(readme, "交付文档", failures)
    checked_paths += _check_paths(trace, "追溯索引", failures)

    # ---------- 7. 追溯索引引用的测试方法名真实存在 ----------
    known_methods = _collect_test_methods()
    referenced = sorted(set(TEST_METHOD_RE.findall(trace)))
    for method in referenced:
        _check(method in known_methods, f"追溯索引引用的测试方法不存在：{method}", failures)

    # ---------- 8. 交付文档必须给出升级/回滚步骤 ----------
    for keyword in ("升级", "回滚", "备份"):
        _check(keyword in readme, f"交付文档缺少「{keyword}」步骤", failures)

    notes.append(f"交付文档 {len(readme)} 字符，追溯索引 {len(trace)} 字符")
    notes.append(f"校验仓库路径 {checked_paths} 个，校验测试方法名 {len(referenced)} 个")
    notes.append(f"覆盖需求 {len(REQUIREMENTS)} 条，验收用例 {len(REQUIRED_AC)} 条，TC 编号 {len(REQUIRED_TC)} 条")

    if failures:
        for item in failures:
            print(f"FAIL | {item}")
        print(f"交付文档自检失败：{len(failures)} 项")
        return 1

    for note in notes:
        print(f"INFO | {note}")
    print(
        "交付文档自检通过：2 份文档，6 条需求，"
        f"{len(REQUIRED_SECTIONS)} 个必备章节，{len(REQUIRED_AC)} 条验收用例，"
        f"{len(REQUIRED_TC)} 条 TC 编号。"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
