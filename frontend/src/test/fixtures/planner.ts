import type { PlannerContext } from '../../api/planner'

export const PLANNER_V2_PLAN_ID = 'pfd30a41e79c4db9bf05c9b7e34f2cc41'

export const plannerContextFixture: PlannerContext = {
  form: {
    spec_text: '',
    project_name: '',
    source_name: 'design-v001.md',
    granularity: 'medium',
    acceptance_contract: '',
    verification_plan: '',
    scope_map: '',
  },
  granularities: [
    { value: 'coarse', label: '粗粒度（模块级任务）' },
    { value: 'medium', label: '中粒度（默认）' },
    { value: 'fine', label: '细粒度（子任务更多）' },
  ],
  max_chars: 2_000_000,
  plans: [
    {
      plan_id: PLANNER_V2_PLAN_ID,
      title: '示例项目',
      demo: true,
      kind: 'm5_v2',
      status: 'published',
    },
    {
      plan_id: 'pa1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6',
      title: '课程管理系统',
      demo: false,
      kind: 'm5_v2',
      status: 'awaiting_approval',
    },
    {
      plan_id: 'fd30a41e79c4db9bf05c9b7e34f2cc41',
      title: '旧版历史计划',
      demo: true,
    },
  ],
}
