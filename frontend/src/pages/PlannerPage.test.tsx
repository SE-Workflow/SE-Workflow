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

const SPEC_LABEL = '模块 1 SDD 设计规格'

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
    expect(screen.getByLabelText('来源文件名')).toHaveValue('design-v001.md')
    expect(
      screen.getByRole('combobox', { name: '分解粒度' }),
    ).toHaveTextContent('中粒度（默认）')
    expect(
      screen.queryByRole('combobox', { name: '输入识别' }),
    ).not.toBeInTheDocument()
    expect(screen.getByText('模块 1 SDD 标准文档（唯一输入格式）')).toBeInTheDocument()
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
    expect(screen.getByRole('heading', { name: '示例项目' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /示例项目/ })).toHaveAttribute(
      'href',
      `/result/${PLANNER_V2_PLAN_ID}`,
    )
    expect(screen.queryByText('旧版历史计划')).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'M5 V2 大模型生成任务图' }),
    ).not.toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: '生成并进入任务工作台' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: '仅验证规格（M5 V2）' }),
    ).toBeInTheDocument()
    expect(document.title).toBe('任务与编排 · 从设计规格到任务工作台')
  })

  it('focuses the SDD input when opened with ?manual=1', async () => {
    mockPlannerContext()
    renderApp('/tools/planner?manual=1')

    const input = await screen.findByLabelText(SPEC_LABEL)
    await waitFor(() => {
      expect(input).toHaveFocus()
    })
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
    const captured: { url: string; body: Record<string, unknown> | null } = {
      url: '',
      body: null,
    }
    fetchMock.mockImplementation(async (input: string, init?: RequestInit) => {
      if (input === '/api/planner/context') {
        return jsonResponse(plannerContextFixture)
      }
      if (input.startsWith('/api/v1/task-plans/workflows')) {
        captured.url = input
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
    expect(captured.url).toBe('/api/v1/task-plans/workflows?async=1&generate=1')
    expect(captured.body).toMatchObject({
      project_name: '',
      granularity: 'medium',
      granularity_mode: 'advisory',
      auto_revise: false,
      enable_skill_sharing: false,
      source_name: 'design-v001.md',
      spec_text: '设计规格测试正文',
    })
    expect(captured.body).not.toHaveProperty('input_mode')
    expect(captured.body).not.toHaveProperty('files')
    expect(captured.body).not.toHaveProperty('async')
    expect(captured.body).not.toHaveProperty('generate')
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
    expect(screen.getByLabelText('来源文件名')).toHaveValue('design-v001.md')
    expect(
      screen.getByText('最近的任务计划暂时无法读取'),
    ).toBeInTheDocument()
  })

  it('shows a release_required warning prompt while keeping auto_revise off by default', async () => {
    mockPlannerContext()
    const user = userEvent.setup()
    renderApp('/tools/planner')
    await screen.findByRole('heading', { level: 1, name: '任务分解与编排' })

    const textarea = screen.getByLabelText(SPEC_LABEL)
    await user.type(textarea, '系统需要完成最终发布与生产部署。')

    expect(
      await screen.findByText(/检测到规格包含上线\/发布要求/),
    ).toBeInTheDocument()
    const autoReviseCheckbox = screen.getByRole('checkbox', {
      name: '根据诊断与审查证据自动修订一次',
    })
    expect(autoReviseCheckbox).not.toBeChecked()

    await user.click(screen.getByRole('button', { name: '立即勾选自动修订' }))
    expect(autoReviseCheckbox).toBeChecked()
    expect(
      screen.queryByText(/检测到规格包含上线\/发布要求/),
    ).not.toBeInTheDocument()
  })
})
