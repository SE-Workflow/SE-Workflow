"""可选插件层。

核心包只暴露设计规格 → 四件套的确定性链路。模型复核、可视化、
PDF/DOCX 输入都从这里按需加载；它们不改变核心计划格式，也不应成为
``import spec2plan`` 的必需依赖。

Web 工作台统一由 SE-Workflow 主平台提供；本包不再维护第二个独立
Web 服务，避免两套 UI、两套状态和两套排期口径。
"""

from __future__ import annotations

from importlib.util import find_spec
from typing import Any, Callable


def model_review_available() -> bool:
    return find_spec("cryptography") is not None


def documents_available() -> bool:
    return find_spec("pypdf") is not None or find_spec("docx") is not None


def load_callable(module: str, attribute: str) -> Callable[..., Any]:
    """按需导入插件入口，导入失败时给出安装提示而不是污染核心启动。"""
    import importlib

    try:
        loaded = importlib.import_module(module)
    except ImportError as exc:
        raise RuntimeError(
            f"可选插件 {module} 未安装或缺少依赖；请安装对应的可选依赖组。"
        ) from exc
    return getattr(loaded, attribute)
