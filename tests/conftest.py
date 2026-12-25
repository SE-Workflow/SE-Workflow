"""测试路径引导：让平台测试能够找到仓库根与 vendored 引擎。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for path in (ROOT, ROOT / "vendor"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))
