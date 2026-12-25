import type { Page } from '@playwright/test'
import {
  demoCasesFixture,
  requirementRunsFixture,
} from '../../src/test/fixtures/home'
import type { DemoCase, RequirementRun } from '../../src/api/home'

type RunsSource =
  | RequirementRun[]
  | ((call: number) => RequirementRun[])

export async function mockHomeApi(
  page: Page,
  options?: {
    demoCases?: DemoCase[]
    runs?: RunsSource
  },
) {
  let runsCall = 0

  await page.route('**/api/demo-cases', (route) =>
    route.fulfill({
      json: { cases: options?.demoCases ?? demoCasesFixture },
    }),
  )
  await page.route('**/api/requirements/runs', (route) => {
    runsCall += 1
    const source = options?.runs
    const runs =
      typeof source === 'function'
        ? source(runsCall)
        : (source ?? requirementRunsFixture)
    return route.fulfill({ json: { runs } })
  })
}
