import { ThemeProvider } from '@mui/material'
import { act, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { AgentScheduleIsland } from './AgentScheduleIsland'
import { theme } from '../theme'
import {
  schedulePlanId,
  scheduleWorkflowState,
  scheduleWorkflowStateWithoutSnapshot,
} from '../test/fixtures/scheduleIsland'

type TestWindow = Window & {
  __SE_WORKFLOW__?: {
    state?: unknown
  }
}

function setWorkflowState(state: unknown) {
  ;(window as TestWindow).__SE_WORKFLOW__ = { state }
}

function renderSchedule(hidden = false) {
  return render(
    <div id="pane-schedule" hidden={hidden}>
      <ThemeProvider theme={theme}>
        <AgentScheduleIsland planId={schedulePlanId} />
      </ThemeProvider>
    </div>,
  )
}

describe('AgentScheduleIsland', () => {
  beforeEach(() => {
    setWorkflowState(scheduleWorkflowState)
  })

  afterEach(() => {
    delete (window as TestWindow).__SE_WORKFLOW__
  })

  it('renders the schedule snapshot, selected task context and report iframe', async () => {
    renderSchedule()

    expect(
      await screen.findByRole('heading', { name: 'Agent 排期甘特' }),
    ).toBeInTheDocument()
    expect(screen.getByText('SCHEDULE SNAPSHOT')).toBeInTheDocument()
    expect(screen.getByText(/数据来自任务编排快照/)).toBeInTheDocument()
    expect(screen.getByText(/T01 · 设计总体架构/)).toBeInTheDocument()
    expect(
      screen.getByRole('link', { name: '新窗口打开 ↗' }),
    ).toHaveAttribute(
      'href',
      `/result/${schedulePlanId}/orchestration-report?task=T01`,
    )
    expect(
      screen.getByRole('button', { name: '返回任务详情' }),
    ).toHaveAttribute('data-trace-view', 'graph')
    const frame = screen.getByTitle('Agent 编排排期甘特图')
    expect(frame.getAttribute('src')).toContain(
      `/result/${schedulePlanId}/orchestration-report?task=T01&_ts=`,
    )
  })

  it('shows the CPM estimate state when no schedule snapshot exists', async () => {
    setWorkflowState(scheduleWorkflowStateWithoutSnapshot)
    renderSchedule()

    expect(
      await screen.findByText('CPM ESTIMATE · 尚无编排快照'),
    ).toBeInTheDocument()
    expect(screen.getByText(/当前方案没有可用的编排快照/)).toBeInTheDocument()
    expect(screen.queryByText(/T01 · 设计总体架构/)).not.toBeInTheDocument()
  })

  it('reloads the iframe when the tab becomes visible with a selected task', async () => {
    setWorkflowState({
      ...scheduleWorkflowState,
      selectedNodeId: null,
    })
    renderSchedule(true)
    expect(
      screen.queryByTitle('Agent 编排排期甘特图'),
    ).not.toBeInTheDocument()

    setWorkflowState({
      ...scheduleWorkflowState,
      selectedNodeId: 'T02',
    })
    const pane = document.getElementById('pane-schedule')
    expect(pane).not.toBeNull()
    act(() => {
      ;(pane as HTMLElement).hidden = false
    })

    await waitFor(() => {
      expect(screen.getByTitle('Agent 编排排期甘特图').getAttribute('src')).toContain(
        `/result/${schedulePlanId}/orchestration-report?task=T02&_ts=`,
      )
    })
    expect(screen.getByText(/T02 · 实现课程管理接口/)).toBeInTheDocument()
  })

  it('reloads after the plan is saved while the tab is active', async () => {
    renderSchedule()
    await screen.findByTitle('Agent 编排排期甘特图')

    setWorkflowState({
      ...scheduleWorkflowState,
      selectedNodeId: 'T02',
      dirty: true,
    })
    act(() => {
      window.dispatchEvent(
        new CustomEvent('se:result-plan-saved', {
          detail: { planId: schedulePlanId },
        }),
      )
    })

    await waitFor(() => {
      expect(screen.getByTitle('Agent 编排排期甘特图').getAttribute('src')).toContain(
        `/result/${schedulePlanId}/orchestration-report?task=T02&_ts=`,
      )
    })
    expect(screen.getByText('排期以最近保存的计划为准。')).toBeInTheDocument()
  })
})
