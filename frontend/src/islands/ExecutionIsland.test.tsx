import { ThemeProvider } from '@mui/material'
import {
  render,
  screen,
  waitFor,
} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ExecutionIsland } from './ExecutionIsland'
import type { ExecutionState } from '../api/execution'
import { theme } from '../theme'
import {
  agentExecutionFixture,
  executionContextAgentFixture,
  executionContextApprovalFixture,
  executionContextFixture,
  executionPlanId,
  executionStateFixture,
  executionWorkspaceFixture,
  waitingHumanExecutionFixture,
} from '../test/fixtures/execution'

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

const contextUrl = `/api/plan/${executionPlanId}/execution-context`
const workspaceUrl = `/api/plan/${executionPlanId}/execution/workspace`
const approvalUrl = `/api/plan/${executionPlanId}/approval`

interface TestWindow extends Window {
  __SE_WORKFLOW__?: {
    state: {
      selectedNodeId: string
      computed: {
        nodeMap: Record<string, { id: string; name: string }>
      }
      execution: unknown
    }
    startExecution: ReturnType<typeof vi.fn>
    stopExecution: ReturnType<typeof vi.fn>
    decideHuman: ReturnType<typeof vi.fn>
    resumeExecution: ReturnType<typeof vi.fn>
  }
}

function setBridge(execution: unknown, selectedNodeId = 'T01') {
  const startExecution = vi.fn().mockResolvedValue(undefined)
  const stopExecution = vi.fn().mockResolvedValue(undefined)
  const decideHuman = vi.fn().mockResolvedValue(undefined)
  const resumeExecution = vi.fn().mockResolvedValue(undefined)
  ;(window as TestWindow).__SE_WORKFLOW__ = {
    state: {
      selectedNodeId,
      computed: {
        nodeMap: {
          T01: { id: 'T01', name: '设计总体架构' },
          T02: { id: 'T02', name: '实现课程管理接口' },
        },
      },
      execution,
    },
    startExecution,
    stopExecution,
    decideHuman,
    resumeExecution,
  }
  return { startExecution, stopExecution, decideHuman, resumeExecution }
}

function renderIsland() {
  return render(
    <div id="pane-execution">
      <ThemeProvider theme={theme}>
        <ExecutionIsland planId={executionPlanId} />
      </ThemeProvider>
    </div>,
  )
}

describe('ExecutionIsland', () => {
  const fetchMock = vi.fn()

  beforeEach(() => {
    fetchMock.mockReset()
    vi.stubGlobal('fetch', fetchMock)
  })

  afterEach(() => {
    delete (window as TestWindow).__SE_WORKFLOW__
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  function mockApi(
    context = executionContextFixture,
    options?: { workspace?: boolean },
  ) {
    fetchMock.mockImplementation(async (input: string, init?: RequestInit) => {
      if (input === contextUrl) return jsonResponse(context)
      if (input === workspaceUrl && options?.workspace) {
        return jsonResponse(executionWorkspaceFixture)
      }
      if (input === approvalUrl && init?.method === 'POST') {
        return jsonResponse({ approval: {} })
      }
      return new Response('not found', { status: 404 })
    })
  }

  it('renders a simulated execution and sends stop through the result bridge', async () => {
    const bridge = setBridge(executionStateFixture)
    mockApi()
    renderIsland()

    expect(
      await screen.findByRole('heading', { name: '执行任务' }),
    ).toBeInTheDocument()
    expect(await screen.findByText('模拟执行记录')).toBeInTheDocument()
    expect(screen.getByText('当前执行方式 · 模拟执行')).toBeInTheDocument()
    expect(screen.getByText('1/2 完成')).toBeInTheDocument()
    expect(screen.getByText(/T01 · 设计总体架构/)).toBeInTheDocument()
    expect(screen.getByText('执行状态：已完成')).toBeInTheDocument()
    expect(
      await screen.findByText('「设计总体架构」模拟执行完成。'),
    ).toBeInTheDocument()

    const stop = screen.getByRole('button', { name: '■ 停止' })
    await userEvent.setup().click(stop)

    expect(bridge.stopExecution).toHaveBeenCalledTimes(1)
  })

  it('starts execution through the result execution bridge', async () => {
    const bridge = setBridge(null)
    mockApi()
    renderIsland()

    await screen.findByText('当前执行方式 · 模拟执行')
    const start = screen.getByRole('button', { name: '▶ 开始执行' })
    await waitFor(() => expect(start).toBeEnabled())
    expect(document.getElementById('exec-inject-conflict')).toBeInTheDocument()

    await userEvent.setup().click(start)

    expect(bridge.startExecution).toHaveBeenCalledTimes(1)
  })

  it('opens the human intervention dialog and sends the chosen option', async () => {
    const bridge = setBridge(waitingHumanExecutionFixture)
    mockApi()
    renderIsland()

    const dialog = await screen.findByRole('dialog')
    expect(dialog).toHaveTextContent('需要人工干预')
    expect(dialog).toHaveTextContent('连续调整后仍未通过验收')
    expect(document.getElementById('human-note')).toBeInTheDocument()

    await userEvent.setup().click(
      screen.getByRole('button', { name: /重试/ }),
    )

    expect(bridge.decideHuman).toHaveBeenCalledWith('retry', '')
  })

  it('renders agent execution details, delivery and workspace files', async () => {
    setBridge(agentExecutionFixture)
    mockApi(executionContextAgentFixture, { workspace: true })
    renderIsland()

    expect(await screen.findByText('内置 Agent 执行记录')).toBeInTheDocument()
    expect(
      screen.getByText('当前执行方式 · 内置代码 Agent（真实执行）'),
    ).toBeInTheDocument()
    expect(screen.getByText('完成总体架构设计。')).toBeInTheDocument()
    expect(screen.getByText('最终交付验收 · 通过')).toBeInTheDocument()
    expect(screen.getByText(/正常交付物已自动保存到/)).toBeInTheDocument()
    expect(screen.getByText(/共尝试 2 次，自动返工 1 次/)).toBeInTheDocument()
    expect(
      screen.getByText('执行过程（1 步工具调用）'),
    ).toBeInTheDocument()
    expect(await screen.findByText('src/main.py')).toBeInTheDocument()
    expect(
      screen.getByRole('link', { name: '下载工作区 ZIP' }),
    ).toBeInTheDocument()
  })

  it('renders the approval form and validates required fields', async () => {
    setBridge(null)
    mockApi(executionContextApprovalFixture)
    renderIsland()

    const approve = await screen.findByRole('button', { name: '人工放行' })
    await userEvent.setup().click(approve)

    expect(screen.getByText('请填写 reviewer 和 scope')).toBeInTheDocument()
  })

  it('shows structured evidence failure details and blocked downstream tasks', async () => {
    const evidenceHuman: ExecutionState = {
      ...agentExecutionFixture,
      status: 'waiting_human',
      human: {
        task_id: 'T09',
        task_name: '性能验收',
        headline: '独立验收已判定通过，但证据校验连续失败，已停止自动返工避免继续消耗 Token',
        category: 'evidence_validation_breaker',
        raw_passed: true,
        problem: '以下验收项未通过证据校验：local:T09:01。',
        detail: '连续 2 次独立验收均判定通过，但同一批验收项未通过平台证据校验。',
        attempts: 9,
        failed_checks: [
          {
            acceptance_id: 'local:T09:01',
            item: 'Given 计数器已启动 When 运行脚本 Then 通过',
            error: "绑定检查失败（第 3 轮 run_command，exit_code=255）：python tools/verify_nfr001.py 2>&1 | tail -40 — 'tail' 不是内部或外部命令",
            failed_tool: {
              tool: 'run_command',
              turn: 3,
              exit_code: 255,
              command: 'python tools/verify_nfr001.py 2>&1 | tail -40',
              output_preview: "'tail' 不是内部或外部命令",
            },
          },
        ],
        blocked_downstream: ['T16', 'T17', 'T20'],
        options: [
          { id: 'retry', label: '重试当前任务' },
          {
            id: 'skip',
            label: '跳过并继续',
            description: '具体阻塞任务：T16、T17、T20。',
          },
        ],
      },
    }
    setBridge(evidenceHuman)
    mockApi(executionContextAgentFixture)
    renderIsland()

    const dialog = await screen.findByRole('dialog')
    expect(dialog).toHaveTextContent('证据校验连续失败')
    expect(dialog).toHaveTextContent('独立验收 Agent 已判定通过，卡在平台证据校验环节')
    expect(dialog).toHaveTextContent('local:T09:01')
    expect(dialog).toHaveTextContent('exit_code=255')
    expect(dialog).toHaveTextContent('查看验收标准原文')
    expect(dialog).toHaveTextContent('若选择跳过，将会阻塞以下任务：T16、T17、T20')
    expect(dialog).toHaveTextContent('具体阻塞任务：T16、T17、T20')
  })

  it('resumes unfinished tasks from the existing run', async () => {
    const bridge = setBridge({
      ...agentExecutionFixture,
      status: 'cancelled',
    })
    mockApi(executionContextAgentFixture)
    renderIsland()

    const resume = await screen.findByRole('button', {
      name: '继续执行未完成任务（保留已完成）',
    })
    expect(
      screen.getByRole('button', { name: '重新开始（全量）' }),
    ).toBeInTheDocument()
    await userEvent.setup().click(resume)

    expect(bridge.resumeExecution).toHaveBeenCalledWith('run-agent-1')
  })
})
