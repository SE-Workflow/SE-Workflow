import { expect, test } from '@playwright/test'
import { openResultPage } from './support/resultPage'

test.describe('React result page shell', () => {
  test('renders the summary, tabs, page actions and graph workspace', async ({
    page,
  }) => {
    await openResultPage(page)

    await expect(page).toHaveTitle(/工作流程图/)
    await expect(
      page.getByRole('heading', {
        level: 1,
        name: /为课程学习平台设计任务依赖与执行流程/,
      }),
    ).toBeVisible()
    await expect(page.getByRole('button', { name: 'JSON' })).toBeVisible()
    await expect(page.getByRole('button', { name: '导出' })).toBeVisible()
    await expect(
      page.getByRole('button', { name: '保存', exact: true }),
    ).toBeVisible()
    await expect(
      page.getByRole('tab', { name: /任务分解/ }),
    ).toBeVisible()
    await expect(
      page.getByRole('tab', { name: /工作流程图/ }),
    ).toHaveAttribute('aria-selected', 'true')
    await expect(
      page.getByRole('tab', { name: /Agent 排期/ }),
    ).toBeVisible()
    await expect(
      page.getByRole('tab', { name: /执行任务/ }),
    ).toBeVisible()
    await expect(page.getByText('方案概览')).toBeVisible()
    await expect(page.locator('.react-flow__node')).toHaveCount(4)
  })

  test('keeps task context when tracing to schedule and execution', async ({
    page,
  }) => {
    await openResultPage(page)
    await page.locator('.react-flow__node[data-id="A"]').click()
    await page.getByRole('button', { name: '定位到甘特图' }).click()

    await expect(
      page.getByRole('tab', { name: /Agent 排期/ }),
    ).toHaveAttribute('aria-selected', 'true')
    await expect(
      page.locator('#pane-schedule').getByText('A · 需求澄清'),
    ).toBeVisible()

    await page.getByRole('tab', { name: /执行任务/ }).click()
    await expect(
      page.locator('#pane-execution').getByText('A · 需求澄清'),
    ).toBeVisible()
    await page
      .locator('#pane-execution')
      .getByRole('button', { name: '返回任务详情' })
      .click()
    await expect(
      page.getByRole('tab', { name: /工作流程图/ }),
    ).toHaveAttribute('aria-selected', 'true')
    await expect(page.getByText('编辑任务 · A')).toBeVisible()
  })

  test('renders the task decomposition and document tabs', async ({ page }) => {
    await openResultPage(page)
    await page.getByRole('tab', { name: /任务分解/ }).click()
    await expect(
      page.getByRole('heading', { name: '任务分解', exact: true }),
    ).toBeVisible()
    await expect(page.locator('#pane-decompose')).toContainText('T01')

    await page.getByRole('tab', { name: /编排文档/ }).click()
    await expect(
      page.locator('#orchestration-document-title'),
    ).toBeVisible()
  })

  test('embeds the React schedule report in the Agent schedule tab', async ({
    page,
  }) => {
    await openResultPage(page, { embedScheduleReport: true })
    await page.getByRole('tab', { name: /Agent 排期/ }).click()

    const report = page.frameLocator('#schedule-report-frame')
    await expect(
      report.getByRole('heading', {
        level: 1,
        name: 'Agent 编排可视化报告',
      }),
    ).toBeVisible()
    await expect(
      report.getByRole('tab', { name: '执行甘特图' }),
    ).toBeVisible()
  })

  test('opens the JSON dialog and saves from the page header', async ({
    page,
  }) => {
    await openResultPage(page)
    await page.getByRole('button', { name: 'JSON' }).click()
    await expect(
      page.getByRole('dialog').getByText('方案 JSON'),
    ).toBeVisible()
    await expect(page.getByRole('dialog')).toContainText('"nodes"')
    await page.getByRole('dialog').getByRole('button', { name: '关闭' }).click()

    const saveRequest = page.waitForRequest(
      (request) =>
        request.method() === 'PUT' &&
        request.url().endsWith('/api/plan/result-plan'),
    )
    await page.getByRole('tab', { name: /编排文档/ }).click()
    await page
      .getByRole('button', { name: '保存', exact: true })
      .click()
    await saveRequest
    await expect(page.getByText('方案已保存到服务端')).toBeVisible()
  })

  test('shows the read-only demo banner and locks editing', async ({ page }) => {
    await openResultPage(page, {
      readOnly: true,
      demoCase: {
        id: 'course-demo',
        title: '课程演示',
        scope: 'mvp',
        requirement_run_id: 'a'.repeat(32),
      },
    })
    await expect(page.getByText(/演示案例.*课程演示.*只读回放/)).toBeVisible()
    await expect(
      page.getByRole('button', { name: '保存', exact: true }),
    ).toBeDisabled()
    await expect(
      page.getByRole('button', { name: '＋ 新增任务' }).first(),
    ).toBeDisabled()
  })

  test('fits the desktop viewport at 1280px without horizontal overflow', async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1280, height: 900 })
    await openResultPage(page)
    const hasHorizontalOverflow = await page.evaluate(
      () =>
        document.documentElement.scrollWidth >
        document.documentElement.clientWidth,
    )
    expect(hasHorizontalOverflow).toBe(false)
  })
})
