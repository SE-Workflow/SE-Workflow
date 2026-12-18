import fs from 'node:fs'
import path from 'node:path'
import type { Page } from '@playwright/test'
import type {
  AgentDocument,
  OrchestrationDocumentPayload,
} from '../../src/api/orchestrationDocument'
import {
  orchestrationDocumentFixture,
  orchestrationDocumentPlanId,
} from '../../src/test/fixtures/orchestrationDocument'

export async function openOrchestrationDocumentIsland(
  page: Page,
  options?: {
    payload?: OrchestrationDocumentPayload
    planId?: string
    savedDocument?: (markdown: string) => AgentDocument
    regeneratedDocument?: (markdown: string) => AgentDocument
  },
) {
  const planId = options?.planId ?? orchestrationDocumentPlanId
  const payload = options?.payload ?? orchestrationDocumentFixture
  const html = fs
    .readFileSync(path.resolve('dist/index.html'), 'utf8')
    .replace(
      '<div id="root"></div>',
      `<div id="orchestration-document-island" data-plan-id="${planId}"></div>`,
    )
  const documentUrl = `/api/plan/${planId}/document`

  await page.route(`**${documentUrl}`, async (route) => {
    if (route.request().method() === 'GET') {
      await route.fulfill({ json: payload })
      return
    }
    if (route.request().method() === 'PUT') {
      const body = route.request().postDataJSON() as { markdown: string }
      const document = options?.savedDocument?.(body.markdown) ?? {
        ...payload.document,
        markdown: body.markdown,
        edited: true,
        stale: false,
        updated_at: '2026-12-18 17:25:00',
      }
      await route.fulfill({ json: { ok: true, document } })
      return
    }
    await route.fallback()
  })
  await page.route(`**${documentUrl}/regenerate`, async (route) => {
    const document = options?.regeneratedDocument?.('') ?? {
      ...payload.document,
      markdown: '# Re-generated\n\nGenerated from the current plan.',
      edited: false,
      stale: false,
      generated_at: '2026-12-18 17:30:00',
    }
    await route.fulfill({ json: { ok: true, document } })
  })
  await page.route('**/__orchestration-document-island', (route) =>
    route.fulfill({ contentType: 'text/html', body: html }),
  )
  await page.goto('/__orchestration-document-island')
}
