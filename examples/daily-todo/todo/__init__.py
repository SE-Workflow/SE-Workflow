"""每日待办 · 领域包。

模块划分（见 docs/design/01-architecture.md §2.2）：
- ``todo.db``      数据访问层：连接管理与建表
- ``todo.service`` 领域/服务层：业务规则、状态机、事务边界
"""

from . import db, service

__all__ = ["db", "service"]
