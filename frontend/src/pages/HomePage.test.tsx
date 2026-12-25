import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { demoCasesFixture, requirementRunsFixture } from '../test/fixtures/home'
import { renderApp } from '../test/render'

function jsonResponse(data: unknown): Response {
  return new Response(JSON.stringify(data), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('HomePage', () => {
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

  function mockHomeApi(
    options: {
      runs?: typeof requirementRunsFixture
    } = {},
  ) {
    fetchMock.mockImplementation(async (input: string) => {
      if (input === '/api/demo-cases') {
        return jsonResponse({ cases: demoCasesFixture })
      }
      if (input === '/api/requirements/runs') {
        return jsonResponse({ runs: options.runs ?? requirementRunsFixture })
      }
      return new Response('not found', { status: 404 })
    })
  }

  it('renders the hero, demo cases, workflow stages and recent runs', async () => {
    mockHomeApi()
    renderApp('/')

    expect(
      await screen.findByRole('heading', { level: 1, name: /从一个想法/ }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('heading', { name: '演示案例' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '每日待办' })).toBeInTheDocument()
    expect(screen.getByText('从这里开始')).toBeInTheDocument()
    expect(
      screen.getByRole('heading', { name: '需求与设计规格' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('link', { name: '打开任务分解 →' }),
    ).toHaveAttribute('href', '/tools/planner')
    expect(
      screen.getByRole('heading', { name: '测试与质量' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /打开完整流程/ })).toHaveAttribute(
      'href',
      '/demo/daily-todo',
    )
    expect(
      await screen.findByRole('heading', { name: '继续之前的需求流程' }),
    ).toBeInTheDocument()
    expect(await screen.findByText('规格已确认')).toBeInTheDocument()
    expect(screen.getByText('Mock 演示')).toBeInTheDocument()
    expect(document.title).toBe('工作台 · SE Workflow Studio')
  })

  it('refreshes recent runs when clicking the refresh button', async () => {
    let calls = 0
    fetchMock.mockImplementation(async (input: string) => {
      if (input === '/api/demo-cases') {
        return jsonResponse({ cases: demoCasesFixture })
      }
      if (input === '/api/requirements/runs') {
        calls += 1
        return jsonResponse({
          runs:
            calls === 1
              ? requirementRunsFixture
              : [
                  {
                    ...requirementRunsFixture[0],
                    idea: '刷新后的流程',
                    run_id: 'refreshed-run',
                    stage: 'WAITING_FOR_USER',
                  },
                ],
        })
      }
      return new Response('not found', { status: 404 })
    })
    const user = userEvent.setup()
    renderApp('/')

    await screen.findByText('规格已确认')
    await user.click(screen.getByRole('button', { name: '刷新记录' }))

    expect(await screen.findByText('刷新后的流程')).toBeInTheDocument()
    expect(screen.getByText('等待你补充信息')).toBeInTheDocument()
    expect(screen.queryByText('规格已确认')).not.toBeInTheDocument()
  })

  it('shows the recent-run empty state', async () => {
    mockHomeApi({ runs: [] })
    renderApp('/')

    expect(await screen.findByText('还没有需求流程')).toBeInTheDocument()
  })
})
