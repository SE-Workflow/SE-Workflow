import type { Page } from '@playwright/test'
import type { DecompositionContext } from '../../src/api/decomposition'
import { decompositionContextFixture } from '../../src/test/fixtures/decomposition'

type ApiResponse = {
  status: number
  body: unknown
}

export const DECOMPOSITION_WORKFLOW_ID = 'p70f8739f2c224cb4adfe83dd09605cec'

const workflowState = {
  id: DECOMPOSITION_WORKFLOW_ID,
  sequence: 2,
  status: 'awaiting_approval',
  source: {
    project_name: '课程管理系统',
    requirements: {},
    files: { 'design-v001.md': '# 软件设计规格 SDD-001\n' },
  },
  agents: {},
  graph: { modules: [], work_packages: [], tasks: [], dependencies: [] },
  stages: {},
  plan: {
    schedule: {
      order: [],
      parallel: [],
      phases: {},
      assignments: [],
      makespan: 0,
      total_person_days: 0,
      critical_length: 0,
    },
    critical_path: [],
    resource_plan: {
      agents: {},
      bottlenecks: [],
      conflicts: [],
      utilization: {},
    },
    documents: { tasks_md: '', orchestration_md: '' },
    lifecycle: { state: 'awaiting_approval', frozen: false },
  },
  history: [],
  calls: [],
  warnings: [],
}

export async function mockDecompositionApi(
  page: Page,
  options?: {
    context?: DecompositionContext
    contextError?: string
    generate?: ApiResponse
  },
) {
  await page.route(/\/api\/planner\/decomposition\/context(?:\?.*)?$/, (route) => {
    if (options?.contextError) {
      return route.fulfill({
        status: 409,
        json: { error: options.contextError },
      })
    }
    return route.fulfill({ json: options?.context ?? decompositionContextFixture })
  })
  await page.route(/\/api\/v1\/task-plans\/workflows(?:\?.*)?$/, (route) => {
    if (options?.generate && options.generate.status !== 200) {
      return route.fulfill({
        status: options.generate.status,
        json: options.generate.body,
      })
    }
    return route.fulfill({
      status: 202,
      json: { id: DECOMPOSITION_WORKFLOW_ID, sequence: 1, status: 'running' },
    })
  })
  await page.route(
    `**/api/v1/task-plans/workflows/${DECOMPOSITION_WORKFLOW_ID}*`,
    (route) => route.fulfill({ json: workflowState }),
  )
  await page.route('**/api/v1/task-plans/workflows/contract', (route) =>
    route.fulfill({
      json: { ok: true, data: { stages: {}, order: [], actions: {} } },
    }),
  )
}