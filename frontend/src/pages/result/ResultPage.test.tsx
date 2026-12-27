import { screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp } from '../../test/render'

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

const M5_ID = 'p70f8739f2c224cb4adfe83dd09605cec'

const workflowState = {
  id: M5_ID,
  sequence: 2,
  revision: 1,
  status: 'awaiting_approval',
  source: {
    project_name: '示例项目',
    requirements: {},
    files: {},
  },
  agents: {},
  graph: { modules: [], work_packages: [], tasks: [], dependencies: [] },
  stages: {},
  plan: {
    schedule: {
      order: [],
      parallel: [],
      phases: {},
      assignments: [],
      makespan: 0,
      total_person_days: 0,
      critical_length: 0,
    },
    critical_path: [],
    resource_plan: {
      agents: {},
      bottlenecks: [],
      conflicts: [],
      utilization: {},
    },
    documents: { tasks_md: '', orchestration_md: '' },
    lifecycle: { state: 'awaiting_approval', frozen: false },
  },
  history: [],
  calls: [],
  warnings: [],
}

describe('ResultPage', () => {
  const fetchMock = vi.fn()

  beforeEach(() => {
    fetchMock.mockReset()
    vi.stubGlobal('fetch', fetchMock)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('shows the offline notice for a legacy 32-char V1 plan id', async () => {
    renderApp('/result/fd30a41e79c4db9bf05c9b7e34f2cc41')

    expect(
      await screen.findByRole('heading', { level: 1, name: '旧版任务计划已下线' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent(
      '旧版 V1 任务计划（计划号 fd30a41e79c4db9bf05c9b7e34f2cc41）已停止访问',
    )
    expect(
      screen.getByRole('link', { name: '前往任务分解与编排' }),
    ).toHaveAttribute('href', '/tools/planner')
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('renders the M5 V2 workbench for p-prefixed workflow ids', async () => {
    fetchMock.mockImplementation(async (input: string) => {
      if (input === '/api/v1/task-plans/workflows/contract') {
        return jsonResponse({ ok: true, data: { stages: {}, order: [], actions: {} } })
      }
      if (input === `/api/v1/task-plans/workflows/${M5_ID}`) {
        return jsonResponse({ ok: true, data: workflowState })
      }
      if (input === '/api/planner/context') {
        return jsonResponse({ plans: [] })
      }
      return new Response('not found', { status: 404 })
    })
    renderApp(`/result/${M5_ID}`)

    expect(
      await screen.findByRole('heading', { level: 1, name: '示例项目', hidden: true }),
    ).toBeInTheDocument()
    expect(await screen.findByText('发布审批待处理')).toBeInTheDocument()
    expect(screen.getByText('M5 V2 · 正式任务图工作台')).toBeInTheDocument()
  })
})
