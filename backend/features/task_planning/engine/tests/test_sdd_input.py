"""M1 SDD Markdown 进入 M5 时的验收兼容回归。"""

from __future__ import annotations

import sys
from pathlib import Path

MODULE_ROOT = Path(__file__).resolve().parents[1]
if str(MODULE_ROOT) not in sys.path:
    sys.path.insert(0, str(MODULE_ROOT))

from taskplan_service.sdd_input import parse_module1_sdd  # noqa: E402


SHARED_ACCEPTANCE = """# 软件设计规格 SDD-001

依据需求 SRS-001 · Mock

## 模块划分

### DES-001 登记

**职责**

- 校验登记输入

**接口**

- 接收登记请求

**依赖模块**

暂无记录。

**关联需求**

- FR-001

**验收**

- AC-FR-001-01：按 README 执行本地测试并以退出码 0 判定通过。

### DES-002 审批

**职责**

- 处理登记审批

**接口**

- 接收审批请求

**依赖模块**

- DES-001

**关联需求**

- FR-001

**验收**

- AC-FR-001-01：在交付环境中执行 README 的自动化测试，退出码为 0。
"""

M1_NORMALIZED_ACCEPTANCE = """# 软件设计规格 SDD-001

依据需求 SRS-001 · Mock

## 模块划分

### DES-001 登记

**职责**

- 校验登记输入

**接口**

- 接收登记请求

**依赖模块**

暂无记录。

**关联需求**

- FR-001

**验收**

- AC-FR-001-01：按姓名查询时只显示当前未归还的物品。
- AC-FR-001-01（模块验收补充）：模块一检查登记时的输入校验。

### DES-002 审批

**职责**

- 处理登记审批

**接口**

- 接收审批请求

**依赖模块**

- DES-001

**关联需求**

- FR-001

**验收**

- AC-FR-001-01：按姓名查询时只显示当前未归还的物品。
- AC-FR-001-01（模块验收补充）：模块二检查审批后的状态展示。
"""


def test_duplicate_module_acceptance_definitions_are_merged() -> None:
    sdd = parse_module1_sdd(SHARED_ACCEPTANCE, source_name="SDD-001.md")

    assert sdd is not None
    requirement = sdd.spec["requirements"][0]
    assert requirement["requirement_id"] == "FR-001"
    tests = requirement["tests"]
    assert [test["id"] for test in tests] == ["AC-FR-001-01"]
    assert "按 README 执行本地测试" in tests[0]["text"]
    assert "在交付环境中执行 README" in tests[0]["text"]


def test_m1_canonical_acceptance_and_supplements_are_one_scenario() -> None:
    sdd = parse_module1_sdd(M1_NORMALIZED_ACCEPTANCE, source_name="SDD-001.md")

    assert sdd is not None
    tests = sdd.spec["requirements"][0]["tests"]
    assert [test["id"] for test in tests] == ["AC-FR-001-01"]
    assert "模块一检查登记时的输入校验" in tests[0]["text"]
    assert "模块二检查审批后的状态展示" in tests[0]["text"]
