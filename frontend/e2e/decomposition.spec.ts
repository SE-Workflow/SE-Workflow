import { expect, test } from '@playwright/test'
import { decompositionContextFixture } from '../src/test/fixtures/decomposition'
import { mockDecompositionApi } from './support/decomposition'

const fixture = decompositionContextFixture
const path = `/tools/decomposition?run=${fixture.run_id}&version=${fixture.version}&design=${fixture.design_version}`

test.describe('decomposition page', () => {
  test('shows the approved source, design modules and generation form', async ({
    page,
  }) => {
    await mockDecompositionApi(page)
    await page.goto(path)

    await expect(
      page.getByRole('heading', { level: 1, name: '课程管理系统' }),
    ).toBeVisible()
    await expect(
      page.getByText('已加载设计 DESIGN-001 与需求 REQ-001'),
    ).toBeVisible()
    await expect(
      page.getByText(
        '提交时在进程内完成 Spec2Plan 任务分解与资源受限排期，不调用大模型。',
      ),
    ).toBeVisible()
    await expect(
      page.getByRole('link', { name: '手动输入任务需求' }),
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

  test('submits the selected source and opens the result page', async ({
    page,
  }) => {
    await mockDecompositionApi(page)
    await page.goto(path)

    const requestPromise = page.waitForRequest(
      (request) =>
        request.method() === 'POST' &&
        new URL(request.url()).pathname === '/api/planner/decomposition',
    )
    await page.getByRole('button', { name: '开始任务分解' }).click()
    const request = await requestPromise

    expect(request.postDataJSON()).toMatchObject({
      source: fixture.source,
      request_id: fixture.request_id,
      design_version: fixture.design_version,
    })
    await page.waitForURL(/\/result\/plan-123#decompose/)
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

  test('reopens a completed generation target from session storage', async ({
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

    await page.waitForURL(/\/result\/plan-123#decompose/)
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
