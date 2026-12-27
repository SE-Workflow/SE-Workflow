import type { RequirementRun } from '../../api/home'

export const requirementRunsFixture: RequirementRun[] = [
  {
    at: '2026-12-17T15:45:51.142389+00:00',
    busy: false,
    idea: '我要做一个课程管理应用，支持课程、作业和考试管理。',
    mode: 'mock',
    revision: 560,
    run_id: 'e5957a3d3d765ac39ff282445eae9153',
    stage: 'COMPLETED',
  },
  {
    at: '2026-12-16T10:00:00+00:00',
    busy: false,
    idea: '一个正在等待补充信息的需求流程。',
    mode: 'model',
    revision: 12,
    run_id: 'b2c8a30d4e5f4a6b8c9d0e1f2a3b4c5d',
    stage: 'WAITING_FOR_USER',
  },
]
