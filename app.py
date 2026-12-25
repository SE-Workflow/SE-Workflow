"""SE Workflow Studio 根启动入口。

保留 `python app.py` 的启动方式；实际 Flask 应用位于
`backend/app/main.py`。
"""

from __future__ import annotations

from backend.app.main import app, main

__all__ = ["app", "main"]

if __name__ == "__main__":
    main()
