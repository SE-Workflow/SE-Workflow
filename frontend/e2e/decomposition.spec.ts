import { expect, test } from '@playwright/test'
import { decompositionContextFixture } from '../src/test/fixtures/decomposition'
import {
  DECOMPOSITION_WORKFLOW_ID,
  mockDecompositionApi,
} from './support/decomposition'

const fixture = decompositionContextFixture
const path = `/tools/decomposition?run=${fixture.run_id}&version=${fixture.version}&design=${fixture.design_version}`

test.describe('decomposition page', () => {
  test('shows the approved source, design modules and M5 V2 generation form', async ({
    page,
  }) => {
    await mockDecompositionApi(page)
    await page.goto(path)

    await expect(
      page.getByRole('heading', { level: 1, name: '课程管理系统' }),
    ).toBeVisible()
    await expect(
      page.getByText(
        '已加载设计 DESIGN-001 与需求 REQ-001 · 输入标准：模块 1 SDD',
      ),
    ).toBeVisible()
    await expect(
      page.getByText(
        '提交后通过 M5 V2 正式工作流校验模块 1 SDD，并调用大模型生成任务图、独立审查与 15 阶段任务编排。',
      ),
    ).toBeVisible()
    await expect(
      page.getByRole('link', { name: '手动输入模块 1 SDD' }),
    ).toHaveAttribute('href', '/tools/planner?manual=1')
    await expect(
      page.getByRole('link', { name: '查看来源规格' }),
    ).toHaveAttribute(
      'href',
      `/requirements#${fixture.run_id}`,
    )

    await page.getByText('设计模块与需求编号').click()
    await expect(
      page.getByText('DES-001 · 课程管理 · FR-001、FR-002'),
    ).toBeVisible()
    await expect(
      page.getByText('DES-002 · 学习任务 · FR-003'),
    ).toBeVisible()
  })

  test('submits the selected source to the M5 V2 workflow and opens the workbench', async ({
    page,
  }) => {
    await mockDecompositionApi(page)
    await page.goto(path)

    const createRequest = page.waitForRequest(
      (request) =>
        request.method() === 'POST' &&
        new URL(request.url()).pathname === '/api/v1/task-plans/workflows',
    )
    const actionRequest = page.waitForRequest(
      (request) =>
        request.method() === 'POST' &&
        new URL(request.url()).pathname ===
          `/api/v1/task-plans/workflows/${DECOMPOSITION_WORKFLOW_ID}`,
    )
    await page.getByRole('button', { name: '开始任务分解' }).click()

    expect((await createRequest).postDataJSON()).toEqual({
      run_id: fixture.run_id,
      version: fixture.version,
      project_name: fixture.product_name,
      design_version: fixture.design_version,
    })
    expect((await actionRequest).postDataJSON()).toEqual({
      action: 'generate',
      sequence: 1,
    })
    await page.waitForURL(
      new RegExp(`/result/${DECOMPOSITION_WORKFLOW_ID}$`),
    )
  })

  test('keeps the page and shows the generation error', async ({ page }) => {
    await mockDecompositionApi(page, {
      generate: {
        status: 400,
        body: { error: '任务分解生成失败：测试错误' },
      },
    })
    await page.goto(path)

    await page.getByRole('button', { name: '开始任务分解' }).click()
    await expect(
      page.getByRole('heading', { level: 2, name: '任务计划尚未生成' }),
    ).toBeVisible()
    await expect(
      page.getByText(/任务分解生成失败：测试错误/),
    ).toBeVisible()
    await expect(
      page.getByRole('button', { name: '重新尝试生成' }),
    ).toBeVisible()

    let dialogMessage = ''
    page.once('dialog', (dialog) => {
      dialogMessage = dialog.message()
      void dialog.dismiss()
    })
    await page.getByRole('button', { name: '重新尝试生成' }).click()
    expect(dialogMessage).toBe('确认前一次请求已经结束，再重新尝试生成。')
    await expect(
      page.getByRole('heading', { level: 2, name: '任务计划尚未生成' }),
    ).toBeVisible()
  })

  test('restores an unfinished generation request from session storage', async ({
    page,
  }) => {
    const key = `task-generation:${fixture.source}:${fixture.design_version}`
    const requestId = 'b'.repeat(32)
    await page.addInitScript(
      ({ storageKey, stored }) => {
        window.sessionStorage.setItem(storageKey, JSON.stringify(stored))
      },
      {
        storageKey: key,
        stored: { status: 'uncertain', requestId },
      },
    )
    await mockDecompositionApi(page)
    await page.goto(path)

    await expect(
      page.getByRole('heading', {
        level: 2,
        name: '这份规格已发起过任务分解',
      }),
    ).toBeVisible()
    await expect(
      page.getByText('之前的请求可能仍在处理中。确认结束后，可以重新尝试生成。'),
    ).toBeVisible()
    await expect(
      page.getByRole('button', { name: '重新尝试生成' }),
    ).toBeVisible()
  })

  test('reopens a completed M5 V2 workbench target from session storage', async ({
    page,
  }) => {
    const key = `task-generation:${fixture.source}:${fixture.design_version}`
    await page.addInitScript(
      ({ storageKey, target }) => {
        window.sessionStorage.setItem(
          storageKey,
          JSON.stringify({
            status: 'completed',
            url: target,
            requestId: 'c'.repeat(32),
          }),
        )
      },
      {
        storageKey: key,
        target: `/result/${DECOMPOSITION_WORKFLOW_ID}`,
      },
    )
    await mockDecompositionApi(page)
    await page.goto(path)

    await page.waitForURL(
      new RegExp(`/result/${DECOMPOSITION_WORKFLOW_ID}$`),
    )
  })

  test('does not redirect to a legacy V1 result target from session storage', async ({
    page,
  }) => {
    const key = `task-generation:${fixture.source}:${fixture.design_version}`
    await page.addInitScript(
      ({ storageKey }) => {
        window.sessionStorage.setItem(
          storageKey,
          JSON.stringify({
            status: 'completed',
            url: '/result/plan-123#decompose',
            requestId: 'c'.repeat(32),
          }),
        )
      },
      { storageKey: key },
    )
    await mockDecompositionApi(page)
    await page.goto(path)

    await expect(
      page.getByRole('heading', {
        level: 2,
        name: '这份规格已发起过任务分解',
      }),
    ).toBeVisible()
    await expect(page).toHaveURL(/\/tools\/decomposition/)
  })

  test('shows a readable error when the source context cannot be loaded', async ({
    page,
  }) => {
    await mockDecompositionApi(page, {
      contextError: '交接引用的设计版本已失效，请从需求工作页重新打开。',
    })
    await page.goto(path)

    await expect(page.getByRole('alert')).toContainText(
      '交接引用的设计版本已失效，请从需求工作页重新打开。',
    )
    await expect(
      page.getByRole('link', { name: '返回需求与规格' }),
    ).toHaveAttribute('href', '/requirements')
  })

  for (const width of [1280, 1440, 1920]) {
    test(`fits the desktop viewport at ${width}px without horizontal overflow`, async ({
      page,
    }) => {
      await mockDecompositionApi(page)
      await page.setViewportSize({ width, height: 900 })
      await page.goto(path)

      await expect(
        page.getByRole('heading', { level: 1, name: '课程管理系统' }),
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