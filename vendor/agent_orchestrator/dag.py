"""DAG 引擎：依赖图的构建、校验与结构计算。

对应工业界 Airflow / Temporal / Argo 的 DAG 语义层，只负责图结构本身，
不涉及业务调度决策。提供：

- 边的清洗（悬空引用、自环、重复边）与诊断；
- DFS 三色环检测（返回具体环路径）；
- Kahn 拓扑排序；
- 最长路径分层（hierarchical level）；
- 传递规约（transitive reduction，等价去冗余）；
- 可达性查询与根 / 汇节点识别。
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from enum import Enum
from typing import Iterable, Optional

from .exceptions import CyclicDependencyError


class _Color(Enum):
    WHITE = 0  # 未访问
    GRAY = 1   # 在当前 DFS 栈中
    BLACK = 2  # 已完成


@dataclass
class RejectedEdge:
    """构建 DAG 时被丢弃的边及原因。"""

    source: str
    target: str
    reason: str


class DAG:
    """有向无环图的不可变结构视图（构建后节点与边不再变化）。"""

    def __init__(
        self,
        node_ids: Iterable[str],
        edges: Iterable[tuple[str, str]],
    ) -> None:
        self.nodes: list[str] = [str(n) for n in node_ids]
        self._node_set: set[str] = set(self.nodes)
        self._successors: dict[str, list[str]] = {n: [] for n in self.nodes}
        self._predecessors: dict[str, list[str]] = {n: [] for n in self.nodes}

        seen: set[tuple[str, str]] = set()
        self.rejected: list[RejectedEdge] = []
        for source, target in edges:
            source, target = str(source), str(target)
            if source not in self._node_set or target not in self._node_set:
                self.rejected.append(RejectedEdge(source, target, "引用了不存在的任务"))
                continue
            if source == target:
                self.rejected.append(RejectedEdge(source, target, "自环"))
                continue
            pair = (source, target)
            if pair in seen:
                self.rejected.append(RejectedEdge(source, target, "重复边"))
                continue
            seen.add(pair)
            self._successors[source].append(target)
            self._predecessors[target].append(source)

        self.edges: list[tuple[str, str]] = [
            (u, v) for u in self.nodes for v in self._successors[u]
        ]

    # ------------------------------------------------------------------ 构建
    @classmethod
    def safe_build(
        cls,
        node_ids: Iterable[str],
        raw_edges: Iterable,
    ) -> tuple["DAG", list[RejectedEdge]]:
        """从松散边（tuple 或带 from/to 的对象）构建，返回 (DAG, 被丢弃的边)。

        环不会在构建时抛错，调用方应显式调用 :meth:`find_cycle` 决定处理方式；
        也可使用 :meth:`build_acyclic` 获得自动去环的 DAG。
        """
        normalized: list[tuple[str, str]] = []
        for edge in raw_edges:
            if isinstance(edge, (tuple, list)) and len(edge) >= 2:
                normalized.append((str(edge[0]), str(edge[1])))
            elif hasattr(edge, "source") and hasattr(edge, "target"):
                normalized.append((str(edge.source), str(edge.target)))
            elif isinstance(edge, dict):
                normalized.append(
                    (str(edge.get("from") or edge.get("source")),
                     str(edge.get("to") or edge.get("target")))
                )
        dag = cls(node_ids, normalized)
        return dag, dag.rejected

    @classmethod
    def build_acyclic(
        cls,
        node_ids: Iterable[str],
        raw_edges: Iterable,
    ) -> tuple["DAG", list[RejectedEdge]]:
        """保证返回无环 DAG：严格按输入顺序逐条保留不成环的边（贪心去环）。

        输入顺序即优先级：排在前面的边先被考虑、优先保留，因此调用方应把
        高优先级边（如 WBS 显式依赖）放在前面。``safe_build`` 先过滤悬空、
        自环与重复边，随后按原始输入顺序（而非 node 存储顺序）做去环，
        保证结果确定、可复现，不依赖 set 迭代或字符串 hash 顺序。
        """
        base, rejected = cls.safe_build(node_ids, raw_edges)
        node_set = set(base.nodes)

        # 按 raw_edges 的原始顺序重建合法、去重的候选边
        ordered: list[tuple[str, str]] = []
        seen: set[tuple[str, str]] = set()
        for edge in raw_edges:
            if isinstance(edge, (tuple, list)) and len(edge) >= 2:
                pair = (str(edge[0]), str(edge[1]))
            elif isinstance(edge, dict):
                pair = (
                    str(edge.get("from") or edge.get("source")),
                    str(edge.get("to") or edge.get("target")),
                )
            elif hasattr(edge, "source") and hasattr(edge, "target"):
                pair = (str(edge.source), str(edge.target))
            else:
                continue
            if pair[0] not in node_set or pair[1] not in node_set or pair[0] == pair[1]:
                continue
            if pair not in seen:
                seen.add(pair)
                ordered.append(pair)

        kept: list[tuple[str, str]] = []
        for pair in ordered:
            candidate = cls(base.nodes, kept + [pair])
            if candidate.find_cycle():
                rejected.append(RejectedEdge(pair[0], pair[1], "会形成环"))
            else:
                kept.append(pair)
        return cls(base.nodes, kept), rejected

    # ------------------------------------------------------------------ 环检测
    def find_cycle(self) -> list[str]:
        """DFS 三色法检测环，返回环上的节点路径；无环返回空列表。"""
        color: dict[str, _Color] = {n: _Color.WHITE for n in self.nodes}
        stack: list[str] = []

        def visit(node: str) -> Optional[list[str]]:
            color[node] = _Color.GRAY
            stack.append(node)
            for nxt in self._successors[node]:
                if color[nxt] == _Color.GRAY:
                    start = stack.index(nxt)
                    return stack[start:] + [nxt]
                if color[nxt] == _Color.WHITE:
                    found = visit(nxt)
                    if found is not None:
                        return found
            stack.pop()
            color[node] = _Color.BLACK
            return None

        for node in self.nodes:
            if color[node] == _Color.WHITE:
                found = visit(node)
                if found is not None:
                    return found
        return []

    def assert_acyclic(self) -> None:
        cycle = self.find_cycle()
        if cycle:
            raise CyclicDependencyError(cycle)

    # ------------------------------------------------------------------ 拓扑
    def topological_order(self) -> list[str]:
        """Kahn 拓扑排序；若有环（理论上不会）抛出异常。"""
        indegree = {n: len(self._predecessors[n]) for n in self.nodes}
        queue = deque(sorted(n for n in self.nodes if indegree[n] == 0))
        order: list[str] = []
        while queue:
            node = queue.popleft()
            order.append(node)
            for nxt in self._successors[node]:
                indegree[nxt] -= 1
                if indegree[nxt] == 0:
                    queue.append(nxt)
        if len(order) != len(self.nodes):
            raise CyclicDependencyError(self.find_cycle())
        return order

    # ------------------------------------------------------------------ 分层
    def levels(self) -> dict[str, int]:
        """最长路径分层：根节点 level=0，每条边从低层指向高层。"""
        order = self.topological_order()
        levels = {n: 0 for n in self.nodes}
        for node in order:
            if self._predecessors[node]:
                levels[node] = max(levels[p] for p in self._predecessors[node]) + 1
        return levels

    # ------------------------------------------------------------------ 可达性
    def reachable(self, source: str, target: str) -> bool:
        """从 source 是否能沿边到达 target。"""
        if source not in self._node_set or target not in self._node_set:
            return False
        stack = [source]
        seen = {source}
        while stack:
            node = stack.pop()
            for nxt in self._successors[node]:
                if nxt == target:
                    return True
                if nxt not in seen:
                    seen.add(nxt)
                    stack.append(nxt)
        return False

    def ancestors(self, node: str) -> set[str]:
        """返回 node 的全部前驱（递归）。"""
        result: set[str] = set()
        stack = list(self._predecessors[node])
        while stack:
            current = stack.pop()
            if current in result:
                continue
            result.add(current)
            stack.extend(self._predecessors[current])
        return result

    def descendants(self, node: str) -> set[str]:
        """返回 node 的全部后继（递归）。"""
        result: set[str] = set()
        stack = list(self._successors[node])
        while stack:
            current = stack.pop()
            if current in result:
                continue
            result.add(current)
            stack.extend(self._successors[current])
        return result

    # ------------------------------------------------------------------ 规约
    def transitive_reduction(self) -> list[tuple[str, str]]:
        """删除冗余边：若 u→v 去掉后 u 仍可达 v，则该边可省略。

        传递规约不改变任意两点间的可达性（依赖语义等价），只让图更清爽。
        """
        kept: list[tuple[str, str]] = []
        for source, target in self.edges:
            other_edges = [
                (u, v) for u, v in self.edges if (u, v) != (source, target)
            ]
            reduced = DAG(self.nodes, other_edges)
            if not reduced.reachable(source, target):
                kept.append((source, target))
        return kept

    # ------------------------------------------------------------------ 邻接
    def successors(self, node: str) -> list[str]:
        return list(self._successors[node])

    def predecessors(self, node: str) -> list[str]:
        return list(self._predecessors[node])

    def roots(self) -> list[str]:
        """无前置的入口节点。"""
        return [n for n in self.nodes if not self._predecessors[n]]

    def sinks(self) -> list[str]:
        """无后继的收口节点。"""
        return [n for n in self.nodes if not self._successors[n]]

    def edge_pairs(self) -> list[tuple[str, str]]:
        return list(self.edges)

    def __repr__(self) -> str:
        return f"DAG(nodes={len(self.nodes)}, edges={len(self.edges)})"
