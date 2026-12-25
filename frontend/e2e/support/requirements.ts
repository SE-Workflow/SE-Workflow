import type { Page } from '@playwright/test'
import type {
  RequirementArtifactDocument,
  RequirementRun,
  RequirementsSnapshot,
} from '../../src/api/requirements'
import {
  courseExampleFixture,
  ideaArtifactDocument,
  ideaGateSnapshot,
  requirementsRunId,
  requirementsRunsFixture,
} from '../../src/test/fixtures/requirements'

export async function mockRequirementsApi(
  page: Page,
  options?: {
    runs?: RequirementRun[]
    snapshot?: RequirementsSnapshot
    artifact?: RequirementArtifactDocument
    events?: Array<Record<string, unknown>>
  },
) {
  const runs = options?.runs ?? requirementsRunsFixture
  const snapshot = options?.snapshot ?? ideaGateSnapshot
  const artifact = options?.artifact ?? ideaArtifactDocument
  const events = options?.events ?? []

  await page.route('**/api/requirements/example', (route) =>
    route.fulfill({ json: { text: courseExampleFixture } }),
  )
  await page.route('**/api/requirements/runs', (route) => {
    if (route.request().method() === 'POST') {
      return route.fulfill({ status: 202, json: { run_id: requirementsRunId } })
    }
    return route.fulfill({ json: { runs } })
  })
  await page.route(
    `**/api/requirements/runs/${requirementsRunId}`,
    (route) => route.fulfill({ json: snapshot }),
  )
  await page.route(
    `**/api/requirements/runs/${requirementsRunId}/artifacts/idea/1`,
    (route) => route.fulfill({ json: artifact }),
  )
  await page.route(
    `**/api/requirements/runs/${requirementsRunId}/events`,
    (route) => route.fulfill({ json: { events } }),
  )
  await page.route(
    `**/api/requirements/runs/${requirementsRunId}/respond`,
    (route) => route.fulfill({ json: snapshot }),
  )
}
