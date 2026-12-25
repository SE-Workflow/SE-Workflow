"""离散事件模拟执行器测试。"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from agent_orchestrator.dag import DAG
from agent_orchestrator.execution import (
    RetryPolicy,
    TaskState,
    simulate_execution,
)
from agent_orchestrator.models import (
    ScoreBreakdown,
    TaskAssignment,
)


def assignment(tid, start, finish, agent="A"):
    return TaskAssignment(
        task_id=tid, agent_id=agent, start=start, finish=finish,
        score=ScoreBreakdown(agent_id=agent),
    )


# 链：T1(0-4) → T2(4-6)
DAG_EDGES = [("T1", "T2")]


class NoFaultTest(unittest.TestCase):
    def test_all_done_matches_plan(self):
        dag = DAG(["T1", "T2"], DAG_EDGES)
        assignments = [assignment("T1", 0, 4), assignment("T2", 4, 6)]
        report = simulate_execution(dag, assignments)
        self.assertEqual(report.failed_count, 0)
        self.assertEqual(report.actual_makespan, 6)
        self.assertEqual(report.total_retries, 0)
        self.assertEqual(
            report.executions["T1"].state, TaskState.DONE
        )


class RetrySuccessTest(unittest.TestCase):
    def test_retry_delays_and_succeeds(self):
        dag = DAG(["T1", "T2"], DAG_EDGES)
        assignments = [assignment("T1", 0, 4), assignment("T2", 4, 6)]
        policy = RetryPolicy(max_retries=2, backoff=0.5)
        report = simulate_execution(
            dag, assignments, retry_policy=policy,
            fault_plan={"T1": 1},
        )
        # T1 失败一次：退避 0.5，重跑后 8.5 完成；T2 被推迟到 10.5
        self.assertEqual(report.failed_count, 0)
        self.assertEqual(report.executions["T1"].retries, 1)
        self.assertEqual(report.actual_makespan, 10.5)


class PermanentFailureTest(unittest.TestCase):
    def test_exhausting_retries_marks_failed(self):
        dag = DAG(["T1"], [])
        assignments = [assignment("T1", 0, 4)]
        policy = RetryPolicy(max_retries=1, backoff=0.5)
        report = simulate_execution(
            dag, assignments, retry_policy=policy,
            fault_plan={"T1": 5},
        )
        self.assertEqual(report.failed_count, 1)
        self.assertEqual(
            report.executions["T1"].state, TaskState.FAILED
        )


class RandomFailureTest(unittest.TestCase):
    def test_same_seed_reproducible(self):
        dag = DAG(["T1", "T2"], DAG_EDGES)
        kwargs = dict(
            retry_policy=RetryPolicy(max_retries=3, backoff=0.2),
            failure_probability=0.6, seed=11,
        )
        first = simulate_execution(
            dag, [assignment("T1", 0, 4), assignment("T2", 4, 6)],
            **kwargs,
        )
        second = simulate_execution(
            dag, [assignment("T1", 0, 4), assignment("T2", 4, 6)],
            **kwargs,
        )
        self.assertEqual(
            first.to_dict()["executions"],
            second.to_dict()["executions"],
        )


if __name__ == "__main__":
    unittest.main()
