import { expect, test } from '@playwright/test'
import { mockHomeApi } from './support/home'

for (const width of [1280, 1440, 1920]) {
  test(`fits the desktop viewport at ${width}px without horizontal overflow`, async ({
    page,
  }) => {
    await mockHomeApi(page)
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/')

    await expect(
      page.getByRole('heading', { level: 1, name: /从一个想法/ }),
    ).toBeVisible()
    await expect(page.getByText('规格已确认')).toBeVisible()

    const hasHorizontalOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
    )
    expect(hasHorizontalOverflow).toBe(false)
  })
}
