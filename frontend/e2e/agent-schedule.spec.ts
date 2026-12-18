import { expect, test } from '@playwright/test'
import {
  schedulePlanId,
  scheduleWorkflowStateWithoutSnapshot,
} from '../src/test/fixtures/scheduleIsland'
import { openAgentScheduleIsland } from './support/agentSchedule'

test.describe('agent schedule island', () => {
  test('renders the schedule snapshot, task context and report iframe', async ({
    page,
  }) => {
    await openAgentScheduleIsland(page)

    await expect(
      page.getByRole('heading', { name: 'Agent 排期甘特' }),
    ).toBeVisible()
    await expect(page.getByText('SCHEDULE SNAPSHOT')).toBeVisible()
    await expect(page.getByText(/T01 · 设计总体架构/)).toBeVisible()
    await expect(
      page.getByRole('link', { name: '新窗口打开 ↗' }),
    ).toHaveAttribute(
      'href',
      `/result/${schedulePlanId}/orchestration-report?task=T01`,
    )
    await expect(
      page.getByRole('button', { name: '返回任务详情' }),
    ).toHaveAttribute('data-trace-view', 'graph')
    const frame = page.getByTitle('Agent 编排排期甘特图')
    await expect(frame).toBeVisible()
    await expect(frame).toHaveAttribute(
      'src',
      new RegExp(
        `/result/${schedulePlanId}/orchestration-report\\?task=T01&_ts=\\d+`,
      ),
    )
    await expect(frame.contentFrame().getByText('排期报告')).toBeVisible()
  })

  test('shows the CPM estimate state when no snapshot exists', async ({
    page,
  }) => {
    await openAgentScheduleIsland(page, {
      state: scheduleWorkflowStateWithoutSnapshot,
    })

    await expect(
      page.getByText('CPM ESTIMATE · 尚无编排快照'),
    ).toBeVisible()
    await expect(
      page.getByText(/当前方案没有可用的编排快照/),
    ).toBeVisible()
  })

  test('reloads the iframe after the plan is saved', async ({ page }) => {
    await openAgentScheduleIsland(page)
    await expect(page.getByTitle('Agent 编排排期甘特图')).toBeVisible()

    await page.evaluate((planId) => {
      const workflow = (
        window as unknown as {
          __SE_WORKFLOW__: { state: Record<string, unknown> }
        }
      ).__SE_WORKFLOW__
      workflow.state.selectedNodeId = 'T02'
      workflow.state.dirty = true
      window.dispatchEvent(
        new CustomEvent('se:result-plan-saved', {
          detail: { planId },
        }),
      )
    }, schedulePlanId)

    await expect(page.getByText(/T02 · 实现课程管理接口/)).toBeVisible()
    await expect(page.getByText('排期以最近保存的计划为准。')).toBeVisible()
    await expect(page.getByTitle('Agent 编排排期甘特图')).toHaveAttribute(
      'src',
      new RegExp(
        `/result/${schedulePlanId}/orchestration-report\\?task=T02&_ts=\\d+`,
      ),
    )
  })

  for (const width of [1280, 1440, 1920]) {
    test(`fits the desktop viewport at ${width}px without horizontal overflow`, async ({
      page,
    }) => {
      await openAgentScheduleIsland(page)
      await page.setViewportSize({ width, height: 900 })

      await expect(
        page.getByRole('heading', { name: 'Agent 排期甘特' }),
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
