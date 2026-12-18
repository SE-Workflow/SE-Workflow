import fs from 'node:fs'
import path from 'node:path'
import type { Page } from '@playwright/test'
import type { TaskDecompositionPayload } from '../../src/api/taskDecomposition'
import {
  taskDecompositionFixture,
  taskDecompositionPlanId,
} from '../../src/test/fixtures/taskDecomposition'

export async function openTaskDecompositionIsland(
  page: Page,
  options?: {
    payload?: TaskDecompositionPayload
    planId?: string
  },
) {
  const planId = options?.planId ?? taskDecompositionPlanId
  const html = fs
    .readFileSync(path.resolve('dist/index.html'), 'utf8')
    .replace(
      '<div id="root"></div>',
      `<div id="task-decomposition-island" data-plan-id="${planId}"></div>`,
    )

  await page.route(
    `**/api/plan/${planId}/task-decomposition`,
    (route) =>
      route.fulfill({ json: options?.payload ?? taskDecompositionFixture }),
  )
  await page.route('**/__task-decomposition-island', (route) =>
    route.fulfill({ contentType: 'text/html', body: html }),
  )
  await page.goto('/__task-decomposition-island')
}
