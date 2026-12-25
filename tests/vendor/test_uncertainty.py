"""PERT 三点估算与蒙特卡洛模拟测试。"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from agent_orchestrator.dag import DAG
from agent_orchestrator.models import Priority, TaskSpec
from agent_orchestrator.uncertainty import monte_carlo, pert_estimate


def make_task(tid, *, effort=4, optimistic=None, pessimistic=None):
    return TaskSpec(
        id=tid, name=tid, module="M", priority=Priority.P0,
        effort=effort, optimistic=optimistic, pessimistic=pessimistic,
    )


class PertTest(unittest.TestCase):
    def test_expected_and_variance(self):
        estimate = pert_estimate(
            make_task("T1", effort=4, optimistic=2, pessimistic=10)
        )
        # (2 + 4*4 + 10)/6 = 28/6
        self.assertAlmostEqual(estimate.expected, 28 / 6, places=2)
        # ((10-2)/6)^2 = (4/3)^2
        self.assertAlmostEqual(estimate.variance, (4 / 3) ** 2, places=2)

    def test_no_three_point_falls_back_to_effort(self):
        estimate = pert_estimate(make_task("T1", effort=5))
        self.assertEqual(estimate.expected, 5)
        self.assertEqual(estimate.variance, 0)


class MonteCarloTest(unittest.TestCase):
    def test_deterministic_input_has_zero_std(self):
        dag = DAG(["T1"], [])
        result = monte_carlo(
            dag, [make_task("T1", effort=3)],
            iterations=200, seed=1,
        )
        self.assertEqual(result.mean, 3)
        self.assertEqual(result.std, 0)
        self.assertEqual(set(result.samples), {3})

    def test_on_time_probability_bounds(self):
        dag = DAG(["T1"], [])
        tasks = [make_task("T1", effort=4, optimistic=2, pessimistic=10)]
        always = monte_carlo(
            dag, tasks, iterations=300, deadline=100, seed=2
        )
        never = monte_carlo(
            dag, tasks, iterations=300, deadline=1, seed=2
        )
        self.assertEqual(always.on_time_probability, 1.0)
        self.assertEqual(never.on_time_probability, 0.0)

    def test_percentiles_present_and_ordered(self):
        dag = DAG(["T1"], [])
        tasks = [make_task("T1", effort=4, optimistic=2, pessimistic=10)]
        result = monte_carlo(dag, tasks, iterations=500, seed=3)
        p = result.percentiles
        self.assertEqual(set(p), {"P50", "P80", "P90", "P95"})
        self.assertLessEqual(p["P50"], p["P95"])

    def test_same_seed_is_reproducible(self):
        dag = DAG(["T1"], [])
        tasks = [make_task("T1", effort=4, optimistic=2, pessimistic=10)]
        first = monte_carlo(dag, tasks, iterations=200, seed=7)
        second = monte_carlo(dag, tasks, iterations=200, seed=7)
        self.assertEqual(first.percentiles, second.percentiles)
        self.assertEqual(first.mean, second.mean)


if __name__ == "__main__":
    unittest.main()
