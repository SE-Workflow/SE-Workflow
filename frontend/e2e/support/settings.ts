import type { Page } from '@playwright/test'
import {
  settingsFixture,
  promptsFixture,
} from '../../src/test/fixtures/settings'

type TestResponse = {
  status: number
  body: unknown
}

export async function mockSettingsApi(
  page: Page,
  options?: {
    settings?: typeof settingsFixture
    prompts?: typeof promptsFixture
    testResponse?: TestResponse
  },
) {
  const testResponse =
    options?.testResponse ??
    ({
      status: 200,
      body: {
        ok: true,
        model: 'deepseek-chat',
        base_url: 'https://api.deepseek.com/v1',
        latency_ms: 123,
        reply: 'OK',
      },
    } satisfies TestResponse)

  await page.route('**/api/**', async (route) => {
    const pathname = new URL(route.request().url()).pathname
    if (pathname === '/api/settings') {
      await route.fulfill({
        json: options?.settings ?? settingsFixture,
      })
      return
    }
    if (pathname === '/api/settings/prompts') {
      await route.fulfill({
        json: options?.prompts ?? promptsFixture,
      })
      return
    }
    if (pathname === '/api/llm/test') {
      await route.fulfill({
        status: testResponse.status,
        json: testResponse.body,
      })
      return
    }
    await route.fallback()
  })
}
