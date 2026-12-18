import { expect, test } from '@playwright/test'
import { openTaskDecompositionIsland } from './support/taskDecomposition'

test.describe('task decomposition island', () => {
  test('renders the task plan and WBS tree', async ({ page }) => {
    await openTaskDecompositionIsland(page)

    await expect(page.getByRole('heading', { name: '任务分解' })).toBeVisible()
    await expect(
      page.getByRole('heading', { name: /课程管理系统 · V1/ }),
    ).toBeVisible()
    await expect(
      page.getByText('来源设计 SDD-001 · 需求 V1 · Mock 离线预览'),
    ).toBeVisible()
    await expect(
      page.getByRole('button', { name: /总体设计与验收基线 DES-/ }),
    ).toBeVisible()
    await expect(
      page.getByRole('button', { name: /T01.*设计总体架构/ }),
    ).toBeVisible()
    await expect(
      page.getByRole('link', { name: '导入新规格' }),
    ).toHaveAttribute('href', '/tools/planner')
  })

  test('switches to the dependency graph and opens a node task', async ({
    page,
  }) => {
    await openTaskDecompositionIsland(page)
    await page.getByRole('button', { name: '任务依赖图' }).click()

    await expect(page.locator('.react-flow__node')).toHaveCount(2)
    await expect(page.locator('.react-flow__node', { hasText: 'T01' })).toBeVisible()
    await page.locator('.react-flow__node', { hasText: 'T01' }).click()

    await expect(
      page.getByRole('heading', { name: '详细任务分解文档' }),
    ).toBeVisible()
  })

  test('switches to the task document and exposes downloads', async ({
    page,
  }) => {
    await openTaskDecompositionIsland(page)
    await page.getByRole('button', { name: '任务文档' }).click()

    await expect(
      page.getByRole('heading', { name: '详细任务分解文档' }),
    ).toBeVisible()
    await expect(
      page.getByRole('link', { name: '下载任务分解文档' }),
    ).toHaveAttribute(
      'href',
      `/tools/planner/decomposition/${'80ceadb510be5fbc896c2216aca0784d'}/download/md?doc=tasks`,
    )
    await page.getByText('需求追溯与验收').click()
    await expect(page.getByText(/教师可以创建课程/)).toBeVisible()
  })

  for (const width of [1280, 1440, 1920]) {
    test(`fits the desktop viewport at ${width}px without horizontal overflow`, async ({
      page,
    }) => {
      await openTaskDecompositionIsland(page)
      await page.setViewportSize({ width, height: 900 })

      await expect(
        page.getByRole('heading', { name: /课程管理系统 · V1/ }),
      ).toBeVisible()
      await expect(
        page.getByRole('button', { name: /T01.*设计总体架构/ }),
      ).toBeVisible()

      const overflow = await page.evaluate(
        () =>
          document.documentElement.scrollWidth -
          document.documentElement.clientWidth,
      )
      expect(overflow).toBeLessThanOrEqual(0)
    })
  }
})
