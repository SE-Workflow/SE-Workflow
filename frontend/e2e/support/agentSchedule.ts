import fs from 'node:fs'
import path from 'node:path'
import type { Page } from '@playwright/test'
import {
  schedulePlanId,
  scheduleWorkflowState,
} from '../../src/test/fixtures/scheduleIsland'

export async function openAgentScheduleIsland(
  page: Page,
  options?: {
    planId?: string
    state?: unknown
    hidden?: boolean
  },
) {
  const planId = options?.planId ?? schedulePlanId
  const state = options?.state ?? scheduleWorkflowState
  const visibility = options?.hidden ? ' hidden' : ''
  const html = fs
    .readFileSync(path.resolve('dist/index.html'), 'utf8')
    .replace(
      '<div id="root"></div>',
      `<div id="pane-schedule"${visibility}><div id="schedule-island" data-plan-id="${planId}"></div></div>`,
    )

  await page.addInitScript((value) => {
    ;(window as unknown as { __SE_WORKFLOW__: unknown }).__SE_WORKFLOW__ = {
      state: value,
    }
  }, state)
  await page.route('**/orchestration-report*', (route) =>
    route.fulfill({
      contentType: 'text/html',
      body: '<!doctype html><html><body><h1>排期报告</h1></body></html>',
    }),
  )
  await page.route('**/__agent-schedule-island', (route) =>
    route.fulfill({ contentType: 'text/html', body: html }),
  )
  await page.goto('/__agent-schedule-island')
}
