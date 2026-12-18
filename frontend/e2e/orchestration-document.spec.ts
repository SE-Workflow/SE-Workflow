import { expect, test } from '@playwright/test'
import {
  orchestrationDocumentFixture,
} from '../src/test/fixtures/orchestrationDocument'
import { openOrchestrationDocumentIsland } from './support/orchestrationDocument'

const editorLabel = 'Agent 编排任务文档编辑器'

test.describe('orchestration document island', () => {
  test('renders the editor, source link and Markdown preview', async ({
    page,
  }) => {
    await openOrchestrationDocumentIsland(page)

    await expect(
      page.getByRole('heading', { level: 2, name: 'Agent 编排任务文档' }),
    ).toBeVisible()
    await expect(
      page.getByRole('link', { name: '下载来源设计 SDD-001' }),
    ).toHaveAttribute(
      'href',
      orchestrationDocumentFixture.source_design?.url ?? '',
    )
    await expect(page.getByLabel(editorLabel)).toHaveValue(
      orchestrationDocumentFixture.document.markdown,
    )
    const preview = page.locator('.orchestration-document-preview')
    await expect(preview.getByText('任务依赖', { exact: true })).toBeVisible()
    await expect(preview.getByText('python -m pytest', { exact: true })).toBeVisible()
    await expect(
      page.getByText(
        `${orchestrationDocumentFixture.document.markdown.length} 字符`,
      ),
    ).toBeVisible()
  })

  test('edits and saves the document through the API', async ({ page }) => {
    const nextMarkdown = '# 编辑后的文档\n\n人工修改内容。'
    await openOrchestrationDocumentIsland(page, {
      savedDocument: (markdown) => ({
        ...orchestrationDocumentFixture.document,
        markdown,
        edited: true,
        stale: false,
        updated_at: '2026-12-18 17:25:00',
      }),
    })
    await page.getByLabel(editorLabel).fill(nextMarkdown)

    await expect(page.getByText('有未保存修改')).toBeVisible()
    await expect(
      page.locator('.orchestration-document-preview').getByText('人工修改内容。', {
        exact: true,
      }),
    ).toBeVisible()
    await page.getByRole('button', { name: '保存文档' }).click()

    await expect(page.getByText('编排文档已保存')).toBeVisible()
    await expect(page.getByText(/已人工编辑 2026-12-18 17:25:00/)).toBeVisible()
    await expect(page.getByLabel(editorLabel)).toHaveValue(nextMarkdown)
  })

  test('regenerates after the confirmation dialog', async ({ page }) => {
    const regeneratedMarkdown = '# 重新生成的文档\n\n按当前任务图生成。'
    await openOrchestrationDocumentIsland(page, {
      regeneratedDocument: () => ({
        ...orchestrationDocumentFixture.document,
        markdown: regeneratedMarkdown,
        edited: false,
        stale: false,
        generated_at: '2026-12-18 17:30:00',
      }),
    })
    page.on('dialog', (dialog) => dialog.accept())
    await page.getByLabel(editorLabel).waitFor()
    await page.getByRole('button', { name: '重新生成' }).click()

    await expect(
      page.getByText('已按当前任务图重新生成文档'),
    ).toBeVisible()
    await expect(page.getByLabel(editorLabel)).toHaveValue(
      regeneratedMarkdown,
    )
  })

  test('hides write actions for a read-only demo document', async ({
    page,
  }) => {
    await openOrchestrationDocumentIsland(page, {
      payload: { ...orchestrationDocumentFixture, read_only: true },
    })

    await expect(page.getByLabel(editorLabel)).toHaveAttribute('readonly', '')
    await expect(
      page.getByRole('button', { name: '保存文档' }),
    ).toHaveCount(0)
    await expect(
      page.getByRole('button', { name: '重新生成' }),
    ).toHaveCount(0)
    await expect(
      page.getByRole('button', { name: '导出 Markdown' }),
    ).toBeVisible()
  })

  for (const width of [1280, 1440, 1920]) {
    test(`fits the desktop viewport at ${width}px without horizontal overflow`, async ({
      page,
    }) => {
      await openOrchestrationDocumentIsland(page)
      await page.setViewportSize({ width, height: 900 })

      await expect(
        page.getByRole('heading', { level: 2, name: 'Agent 编排任务文档' }),
      ).toBeVisible()
      await expect(page.getByLabel(editorLabel)).toBeVisible()

      const overflow = await page.evaluate(
        () =>
          document.documentElement.scrollWidth -
          document.documentElement.clientWidth,
      )
      expect(overflow).toBeLessThanOrEqual(0)
    })
  }
})
