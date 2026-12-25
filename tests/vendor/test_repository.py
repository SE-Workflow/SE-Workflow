"""持久化仓储测试：内存实现与文件实现（含原子写与路径穿越防护）。"""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from agent_orchestrator.exceptions import (
    PlanNotFoundError,
    RepositoryError,
)
from agent_orchestrator.models import (
    DependencyEdge,
    OrchestrationPlan,
    SchedulingPolicy,
    ScoreBreakdown,
    TaskAssignment,
)
from agent_orchestrator.repository import (
    FilePlanRepository,
    InMemoryPlanRepository,
)


def make_plan() -> OrchestrationPlan:
    score = ScoreBreakdown(agent_id="A1", total_score=0.9)
    assignment = TaskAssignment(
        task_id="T1", agent_id="A1", start=0.0, finish=2.0, score=score
    )
    return OrchestrationPlan(
        requirement="REQ",
        policy=SchedulingPolicy.HEFT,
        edges=[DependencyEdge(source="T1", target="T2")],
        assignments=[assignment],
        stages=[],
        parallel_groups=[],
        timeline={"A1": []},
        metrics={"makespan": 2.0},
    )


class InMemoryRepositoryTest(unittest.TestCase):
    def setUp(self):
        self.repo = InMemoryPlanRepository()

    def test_save_get_roundtrip(self):
        self.repo.save(make_plan(), "p1")
        restored = self.repo.get("p1")
        self.assertEqual(restored.to_dict(), make_plan().to_dict())

    def test_list_and_exists(self):
        self.repo.save(make_plan(), "b")
        self.repo.save(make_plan(), "a")
        self.assertEqual(self.repo.list_ids(), ["a", "b"])
        self.assertTrue(self.repo.exists("a"))
        self.assertFalse(self.repo.exists("x"))

    def test_get_missing_raises(self):
        with self.assertRaises(PlanNotFoundError):
            self.repo.get("nope")

    def test_delete(self):
        self.repo.save(make_plan(), "p1")
        self.assertTrue(self.repo.delete("p1"))
        self.assertFalse(self.repo.delete("p1"))
        self.assertEqual(self.repo.list_ids(), [])

    def test_invalid_id_rejected(self):
        with self.assertRaises(RepositoryError):
            self.repo.save(make_plan(), "../evil")


class FileRepositoryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.repo = FilePlanRepository(self.tmp)

    def test_persists_json_file(self):
        self.repo.save(make_plan(), "plan-1")
        path = os.path.join(self.tmp, "plan-1.json")
        self.assertTrue(os.path.exists(path))
        with open(path, encoding="utf-8") as handle:
            on_disk = json.load(handle)
        self.assertEqual(on_disk, make_plan().to_dict())

    def test_reload_from_new_repository_instance(self):
        self.repo.save(make_plan(), "plan-1")
        fresh = FilePlanRepository(self.tmp)
        self.assertEqual(fresh.list_ids(), ["plan-1"])
        self.assertEqual(fresh.get("plan-1").to_dict(), make_plan().to_dict())

    def test_overwrite(self):
        self.repo.save(make_plan(), "p")
        self.repo.save(make_plan(), "p")
        self.assertEqual(self.repo.list_ids(), ["p"])

    def test_delete_removes_file(self):
        self.repo.save(make_plan(), "p")
        self.assertTrue(self.repo.delete("p"))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "p.json")))

    def test_path_traversal_blocked(self):
        with self.assertRaises(RepositoryError):
            self.repo.save(make_plan(), "..")
        with self.assertRaises(RepositoryError):
            self.repo.get("a/b")

    def test_creates_base_directory(self):
        nested = os.path.join(self.tmp, "nested", "dir")
        repo = FilePlanRepository(nested)
        repo.save(make_plan(), "p")
        self.assertTrue(os.path.isdir(nested))


if __name__ == "__main__":
    unittest.main()
