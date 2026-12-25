import { expect, test } from '@playwright/test'
import {
  courseExampleFixture,
  requirementsRunId,
} from '../src/test/fixtures/requirements'
import { mockRequirementsApi } from './support/requirements'

test.describe('requirements page', () => {
  test('binds parsed document and ZIP references to a new run', async ({ page }) => {
    await mockRequirementsApi(page)
    const doc = 'a'.repeat(64)
    const project = 'b'.repeat(64)
    await page.route('**/api/requirements/documents', (route) =>
      route.fulfill({ status: 201, json: {
        input_id: doc, source: 'document', name: 'brief.md', characters: 32, sha256: doc,
      } }),
    )
    await page.route('**/api/requirements/projects', (route) =>
      route.fulfill({ status: 201, json: {
        input_id: project, source: 'zip', name: 'old.zip', sha256: project,
        baseline: ['基线 old.zip · SHA-256 ' + project, '纳入 102 个文件'],
      } }),
    )
    await page.setViewportSize({ width: 390, height: 850 })
    await page.goto('/requirements')
    await page.getByLabel('添加资料').setInputFiles({
      name: 'brief.md', mimeType: 'text/markdown', buffer: Buffer.from('# Change'),
    })
    await expect(page.getByText('brief.md · 32 字')).toBeVisible()
    await page.getByLabel('导入项目 ZIP').setInputFiles({
      name: 'old.zip', mimeType: 'application/zip', buffer: Buffer.from('mock'),
    })
    await expect(page.getByText('纳入 102 个文件')).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth))
      .toBeLessThanOrEqual(0)
    const creation = page.waitForRequest((r) => r.method() === 'POST' && r.url().endsWith('/runs'))
    await page.getByRole('button', { name: '开始分析 →' }).click()
    expect((await creation).postDataJSON()).toMatchObject({
      idea: '', document_ids: [doc], project_kind: 'existing', project_id: project,
    })
  })

  test('keeps the idea after an unsuccessful upload', async ({ page }) => {
    await mockRequirementsApi(page)
    await page.route('**/api/requirements/documents', (route) =>
      route.fulfill({ status: 400, json: { error: 'PDF 已加密，请先解密' } }),
    )
    await page.goto('/requirements')
    await page.getByLabel(/产品想法/).fill('更新选课系统')
    await page.getByLabel('添加资料').setInputFiles({
      name: 'locked.pdf', mimeType: 'application/pdf', buffer: Buffer.from('mock'),
    })
    await expect(page.getByText('PDF 已加密，请先解密')).toBeVisible()
    await expect(page.getByLabel(/产品想法/)).toHaveValue('更新选课系统')
  })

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
    await expect(page.getByRole('link', { name: 'JSON' })).toHaveCount(0)
    await page.getByRole('button', { name: '高级视图' }).click()
    await expect(page.getByRole('link', { name: 'JSON' })).toBeVisible()
    await page.getByRole('button', { name: '引导视图' }).click()
    await expect(page.getByLabel('你的补充')).toHaveValue('优先支持课程和成绩管理')
    await expect(page.getByLabel(/操作者姓名/)).toHaveValue('验收人')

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
    expect(payload.answers).toEqual([
      {
        field: 'goals',
        question: '优先希望解决哪些问题、取得哪些成果？',
        answer: '优先支持课程和成绩管理',
      },
    ])
    expect(payload.artifact_id).toBe('IDEA-001')
    expect(payload.revision).toBe(3)
    expect(payload.version).toBe(1)
  })

  for (const width of [390, 1280, 1440, 1920]) {
    test(`fits the viewport at ${width}px without horizontal overflow`, async ({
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
