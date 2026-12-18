import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type {
  JsonRecord,
  RequirementArtifactDocument,
  RequirementRun,
  RequirementsSnapshot,
} from '../api/requirements'
import {
  courseExampleFixture,
  ideaArtifactDocument,
  ideaGateSnapshot,
  requirementsRunId,
  requirementsRunsFixture,
} from '../test/fixtures/requirements'
import { renderApp } from '../test/render'

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('RequirementsPage', () => {
  const fetchMock = vi.fn()
  const captured: {
    create?: JsonRecord
    respond?: JsonRecord
  } = {}

  beforeEach(() => {
    window.localStorage.clear()
    window.history.replaceState(null, '', '/')
    captured.create = undefined
    captured.respond = undefined
    fetchMock.mockReset()
    vi.stubGlobal('fetch', fetchMock)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
    window.localStorage.clear()
    window.history.replaceState(null, '', '/')
  })

  function mockRequirementsApi(options: {
    snapshot?: RequirementsSnapshot
    artifact?: RequirementArtifactDocument
    runs?: RequirementRun[]
    events?: JsonRecord[]
  } = {}) {
    const snapshot = options.snapshot ?? ideaGateSnapshot
    const artifact = options.artifact ?? ideaArtifactDocument
    const runs = options.runs ?? requirementsRunsFixture
    const events = options.events ?? []
    fetchMock.mockImplementation(async (input: string, init?: RequestInit) => {
      const method = init?.method || 'GET'
      if (input === '/api/requirements/example') {
        return jsonResponse({ text: courseExampleFixture })
      }
      if (input === '/api/requirements/runs' && method === 'GET') {
        return jsonResponse({ runs })
      }
      if (input === '/api/requirements/runs' && method === 'POST') {
        captured.create = JSON.parse(String(init?.body || '{}')) as JsonRecord
        return jsonResponse({ run_id: requirementsRunId }, 202)
      }
      if (input === `/api/requirements/runs/${requirementsRunId}`) {
        return jsonResponse(snapshot)
      }
      if (
        input ===
        `/api/requirements/runs/${requirementsRunId}/artifacts/idea/1`
      ) {
        return jsonResponse(artifact)
      }
      if (input === `/api/requirements/runs/${requirementsRunId}/events`) {
        return jsonResponse({ events })
      }
      if (
        input === `/api/requirements/runs/${requirementsRunId}/respond` &&
        method === 'POST'
      ) {
        captured.respond = JSON.parse(String(init?.body || '{}')) as JsonRecord
        return jsonResponse(snapshot)
      }
      return new Response('not found', { status: 404 })
    })
  }

  function openRun() {
    window.history.replaceState(
      null,
      '',
      `/requirements#${requirementsRunId}`,
    )
    renderApp('/requirements')
  }

  it('creates a run from the form and opens its workspace', async () => {
    mockRequirementsApi({ runs: [] })
    const user = userEvent.setup()
    renderApp('/requirements')

    expect(
      await screen.findByRole('heading', { level: 1, name: '需求与设计规格' }),
    ).toBeInTheDocument()
    const fill = screen.getByRole('button', { name: '填入课程案例' })
    await waitFor(() => expect(fill).toBeEnabled())
    await user.click(fill)
    expect(screen.getByLabelText(/产品想法/)).toHaveValue(courseExampleFixture)

    await user.click(screen.getByRole('button', { name: '开始分析 →' }))

    await waitFor(() => expect(captured.create).toBeDefined())
    expect(captured.create?.idea).toBe(courseExampleFixture)
    expect(captured.create?.mode).toBe('mock')
    expect(captured.create?.request_id).toMatch(/^[0-9a-f]{32}$/)
    expect(
      await screen.findByRole('heading', { name: '课程管理系统' }),
    ).toBeInTheDocument()
    expect(screen.queryByLabelText('产品想法')).not.toBeInTheDocument()
  })

  it('submits clarification answers with gate binding', async () => {
    mockRequirementsApi()
    const user = userEvent.setup()
    openRun()

    expect(
      await screen.findByRole('heading', { name: '课程管理系统' }),
    ).toBeInTheDocument()
    expect(
      await screen.findByRole('heading', { name: /请确认或补充/ }),
    ).toBeInTheDocument()

    const openButtons = screen.getAllByRole('button', { name: '回答这项' })
    await user.click(openButtons[0])
    await user.type(
      screen.getByLabelText('你的补充'),
      '优先支持课程和成绩管理',
    )
    await user.type(screen.getByLabelText(/操作者姓名/), '验收人')

    const submitButtons = screen.getAllByRole('button', {
      name: '汇总提交补充',
    })
    await user.click(submitButtons[submitButtons.length - 1])

    await waitFor(() => expect(captured.respond).toBeDefined())
    expect(captured.respond?.action).toBe('clarify')
    expect(captured.respond?.actor).toBe('验收人')
    expect(captured.respond?.note).toContain('目标：')
    expect(captured.respond?.note).toContain('优先支持课程和成绩管理')
    expect(captured.respond?.artifact_id).toBe('IDEA-001')
    expect(captured.respond?.revision).toBe(3)
    expect(captured.respond?.version).toBe(1)
  })

  it('shows event usage and recent events in the events tab', async () => {
    window.history.replaceState(
      null,
      '',
      `/requirements#${requirementsRunId}`,
    )
    mockRequirementsApi({
      events: [
        {
          at: '2026-12-18T08:00:00+00:00',
          kind: 'mock_event',
          data: { example: true },
        },
      ],
    })
    const user = userEvent.setup()
    renderApp('/requirements')

    await screen.findByRole('heading', { name: '课程管理系统' })
    await user.click(screen.getByRole('button', { name: '事件与用量' }))

    expect(await screen.findByText('请求次数')).toBeInTheDocument()
    expect(await screen.findByText(/mock_event/)).toBeInTheDocument()
  })

  it('keeps the demo run read-only and hides create/list controls', async () => {
    window.history.replaceState(
      null,
      '',
      `/requirements#${requirementsRunId}`,
    )
    mockRequirementsApi({
      snapshot: {
        ...ideaGateSnapshot,
        demo: true,
        actions: [],
        demo_case: {
          title: '每日待办',
          scope: 'mvp',
          scope_note: '只读回放。',
        },
        handoff: {
          url: '/result/demo-plan#decompose',
          label: '下一步：查看任务分解与编排 →',
        },
      },
    })
    renderApp('/requirements')

    expect(await screen.findByText(/演示案例 · 每日待办/)).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: /新建需求流程/ }),
    ).not.toBeInTheDocument()
    expect(
      screen.queryByLabelText('选择已有需求流程'),
    ).not.toBeInTheDocument()
    expect(screen.queryByLabelText('操作者姓名')).not.toBeInTheDocument()
    const demoLinks = screen.getAllByRole('link', {
      name: '下一步：查看任务分解与编排 →',
    })
    expect(demoLinks.length).toBeGreaterThan(0)
    expect(demoLinks[0]).toHaveAttribute('href', '/result/demo-plan#decompose')
  })
})
