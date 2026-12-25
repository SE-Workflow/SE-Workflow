"""Agent 时间线测试：插入时隙、容量约束与负载统计。"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from agent_orchestrator.timeline import AgentTimeline


class TimelineTest(unittest.TestCase):
    def test_appends_when_empty(self):
        timeline = AgentTimeline("a", capacity=2)
        start = timeline.earliest_slot(ready_time=3, duration=2)
        self.assertEqual(start, 3)
        timeline.add("T1", start, start + 2)
        self.assertEqual(timeline.last_finish(), 5)

    def test_inserts_in_gap(self):
        timeline = AgentTimeline("a", capacity=1)
        # 已有 [0,2] 和 [6,8]，中间 [2,6] 有空隙
        timeline.add("T1", 0, 2)
        timeline.add("T2", 6, 8)
        start = timeline.earliest_slot(ready_time=0, duration=3)
        self.assertEqual(start, 2)

    def test_respects_ready_time(self):
        timeline = AgentTimeline("a", capacity=1)
        timeline.add("T1", 0, 4)
        start = timeline.earliest_slot(ready_time=6, duration=2)
        self.assertEqual(start, 6)

    def test_capacity_allows_parallel(self):
        # capacity=2：两个任务可同时进行，新任务无需等待
        timeline = AgentTimeline("a", capacity=2)
        timeline.add("T1", 0, 5)
        start = timeline.earliest_slot(ready_time=0, duration=3)
        self.assertEqual(start, 0)

    def test_capacity_blocks_when_full(self):
        timeline = AgentTimeline("a", capacity=1)
        timeline.add("T1", 0, 5)
        start = timeline.earliest_slot(ready_time=0, duration=2)
        self.assertEqual(start, 5)

    def test_available_from_floor(self):
        timeline = AgentTimeline("a", capacity=2)
        start = timeline.earliest_slot(
            ready_time=0, duration=1, available_from=4
        )
        self.assertEqual(start, 4)

    def test_allocated_effort(self):
        timeline = AgentTimeline("a", capacity=2)
        timeline.add("T1", 0, 3)
        timeline.add("T2", 3, 5)
        self.assertEqual(timeline.allocated_effort(), 5)


if __name__ == "__main__":
    unittest.main()
