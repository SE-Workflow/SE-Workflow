import type { Page } from '@playwright/test'
import type { PlannerContext } from '../../src/api/planner'
import { plannerContextFixture } from '../../src/test/fixtures/planner'

export const PLANNER_WORKFLOW_ID = 'p70f8739f2c224cb4adfe83dd09605cec'

type ApiResponse = {
  status: number
  body: unknown
}

const workflowState = {
  id: PLANNER_WORKFLOW_ID,
  sequence: 2,
  status: 'awaiting_approval',
  source: {
    project_name: '示例项目',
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

export async function mockPlannerApi(
  page: Page,
  options?: {
    context?: PlannerContext
    generate?: ApiResponse
  },
) {
  await page.route('**/api/planner/context', (route) =>
    route.fulfill({ json: options?.context ?? plannerContextFixture }),
  )
  await page.route(/\/api\/v1\/task-plans\/workflows(?:\?.*)?$/, (route) => {
    if (options?.generate && options.generate.status !== 200) {
      return route.fulfill({
        status: options.generate.status,
        json: options.generate.body,
      })
    }
    return route.fulfill({
      status: 202,
      json: { id: PLANNER_WORKFLOW_ID, sequence: 1, status: 'running' },
    })
  })
  await page.route(
    `**/api/v1/task-plans/workflows/${PLANNER_WORKFLOW_ID}*`,
    (route) => {
      if (route.request().method() === 'POST') {
        return route.fulfill({ json: workflowState })
      }
      return route.fulfill({ json: workflowState })
    },
  )
  await page.route('**/api/v1/task-plans/workflows/contract', (route) =>
    route.fulfill({
      json: { ok: true, data: { stages: {}, order: [], actions: {} } },
    }),
  )
}
