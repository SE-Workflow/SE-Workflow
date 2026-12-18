import type { Page } from '@playwright/test'
import type { PlannerContext } from '../../src/api/planner'
import { plannerContextFixture } from '../../src/test/fixtures/planner'

type GenerateResponse = {
  status: number
  body: unknown
}

export async function mockPlannerApi(
  page: Page,
  options?: {
    context?: PlannerContext
    generate?: GenerateResponse
  },
) {
  const generate = options?.generate ?? {
    status: 200,
    body: {
      plan_id: 'plan-123',
      redirect: '/result/plan-123#decompose',
    },
  }

  await page.route('**/api/planner/context', (route) =>
    route.fulfill({ json: options?.context ?? plannerContextFixture }),
  )
  await page.route('**/api/planner/generate', (route) =>
    route.fulfill({ status: generate.status, json: generate.body }),
  )
}
