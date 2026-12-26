import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { decompositionContextFixture } from '../test/fixtures/decomposition'
import { renderApp } from '../test/render'

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

const fixture = decompositionContextFixture
const route = `/tools/decomposition?run=${fixture.run_id}&version=${fixture.version}&design=${fixture.design_version}`
const WORKFLOW_ID = 'p70f8739f2c224cb4adfe83dd09605cec'

describe('DecompositionPage', () => {
  const fetchMock = vi.fn()

  beforeEach(() => {
    window.localStorage.clear()
    window.sessionStorage.clear()
    fetchMock.mockReset()
    vi.stubGlobal('fetch', fetchMock)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
    window.localStorage.clear()
    window.sessionStorage.clear()
  })

  function mockApi(options?: {
    contextStatus?: number
    contextBody?: unknown
    createStatus?: number
    createBody?: unknown
    actionStatus?: number
    actionBody?: unknown
    onCreate?: (init: RequestInit | undefined) => void
    onAction?: (input: string, init: RequestInit | undefined) => void
  }) {
    fetchMock.mockImplementation(
      async (input: string, init?: RequestInit) => {
        if (input.startsWith('/api/planner/decomposition/context')) {
          return jsonResponse(
            options?.contextBody ?? fixture,
            options?.contextStatus ?? 200,
          )
        }
        if (
          input === '/api/v1/task-plans/workflows' ||
          input.startsWith('/api/v1/task-plans/workflows?')
        ) {
          options?.onCreate?.(init)
          return jsonResponse(
            options?.createBody ?? {
              id: WORKFLOW_ID,
              sequence: 1,
              status: 'running',
            },
            options?.createStatus ?? 202,
          )
        }
        if (input.startsWith(`/api/v1/task-plans/workflows/${WORKFLOW_ID}`)) {
          options?.onAction?.(input, init)
          return jsonResponse(
            options?.actionBody ?? {
              id: WORKFLOW_ID,
              sequence: 2,
              status: 'awaiting_approval',
            },
            options?.actionStatus ?? 200,
          )
        }
        return new Response('not found', { status: 404 })
      },
    )
  }

  it('loads the source context, design modules and M5 V2 generation form', async () => {
    mockApi()
    const user = userEvent.setup()
    renderApp(route)

    expect(
      await screen.findByRole('heading', { level: 1, name: '课程管理系统' }),
    ).toBeInTheDocument()
    expect(
      screen.getByText(
        '已加载设计 DESIGN-001 与需求 REQ-001 · 输入标准：模块 1 SDD',
      ),
    ).toBeInTheDocument()
    expect(
      screen.getByText(
        '提交后通过 M5 V2 正式工作流校验模块 1 SDD，并调用大模型生成任务图、独立审查与 15 阶段任务编排。',
      ),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('link', { name: '手动输入模块 1 SDD' }),
    ).toHaveAttribute('href', '/tools/planner?manual=1')
    expect(screen.getByRole('link', { name: '查看来源规格' })).toHaveAttribute(
      'href',
      `/requirements#${fixture.run_id}`,
    )
    expect(screen.getByRole('button', { name: '开始任务分解' })).toBeEnabled()

    await user.click(screen.getByText('设计模块与需求编号'))
    expect(
      await screen.findByText('DES-001 · 课程管理 · FR-001、FR-002'),
    ).toBeInTheDocument()
    expect(
      screen.getByText('DES-002 · 学习任务 · FR-003'),
    ).toBeInTheDocument()

    await waitFor(() => {
      expect(document.title).toBe('任务分解 · 课程管理系统')
    })
    expect(fetchMock.mock.calls[0][0]).toContain(
      '/api/planner/decomposition/context',
    )
    expect(fetchMock.mock.calls[0][0]).toContain(
      `run=${fixture.run_id}&version=${fixture.version}&design=${fixture.design_version}`,
    )
  })

  it('restores a saved request and submits an M5 V2 workflow payload', async () => {
    window.sessionStorage.setItem(
      `task-generation:${fixture.source}:${fixture.design_version}`,
      JSON.stringify({ status: 'uncertain', requestId: 'b'.repeat(32) }),
    )
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    let createBody: Record<string, unknown> | null = null
    let actionInput = ''
    let actionBody: Record<string, unknown> | null = null
    mockApi({
      createStatus: 400,
      createBody: { error: '任务分解生成失败：测试错误' },
      onCreate: (init) => {
        createBody = JSON.parse(String(init?.body)) as Record<string, unknown>
      },
      onAction: (input, init) => {
        actionInput = input
        actionBody = JSON.parse(String(init?.body)) as Record<string, unknown>
      },
    })
    const user = userEvent.setup()
    renderApp(route)

    expect(
      await screen.findByRole('heading', {
        level: 2,
        name: '这份规格已发起过任务分解',
      }),
    ).toBeInTheDocument()
    expect(
      screen.getByText('之前的请求可能仍在处理中。确认结束后，可以重新尝试生成。'),
    ).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '重新尝试生成' }))
    expect(confirm).toHaveBeenCalledWith('确认前一次请求已经结束，再重新尝试生成。')
    await waitFor(() => {
      expect(
        screen.getByRole('heading', { level: 2, name: '任务计划尚未生成' }),
      ).toBeInTheDocument()
    })
    expect(createBody).toEqual({
      run_id: fixture.run_id,
      version: fixture.version,
      project_name: fixture.product_name,
      design_version: fixture.design_version,
    })
    expect(actionInput).toBe('')
    expect(actionBody).toBeNull()
  })

  it('creates the M5 V2 workflow and calls generate when sync ready is returned', async () => {
    const calls: Array<{ input: string; body: Record<string, unknown> }> = []
    mockApi({
      createStatus: 200,
      createBody: { id: WORKFLOW_ID, sequence: 1, status: 'ready' },
      onCreate: (init) => {
        calls.push({
          input: 'create',
          body: JSON.parse(String(init?.body)) as Record<string, unknown>,
        })
      },
      onAction: (input, init) => {
        calls.push({
          input,
          body: JSON.parse(String(init?.body)) as Record<string, unknown>,
        })
      },
      actionStatus: 400,
      actionBody: { error: '任务图生成失败：模型未配置' },
    })

    // The action fails so the page stays in place while recording the
    // fallback create + generate request chain.
    const user = userEvent.setup()
    renderApp(route)

    await screen.findByRole('heading', { level: 1, name: '课程管理系统' })
    await user.click(screen.getByRole('button', { name: '开始任务分解' }))

    await waitFor(() => {
      expect(
        screen.getByRole('heading', { level: 2, name: '任务计划尚未生成' }),
      ).toBeInTheDocument()
    })
    expect(calls).toEqual([
      {
        input: 'create',
        body: {
          run_id: fixture.run_id,
          version: fixture.version,
          project_name: fixture.product_name,
          design_version: fixture.design_version,
        },
      },
      {
        input: `/api/v1/task-plans/workflows/${WORKFLOW_ID}?async=1`,
        body: { action: 'generate', sequence: 1 },
      },
    ])
    expect(
      screen.getByText(
        '任务图生成失败：模型未配置 请修正输入后重新尝试；若工作流已创建，可到任务工作台列表中继续处理。',
      ),
    ).toBeInTheDocument()
  })

  it('keeps the form and shows a generation error', async () => {
    mockApi({
      createStatus: 400,
      createBody: { error: '任务分解生成失败：测试错误' },
    })
    const user = userEvent.setup()
    renderApp(route)

    await screen.findByRole('heading', { level: 1, name: '课程管理系统' })
    await user.click(screen.getByRole('button', { name: '开始任务分解' }))

    await waitFor(() => {
      expect(
        screen.getByRole('heading', { level: 2, name: '任务计划尚未生成' }),
      ).toBeInTheDocument()
    })
    expect(
      screen.getByText(
        '任务分解生成失败：测试错误 请修正输入后重新尝试；若工作流已创建，可到任务工作台列表中继续处理。',
      ),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: '重新尝试生成' }),
    ).toBeEnabled()
  })

  it('asks the user to paste SDD when no approved design exists', async () => {
    mockApi({
      contextBody: {
        ...fixture,
        handoff: null,
      },
    })
    renderApp(route)

    expect(
      await screen.findByRole('heading', { level: 2, name: '缺少已审批的设计规格' }),
    ).toBeInTheDocument()
    expect(
      screen.getByText(
        '当前历史需求没有已审批的设计。请前往任务分解与编排页粘贴或载入模块 1 SDD 标准文档（design-v001 格式），系统会通过 M5 V2 正式工作流生成任务图与编排。',
      ),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('link', { name: '前往任务分解与编排粘贴 SDD' }),
    ).toHaveAttribute('href', '/tools/planner?manual=1')
    expect(
      screen.queryByRole('button', { name: '开始任务分解' }),
    ).not.toBeInTheDocument()
  })

  it('does not redirect to a legacy 32-char V1 result page', async () => {
    window.sessionStorage.setItem(
      `task-generation:${fixture.source}:${fixture.design_version}`,
      JSON.stringify({
        status: 'completed',
        url: '/result/plan-123#decompose',
        requestId: 'c'.repeat(32),
      }),
    )
    mockApi()
    const before = window.location.href
    renderApp(route)

    expect(
      await screen.findByRole('heading', {
        level: 2,
        name: '这份规格已发起过任务分解',
      }),
    ).toBeInTheDocument()
    expect(window.location.href).toBe(before)
  })

  it('shows a readable error when the context cannot be loaded', async () => {
    mockApi({
      contextStatus: 409,
      contextBody: { error: '交接引用的设计版本已失效，请从需求工作页重新打开。' },
    })
    renderApp(route)

    expect(await screen.findByRole('alert')).toHaveTextContent(
      '交接引用的设计版本已失效，请从需求工作页重新打开。',
    )
    expect(
      screen.getByRole('link', { name: '返回需求与规格' }),
    ).toHaveAttribute('href', '/requirements')
  })

  it('shows a helpful entry card without calling context API when run/version are absent', async () => {
    mockApi()
    renderApp('/tools/decomposition')

    expect(
      await screen.findByRole('heading', {
        level: 2,
        name: '请选择已审批的设计规格，或直接粘贴 SDD 文档',
      }),
    ).toBeInTheDocument()
    expect(fetchMock).not.toHaveBeenCalled()
    expect(
      screen.getByRole('link', { name: '前往任务分解与编排' }),
    ).toHaveAttribute('href', '/tools/planner')
    expect(
      screen.getByRole('link', { name: '前往需求与规格' }),
    ).toHaveAttribute('href', '/requirements')
  })
})