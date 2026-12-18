import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { plannerContextFixture } from '../test/fixtures/planner'
import { renderApp } from '../test/render'

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('PlannerPage', () => {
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

  function mockPlannerContext(context = plannerContextFixture) {
    fetchMock.mockImplementation(async (input: string) => {
      if (input === '/api/planner/context') {
        return jsonResponse(context)
      }
      return new Response('not found', { status: 404 })
    })
  }

  it('loads planner defaults, advanced inputs and recent plans', async () => {
    mockPlannerContext()
    renderApp('/tools/planner')

    expect(
      await screen.findByRole('heading', { level: 1, name: '任务分解与编排' }),
    ).toBeInTheDocument()
    await screen.findByText('2 个 · 打开后进入任务工作台')
    expect(screen.getByLabelText('项目名称（可选）')).toHaveValue('')
    expect(screen.getByLabelText('来源文件名')).toHaveValue('spec.md')
    expect(
      screen.getByRole('combobox', { name: '分解粒度' }),
    ).toHaveTextContent('中粒度（默认）')
    expect(
      screen.getByRole('combobox', { name: '输入识别' }),
    ).toHaveTextContent('自动识别 Markdown / 交接 JSON')
    expect(screen.getByLabelText('设计规格或交接 JSON')).toHaveAttribute(
      'maxlength',
      '2000000',
    )
    expect(screen.getByLabelText('人工验收契约')).toBeInTheDocument()
    expect(screen.getByLabelText('人工验证计划')).toBeInTheDocument()
    expect(screen.getByLabelText('写域映射')).toBeInTheDocument()
    expect(
      screen.getByRole('heading', { name: '最近的任务计划' }),
    ).toBeInTheDocument()
    expect(screen.getByText('2 个 · 打开后进入任务工作台')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '每日待办' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /每日待办/ })).toHaveAttribute(
      'href',
      '/result/fd30a41e79c4db9bf05c9b7e34f2cc41#decompose',
    )
    expect(document.title).toBe('任务与编排 · 从设计规格到任务工作台')
  })

  it('loads a selected file into the spec text and source name', async () => {
    mockPlannerContext()
    const user = userEvent.setup()
    renderApp('/tools/planner')
    await screen.findByRole('heading', { level: 1, name: '任务分解与编排' })
    await screen.findByText('2 个 · 打开后进入任务工作台')

    const file = new File(['# 软件设计规格 SDD-001\n\n正文'], 'SDD-001.md', {
      type: 'text/markdown',
    })
    await user.upload(screen.getByLabelText('载入文件'), file)

    await waitFor(() => {
      expect(screen.getByLabelText('设计规格或交接 JSON')).toHaveValue(
        '# 软件设计规格 SDD-001\n\n正文',
      )
    })
    expect(screen.getByLabelText('来源文件名')).toHaveValue('SDD-001.md')
    expect(screen.getByText(/已载入 SDD-001\.md/)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '清空' }))
    expect(screen.getByLabelText('设计规格或交接 JSON')).toHaveValue('')
    expect(
      screen.getByText('文件只会填入输入框，不会直接提交。'),
    ).toBeInTheDocument()
  })

  it('submits form data and shows an API generation error', async () => {
    const captured: { body: FormData | null } = { body: null }
    fetchMock.mockImplementation(async (input: string, init?: RequestInit) => {
      if (input === '/api/planner/context') {
        return jsonResponse(plannerContextFixture)
      }
      if (input === '/api/planner/generate') {
        captured.body = init?.body as FormData
        return jsonResponse({ error: '设计规格无法生成任务计划：测试错误' }, 400)
      }
      return new Response('not found', { status: 404 })
    })
    const user = userEvent.setup()
    renderApp('/tools/planner')
    await screen.findByRole('heading', { level: 1, name: '任务分解与编排' })
    await screen.findByText('2 个 · 打开后进入任务工作台')

    await user.type(
      screen.getByLabelText('设计规格或交接 JSON'),
      '设计规格测试正文',
    )
    await user.click(
      screen.getByRole('button', { name: '生成并进入任务工作台' }),
    )

    expect(
      await screen.findByText('设计规格无法生成任务计划：测试错误'),
    ).toBeInTheDocument()
    expect(captured.body).toBeInstanceOf(FormData)
    expect(captured.body?.get('spec_text')).toBe('设计规格测试正文')
    expect(captured.body?.get('source_name')).toBe('spec.md')
    expect(captured.body?.get('input_mode')).toBe('auto')
    expect(captured.body?.get('granularity')).toBe('medium')
    expect(
      screen.getByRole('button', { name: '生成并进入任务工作台' }),
    ).toBeEnabled()
  })

  it('shows the empty recent-plan state', async () => {
    mockPlannerContext({ ...plannerContextFixture, plans: [] })
    renderApp('/tools/planner')

    expect(
      await screen.findByText('还没有可以继续的任务'),
    ).toBeInTheDocument()
    expect(screen.queryByText('2 个 · 打开后进入任务工作台')).not.toBeInTheDocument()
  })

  it('keeps the fallback form available when the context API fails', async () => {
    fetchMock.mockResolvedValue(
      jsonResponse({ error: '服务暂不可用' }, 500),
    )
    renderApp('/tools/planner')

    expect(
      await screen.findByText(/页面配置读取失败/),
    ).toBeInTheDocument()
    expect(screen.getByLabelText('来源文件名')).toHaveValue('spec.md')
    expect(
      screen.getByText('最近的任务计划暂时无法读取'),
    ).toBeInTheDocument()
  })
})
