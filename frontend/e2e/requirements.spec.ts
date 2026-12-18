import { expect, test } from '@playwright/test'
import {
  courseExampleFixture,
  requirementsRunId,
} from '../src/test/fixtures/requirements'
import { mockRequirementsApi } from './support/requirements'

test.describe('requirements page', () => {
  test('creates a run from the course example and opens the workspace', async ({
    page,
  }) => {
    await mockRequirementsApi(page, { runs: [] })
    await page.goto('/requirements')

    await expect(
      page.getByRole('heading', { level: 1, name: '需求与设计规格' }),
    ).toBeVisible()
    await page.getByRole('button', { name: '填入课程案例' }).click()
    await expect(page.getByLabel(/产品想法/)).toHaveValue(courseExampleFixture)
    await page.getByRole('button', { name: '开始分析 →' }).click()

    await expect(page).toHaveURL(new RegExp(`#${requirementsRunId}$`))
    await expect(
      page.getByRole('heading', { name: '课程管理系统' }),
    ).toBeVisible()
  })

  test('shows the idea workspace, actions and artifact links', async ({
    page,
  }) => {
    await mockRequirementsApi(page)
    await page.goto(`/requirements#${requirementsRunId}`)

    await expect(
      page.getByRole('heading', { name: '课程管理系统' }),
    ).toBeVisible()
    await expect(
      page.getByRole('heading', { name: /请确认或补充/ }),
    ).toBeVisible()
    await expect(page.getByLabel(/操作者姓名/)).toBeVisible()
    await expect(
      page.getByRole('link', { name: 'Markdown' }),
    ).toHaveAttribute(
      'href',
      `/api/requirements/runs/${requirementsRunId}/artifacts/idea/1?format=md`,
    )
    await expect(
      page.getByRole('link', { name: '下载阶段产物 ZIP' }),
    ).toHaveAttribute(
      'href',
      `/api/requirements/runs/${requirementsRunId}/artifacts.zip`,
    )
  })

  test('submits clarification answers and gate binding', async ({ page }) => {
    await mockRequirementsApi(page)
    await page.goto(`/requirements#${requirementsRunId}`)
    await page.getByRole('heading', { name: /请确认或补充/ }).waitFor()

    await page.getByRole('button', { name: '回答这项' }).first().click()
    await page.getByLabel('你的补充').fill('优先支持课程和成绩管理')
    await page.getByLabel(/操作者姓名/).fill('验收人')

    const requestPromise = page.waitForRequest(
      (request) =>
        request.url().endsWith('/respond') && request.method() === 'POST',
    )
    await page
      .getByRole('button', { name: '汇总提交补充' })
      .last()
      .click()
    const request = await requestPromise
    const payload = request.postDataJSON()

    expect(payload.action).toBe('clarify')
    expect(payload.actor).toBe('验收人')
    expect(payload.note).toContain('优先支持课程和成绩管理')
    expect(payload.artifact_id).toBe('IDEA-001')
    expect(payload.revision).toBe(3)
    expect(payload.version).toBe(1)
  })

  for (const width of [1280, 1440, 1920]) {
    test(`fits the desktop viewport at ${width}px without horizontal overflow`, async ({
      page,
    }) => {
      await mockRequirementsApi(page)
      await page.setViewportSize({ width, height: 900 })
      await page.goto(`/requirements#${requirementsRunId}`)

      await expect(
        page.getByRole('heading', { name: '课程管理系统' }),
      ).toBeVisible()
      await expect(
        page.getByRole('heading', { name: /请确认或补充/ }),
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
