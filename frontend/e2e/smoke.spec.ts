import { expect, test } from '@playwright/test'

test('renders the frontend migration shell and navigates through its routes', async ({
  page,
}) => {
  await page.goto('/')

  await expect(
    page.getByRole('heading', { level: 1, name: '工作台' }),
  ).toBeVisible()
  await expect(page.getByRole('navigation', { name: '主导航' })).toContainText(
    '任务与编排',
  )

  await page.getByRole('link', { name: '设置' }).click()
  await expect(page).toHaveURL(/\/settings$/)
  await expect(
    page.getByRole('heading', { level: 1, name: '设置' }),
  ).toBeVisible()
})
