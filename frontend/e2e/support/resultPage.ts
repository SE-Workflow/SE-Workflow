import type { Page } from '@playwright/test'
import type { GraphContextPayload } from '../../src/api/graphContext'
import { executionContextFixture } from '../../src/test/fixtures/execution'
import { orchestrationReportFixture } from '../../src/test/fixtures/orchestrationReport'
import {
  orchestrationDocumentFixture,
} from '../../src/test/fixtures/orchestrationDocument'
import {
  taskDecompositionFixture,
} from '../../src/test/fixtures/taskDecomposition'
import {
  workflowAgents,
  workflowGraphPlanFixture,
} from '../../src/test/fixtures/workflowGraph'

export async function openResultPage(
  page: Page,
  options?: {
    planId?: string
    plan?: Record<string, any>
    readOnly?: boolean
    demoCase?: Record<string, any> | null
    embedScheduleReport?: boolean
  },
) {
  const planId = options?.planId ?? 'result-plan'
  const plan = options?.plan ?? workflowGraphPlanFixture
  const readOnly = Boolean(options?.readOnly)
  const demoCase = options?.demoCase ?? null
  const context: GraphContextPayload = {
    plan_id: planId,
    plan,
    view: {},
    agents_catalog: Object.values(workflowAgents),
    read_only: readOnly,
    demo_locked: readOnly,
    demo_case: demoCase,
    task_projects: [
      { id: planId, title: '结果页测试项目', demo: false },
      { id: 'other-project', title: '另一个项目', demo: true },
    ],
  }

  await page.route(`**/api/plan/${planId}**`, async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const pathname = url.pathname
    const method = request.method()
    if (pathname === `/api/plan/${planId}/graph-context`) {
      await route.fulfill({ json: context })
      return
    }
    if (pathname === `/api/plan/${planId}/task-decomposition`) {
      await route.fulfill({ json: taskDecompositionFixture })
      return
    }
    if (pathname === `/api/plan/${planId}/document`) {
      if (method === 'GET') {
        await route.fulfill({ json: orchestrationDocumentFixture })
        return
      }
      const body = request.postDataJSON() as { markdown?: string }
      await route.fulfill({
        json: {
          ok: true,
          document: {
            ...orchestrationDocumentFixture.document,
            markdown: body.markdown || '',
            edited: true,
            stale: false,
          },
        },
      })
      return
    }
    if (pathname === `/api/plan/${planId}/execution-context`) {
      await route.fulfill({
        json: {
          ...executionContextFixture,
          plan_id: planId,
          demo_locked: readOnly,
        },
      })
      return
    }
    if (pathname === `/api/plan/${planId}/orchestration-report`) {
      await route.fulfill({ json: orchestrationReportFixture })
      return
    }
    if (pathname === `/api/plan/${planId}/execution` && method === 'GET') {
      await route.fulfill({
        status: 404,
        json: { error: '尚未开始执行' },
      })
      return
    }
    if (pathname === `/api/plan/${planId}` && method === 'PUT') {
      const body = request.postDataJSON() as { plan: Record<string, any> }
      await route.fulfill({ json: { plan: body.plan } })
      return
    }
    await route.fallback()
  })
  if (!options?.embedScheduleReport) {
    await page.route(`**/result/${planId}/orchestration-report*`, (route) =>
      route.fulfill({
        contentType: 'text/html',
        body: '<!doctype html><html><body><h1>排期报告</h1></body></html>',
      }),
    )
  }
  await page.goto(`/result/${planId}`)
  await page.getByLabel('搜索任务').waitFor()
}
