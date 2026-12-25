import { expect, test } from '@playwright/test'
import { qualitySummaryFixture } from '../src/test/fixtures/testing'

test.describe('testing page', () => {
  test('shows the last gate counts and command paths', async ({ page }) => {
    await page.route('**/api/testing/summary', (route) =>
      route.fulfill({ json: qualitySummaryFixture }),
    )
    await page.goto('/testing')

    await expect(
      page.getByRole('heading', { level: 1, name: '测试与质量' }),
    ).toBeVisible()
    const metrics = page.getByRole('region', { name: '测试规模' })
    await expect(metrics.getByText('331')).toBeVisible()
    await expect(metrics.getByText('127')).toBeVisible()
    await expect(metrics.getByText('69')).toBeVisible()
    await expect(metrics.getByText('726')).toBeVisible()
    await expect(metrics.getByText('1253')).toBeVisible()
    await expect(
      page.getByText('python -m pytest tests/quality_gate -q'),
    ).toBeVisible()
    await expect(page.getByText('最近一次门禁：通过')).toBeVisible()
  })

  test('shows an explicit empty state before a full gate has run', async ({
    page,
  }) => {
    await page.route('**/api/testing/summary', (route) =>
      route.fulfill({ json: { available: false } }),
    )
    await page.goto('/testing')

    await expect(page.getByText(/尚无完整门禁统计/)).toBeVisible()
    await expect(
      page.getByText('python tests/quality_gate/run_all.py').first(),
    ).toBeVisible()
  })

  for (const width of [1280, 1440, 1920]) {
    test(`fits the desktop viewport at ${width}px without horizontal overflow`, async ({
      page,
    }) => {
      await page.route('**/api/testing/summary', (route) =>
        route.fulfill({ json: qualitySummaryFixture }),
      )
      await page.setViewportSize({ width, height: 900 })
      await page.goto('/testing')

      await expect(
        page.getByRole('heading', { level: 1, name: '测试与质量' }),
      ).toBeVisible()
      await expect(page.getByText('最近一次门禁：通过')).toBeVisible()
      const hasHorizontalOverflow = await page.evaluate(
        () =>
          document.documentElement.scrollWidth >
          document.documentElement.clientWidth,
      )
      expect(hasHorizontalOverflow).toBe(false)
    })
  }
})
