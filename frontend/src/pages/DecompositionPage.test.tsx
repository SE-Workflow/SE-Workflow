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
    generateStatus?: number
    generateBody?: unknown
    onGenerate?: (init: RequestInit | undefined) => void
  }) {
    fetchMock.mockImplementation(
      async (input: string, init?: RequestInit) => {
        if (input.startsWith('/api/planner/decomposition/context')) {
          return jsonResponse(
            options?.contextBody ?? fixture,
            options?.contextStatus ?? 200,
          )
        }
        if (input === '/api/planner/decomposition') {
          options?.onGenerate?.(init)
          return jsonResponse(
            options?.generateBody ?? {
              plan_id: 'plan-123',
              redirect: '/result/plan-123#decompose',
            },
            options?.generateStatus ?? 200,
          )
        }
        return new Response('not found', { status: 404 })
      },
    )
  }

  it('loads the source context, design modules and generation form', async () => {
    mockApi()
    const user = userEvent.setup()
    renderApp(route)

    expect(
      await screen.findByRole('heading', { level: 1, name: '课程管理系统' }),
    ).toBeInTheDocument()
    expect(
      screen.getByText('已加载设计 DESIGN-001 与需求 REQ-001'),
    ).toBeInTheDocument()
    expect(
      screen.getByText(
        '提交时在进程内完成 Spec2Plan 任务分解与资源受限排期，不调用大模型。',
      ),
    ).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '手动输入任务需求' })).toHaveAttribute(
      'href',
      '/tools/planner?manual=1',
    )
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

  it('restores a saved request id and asks before retrying', async () => {
    window.sessionStorage.setItem(
      `task-generation:${fixture.source}:${fixture.design_version}`,
      JSON.stringify({ status: 'uncertain', requestId: 'b'.repeat(32) }),
    )
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    let body: Record<string, string> | null = null
    mockApi({
      generateStatus: 400,
      generateBody: { error: '任务分解生成失败：测试错误' },
      onGenerate: (init) => {
        body = JSON.parse(String(init?.body)) as Record<string, string>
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
    expect(body).toMatchObject({
      source: fixture.source,
      request_id: 'b'.repeat(32),
      design_version: fixture.design_version,
    })
  })

  it('keeps the form and shows a generation error', async () => {
    mockApi({
      generateStatus: 400,
      generateBody: { error: '任务分解生成失败：测试错误' },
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
        '任务分解生成失败：测试错误 网络中断时后台可能仍在处理，请先核对结果，避免重复调用。',
      ),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: '重新尝试生成' }),
    ).toBeEnabled()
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
})
