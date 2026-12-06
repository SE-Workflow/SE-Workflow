"""通信网络模型：Agent 间交接（数据传输）延迟。

经典 HEFT 用处理器对之间的通信速率矩阵计算边的通信成本：同一处理器上
两个任务之间通信为 0，不同处理器之间按网络链路延迟计算。本模块把通信
建模成独立的 ``NetworkModel``，与计算资源解耦：

- 同 Agent 通信恒为 0；
- 异 Agent 默认回退到配置的固定通信成本，也可注入显式速率矩阵；
- 矩阵自动补对称链路，缺失项回退默认值，同时允许非对称覆盖。
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class NetworkModel:
    """Agent 间通信延迟模型。"""

    default_latency: float = 0.5
    # 显式链路延迟：(source, target) -> latency
    links: dict[tuple[str, str], float] = field(default_factory=dict)

    @classmethod
    def from_dict(
        cls,
        raw: dict | None,
        *,
        default_latency: float = 0.5,
    ) -> "NetworkModel":
        """从矩阵 dict 构建。

        支持两种形态：
        - 嵌套矩阵：``{"agent_a": {"agent_b": 1.2}}``（自动补对称项）；
        - 完整对象：``{"default": 0.5, "matrix": {...}}``。
        """
        if not raw:
            return cls(default_latency=default_latency)

        default = float(raw.get("default", default_latency))
        matrix = raw.get("matrix")
        if matrix is None:
            matrix = {key: value for key, value in raw.items() if key != "default"}

        links: dict[tuple[str, str], float] = {}
        if isinstance(matrix, dict):
            for source, row in matrix.items():
                if not isinstance(row, dict):
                    continue
                for target, latency in row.items():
                    source, target = str(source), str(target)
                    value = float(latency)
                    links[(source, target)] = value
                    # 通信链路默认对称：反向未显式给出时补同值
                    links.setdefault((target, source), value)
        return cls(default_latency=default, links=links)

    def latency(self, source: str, target: str) -> float:
        """返回 source → target 的通信延迟；同 Agent 为 0。"""
        if source == target:
            return 0.0
        return float(self.links.get((source, target), self.default_latency))

    def average_latency(self, agent_ids: list[str]) -> float:
        """所有 Agent 对（含自身=0）的平均通信延迟，用于 HEFT 静态 rank。"""
        if not agent_ids:
            return self.default_latency
        total = sum(
            self.latency(source, target)
            for source in agent_ids for target in agent_ids
        )
        return total / (len(agent_ids) ** 2)

    def to_dict(self) -> dict:
        return {
            "default": self.default_latency,
            "link_count": len(self.links),
        }
