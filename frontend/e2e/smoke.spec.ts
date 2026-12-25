import { expect, test } from '@playwright/test'
import { mockSettingsApi } from './support/settings'
import { mockHomeApi } from './support/home'
import { mockPlannerApi } from './support/planner'
import { mockRequirementsApi } from './support/requirements'

test('renders the app shell and navigates through its routes', async ({
  page,
}) => {
  await mockHomeApi(page)
  await mockSettingsApi(page)
  await mockPlannerApi(page)
  await mockRequirementsApi(page)
  await page.goto('/')

  await expect(
    page.getByRole('heading', { level: 1, name: /从一个想法/ }),
  ).toBeVisible()
  await expect(page.getByRole('navigation', { name: '主导航' })).toContainText(
    '任务与编排',
  )

  await page.getByRole('link', { name: '设置' }).click()
  await expect(page).toHaveURL(/\/settings$/)
  await expect(
    page.getByRole('heading', { level: 1, name: 'LLM 接入与密钥安全' }),
  ).toBeVisible()

  await page.getByRole('link', { name: '工作台' }).click()
  await expect(page).toHaveURL(/\/$/)
  await expect(
    page.getByRole('heading', { level: 1, name: /从一个想法/ }),
  ).toBeVisible()

  await page.getByRole('link', { name: '任务与编排' }).click()
  await expect(page).toHaveURL(/\/tools\/planner$/)
  await expect(
    page.getByRole('heading', { level: 1, name: '任务分解与编排' }),
  ).toBeVisible()

  await page
    .getByRole('link', { name: '需求与规格', exact: true })
    .click()
  await expect(page).toHaveURL(/\/requirements$/)
  await expect(
    page.getByRole('heading', { level: 1, name: '需求与设计规格' }),
  ).toBeVisible()
})
