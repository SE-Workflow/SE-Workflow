import type { Page } from '@playwright/test'
import { orchestrationReportFixture } from '../../src/test/fixtures/orchestrationReport'

export const scheduleReportPlanId = 'plan-schedule-report'

export function scheduleReportPath(task?: string) {
  const query = task ? `?task=${encodeURIComponent(task)}` : ''
  return `/result/${scheduleReportPlanId}/orchestration-report${query}`
}

export async function mockScheduleReportApi(
  page: Page,
  options?: {
    data?: typeof orchestrationReportFixture
    status?: number
    body?: unknown
  },
) {
  await page.route(
    `**/api/plan/${scheduleReportPlanId}/orchestration-report`,
    (route) =>
      route.fulfill({
        status: options?.status ?? 200,
        json: options?.body ?? options?.data ?? orchestrationReportFixture,
      }),
  )
}
