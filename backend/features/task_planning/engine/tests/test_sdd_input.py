"""M1 SDD Markdown 进入 M5 时的验收兼容回归。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

MODULE_ROOT = Path(__file__).resolve().parents[1]
if str(MODULE_ROOT) not in sys.path:
    sys.path.insert(0, str(MODULE_ROOT))

from taskplan_service.design_input import (  # noqa: E402
    prepare,
    semantic_checks,
    validate_input,
)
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


def test_v2_prepare_accepts_module1_sdd_as_standard_input() -> None:
    source = prepare(
        {
            "spec_text": SHARED_ACCEPTANCE,
            "source_name": "design-v001(1).md",
            "project_name": "待办应用",
        }
    )

    assert source["metadata"]["origin"] == "sdd"
    assert source["metadata"]["design_version"] == 1
    assert source["metadata"]["requirements_version"] == 1
    assert source["metadata"]["original_name"] == "design-v001(1).md"
    assert source["design_links"] == {"FR-001": ["DES-001", "DES-002"]}
    assert source["files"] == {"design-v001(1).md": SHARED_ACCEPTANCE}
    assert validate_input(source)["requirements"] == 1


def test_v2_prepare_rejects_malformed_module1_sdd_with_actionable_hint() -> None:
    malformed = (
        "# 软件设计规格 SDD-001\n\n"
        "## 模块划分\n\n"
        "### DES-001 登记\n\n"
        "**职责**\n\n"
        "- 只写了职责但没有关联需求与验收\n"
    )

    with pytest.raises(ValueError, match="模块 1 SDD 格式无效"):
        prepare({"spec_text": malformed, "source_name": "design-v001(1).md"})


def test_v2_prepare_rejects_non_sdd_markdown():
    other = """# Design

## Context

本系统提供本地待办服务。

## Requirements

### Requirement: FR-001 新增任务

System SHALL 允许用户新增任务并持久化。

#### Scenario: AC-FR-001-01

- **WHEN** 用户提交有效标题
- **THEN** 新任务出现在列表中
"""

    with pytest.raises(ValueError, match="请粘贴模块 1 SDD"):
        prepare(
            {
                "spec_text": other,
                "source_name": "design.md",
            }
        )


def test_v2_prepare_rejects_generic_markdown_with_explicit_format_error():
    with pytest.raises(ValueError, match="请粘贴模块 1 SDD 标准文档"):
        prepare(
            {
                "spec_text": "# Demo\n\n## 需求\n\n- FR-001 必须记录请求。\n验收：返回请求编号。\n",
                "source_name": "design.md",
            }
        )


def test_v2_semantic_checks_allow_shared_responsibility_between_requirements():
    shared = """# 软件设计规格 SDD-001

依据需求 SRS-001

## 模块划分

### DES-001 启动服务

**职责**

- 创建并启动本地服务，读取实际监听主机与端口并校验监听地址（FR-001、NFR-001）。

**接口**

- 输入启动参数，输出监听端口。

**依赖模块**

暂无记录。

**关联需求**

- FR-001
- NFR-001

**验收**

- AC-FR-001-01：启动服务并核对实际监听地址（FR-001）。
- AC-NFR-001-01：非法监听地址导致启动失败（NFR-001）。
"""

    source = prepare({"spec_text": shared, "source_name": "design-v001(1).md"})
    validate_input(source)
    semantic_checks(source)
    assert source["requirements"]["FR-001"]["statement"] == source["requirements"]["NFR-001"]["statement"]
