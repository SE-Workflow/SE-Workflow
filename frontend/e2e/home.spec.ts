import { expect, test } from '@playwright/test'
import { requirementRunsFixture } from '../src/test/fixtures/home'
import { mockHomeApi } from './support/home'

test.describe('home page', () => {
  test('shows hero, demo cases, workflow stages and recent runs', async ({
    page,
  }) => {
    await mockHomeApi(page)
    await page.goto('/')

    await expect(
      page.getByRole('heading', { level: 1, name: /从一个想法/ }),
    ).toBeVisible()
    await expect(page.getByRole('heading', { name: '演示案例' })).toBeVisible()
    await expect(
      page.getByRole('heading', { name: '每日待办', exact: true }),
    ).toBeVisible()
    await expect(page.getByText('从这里开始')).toBeVisible()
    await expect(
      page.getByRole('heading', { name: '测试与质量' }),
    ).toBeVisible()
    await expect(
      page.getByRole('link', { name: '打开完整流程 →' }),
    ).toHaveAttribute('href', '/demo/daily-todo')
    await expect(
      page.getByRole('heading', { name: '继续之前的需求流程' }),
    ).toBeVisible()
    await expect(page.getByText('规格已确认')).toBeVisible()
    await expect(page.getByText('Mock 演示')).toBeVisible()
  })

  test('refreshes the recent runs list', async ({ page }) => {
    await mockHomeApi(page, {
      runs: (call) =>
        call === 1
          ? requirementRunsFixture
          : [
              {
                ...requirementRunsFixture[0],
                idea: '刷新后的流程',
                run_id: 'refreshed-run',
                stage: 'WAITING_FOR_USER',
              },
            ],
    })
    await page.goto('/')

    await expect(page.getByText('规格已确认')).toBeVisible()
    await page.getByRole('button', { name: '刷新记录' }).click()

    await expect(page.getByText('刷新后的流程')).toBeVisible()
    await expect(page.getByText('等待你补充信息')).toBeVisible()
    await expect(page.getByText('规格已确认')).toHaveCount(0)
  })

  test('shows the empty recent-run state', async ({ page }) => {
    await mockHomeApi(page, { runs: [] })
    await page.goto('/')

    await expect(page.getByText('还没有需求流程')).toBeVisible()
  })
})
