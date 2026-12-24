import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  PLANNER_V2_PLAN_ID,
  plannerContextFixture,
} from '../test/fixtures/planner'
import { renderApp } from '../test/render'

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

const SPEC_LABEL = '模块 1 SDD 设计规格（OpenSpec 风格文本也可粘贴）'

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

  it('loads planner defaults, SDD V2 inputs and only V2 recent plans', async () => {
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
      screen.queryByRole('combobox', { name: '输入识别' }),
    ).not.toBeInTheDocument()
    expect(screen.getByText('模块 1 SDD 标准文档（主输入）')).toBeInTheDocument()
    expect(
      screen.getByText('OpenSpec 风格文本（粘贴兼容）'),
    ).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '导入 OpenSpec 目录' })).not.toBeInTheDocument()
    expect(screen.getByLabelText(SPEC_LABEL)).toHaveAttribute(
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
      `/result/${PLANNER_V2_PLAN_ID}`,
    )
    expect(screen.queryByText('旧版历史计划')).not.toBeInTheDocument()
    expect(document.title).toBe('任务与编排 · 从设计规格到任务工作台')
  })

  it('loads a selected SDD file into the spec text and source name', async () => {
    mockPlannerContext()
    const user = userEvent.setup()
    renderApp('/tools/planner')
    await screen.findByRole('heading', { level: 1, name: '任务分解与编排' })
    await screen.findByText('2 个 · 打开后进入任务工作台')

    const file = new File(['# 软件设计规格 SDD-001\n\n正文'], 'SDD-001.md', {
      type: 'text/markdown',
    })
    await user.upload(screen.getByLabelText('载入 SDD 文件'), file)

    await waitFor(() => {
      expect(screen.getByLabelText(SPEC_LABEL)).toHaveValue(
        '# 软件设计规格 SDD-001\n\n正文',
      )
    })
    expect(screen.getByLabelText('来源文件名')).toHaveValue('SDD-001.md')
    expect(screen.getByText(/已载入 SDD-001\.md/)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '清空' }))
    expect(screen.getByLabelText(SPEC_LABEL)).toHaveValue('')
    expect(
      screen.getByText(/文件只会填入输入框，不会直接提交/),
    ).toBeInTheDocument()
  })

  it('submits the SDD input to the M5 V2 workflow API and shows an error', async () => {
    const captured: { body: Record<string, unknown> | null } = { body: null }
    fetchMock.mockImplementation(async (input: string, init?: RequestInit) => {
      if (input === '/api/planner/context') {
        return jsonResponse(plannerContextFixture)
      }
      if (input === '/api/v1/task-plans/workflows') {
        captured.body = JSON.parse(String(init?.body ?? '{}')) as Record<
          string,
          unknown
        >
        return jsonResponse({ error: '模块 1 SDD 格式无效：测试错误' }, 400)
      }
      return new Response('not found', { status: 404 })
    })
    const user = userEvent.setup()
    renderApp('/tools/planner')
    await screen.findByRole('heading', { level: 1, name: '任务分解与编排' })
    await screen.findByText('2 个 · 打开后进入任务工作台')

    await user.type(
      screen.getByLabelText(SPEC_LABEL),
      '设计规格测试正文',
    )
    await user.click(
      screen.getByRole('button', { name: '生成并进入任务工作台' }),
    )

    expect(
      await screen.findByText('模块 1 SDD 格式无效：测试错误'),
    ).toBeInTheDocument()
    expect(captured.body).toMatchObject({
      project_name: '',
      granularity: 'medium',
      granularity_mode: 'advisory',
      auto_revise: false,
      enable_skill_sharing: false,
      source_name: 'spec.md',
      spec_text: '设计规格测试正文',
    })
    expect(captured.body).not.toHaveProperty('input_mode')
    expect(captured.body).not.toHaveProperty('files')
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