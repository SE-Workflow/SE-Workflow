import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { PublicSettings, SettingsPrompts } from '../api/settings'
import {
  mockSettingsFixture,
  promptsFixture,
  settingsFixture,
} from '../test/fixtures/settings'
import { renderApp } from '../test/render'

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('SettingsPage', () => {
  const fetchMock = vi.fn()

  beforeEach(() => {
    window.localStorage.clear()
    fetchMock.mockReset()
    vi.stubGlobal('fetch', fetchMock)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
    window.localStorage.clear()
  })

  function mockSettingsApi(options?: {
    settings?: PublicSettings
    prompts?: SettingsPrompts
    testResponse?: Response
  }) {
    fetchMock.mockImplementation(async (input: string) => {
      if (input === '/api/settings') {
        return jsonResponse(options?.settings ?? settingsFixture)
      }
      if (input === '/api/settings/prompts') {
        return jsonResponse(options?.prompts ?? promptsFixture)
      }
      if (input === '/api/llm/test') {
        return (
          options?.testResponse ??
          jsonResponse({
            ok: true,
            model: 'deepseek-chat',
            base_url: 'https://api.deepseek.com/v1',
            latency_ms: 123,
            reply: 'OK',
          })
        )
      }
      return new Response('not found', { status: 404 })
    })
  }

  it('loads settings and prompts and preserves the page title', async () => {
    mockSettingsApi()
    renderApp('/settings')

    expect(
      await screen.findByRole('heading', {
        level: 1,
        name: 'LLM 接入与密钥安全',
      }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('heading', { level: 2, name: 'LLM 真实调用' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('heading', { name: 'Prompt 模板（test）' }),
    ).toBeInTheDocument()
    expect(screen.getByText('阶段一 System Prompt')).toBeInTheDocument()
    expect(document.title).toBe('设置 · LLM 配置 · SE Workflow Studio')
  })

  it('shows the connection test result', async () => {
    mockSettingsApi()
    const user = userEvent.setup()
    renderApp('/settings')

    await screen.findByRole('heading', {
      level: 1,
      name: 'LLM 接入与密钥安全',
    })
    await user.click(screen.getByRole('button', { name: '测试连接' }))

    expect(
      await screen.findByText(/连接成功：deepseek-chat · 123 ms · 回复「OK」/),
    ).toBeInTheDocument()
  })

  it('shows the server error and hint when the connection test fails', async () => {
    mockSettingsApi({
      settings: mockSettingsFixture,
      testResponse: jsonResponse(
        {
          error: '尚未配置 LLM_API_KEY',
          hint: '复制 .env.example 为 .env，填入 Key、base_url 与模型名后重启服务。',
        },
        400,
      ),
    })
    const user = userEvent.setup()
    renderApp('/settings')

    expect(
      await screen.findByRole('heading', {
        level: 2,
        name: 'Mock 模式（未配置 Key）',
      }),
    ).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '测试连接' }))

    expect(
      await screen.findByText('连接失败：尚未配置 LLM_API_KEY'),
    ).toBeInTheDocument()
    expect(
      screen.getByText(
        '复制 .env.example 为 .env，填入 Key、base_url 与模型名后重启服务。',
      ),
    ).toBeInTheDocument()
  })
})
