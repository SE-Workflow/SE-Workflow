import type { DecompositionContext } from '../../api/decomposition'

export const decompositionContextFixture: DecompositionContext = {
  run_id: 'run-1234567890abcdef1234567890abcd',
  version: '2',
  spec_version: 2,
  product_name: '课程管理系统',
  source: 'run-1234567890abcdef1234567890abcd:2',
  design_version: '1',
  handoff: {
    design_artifact_id: 'DESIGN-001',
    design_version: 1,
    requirements_artifact_id: 'REQ-001',
    requirements_version: 2,
    run_mode: 'model',
    design_modules: [
      {
        design_id: 'DES-001',
        name: '课程管理',
        requirement_ids: ['FR-001', 'FR-002'],
      },
      {
        design_id: 'DES-002',
        name: '学习任务',
        requirement_ids: ['FR-003'],
      },
    ],
  },
  request_id: 'a'.repeat(32),
  manual_url: '/tools/planner?manual=1',
  source_url: '/requirements#run-1234567890abcdef1234567890abcd',
  workflow_url: '/api/v1/task-plans/workflows',
}
