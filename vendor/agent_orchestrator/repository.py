"""编排计划持久化仓储：抽象接口 + 内存 / 文件两种实现。

零第三方依赖，文件实现仅使用标准库，支持：
- 统一的 CRUD 接口，便于在测试（内存）与生产（文件）之间无缝替换；
- 文件原子写入（临时文件 + ``os.replace``），避免进程中断产生半截 JSON；
- 严格的标识符校验，杜绝路径穿越（path traversal）。
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from abc import ABC, abstractmethod

from .exceptions import PlanNotFoundError, RepositoryError
from .models import OrchestrationPlan

# 只允许文件名安全字符，禁止路径分隔符与 ".."，防止路径穿越。
_SAFE_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]+$")


def validate_plan_id(plan_id: str) -> str:
    """校验计划标识符可安全用于文件名。"""
    if not isinstance(plan_id, str) or not plan_id:
        raise RepositoryError("计划 ID 不能为空")
    if plan_id in {".", ".."} or not _SAFE_ID_PATTERN.match(plan_id):
        raise RepositoryError(
            f"计划 ID 非法：{plan_id!r}（仅允许字母、数字、点、下划线、连字符）"
        )
    return plan_id


class PlanRepository(ABC):
    """编排计划仓储的抽象接口。"""

    @abstractmethod
    def save(self, plan: OrchestrationPlan, plan_id: str) -> None:
        """新建或覆盖一个计划。"""

    @abstractmethod
    def get(self, plan_id: str) -> OrchestrationPlan:
        """按 ID 读取计划，不存在时抛 :class:`PlanNotFoundError`。"""

    @abstractmethod
    def delete(self, plan_id: str) -> bool:
        """删除计划，返回是否删除了已存在的记录。"""

    @abstractmethod
    def list_ids(self) -> list[str]:
        """列出全部已存储的计划 ID。"""

    def exists(self, plan_id: str) -> bool:
        """判断计划是否存在。"""
        return plan_id in self.list_ids()


class InMemoryPlanRepository(PlanRepository):
    """进程内仓储，主要用于单元测试与临时运行。"""

    def __init__(self) -> None:
        self._store: dict[str, OrchestrationPlan] = {}

    def save(self, plan: OrchestrationPlan, plan_id: str) -> None:
        validate_plan_id(plan_id)
        self._store[plan_id] = plan

    def get(self, plan_id: str) -> OrchestrationPlan:
        validate_plan_id(plan_id)
        try:
            return self._store[plan_id]
        except KeyError:
            raise PlanNotFoundError(plan_id) from None

    def delete(self, plan_id: str) -> bool:
        validate_plan_id(plan_id)
        if plan_id in self._store:
            del self._store[plan_id]
            return True
        return False

    def list_ids(self) -> list[str]:
        return sorted(self._store.keys())


class FilePlanRepository(PlanRepository):
    """基于文件系统的仓储：每个计划存为目录下的 ``{plan_id}.json``。"""

    def __init__(self, base_dir: str) -> None:
        self.base_dir = os.path.abspath(base_dir)
        # 串行化同一仓储内的写操作，避免多线程并发保存/删除时互相覆盖。
        self._lock = threading.Lock()
        os.makedirs(self.base_dir, exist_ok=True)

    def _path_for(self, plan_id: str) -> str:
        validate_plan_id(plan_id)
        return os.path.join(self.base_dir, f"{plan_id}.json")

    def save(self, plan: OrchestrationPlan, plan_id: str) -> None:
        with self._lock:
            target = self._path_for(plan_id)
            directory = os.path.dirname(target)
            # 同目录临时文件 + 原子替换，保证不会留下写一半的 JSON。
            fd, tmp_path = tempfile.mkstemp(
                prefix=f".{plan_id}.", suffix=".tmp", dir=directory
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump(plan.to_dict(), handle, ensure_ascii=False, indent=2)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(tmp_path, target)
            except OSError as exc:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
                raise RepositoryError(f"写入计划 {plan_id} 失败：{exc}") from exc

    def get(self, plan_id: str) -> OrchestrationPlan:
        path = self._path_for(plan_id)
        if not os.path.exists(path):
            raise PlanNotFoundError(plan_id)
        try:
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, json.JSONDecodeError) as exc:
            raise RepositoryError(f"读取计划 {plan_id} 失败：{exc}") from exc
        return OrchestrationPlan.from_dict(data)

    def delete(self, plan_id: str) -> bool:
        with self._lock:
            path = self._path_for(plan_id)
            if os.path.exists(path):
                os.remove(path)
                return True
            return False

    def list_ids(self) -> list[str]:
        ids: list[str] = []
        for name in os.listdir(self.base_dir):
            if name.endswith(".json") and not name.startswith("."):
                ids.append(name[: -len(".json")])
        return sorted(ids)
