"""全仓质量门禁：依次运行平台引擎、M1 idea2req 与 M6 测试套件并汇总。"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SUITES = [
    ("平台与 V5 引擎", ROOT / "tests"),
    ("M1 idea2req", ROOT / "01idea2req_project" / "tests"),
    ("M6 测试模块", ROOT / "06testing_project" / "tests"),
]


def main() -> int:
    failed = False
    for name, path in SUITES:
        print(f"\n=== {name}  {path.relative_to(ROOT)} ===")
        code = pytest.main([str(path), "-q", "--no-header", "-p", "no:cacheprovider"])
        failed = failed or code != 0
    print("\n门禁结果：" + ("全部通过" if not failed else "存在失败，禁止合入"))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
