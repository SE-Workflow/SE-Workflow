import { expect, test } from '@playwright/test'
import { PLANNER_V2_PLAN_ID } from '../src/test/fixtures/planner'
import { mockPlannerApi } from './support/planner'

const SPEC_LABEL = '模块 1 SDD 设计规格（OpenSpec 风格文本也可粘贴）'

test.describe('planner page', () => {
  test('shows SDD V2 defaults, advanced inputs and recent V2 plans', async ({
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
    await expect(
      page.getByRole('combobox', { name: '输入识别' }),
    ).toHaveCount(0)
    await expect(
      page.getByText('模块 1 SDD 标准文档（主输入）'),
    ).toBeVisible()
    await expect(
      page.getByText('OpenSpec 风格文本（粘贴兼容）'),
    ).toBeVisible()
    await expect(
      page.getByRole('button', { name: '导入 OpenSpec 目录' }),
    ).toHaveCount(0)
    await page
      .getByText('可选：日历、资源容量、人工验收契约 / 验证计划 / 写域映射（JSON）')
      .click()
    await expect(page.getByLabel('人工验收契约')).toBeVisible()
    await expect(page.getByText('2 个 · 打开后进入任务工作台')).toBeVisible()
    await expect(page.getByRole('heading', { name: '每日待办' })).toBeVisible()
    await expect(page.getByText('旧版历史计划')).toHaveCount(0)
    await expect(
      page.getByRole('link', { name: /每日待办/ }),
    ).toHaveAttribute('href', `/result/${PLANNER_V2_PLAN_ID}`)
  })

  test('loads a selected SDD file into the spec text and source name', async ({
    page,
  }) => {
    await mockPlannerApi(page)
    await page.goto('/tools/planner')

    await page
      .locator('input[type="file"][aria-label="载入 SDD 文件"]')
      .setInputFiles({
        name: 'SDD-001.md',
        mimeType: 'text/markdown',
        buffer: Buffer.from('# 软件设计规格 SDD-001\n\n正文'),
      })

    await expect(page.getByLabel(SPEC_LABEL)).toHaveValue(
      '# 软件设计规格 SDD-001\n\n正文',
    )
    await expect(page.getByLabel('来源文件名')).toHaveValue('SDD-001.md')
    await expect(page.getByText(/已载入 SDD-001\.md/)).toBeVisible()
  })

  test('submits the SDD form to the M5 V2 workflow and opens the workbench', async ({
    page,
  }) => {
    await mockPlannerApi(page)
    await page.goto('/tools/planner')

    await page
      .getByLabel(SPEC_LABEL)
      .fill('# 软件设计规格 SDD-001\n\n## 模块划分\n\n### DES-001 模块\n')
    await Promise.all([
      page.waitForURL(/\/result\/p[0-9a-f]{32}$/),
      page.getByRole('button', { name: '生成并进入任务工作台' }).click(),
    ])

    await expect(page).toHaveURL(/\/result\/p[0-9a-f]{32}$/)
  })

  test('keeps the form and shows a workflow validation error', async ({ page }) => {
    await mockPlannerApi(page, {
      generate: {
        status: 400,
        body: { error: '模块 1 SDD 格式无效：测试错误' },
      },
    })
    await page.goto('/tools/planner')

    const spec = page.getByLabel(SPEC_LABEL)
    await spec.fill('设计规格测试正文')
    await page.getByRole('button', { name: '生成并进入任务工作台' }).click()

    await expect(
      page.getByText('模块 1 SDD 格式无效：测试错误'),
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