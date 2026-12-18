import { expect, test } from '@playwright/test'

for (const width of [1280, 1440, 1920]) {
  test(`fits the desktop viewport at ${width}px without horizontal overflow`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/')

    await expect(
      page.getByRole('heading', { level: 1, name: '工作台' }),
    ).toBeVisible()

    const hasHorizontalOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
    )
    expect(hasHorizontalOverflow).toBe(false)
  })
}
