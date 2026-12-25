import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ThemeProvider } from '@mui/material'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { theme } from '../../theme'
import type { M5WorkflowState } from '../../api/m5Workflow'
import { M5ExecutionView } from './M5SecondaryViews'

const mocks = vi.hoisted(() => ({
  getM5Execution: vi.fn(),
  runM5ExecutionAction: vi.fn(),
}))

vi.mock('../../api/m5Workflow', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/m5Workflow')>()
  return {
    ...actual,
    getM5Execution: (...args: unknown[]) => mocks.getM5Execution(...args),
    runM5ExecutionAction: (...args: unknown[]) => mocks.runM5ExecutionAction(...args),
  }
})

const PID = 'p' + 'b'.repeat(32)

const workflowState = {
  id: PID,
  sequence: 1,
  revision: 3,
  status: 'published',
  plan: { lifecycle: { state: 'published', frozen: true } },
  stages: {},
  history: [],
  calls: [],
} as unknown as M5WorkflowState

function renderExecutionView() {
  const onError = vi.fn()
  render(
    <ThemeProvider theme={theme}>
      <M5ExecutionView state={workflowState} onError={onError} />
    </ThemeProvider>,
  )
  return { onError }
}

describe('M5ExecutionView', () => {
  beforeEach(() => {
    mocks.getM5Execution.mockReset()
    mocks.runM5ExecutionAction.mockReset()
  })

  it('starts built-in real Agent execution with confirmed mode', async () => {
    const payload = {
      sequence: 1,
      session: null,
      history: [],
      http_ready: false,
      agent_ready: true,
      agent_model: 'fake-agent-model',
    }
    mocks.getM5Execution.mockResolvedValue(payload)
    mocks.runM5ExecutionAction.mockResolvedValue(payload)
    renderExecutionView()

    const button = await screen.findByRole('button', { name: '真实 Agent 执行' })
    expect(button).toHaveAttribute('title', '内置模型：fake-agent-model')
    expect(
      screen.queryByRole('button', { name: '真实 HTTP 执行' }),
    ).not.toBeInTheDocument()

    await userEvent.setup().click(button)
    await waitFor(() =>
      expect(mocks.runM5ExecutionAction).toHaveBeenCalledWith(PID, {
        sequence: 1,
        action: 'start',
        mode: 'agent',
        confirmed: true,
        previous_run: null,
      }),
    )
  })

  it('shows human problem, detail, workspace and artifacts for Agent runs', async () => {
    mocks.getM5Execution.mockResolvedValue({
      sequence: 1,
      history: [],
      http_ready: false,
      agent_ready: true,
      session: {
        run_id: 'b30a0888000000000000000000000000',
        plan_id: PID,
        sequence: 1,
        revision: 3,
        status: 'waiting_human',
        execution_mode: 'agent',
        current_task: 'T1',
        order: ['T1'],
        tick: 3,
        workspace: 'workspaces/plan/run',
        human: {
          task_id: 'T1',
          title: '接口实现',
          problem: '任务验收未通过：接口返回 200（接口返回 500）',
          detail: '内置真实 Agent 执行未通过，已暂停派发。',
          options: [],
        },
        summary: {
          total: 1,
          completed: 0,
          skipped: 0,
          blocked: 0,
          failed: 0,
          cancelled: 0,
          pending: 0,
          running: 0,
          waiting_human: 1,
          unverified: 0,
        },
        tasks: {
          T1: {
            id: 'T1',
            name: '接口实现',
            agent: 'api-engineer',
            agent_name: '接口工程师',
            status: 'waiting_human',
            result: {
              summary: '写入接口代码',
              artifacts: ['app.py', 'tests/test_api.py'],
              checks: [{ item: '接口返回 200', passed: false, error: '接口返回 500' }],
              verified: false,
              mode: 'agent',
            },
          },
        },
        events: [],
      },
    })
    renderExecutionView()

    expect(
      await screen.findByText('任务验收未通过：接口返回 200（接口返回 500）'),
    ).toBeInTheDocument()
    expect(screen.getByText(/内置真实 Agent 执行未通过/)).toBeInTheDocument()
    expect(screen.getByText('失败原因：接口返回 500')).toBeInTheDocument()
    expect(screen.getByText('workspaces/plan/run')).toBeInTheDocument()
    expect(screen.getByText(/产物：app\.py、tests\/test_api\.py/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '真实 Agent 执行' })).toBeDisabled()
  })

  it('sends confirmed=true on retry in agent mode and surfaces action errors inline', async () => {
    const waitingPayload = {
      sequence: 1,
      history: [],
      http_ready: false,
      agent_ready: true,
      session: {
        run_id: 'b30a0888000000000000000000000000',
        plan_id: PID,
        sequence: 1,
        revision: 3,
        status: 'waiting_human',
        execution_mode: 'agent',
        current_task: 'T1',
        order: ['T1'],
        tick: 9,
        human: {
          task_id: 'T1',
          title: '接口实现',
          problem: '任务验收未通过：接口返回 200',
          detail: '内置真实 Agent 执行未通过，已暂停派发。',
          options: [],
        },
        summary: {
          total: 1,
          completed: 0,
          skipped: 0,
          blocked: 0,
          failed: 0,
          cancelled: 0,
          pending: 0,
          running: 0,
          waiting_human: 1,
          unverified: 0,
        },
        tasks: {
          T1: {
            id: 'T1',
            name: '接口实现',
            agent: 'api-engineer',
            agent_name: '接口工程师',
            status: 'waiting_human',
            result: null,
          },
        },
        events: [],
      },
    }
    mocks.getM5Execution.mockResolvedValue(waitingPayload)
    mocks.runM5ExecutionAction.mockRejectedValueOnce(new Error('执行记录已变化，请刷新'))
    const { onError } = renderExecutionView()

    const retryButton = await screen.findByRole('button', { name: '重试' })
    await userEvent.setup().click(retryButton)

    await waitFor(() =>
      expect(mocks.runM5ExecutionAction).toHaveBeenCalledWith(PID, {
        sequence: 1,
        action: 'retry',
        mode: 'agent',
        run_id: 'b30a0888000000000000000000000000',
        tick: 9,
        note: '',
        confirmed: true,
      }),
    )
    expect(await screen.findByText('执行记录已变化，请刷新')).toBeInTheDocument()
    expect(onError).toHaveBeenCalledWith('执行记录已变化，请刷新')
  })
})