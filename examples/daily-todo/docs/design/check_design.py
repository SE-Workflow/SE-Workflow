"""设计工作包自检脚本（T01）。

校验 docs/design 下的设计交付物是否完整、是否覆盖全部需求、
接口清单是否与契约一致。运行方式：

    python docs/design/check_design.py
"""

import os
import re
import sys

BASE = os.path.dirname(os.path.abspath(__file__))

REQUIRED_FILES = [
    "README.md",
    "01-architecture.md",
    "02-api-contract.md",
    "03-data-and-state.md",
    "04-review-record.md",
]

REQUIRED_REQS = ["FR-001", "FR-002", "FR-003", "FR-004", "FR-005", "NFR-001"]

REQUIRED_ENDPOINTS = [
    "GET /api/tasks",
    "POST /api/tasks",
    "GET /api/tasks/<int:id>",
    "PUT /api/tasks/<int:id>",
    "DELETE /api/tasks/<int:id>",
    "PATCH /api/tasks/<int:id>/completion",
    "GET /api/reminders/due",
    "POST /api/tasks/<int:id>/remind-ack",
    "POST /api/reminders/consume-expired",
]

REQUIRED_TERMS = [
    "reminded_at",
    "remind_at",
    "completed",
    "127.0.0.1:5050",
    "data/todo.db",
    "VALIDATION_ERROR",
    "NOT_FOUND",
    "STORAGE_ERROR",
    "CREATE TABLE IF NOT EXISTS tasks",
]


def main() -> int:
    errors = []
    texts = {}

    for name in REQUIRED_FILES:
        path = os.path.join(BASE, name)
        if not os.path.isfile(path):
            errors.append("缺少交付文件: %s" % name)
            continue
        with open(path, encoding="utf-8") as fh:
            content = fh.read()
        texts[name] = content
        if len(content.strip()) < 200:
            errors.append("文件内容过短，疑似不完整: %s" % name)

    all_text = "\n".join(texts.values())

    for req in REQUIRED_REQS:
        if req not in all_text:
            errors.append("需求未被设计覆盖: %s" % req)

    for ep in REQUIRED_ENDPOINTS:
        if ep not in all_text:
            errors.append("接口契约缺失: %s" % ep)

    for term in REQUIRED_TERMS:
        if term not in all_text:
            errors.append("关键契约术语缺失: %s" % term)

    # 评审记录必须包含检查项与结论
    review = texts.get("04-review-record.md", "")
    for marker in ["通过", "R-01", "已知限制", "变更记录"]:
        if marker not in review:
            errors.append("评审记录缺少要素: %s" % marker)

    # 追溯矩阵必须逐条列出 6 条需求
    arch = texts.get("01-architecture.md", "")
    for req in REQUIRED_REQS:
        if not re.search(r"\|\s*%s" % re.escape(req), arch):
            errors.append("追溯矩阵缺少需求行: %s" % req)

    if errors:
        print("设计自检失败：")
        for err in errors:
            print("  - %s" % err)
        return 1

    print("设计自检通过：%d 个交付文件，%d 条需求，%d 个接口，%d 项关键术语。"
          % (len(texts), len(REQUIRED_REQS), len(REQUIRED_ENDPOINTS), len(REQUIRED_TERMS)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
