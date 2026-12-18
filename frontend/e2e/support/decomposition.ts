import type { Page } from '@playwright/test'
import type { DecompositionContext } from '../../src/api/decomposition'
import { decompositionContextFixture } from '../../src/test/fixtures/decomposition'

type ApiResponse = {
  status: number
  body: unknown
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
  await page.route(/\/api\/planner\/decomposition$/, (route) => {
    const generate = options?.generate ?? {
      status: 200,
      body: {
        plan_id: 'plan-123',
        redirect: '/result/plan-123#decompose',
      },
    }
    return route.fulfill({ status: generate.status, json: generate.body })
  })
}
