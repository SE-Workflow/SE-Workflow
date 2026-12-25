import fs from 'node:fs'
import path from 'node:path'
import type { Page } from '@playwright/test'
import {
  workflowAgents,
  workflowGraphPlanFixture,
} from '../../src/test/fixtures/workflowGraph'

export async function openWorkflowGraphIsland(
  page: Page,
  options?: {
    planId?: string
    plan?: unknown
    agents?: unknown[]
    readOnly?: boolean
  },
) {
  const planId = options?.planId ?? 'graph-plan'
  const plan = options?.plan ?? workflowGraphPlanFixture
  const agents = options?.agents ?? Object.values(workflowAgents)
  const html = fs
    .readFileSync(path.resolve('dist/index.html'), 'utf8')
    .replace(
      '<div id="root"></div>',
      `<div id="graph-island" data-plan-id="${planId}"></div>`,
    )

  await page.route(`**/api/plan/${planId}/graph-context`, (route) =>
    route.fulfill({
      contentType: 'application/json',
      body: JSON.stringify({
        plan_id: planId,
        plan,
        view: {},
        agents_catalog: agents,
        read_only: Boolean(options?.readOnly),
        demo_locked: Boolean(options?.readOnly),
        demo_case: null,
        task_projects: [],
      }),
    }),
  )
  await page.route('**/__workflow-graph-island', (route) =>
    route.fulfill({ contentType: 'text/html', body: html }),
  )
  await page.goto('/__workflow-graph-island')
  await page.waitForSelector('.react-flow__node')
}
