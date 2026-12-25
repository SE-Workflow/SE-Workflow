"""轻量/分层组织建议的结构回归。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from spec2plan.models import (  # noqa: E402
    Agent,
    Assignment,
    Edge,
    OrchestrationPlan,
    Task,
)
from spec2plan.topology import build_topology_advice  # noqa: E402


def layered_plan() -> OrchestrationPlan:
    agents = [
        Agent(id="pm", name="项目经理", role="project-manager"),
        Agent(id="dev-a", name="开发 A", role="backend-engineer"),
        Agent(id="dev-b", name="开发 B", role="frontend-engineer"),
        Agent(id="qa", name="测试", role="test-engineer"),
    ]
    tasks: list[Task] = []
    assignments: list[Assignment] = []
    edges: list[Edge] = []
    previous = ""
    for index in range(45):
        task_id = f"T{index + 1:02d}"
        phase = "verification" if index == 44 else "implementation"
        title = "独立 Review 与验收" if phase == "verification" else f"实现功能 {index + 1}"
        task = Task(
            id=task_id,
            title=title,
            description=title,
            workstream=f"区块{index % 5 + 1}",
            role="test-engineer" if phase == "verification" else "engineer",
            effort=2.0,
            phase=phase,
            depends_on=[previous] if previous else [],
        )
        tasks.append(task)
        if previous:
            edges.append(Edge(source=previous, target=task_id))
        agent_id = "qa" if phase == "verification" else ("dev-a" if index % 2 else "dev-b")
        assignments.append(
            Assignment(
                task_id=task_id,
                agent_id=agent_id,
                start=float(index * 2),
                finish=float(index * 2 + 2),
                duration=2.0,
            )
        )
        previous = task_id
    return OrchestrationPlan(
        project="大型项目",
        spec_title="大型项目设计规格",
        generated_at="2026-12-11 00:00:00",
        tasks=tasks,
        agents=agents,
        assignments=assignments,
        edges=edges,
        makespan=90.0,
        critical_path=[task.id for task in tasks],
        critical_length=90.0,
        context={"accountable": "pm"},
    )


class TopologyTests(unittest.TestCase):
    def test_layered_hierarchy_entry_exit_and_review_rollback(self) -> None:
        topology = build_topology_advice(layered_plan())
        self.assertEqual(topology["scale"]["profile"], "layered")
        organization = topology["organization"]
        self.assertEqual(organization["recommended_mode"], "router-block-workers")
        self.assertEqual(len(organization["layers"]), 3)
        self.assertEqual(organization["layers"][1]["name"], "区块负责人")
        self.assertTrue(organization["block_leads"])
        self.assertTrue(all(block["contract"]["entry_task_ids"] for block in topology["blocks"]))
        self.assertTrue(all(block["contract"]["exit_task_ids"] for block in topology["blocks"]))
        self.assertTrue(all(item.get("entry_task_ids") for item in topology["handoffs"]))

        gate = topology["integration_gate"]
        self.assertEqual(gate["review_gate"]["authority"], "blocking")
        self.assertEqual(gate["rollback"]["status"], "review-defined")
        self.assertGreater(gate["rollback"]["affected_task_count"], 0)
        self.assertTrue(gate["rollback"]["rework_entry_task_ids"])
        self.assertTrue(gate["rollback"]["block_scopes"])

    def test_policies_expose_budget_and_human_decisions(self) -> None:
        topology = build_topology_advice(layered_plan())
        context = topology["policies"]["context"]
        self.assertGreater(context["budget"]["max_task_report_lines"], 0)
        self.assertEqual(context["summary_hierarchy"], ["task", "block", "program"])
        self.assertTrue(topology["policies"]["gating"]["human_decision_points"])


if __name__ == "__main__":
    unittest.main()
