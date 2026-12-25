import { expect, test } from '@playwright/test'
import {
  mockScheduleReportApi,
  scheduleReportPath,
} from './support/scheduleReport'

test.describe('React schedule report', () => {
  test('renders the report overview, KPIs, tabs and DAG', async ({ page }) => {
    await mockScheduleReportApi(page)
    await page.goto(scheduleReportPath())

    await expect(page).toHaveTitle('Agent 编排可视化报告')
    await expect(
      page.getByRole('heading', { level: 1, name: 'Agent 编排可视化报告' }),
    ).toBeVisible()
    await expect(page.locator('#req')).toContainText('每日待办')
    await expect(page.locator('#onboarding')).toContainText(
      '第一次使用？先花 30 秒看懂这份项目计划',
    )
    await expect(page.locator('#overview')).toContainText('项目概览')
    await expect(page.locator('#overview')).toContainText('HEFT 排期工期')
    await expect(page.locator('#kpis')).toContainText('HEFT 总工期')
    await expect(page.locator('#kpis')).toContainText('整体评级')
    await expect(page.getByRole('tab', { name: '编排流程图' })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    await expect(page.locator('#dagSvg')).toBeVisible()
    await expect(page.locator('.dag-node')).toHaveCount(11)
    await expect(page.getByRole('navigation', { name: '主导航' })).toHaveCount(0)
  })

  test('switches between all report tabs', async ({ page }) => {
    await mockScheduleReportApi(page)
    await page.goto(scheduleReportPath())

    await page.getByRole('tab', { name: '执行甘特图' }).click()
    await expect(page.locator('#panel-gantt')).toBeVisible()
    await expect(page.locator('#gantt .block').first()).toBeVisible()

    await page.getByRole('tab', { name: '阶段波次' }).click()
    await expect(page.locator('#panel-waves')).toBeVisible()
    await expect(page.locator('#waves')).toContainText('阶段 1')

    await page.getByRole('tab', { name: '浮动分析' }).click()
    await expect(page.locator('#panel-float')).toBeVisible()
    await expect(page.locator('#floatTable')).toContainText('CPM ES')

    await page.getByRole('tab', { name: '质量指标' }).click()
    await expect(page.locator('#panel-metrics')).toBeVisible()
    await expect(page.locator('#panel-metrics')).toContainText('工期与并行度')
    await expect(page.locator('#panel-metrics')).toContainText(
      '角色利用率与负载',
    )
    await expect(page.locator('#mLeft')).toContainText('HEFT 总工期')
  })

  test('focuses the selected task in the Gantt from the query', async ({
    page,
  }) => {
    await mockScheduleReportApi(page)
    await page.goto(scheduleReportPath('T01'))

    await expect(
      page.getByRole('tab', { name: '执行甘特图' }),
    ).toHaveAttribute('aria-selected', 'true')
    await expect(page.locator('#ganttTaskLocation')).toHaveText(
      /已定位：T01/,
    )
    await expect(page.locator('#gantt .block.is-traced')).toBeVisible()
    await expect(page.locator('#gantt .block.is-traced')).toHaveAttribute(
      'data-id',
      'T01',
    )
  })

  test('supports DAG dependency and flow toggles, tooltip, and help', async ({
    page,
  }) => {
    await mockScheduleReportApi(page)
    await page.goto(scheduleReportPath())

    const svg = page.locator('#dagSvg')
    await expect(svg).toHaveClass(/essential-only/)
    await page.locator('#cpToggle').uncheck()
    await expect(svg).not.toHaveClass(/essential-only/)

    await page.locator('#flowToggle').check()
    await expect(svg).toHaveClass(/flowing/)

    await page.locator('.dag-node').filter({ hasText: 'T01' }).hover()
    await expect(page.locator('#tooltip')).toBeVisible()
    await expect(page.locator('#tooltip')).toContainText('接口与契约')
    await page.mouse.move(10, 10)
    await expect(page.locator('#tooltip')).toBeHidden()

    await page.getByRole('button', { name: '使用帮助' }).click()
    await expect(page.locator('#helpMask')).toBeVisible()
    await expect(page.getByText('使用帮助与名词解释')).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(page.locator('#helpMask')).toBeHidden()
  })

  test('supports Gantt toggles and CSV export', async ({ page }) => {
    await mockScheduleReportApi(page)
    await page.goto(scheduleReportPath())
    await page.getByRole('tab', { name: '执行甘特图' }).click()

    await expect(page.locator('#gantt .g-row')).toHaveCount(5)
    await page.locator('#ganttIdleToggle').check()
    await expect(page.locator('#gantt .g-row')).toHaveCount(12)

    await expect(page.locator('#gantt .wait').first()).toBeVisible()
    await page.locator('#ganttWaitToggle').uncheck()
    await expect(page.locator('#gantt .wait')).toHaveCount(0)

    const download = page.waitForEvent('download')
    await page.locator('#ganttExport').click()
    await expect((await download).suggestedFilename()).toBe(
      'orchestration-schedule.csv',
    )
  })

  test('drags and resets DAG node positions', async ({ page }) => {
    await mockScheduleReportApi(page)
    await page.goto(scheduleReportPath())

    const node = page.locator('.dag-node').filter({ hasText: 'T01' })
    const foreignObject = node.locator('xpath=..')
    const beforeX = await foreignObject.getAttribute('x')
    const beforeY = await foreignObject.getAttribute('y')
    await node.hover()
    const box = await node.boundingBox()
    expect(box).not.toBeNull()
    if (!box) return
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2)
    await page.mouse.down()
    await page.mouse.move(
      box.x + box.width / 2 + 80,
      box.y + box.height / 2 + 30,
      { steps: 5 },
    )
    await page.mouse.up()
    await expect
      .poll(() => foreignObject.getAttribute('x'))
      .not.toBe(beforeX)
    await expect
      .poll(() => foreignObject.getAttribute('y'))
      .not.toBe(beforeY)

    await page.locator('#dagReset').click()
    await expect(foreignObject).toHaveAttribute('x', beforeX ?? '0')
    await expect(foreignObject).toHaveAttribute('y', beforeY ?? '0')
  })

  test('closes onboarding and remembers the choice', async ({ page }) => {
    await mockScheduleReportApi(page)
    await page.goto(scheduleReportPath())
    await expect(page.locator('#onboarding')).toBeVisible()
    await page.locator('#obClose').click()
    await expect(page.locator('#onboarding')).toBeHidden()
    await page.reload()
    await expect(page.locator('#onboarding')).toHaveCount(0)
  })

  test('shows a report loading error', async ({ page }) => {
    await mockScheduleReportApi(page, {
      status: 502,
      body: { error: 'Agent 编排报告生成失败' },
    })
    await page.goto(scheduleReportPath())

    await expect(page.getByRole('alert')).toContainText(
      'Agent 编排报告生成失败',
    )
  })

  for (const width of [1280, 1440, 1920]) {
    test(`fits the desktop viewport at ${width}px without horizontal overflow`, async ({
      page,
    }) => {
      await mockScheduleReportApi(page)
      await page.setViewportSize({ width, height: 900 })
      await page.goto(scheduleReportPath())

      await expect(
        page.getByRole('heading', { level: 1, name: 'Agent 编排可视化报告' }),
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
