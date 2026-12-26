"""全仓质量门禁：依次运行平台引擎、M1 idea2req、M5 与 M6 测试套件并汇总。

同时把本次门禁的收集数、通过数、跳过数和门禁结果写入
data/quality_gate/latest.json，供测试与质量页面展示最近一次真实结果。
"""
import json
import sys
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SUITES = [
    (
        "平台与 V5 引擎",
        (ROOT / "tests" / "platform", ROOT / "tests" / "vendor"),
        "平台与 V5 引擎",
    ),
    (
        "M1 idea2req",
        (ROOT / "backend" / "features" / "design_spec" / "engine" / "tests",),
        "M1 需求分析",
    ),
    (
        "M5 任务分解与编排",
        (ROOT / "backend" / "features" / "task_planning" / "engine" / "tests",),
        "M5 任务分解与编排",
    ),
    ("M6 测试模块", (ROOT / "tests" / "quality_gate",), "M6 测试模块"),
]
SUMMARY_FILE = ROOT / "data" / "quality_gate" / "latest.json"


class _Counter:
    def __init__(self) -> None:
        self.passed = 0
        self.collected = 0
        self.failed = 0
        self.skipped = 0

    def pytest_collection_modifyitems(self, items) -> None:
        # 页面标称的是「用例数」，即收集到的用例，跳过与 xfail 也算在内。
        self.collected = len(items)

    def pytest_runtest_logreport(self, report) -> None:
        # 失败与错误都要计入 failed，否则会被算成「跳过」，页面统计失真。
        if report.failed:
            self.failed += 1
        elif report.skipped:
            self.skipped += 1
        elif report.when == "call" and report.passed:
            self.passed += 1


def main() -> int:
    failed = False
    suites: list[dict] = []
    for name, paths, label in SUITES:
        shown = ", ".join(str(path.relative_to(ROOT)) for path in paths)
        print(f"\n=== {name}  {shown} ===")
        counter = _Counter()
        code = pytest.main([*[str(path) for path in paths], "-q", "--no-header",
                            "-p", "no:cacheprovider"], plugins=[counter])
        failed = failed or code != 0
        suites.append({
            "name": name, "label": label,
            "collected": counter.collected, "passed": counter.passed,
            "failed": counter.failed, "skipped": counter.skipped,
        })
        print(f"{name}：收集 {counter.collected}，通过 {counter.passed}，"
              f"失败 {counter.failed}，跳过 {counter.skipped}")

    summary = {
        "schema_version": 1,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "suites": suites,
        "total_collected": sum(suite["collected"] for suite in suites),
        "total_passed": sum(suite["passed"] for suite in suites),
        "total_failed": sum(suite["failed"] for suite in suites),
        "total_skipped": sum(suite["skipped"] for suite in suites),
        # 兼容旧字段：历史上 skipped 表示「未通过」，会把失败也算进去
        "skipped": sum(suite["skipped"] for suite in suites),
        "failed": failed,
    }
    try:
        SUMMARY_FILE.parent.mkdir(parents=True, exist_ok=True)
        SUMMARY_FILE.write_text(
            json.dumps(summary, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"\n门禁统计已写入 {SUMMARY_FILE.relative_to(ROOT)}")
    except OSError as exc:
        print(f"\n门禁统计写入失败：{exc}")

    print("\n门禁结果：" + ("全部通过" if not failed else "存在失败，禁止合入"))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
