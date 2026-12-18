import { expect, test } from '@playwright/test'
import { openWorkflowGraphIsland } from './support/workflowGraph'

test.describe('workflow graph editor', () => {
  test('renders the graph toolbar, canvas, inspector and side panels', async ({
    page,
  }) => {
    await openWorkflowGraphIsland(page)

    await expect(page.getByLabel('搜索任务')).toBeVisible()
    await expect(page.getByText('方案概览')).toBeVisible()
    await expect(page.getByText('执行阶段')).toBeVisible()
    await expect(page.getByText('Agent 负载')).toBeVisible()
    await expect(page.locator('.react-flow__node')).toHaveCount(4)
    await expect(page.getByText('A · 需求澄清')).toBeVisible()
  })

  test('edits a task and adds a new task from the toolbar', async ({
    page,
  }) => {
    await openWorkflowGraphIsland(page)
    await page.locator('.react-flow__node[data-id="B"]').click()
    await expect(page.getByText('编辑任务 · B')).toBeVisible()

    await page.getByLabel(/任务名称/).fill('架构设计（浏览器）')
    await page.getByRole('button', { name: '保存修改' }).click()
    await expect(
      page.getByRole('heading', { name: '架构设计（浏览器）' }),
    ).toBeVisible()

    await page.getByRole('button', { name: '＋ 新增任务' }).first().click()
    await expect(page.getByText('编辑任务 · T01')).toBeVisible()
    await expect(page.locator('.react-flow__node')).toHaveCount(5)
  })

  test('filters the canvas and clears the filters', async ({ page }) => {
    await openWorkflowGraphIsland(page)
    await page.getByLabel('按 Agent 筛选').selectOption('qa')
    await expect(page.locator('.react-flow__node')).toHaveCount(1)
    await expect(page.getByText('D · 集成验收')).toBeVisible()

    await page.getByLabel('搜索任务').fill('不存在的任务')
    await expect(page.getByText('当前筛选条件下没有任务。')).toBeVisible()
    await page.getByRole('button', { name: '清除筛选' }).click()
    await expect(page.locator('.react-flow__node')).toHaveCount(4)
  })

  test('adds a dependency in link mode and exits with Escape', async ({
    page,
  }) => {
    await openWorkflowGraphIsland(page)
    await page.getByRole('button', { name: '连线模式' }).click()
    await expect(page.getByText(/连线模式：先点击起点任务/)).toBeVisible()
    await page.locator('.react-flow__node[data-id="C"]').click()
    await expect(page.getByText(/已选择起点/)).toBeVisible()
    await page.locator('.react-flow__node[data-id="B"]').click()
    await expect(page.getByText(/连线模式：先点击起点任务/)).not.toBeVisible()
    await expect(page.locator('.react-flow__edge')).toHaveCount(5)

    await page.getByRole('button', { name: '连线模式' }).click()
    await page.keyboard.press('Escape')
    await expect(page.getByText(/连线模式：先点击起点任务/)).not.toBeVisible()
  })
})
