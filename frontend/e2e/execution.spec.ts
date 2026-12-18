import { expect, test } from '@playwright/test'
import {
  agentExecutionFixture,
  executionContextAgentFixture,
  executionContextApprovalFixture,
  waitingHumanExecutionFixture,
} from '../src/test/fixtures/execution'
import { openExecutionIsland } from './support/execution'

async function calls(page: import('@playwright/test').Page) {
  return page.evaluate(() =>
    (
      window as unknown as {
        __SE_WORKFLOW__: { calls: string[] }
      }
    ).__SE_WORKFLOW__.calls,
  )
}

test.describe('execution island', () => {
  test('renders a simulated execution record and task context', async ({
    page,
  }) => {
    await openExecutionIsland(page)

    await expect(
      page.getByRole('heading', { name: '执行任务' }),
    ).toBeVisible()
    await expect(page.getByText('当前执行方式 · 模拟执行')).toBeVisible()
    await expect(page.getByText('模拟执行记录')).toBeVisible()
    await expect(page.getByText(/T01 · 设计总体架构/)).toBeVisible()
    await expect(page.getByText('执行状态：已完成')).toBeVisible()
    await expect(
      page.getByText('「设计总体架构」模拟执行完成。'),
    ).toBeVisible()
    await expect(
      page.getByRole('button', { name: '■ 停止' }),
    ).toBeVisible()
    await expect(
      page.getByRole('link', { name: '下载本次执行记录' }),
    ).toHaveAttribute(
      'href',
      `/api/plan/${'80ceadb510be5fbc896c2216aca0784d'}/execution`,
    )
  })

  test('calls the result execution bridge for start and stop', async ({ page }) => {
    await openExecutionIsland(page, { execution: null })

    await expect(page.getByText('当前执行方式 · 模拟执行')).toBeVisible()
    const start = page.getByRole('button', { name: '▶ 开始执行' })
    await expect(start).toBeEnabled()
    await start.click()
    await expect.poll(() => calls(page)).toContain('start')
    await expect(page.locator('#exec-inject-conflict')).toBeVisible()

    await openExecutionIsland(page)
    await page.getByRole('button', { name: '■ 停止' }).click()
    await expect.poll(() => calls(page)).toContain('stop')
  })

  test('shows the human intervention dialog and sends the decision', async ({
    page,
  }) => {
    await openExecutionIsland(page, {
      execution: waitingHumanExecutionFixture,
    })

    const dialog = page.getByRole('dialog')
    await expect(dialog).toBeVisible()
    await expect(dialog).toContainText('需要人工干预')
    await expect(dialog).toContainText('连续调整后仍未通过验收')
    await expect(page.locator('#human-note')).toBeVisible()
    await page.getByRole('button', { name: /重试/ }).click()

    await expect.poll(() => calls(page)).toContain('decision:retry')
  })

  test('shows approval controls when the execution context allows approval', async ({
    page,
  }) => {
    await openExecutionIsland(page, {
      context: executionContextApprovalFixture,
      execution: null,
    })

    await expect(
      page.getByRole('button', { name: '人工放行' }),
    ).toBeVisible()
    await expect(page.getByLabel('reviewer')).toBeVisible()
    await expect(page.getByLabel('scope（放行范围）')).toBeVisible()
  })

  test('renders agent execution details and workspace files', async ({
    page,
  }) => {
    await openExecutionIsland(page, {
      context: executionContextAgentFixture,
      execution: agentExecutionFixture,
      workspace: true,
    })

    await expect(page.getByText('内置 Agent 执行记录')).toBeVisible()
    await expect(
      page.getByText('当前执行方式 · 内置代码 Agent（真实执行）'),
    ).toBeVisible()
    await expect(page.getByText('最终交付验收 · 通过')).toBeVisible()
    await expect(page.getByText(/正常交付物已自动保存到/)).toBeVisible()
    await expect(page.getByText('src/main.py')).toBeVisible()
    await expect(
      page.getByRole('link', { name: '下载工作区 ZIP' }),
    ).toBeVisible()
  })

  for (const width of [1280, 1440, 1920]) {
    test(`fits the desktop viewport at ${width}px without horizontal overflow`, async ({
      page,
    }) => {
      await openExecutionIsland(page)
      await page.setViewportSize({ width, height: 900 })

      await expect(
        page.getByRole('heading', { name: '执行任务' }),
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
