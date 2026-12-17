"""全仓质量门禁：依次运行平台引擎、M1 idea2req 与 M6 测试套件并汇总。

附带页面自检：frontend/templates/features/quality/testing.html 声称「用例数为当前收集值」，但数字是写死的。
这里把实际通过数与页面数字逐一比对，不一致就明确报出，避免页面长期谎报实时状态。
"""
import re
import sys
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
TEMPLATE = ROOT / "frontend" / "templates" / "features" / "quality" / "testing.html"
CLAIM = "用例数为当前收集值"


class _Counter:
    def __init__(self) -> None:
        self.passed = 0
        self.collected = 0

    def pytest_collection_modifyitems(self, items) -> None:
        # 页面标称的是「用例数」，即收集到的用例，跳过与 xfail 也算在内。
        self.collected = len(items)

    def pytest_runtest_logreport(self, report) -> None:
        if report.when == "call" and report.passed:
            self.passed += 1


def page_counts() -> dict[str, int]:
    if not TEMPLATE.is_file():
        return {}
    text = TEMPLATE.read_text(encoding="utf-8")
    return {label: int(number) for number, label in
            re.findall(r"<b>(\d+)</b><span>([^<]+)</span>", text)}


def main() -> int:
    failed = False
    actual: dict[str, int] = {}
    passed_counts: dict[str, int] = {}
    for name, paths, label in SUITES:
        shown = ", ".join(str(path.relative_to(ROOT)) for path in paths)
        print(f"\n=== {name}  {shown} ===")
        counter = _Counter()
        failed = failed or pytest.main([*[str(path) for path in paths], "-q", "--no-header",
                                        "-p", "no:cacheprovider"], plugins=[counter]) != 0
        actual[label] = counter.collected
        passed_counts[label] = counter.passed

    declared = page_counts()
    if declared:
        total = sum(actual.values())
        drift = [(label, declared[label], actual[label]) for label in actual
                 if label in declared and declared[label] != actual[label]]
        if "合计用例" in declared and declared["合计用例"] != total:
            drift.append(("合计用例", declared["合计用例"], total))
        if drift:
            claims_live = CLAIM in TEMPLATE.read_text(encoding="utf-8")
            print("\n页面自检：frontend/templates/features/quality/testing.html 数字与实际不符"
                  + ("（且页面标称「" + CLAIM + "」）" if claims_live else ""))
            for label, shown, real in drift:
                print(f"  · {label}：页面 {shown}，实际 {real}")
        else:
            print("\n页面自检：testing.html 数字与实际一致")
        skipped = sum(actual.values()) - sum(passed_counts.values())
        if skipped:
            print(f"说明：共收集 {sum(actual.values())} 例，其中 {skipped} 例未实际执行"
                  f"（默认跳过的真实模式冒烟与已记录缺陷的 xfail）")

    print("\n门禁结果：" + ("全部通过" if not failed else "存在失败，禁止合入"))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
