import { expect, test } from '@playwright/test'
import { mockSettingsFixture } from '../src/test/fixtures/settings'
import { mockSettingsApi } from './support/settings'

test.describe('settings page', () => {
  test('shows settings, prompts and connection test success', async ({ page }) => {
    await mockSettingsApi(page)
    await page.goto('/settings')

    await expect(
      page.getByRole('heading', { level: 1, name: 'LLM 接入与密钥安全' }),
    ).toBeVisible()
    await expect(
      page.getByRole('heading', { level: 2, name: 'LLM 真实调用' }),
    ).toBeVisible()
    await expect(page.getByText('Prompt 模板（test）')).toBeVisible()
    await expect(page.getByText('阶段一 System Prompt')).toBeVisible()

    await page.getByRole('button', { name: '测试连接' }).click()
    await expect(
      page.getByText('连接成功：deepseek-chat · 123 ms · 回复「OK」'),
    ).toBeVisible()
  })

  test('shows the connection error and server hint in mock mode', async ({
    page,
  }) => {
    await mockSettingsApi(page, {
      settings: mockSettingsFixture,
      testResponse: {
        status: 400,
        body: {
          error: '尚未配置 LLM_API_KEY',
          hint: '复制 .env.example 为 .env，填入 Key、base_url 与模型名后重启服务。',
        },
      },
    })
    await page.goto('/settings')

    await expect(
      page.getByRole('heading', { level: 2, name: 'Mock 模式（未配置 Key）' }),
    ).toBeVisible()
    await page.getByRole('button', { name: '测试连接' }).click()
    await expect(page.getByText('连接失败：尚未配置 LLM_API_KEY')).toBeVisible()
    await expect(
      page.getByText(
        '复制 .env.example 为 .env，填入 Key、base_url 与模型名后重启服务。',
      ),
    ).toBeVisible()
  })

  for (const width of [1280, 1440, 1920]) {
    test(`fits the desktop viewport at ${width}px without horizontal overflow`, async ({
      page,
    }) => {
      await mockSettingsApi(page)
      await page.setViewportSize({ width, height: 900 })
      await page.goto('/settings')

      await expect(
        page.getByRole('heading', { level: 1, name: 'LLM 接入与密钥安全' }),
      ).toBeVisible()
      const hasHorizontalOverflow = await page.evaluate(
        () =>
          document.documentElement.scrollWidth >
          document.documentElement.clientWidth,
      )
      expect(hasHorizontalOverflow).toBe(false)
    })
  }
})
