"""DAG 引擎测试：清洗、环检测、拓扑、分层、规约与可达性。"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from agent_orchestrator.dag import DAG
from agent_orchestrator.exceptions import CyclicDependencyError

NODES = ["T01", "T02", "T03", "T04"]


class DAGConstructionTest(unittest.TestCase):
    def test_drops_dangling_self_loop_duplicate(self):
        edges = [
            ("T01", "T02"),
            ("T01", "T02"),               # 重复
            ("T02", "T02"),               # 自环
            ("T01", "T99"),               # 悬空
            ("T02", "T03"),
        ]
        dag = DAG(NODES, edges)
        self.assertEqual(dag.edge_pairs(), [("T01", "T02"), ("T02", "T03")])
        reasons = {r.reason for r in dag.rejected}
        self.assertEqual(
            reasons, {"重复边", "自环", "引用了不存在的任务"}
        )

    def test_accepts_dict_and_object_edges(self):
        dag, rejected = DAG.safe_build(
            NODES,
            [
                {"from": "T01", "to": "T02"},
                ("T02", "T03"),
            ],
        )
        self.assertEqual(len(dag.edges), 2)
        self.assertEqual(rejected, [])


class CycleTest(unittest.TestCase):
    def test_detects_cycle(self):
        dag = DAG(NODES, [("T01", "T02"), ("T02", "T03"), ("T03", "T01")])
        cycle = dag.find_cycle()
        self.assertTrue(cycle)
        with self.assertRaises(CyclicDependencyError):
            dag.assert_acyclic()

    def test_no_cycle_returns_empty(self):
        dag = DAG(NODES, [("T01", "T02"), ("T02", "T03")])
        self.assertEqual(dag.find_cycle(), [])

    def test_build_acyclic_removes_cycle_edges(self):
        dag, rejected = DAG.build_acyclic(
            NODES,
            [("T01", "T02"), ("T02", "T03"), ("T03", "T01"), ("T03", "T04")],
        )
        self.assertEqual(dag.find_cycle(), [])
        self.assertTrue(any(r.reason == "会形成环" for r in rejected))
        self.assertEqual(
            dag.edge_pairs(),
            [("T01", "T02"), ("T02", "T03"), ("T03", "T04")],
        )


class TopologyAndLevelTest(unittest.TestCase):
    def test_topological_order(self):
        dag = DAG(NODES, [("T01", "T03"), ("T02", "T03"), ("T03", "T04")])
        order = dag.topological_order()
        self.assertEqual(order[-1], "T04")
        self.assertLess(order.index("T01"), order.index("T03"))
        self.assertLess(order.index("T02"), order.index("T03"))

    def test_levels_longest_path(self):
        dag = DAG(
            NODES,
            [("T01", "T02"), ("T01", "T03"), ("T02", "T04"), ("T03", "T04")],
        )
        levels = dag.levels()
        self.assertEqual(levels["T01"], 0)
        self.assertEqual(levels["T02"], 1)
        self.assertEqual(levels["T03"], 1)
        self.assertEqual(levels["T04"], 2)


class ReachabilityTest(unittest.TestCase):
    def test_reachable(self):
        dag = DAG(NODES, [("T01", "T02"), ("T02", "T03"), ("T03", "T04")])
        self.assertTrue(dag.reachable("T01", "T04"))
        self.assertFalse(dag.reachable("T04", "T01"))
        self.assertFalse(dag.reachable("T01", "T99"))

    def test_ancestors_descendants(self):
        dag = DAG(NODES, [("T01", "T02"), ("T02", "T03"), ("T03", "T04")])
        self.assertEqual(dag.ancestors("T04"), {"T01", "T02", "T03"})
        self.assertEqual(dag.descendants("T01"), {"T02", "T03", "T04"})

    def test_roots_and_sinks(self):
        dag = DAG(NODES, [("T01", "T02"), ("T02", "T03"), ("T01", "T04")])
        self.assertEqual(dag.roots(), ["T01"])
        self.assertEqual(set(dag.sinks()), {"T03", "T04"})


class TransitiveReductionTest(unittest.TestCase):
    def test_removes_redundant_edge(self):
        # T01→T03 是冗余的，因为 T01→T02→T03 已可达
        dag = DAG(NODES[:3], [("T01", "T02"), ("T02", "T03"), ("T01", "T03")])
        reduced = dag.transitive_reduction()
        self.assertEqual(reduced, [("T01", "T02"), ("T02", "T03")])

    def test_keeps_necessary_edges_in_diamond(self):
        dag = DAG(
            NODES,
            [("T01", "T02"), ("T01", "T03"), ("T02", "T04"), ("T03", "T04")],
        )
        reduced = dag.transitive_reduction()
        self.assertEqual(len(reduced), 4)


if __name__ == "__main__":
    unittest.main()
