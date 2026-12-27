import type { Page } from '@playwright/test'
import { requirementRunsFixture } from '../../src/test/fixtures/home'
import type { RequirementRun } from '../../src/api/home'

type RunsSource =
  | RequirementRun[]
  | ((call: number) => RequirementRun[])

export async function mockHomeApi(
  page: Page,
  options?: {
    runs?: RunsSource
  },
) {
  let runsCall = 0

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
