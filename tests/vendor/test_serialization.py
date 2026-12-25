"""输出模型反序列化、schema 版本与往返一致性测试。"""

from __future__ import annotations

import unittest

from agent_orchestrator.models import (
    CURRENT_SCHEMA_VERSION,
    DependencyEdge,
    EdgeKind,
    OrchestrationPlan,
    ParallelGroup,
    SchedulingPolicy,
    ScheduleEntry,
    ScoreBreakdown,
    Stage,
    TaskAssignment,
    _PLAN_MIGRATIONS,
    migrate_plan_dict,
    register_plan_migration,
)


def build_plan() -> OrchestrationPlan:
    """构造一个最小但字段齐全的计划，覆盖所有嵌套对象类型。"""
    score = ScoreBreakdown(
        agent_id="A1",
        est=0.0,
        eft=3.0,
        skill_score=0.8,
        locality_score=0.5,
        balance_score=0.6,
        cost=12.0,
        cost_score=0.7,
        eft_score=0.9,
        total_score=0.82,
        reasons=["技能匹配高"],
    )
    assignment = TaskAssignment(
        task_id="T1",
        agent_id="A1",
        start=0.0,
        finish=3.0,
        score=score,
        source="heft",
        overridden=False,
        override_reason="",
    )
    edge = DependencyEdge(
        source="T1",
        target="T2",
        kind=EdgeKind.DEPENDENCY,
        label="交付",
        critical=True,
    )
    stage = Stage(
        level=1,
        name="阶段一",
        node_ids=["T1"],
        parallel=False,
        effort=3.0,
    )
    group = ParallelGroup(name="G1", node_ids=["T1", "T2"], level=2)
    timeline = {
        "A1": [ScheduleEntry(task_id="T1", start=0.0, finish=3.0)],
    }
    return OrchestrationPlan(
        requirement="REQ-1",
        policy=SchedulingPolicy.HEFT,
        edges=[edge],
        assignments=[assignment],
        stages=[stage],
        parallel_groups=[group],
        timeline=timeline,
        metrics={"makespan": 3.0},
        critical_path=["T1", "T2"],
        warnings=["提示"],
        float_analysis={"T1": {"total_float": 0.0}},
        meta={"generated_by": "test"},
    )


class ScoreBreakdownSerializationTest(unittest.TestCase):
    def test_roundtrip(self):
        original = ScoreBreakdown(agent_id="A1", total_score=0.5, reasons=["x"])
        restored = ScoreBreakdown.from_dict(original.to_dict())
        self.assertEqual(original.to_dict(), restored.to_dict())
        self.assertEqual(restored.agent_id, "A1")
        self.assertEqual(restored.reasons, ["x"])


class TaskAssignmentSerializationTest(unittest.TestCase):
    def test_roundtrip_keeps_nested_score(self):
        plan = build_plan()
        original = plan.assignments[0]
        restored = TaskAssignment.from_dict(original.to_dict())
        self.assertEqual(original.to_dict(), restored.to_dict())
        self.assertIsInstance(restored.score, ScoreBreakdown)
        self.assertEqual(restored.score.total_score, 0.82)
        self.assertEqual(restored.finish, 3.0)


class ScheduleEntrySerializationTest(unittest.TestCase):
    def test_roundtrip(self):
        entry = ScheduleEntry(task_id="T9", start=1.5, finish=4.5)
        restored = ScheduleEntry.from_dict(entry.to_dict())
        self.assertEqual(entry.to_dict(), restored.to_dict())


class StageSerializationTest(unittest.TestCase):
    def test_roundtrip(self):
        stage = Stage(level=2, name="S", node_ids=["a", "b"], parallel=True, effort=5.0)
        restored = Stage.from_dict(stage.to_dict())
        self.assertEqual(stage.to_dict(), restored.to_dict())
        self.assertEqual(restored.node_ids, ["a", "b"])

    def test_accepts_node_ids_alias(self):
        restored = Stage.from_dict(
            {"level": 1, "name": "S", "node_ids": ["x"], "parallel": False}
        )
        self.assertEqual(restored.node_ids, ["x"])


class ParallelGroupSerializationTest(unittest.TestCase):
    def test_roundtrip(self):
        group = ParallelGroup(name="G", node_ids=["a"], level=3)
        restored = ParallelGroup.from_dict(group.to_dict())
        self.assertEqual(group.to_dict(), restored.to_dict())
        self.assertEqual(restored.level, 3)

    def test_accepts_node_ids_alias(self):
        restored = ParallelGroup.from_dict({"name": "G", "node_ids": ["y"]})
        self.assertEqual(restored.node_ids, ["y"])


class DependencyEdgeSerializationTest(unittest.TestCase):
    def test_accepts_source_target_alias(self):
        edge = DependencyEdge.from_dict(
            {"from": "T1", "to": "T2", "kind": "review", "critical": True}
        )
        self.assertEqual(edge.source, "T1")
        self.assertEqual(edge.target, "T2")
        self.assertEqual(edge.kind, EdgeKind.REVIEW)


class OrchestrationPlanSerializationTest(unittest.TestCase):
    def test_full_roundtrip_dict_equal(self):
        plan = build_plan()
        d1 = plan.to_dict()
        restored = OrchestrationPlan.from_dict(d1)
        d2 = restored.to_dict()
        self.assertEqual(d1, d2)

    def test_nested_types_rebuilt(self):
        restored = OrchestrationPlan.from_dict(build_plan().to_dict())
        self.assertIsInstance(restored.assignments[0], TaskAssignment)
        self.assertIsInstance(restored.edges[0], DependencyEdge)
        self.assertIsInstance(restored.stages[0], Stage)
        self.assertIsInstance(restored.parallel_groups[0], ParallelGroup)
        entry = restored.timeline["A1"][0]
        self.assertIsInstance(entry, ScheduleEntry)

    def test_schema_version_present_and_current(self):
        d = build_plan().to_dict()
        self.assertIn("schema_version", d)
        self.assertEqual(d["schema_version"], CURRENT_SCHEMA_VERSION)

    def test_legacy_dict_without_version_loads(self):
        d = build_plan().to_dict()
        legacy = {k: v for k, v in d.items() if k != "schema_version"}
        restored = OrchestrationPlan.from_dict(legacy)
        self.assertEqual(restored.to_dict(), d)

    def test_unknown_policy_falls_back_to_heft(self):
        d = build_plan().to_dict()
        d["policy"] = "unknown_policy"
        restored = OrchestrationPlan.from_dict(d)
        self.assertEqual(restored.policy, SchedulingPolicy.HEFT)


class SchemaMigrationTest(unittest.TestCase):
    def test_missing_migration_raises(self):
        # 版本 0 低于当前版本 1，但没有注册 0→1 迁移，应明确报错。
        with self.assertRaises(ValueError):
            migrate_plan_dict({"schema_version": 0})

    def test_register_migration_adds_entry(self):
        @register_plan_migration(999)
        def fake(data: dict) -> dict:
            return data

        self.assertIn(999, _PLAN_MIGRATIONS)
        del _PLAN_MIGRATIONS[999]
        self.assertNotIn(999, _PLAN_MIGRATIONS)


if __name__ == "__main__":
    unittest.main()
