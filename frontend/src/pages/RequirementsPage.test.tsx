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
    upload?: FormData
  } = {}

  const pendingDataNeed = {
    need_id: 'DN-001',
    name: '图书目录',
    purpose: '支持按书名和作者搜索已有图书',
    fields: ['书名', '作者'],
    necessity: 'required',
    status: 'pending',
    evidence: '想法提到搜索图书',
  }

  function snapshotWithDataNeed(): RequirementsSnapshot {
    return {
      ...ideaGateSnapshot,
      state: {
        ...ideaGateSnapshot.state,
        data_needs: [pendingDataNeed],
        data_assets: [],
      },
    }
  }

  function artifactWithDataNeed(): RequirementArtifactDocument {
    const snapshot = snapshotWithDataNeed()
    return {
      ...ideaArtifactDocument,
      structured_data: {
        ...ideaArtifactDocument.structured_data,
        data_needs: snapshot.state.data_needs,
        data_assets: snapshot.state.data_assets,
      },
    }
  }

  beforeEach(() => {
    window.localStorage.clear()
    window.history.replaceState(null, '', '/')
    captured.create = undefined
    captured.respond = undefined
    captured.upload = undefined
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
    otherDocuments?: RequirementArtifactDocument[]
    runs?: RequirementRun[]
    events?: JsonRecord[]
  } = {}) {
    const snapshot = options.snapshot ?? ideaGateSnapshot
    const artifact = options.artifact ?? ideaArtifactDocument
    const documents = [artifact, ...(options.otherDocuments || [])]
    const runs = options.runs ?? requirementsRunsFixture
    const events = options.events ?? []
    fetchMock.mockImplementation(async (input: string, init?: RequestInit) => {
      const method = init?.method || 'GET'
      if (input === '/api/requirements/example') {
        return jsonResponse({ text: courseExampleFixture })
      }
      if (input === '/api/requirements/documents' && method === 'POST') {
        captured.upload = init?.body as FormData
        return jsonResponse({
          document_id: 'uploaded-book-list',
          input_id: 'uploaded-book-list',
          source: 'document',
          name: 'books.txt',
          sha256: 'f'.repeat(64),
          size: 128,
          count: 3,
          characters: 64,
        }, 201)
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
      const document = documents.find(({ artifact }) =>
        input === `/api/requirements/runs/${requirementsRunId}/artifacts/${artifact.kind}/${artifact.version}`,
      )
      if (document) return jsonResponse(document)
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
    expect(captured.create?.profile).toBeNull()
    expect(captured.create?.request_id).toMatch(/^[0-9a-f]{32}$/)
    expect(
      await screen.findByRole('heading', { name: '课程管理系统' }),
    ).toBeInTheDocument()
    expect(screen.queryByLabelText('产品想法')).not.toBeInTheDocument()
  })

  it('submits the selected depth and explains a different recommendation', async () => {
    mockRequirementsApi({ snapshot: {
      ...ideaGateSnapshot,
      metrics: {
        analysis_profile: {
          requested: 'quick', selected: 'quick', recommended: 'rigorous',
          reasons: ['涉及身份与权限'], risks: ['身份与权限'],
        },
        loop_budget: { total_limit: 6, total_remaining: 4, open_count: 1 },
      },
      state: {
        ...ideaGateSnapshot.state,
        brief: {
          ...ideaGateSnapshot.state.brief,
          fields: { goals: [{ value: '管理教学资料' }] },
          assumptions: ['仅面向本校师生'],
        },
        issue_ledger: [{ status: 'blocked', description: '需要确认账号来源' }],
      },
    } })
    const user = userEvent.setup()
    renderApp('/requirements')
    await user.type(await screen.findByLabelText(/产品想法/), '学校账号登录')
    await user.click(screen.getByRole('combobox', { name: '分析深度' }))
    await user.click(screen.getByRole('option', { name: '快速' }))
    await user.click(screen.getByRole('button', { name: '开始分析 →' }))
    expect(await screen.findByText('快速分析')).toBeVisible()
    expect(captured.create?.profile).toBe('quick')
    expect(screen.getByText(/系统建议严格/)).toBeVisible()
    expect(screen.getByText('管理教学资料')).toBeVisible()
    expect(screen.getByText('仅面向本校师生')).toBeVisible()
    expect(screen.getByText('身份与权限')).toBeVisible()
    expect(screen.getByText(/需要确认账号来源/)).toBeVisible()
    expect(screen.getByText(/自动修订剩余 4/)).toBeVisible()
  })

  it('shows final documents and keeps approvals bound to the design version', async () => {
    const design = { artifact_id: 'DESIGN-002', kind: 'design', version: 2 }
    const requirements = { artifact_id: 'SRS-001', kind: 'requirements', version: 1 }
    mockRequirementsApi({
      snapshot: {
        ...ideaGateSnapshot,
        actions: ['revise-design', 'revise-spec'],
        state: { ...ideaGateSnapshot.state, stage: 'COMPLETED', artifacts: [requirements, design] },
        stages: [requirements, design].map((row) => ({
          ...row, active: row.kind === 'design', status: 'completed',
        })),
        gate: { ...design, revision: 3 },
      },
      otherDocuments: [{
        ...ideaArtifactDocument,
        artifact: requirements,
        structured_data: {
          requirements: [{
            requirement_id: 'FR-001',
            details: { name: '课程管理', description: '维护选课信息', acceptance: ['按学号查询课程'] },
          }],
        },
      }],
      artifact: {
        ...ideaArtifactDocument,
        artifact: design,
        structured_data: {
          architecture: '本地存储',
          modules: [{ design_id: 'MOD-1', name: '课程维护', responsibilities: ['添加课程'] }],
        },
      },
    })
    const user = userEvent.setup()
    openRun()
    expect(await screen.findByText('添加课程')).toBeVisible()
    expect(screen.getByRole('link', { name: '下载需求规格' })).toHaveAttribute(
      'href', `/api/requirements/runs/${requirementsRunId}/artifacts/requirements/1?format=md`,
    )
    expect(screen.getByRole('link', { name: '下载设计规格' })).toHaveAttribute(
      'href', `/api/requirements/runs/${requirementsRunId}/artifacts/design/2?format=md`,
    )
    expect(screen.getByRole('button', { name: '修订设计规格' })).toBeEnabled()
    await user.click(screen.getByRole('button', { name: '查看需求规格' }))
    expect(await screen.findByText('按学号查询课程')).toBeVisible()
    expect(screen.queryByText('FR-001')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: '修订设计规格' })).toBeDisabled()
    expect(captured.respond).toBeUndefined()
  })

  it('does not carry a busy cancellation into the next confirmation', async () => {
    const snapshot: RequirementsSnapshot = {
      ...ideaGateSnapshot,
      gate: null,
      busy: true,
      actions: ['cancel'],
      state: { ...ideaGateSnapshot.state, stage: 'IDEA_CLARIFICATION', revision: 2 },
    }
    mockRequirementsApi({ snapshot })
    openRun()
    expect(await screen.findByRole('button', { name: '取消流程' })).toBeVisible()
    Object.assign(snapshot, ideaGateSnapshot)
    document.dispatchEvent(new Event('visibilitychange'))
    await waitFor(() => expect(screen.getByRole('combobox', { name: '操作' })).toHaveTextContent('补充信息'))
    expect(screen.queryByRole('button', { name: '取消流程' })).not.toBeInTheDocument()
    expect(captured.respond).toBeUndefined()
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
    expect(captured.respond?.answers).toEqual([
      {
        field: 'goals',
        question: '优先希望解决哪些问题、取得哪些成果？',
        answer: '优先支持课程和成绩管理',
      },
    ])
    expect(captured.respond?.artifact_id).toBe('IDEA-001')
    expect(captured.respond?.revision).toBe(3)
    expect(captured.respond?.version).toBe(1)
  })

  it('submits a generated sample-data choice without free-text answers', async () => {
    mockRequirementsApi({ snapshot: snapshotWithDataNeed(), artifact: artifactWithDataNeed() })
    const user = userEvent.setup()
    openRun()

    expect(await screen.findByText('运行数据需求')).toBeVisible()
    await user.click(screen.getByRole('button', { name: '生成示例数据' }))
    await user.type(screen.getByLabelText(/操作者姓名/), '验收人')
    const submitButtons = screen.getAllByRole('button', { name: '汇总提交补充' })
    await user.click(submitButtons[submitButtons.length - 1])

    await waitFor(() => expect(captured.respond).toBeDefined())
    expect(captured.respond?.action).toBe('clarify')
    expect(captured.respond?.data_choices).toEqual([
      { need_id: 'DN-001', action: 'generate' },
    ])
    expect(captured.respond?.answers).toBeUndefined()
    expect(captured.respond?.note).toContain('运行数据「图书目录」')
    expect(captured.respond?.note).toContain('生成示例数据')
  })

  it('uploads a real data file and sends its input binding', async () => {
    mockRequirementsApi({ snapshot: snapshotWithDataNeed(), artifact: artifactWithDataNeed() })
    const user = userEvent.setup()
    window.history.replaceState(null, '', `/requirements#${requirementsRunId}`)
    const { container } = renderApp('/requirements')

    expect(await screen.findByText('运行数据需求')).toBeVisible()
    const uploadInput = container.querySelector('input[type="file"]')
    expect(uploadInput).not.toBeNull()
    await user.upload(
      uploadInput as HTMLInputElement,
      new File(['书名\t作者\n三体\t刘慈欣\n'], 'books.txt', { type: 'text/plain' }),
    )
    await waitFor(() => expect(captured.upload).toBeInstanceOf(FormData))
    expect(await screen.findByText(/已选择：上传真实数据：books.txt/)).toBeVisible()

    await user.type(screen.getByLabelText(/操作者姓名/), '验收人')
    const submitButtons = screen.getAllByRole('button', { name: '汇总提交补充' })
    await user.click(submitButtons[submitButtons.length - 1])
    await waitFor(() => expect(captured.respond).toBeDefined())
    expect(captured.respond?.data_choices).toEqual([
      { need_id: 'DN-001', action: 'provide', input_id: 'uploaded-book-list' },
    ])
  })

  it('shows event usage and recent events in the events tab', async () => {
    window.history.replaceState(
      null,
      '',
      `/requirements#${requirementsRunId}`,
    )
    mockRequirementsApi({
      snapshot: {
        ...ideaGateSnapshot,
        metrics: { ...ideaGateSnapshot.metrics, stages: { idea: {
          versions: 1, calls: 2, input_tokens: 1234, output_tokens: 126, active_seconds: 3.5,
          automatic_revisions: 0, open_issues: 0,
        } } },
      },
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
    await user.click(screen.getByText('分阶段用量与耗时'))
    expect(screen.getByRole('table', { name: '六阶段指标' })).toHaveTextContent('1234')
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
