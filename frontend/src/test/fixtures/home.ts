import type { DemoCase, RequirementRun } from '../../api/home'

export const demoCasesFixture: DemoCase[] = [
  {
    id: 'daily-todo',
    title: '每日待办',
    summary:
      '一个单用户本地待办应用首版：任务增删改、完成标记、页面打开时的一次性提醒和 SQLite 持久化。',
    steps: ['需求讨论回放', '任务分解与 Agent 编排', '内置代码 Agent 真实执行'],
    deliverable_label: 'Flask + SQLite 可运行应用',
  },
]

export const requirementRunsFixture: RequirementRun[] = [
  {
    at: '2026-12-17T15:45:51.142389+00:00',
    busy: false,
    idea: '我要做一个每日待办应用，支持任务管理、完成标记和一次性提醒。',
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
