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

    def __post_init__(self) -> None:
        if float(self.default_latency) < 0:
            raise ValueError("网络默认延迟不能为负数")
        for source, target in self.links:
            if not str(source).strip() or not str(target).strip():
                raise ValueError("网络链路的 source/target 不能为空")
        for value in self.links.values():
            if float(value) < 0:
                raise ValueError("网络链路延迟不能为负数")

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
        if default < 0 or default != default:
            raise ValueError("网络默认延迟不能为负数")
        matrix = raw.get("matrix")
        if matrix is None:
            matrix = {
                key: value for key, value in raw.items()
                if key not in {"default", "links", "link_count", "matrix"}
            }

        links: dict[tuple[str, str], float] = {}
        raw_links = raw.get("links")
        if isinstance(raw_links, list):
            for item in raw_links:
                if not isinstance(item, dict):
                    continue
                source = str(item.get("source") or "").strip()
                target = str(item.get("target") or "").strip()
                if not source or not target:
                    continue
                value = float(item.get("latency", default))
                if value < 0 or value != value:
                    raise ValueError("网络链路延迟不能为负数")
                links[(source, target)] = value
                links.setdefault((target, source), value)
        if isinstance(matrix, dict):
            for source, row in matrix.items():
                if not isinstance(row, dict):
                    continue
                for target, latency in row.items():
                    source, target = str(source), str(target)
                    value = float(latency)
                    if value < 0 or value != value:
                        raise ValueError("网络链路延迟不能为负数")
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
        """所有不同 Agent 对的平均通信延迟，用于 HEFT 静态 rank。

        自身延迟恒为 0，不能放进分母：否则 n 个 Agent 的平均延迟会被
        自身对稀释，rank 随 Agent 数量变化而系统性偏小。
        """
        if not agent_ids:
            return self.default_latency
        pairs = [
            self.latency(source, target)
            for source in agent_ids for target in agent_ids
            if source != target
        ]
        if not pairs:
            return 0.0
        return sum(pairs) / len(pairs)

    def to_dict(self) -> dict:
        return {
            "default": self.default_latency,
            # 不能再只写 link_count：重新加载时无法恢复显式链路。
            "links": [
                {"source": source, "target": target, "latency": latency}
                for (source, target), latency in sorted(self.links.items())
            ],
        }
