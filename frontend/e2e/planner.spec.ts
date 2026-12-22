import { expect, test } from '@playwright/test'
import { mockPlannerApi } from './support/planner'

test.describe('planner page', () => {
  test('shows input defaults, advanced inputs and recent plans', async ({
    page,
  }) => {
    await mockPlannerApi(page)
    await page.goto('/tools/planner')

    await expect(
      page.getByRole('heading', { level: 1, name: '任务分解与编排' }),
    ).toBeVisible()
    await expect(page.getByLabel('来源文件名')).toHaveValue('spec.md')
    await expect(page.getByRole('combobox', { name: '分解粒度' })).toContainText(
      '中粒度（默认）',
    )
    await expect(page.getByRole('combobox', { name: '输入识别' })).toContainText(
      '自动识别 Markdown / 交接 JSON',
    )
    await page
      .getByText('可选：日历、资源容量、人工验收契约 / 验证计划 / 写域映射（JSON）')
      .click()
    await expect(page.getByLabel('人工验收契约')).toBeVisible()
    await expect(page.getByText('2 个 · 打开后进入任务工作台')).toBeVisible()
    await expect(page.getByRole('heading', { name: '每日待办' })).toBeVisible()
    await expect(
      page.getByRole('link', { name: /每日待办/ }),
    ).toHaveAttribute(
      'href',
      '/result/fd30a41e79c4db9bf05c9b7e34f2cc41#decompose',
    )
  })

  test('loads a selected file into the spec text and source name', async ({
    page,
  }) => {
    await mockPlannerApi(page)
    await page.goto('/tools/planner')

    await page.locator('input[type="file"][aria-label="载入文件"]').setInputFiles({
      name: 'SDD-001.md',
      mimeType: 'text/markdown',
      buffer: Buffer.from('# 软件设计规格 SDD-001\n\n正文'),
    })

    await expect(page.getByLabel('设计规格或交接 JSON')).toHaveValue(
      '# 软件设计规格 SDD-001\n\n正文',
    )
    await expect(page.getByLabel('来源文件名')).toHaveValue('SDD-001.md')
    await expect(page.getByText(/已载入 SDD-001\.md/)).toBeVisible()
  })

  test('submits the form and opens the result page', async ({ page }) => {
    await mockPlannerApi(page)
    await page.goto('/tools/planner')

    await page.getByLabel('设计规格或交接 JSON').fill('设计规格测试正文')
    await Promise.all([
      page.waitForURL(/\/result\/plan-123#decompose/),
      page.getByRole('button', { name: '生成并进入任务工作台' }).click(),
    ])

    await expect(page).toHaveURL(/\/result\/plan-123#decompose/)
  })

  test('keeps the form and shows a generation error', async ({ page }) => {
    await mockPlannerApi(page, {
      generate: {
        status: 400,
        body: { error: '设计规格无法生成任务计划：测试错误' },
      },
    })
    await page.goto('/tools/planner')

    const spec = page.getByLabel('设计规格或交接 JSON')
    await spec.fill('设计规格测试正文')
    await page.getByRole('button', { name: '生成并进入任务工作台' }).click()

    await expect(
      page.getByText('设计规格无法生成任务计划：测试错误'),
    ).toBeVisible()
    await expect(spec).toHaveValue('设计规格测试正文')
  })

  for (const width of [1280, 1440, 1920]) {
    test(`fits the desktop viewport at ${width}px without horizontal overflow`, async ({
      page,
    }) => {
      await mockPlannerApi(page)
      await page.setViewportSize({ width, height: 900 })
      await page.goto('/tools/planner')

      await expect(
        page.getByRole('heading', { level: 1, name: '任务分解与编排' }),
      ).toBeVisible()
      await expect(
        page.getByText('2 个 · 打开后进入任务工作台'),
      ).toBeVisible()

      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      )
      expect(overflow).toBeLessThanOrEqual(0)
    })
  }
})
