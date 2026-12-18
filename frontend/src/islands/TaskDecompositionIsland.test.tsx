import { ThemeProvider } from '@mui/material'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { TaskDecompositionIsland } from './TaskDecompositionIsland'
import { theme } from '../theme'
import {
  taskDecompositionFixture,
  taskDecompositionPlanId,
} from '../test/fixtures/taskDecomposition'

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function renderIsland(planId = taskDecompositionPlanId) {
  return render(
    <ThemeProvider theme={theme}>
      <TaskDecompositionIsland planId={planId} />
    </ThemeProvider>,
  )
}

describe('TaskDecompositionIsland', () => {
  const fetchMock = vi.fn()

  beforeEach(() => {
    window.history.replaceState(null, '', '/')
    fetchMock.mockReset()
    vi.stubGlobal('fetch', fetchMock)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
    window.history.replaceState(null, '', '/')
  })

  function mockTaskDecomposition(
    payload = taskDecompositionFixture,
  ) {
    fetchMock.mockImplementation(async (input: string) => {
      if (input === `/api/plan/${taskDecompositionPlanId}/task-decomposition`) {
        return jsonResponse(payload)
      }
      return new Response('not found', { status: 404 })
    })
  }

  it('renders the task plan, design trace and WBS task tree', async () => {
    mockTaskDecomposition()
    renderIsland()

    expect(
      await screen.findByRole('heading', { name: '任务分解' }),
    ).toBeInTheDocument()
    expect(
      await screen.findByRole('heading', { name: /课程管理系统 · V1/ }),
    ).toBeInTheDocument()
    expect(screen.getByText('来源设计 SDD-001 · 需求 V1 · Mock 离线预览')).toBeInTheDocument()
    expect(screen.getByText('总体设计与验收基线')).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: /T01.*设计总体架构/ }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('link', { name: '导入新规格' }),
    ).toHaveAttribute('href', '/tools/planner')
  })

  it('switches to the task document and exposes download links', async () => {
    mockTaskDecomposition()
    const user = userEvent.setup()
    renderIsland()
    await screen.findByRole('heading', { name: /课程管理系统 · V1/ })

    await user.click(screen.getByRole('button', { name: '任务文档' }))

    expect(
      await screen.findByRole('heading', { name: '详细任务分解文档' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('link', { name: '下载任务分解文档' }),
    ).toHaveAttribute(
      'href',
      `/tools/planner/decomposition/${taskDecompositionPlanId}/download/md?doc=tasks`,
    )
    expect(
      screen.getByRole('link', { name: '下载 JSON' }),
    ).toHaveAttribute(
      'href',
      `/tools/planner/decomposition/${taskDecompositionPlanId}/download/json`,
    )
    expect(screen.getByText('完成总体架构、接口契约和验收基线。')).toBeInTheDocument()
    expect(screen.getByText(/教师可以创建课程/)).toBeInTheDocument()
  })

  it('shows the dependency graph view with zoom controls', async () => {
    mockTaskDecomposition()
    const user = userEvent.setup()
    renderIsland()
    await screen.findByRole('heading', { name: /课程管理系统 · V1/ })

    await user.click(screen.getByRole('button', { name: '任务依赖图' }))

    expect(await screen.findByRole('button', { name: '放大' })).toBeInTheDocument()
    expect(
      screen.getByText('关键路径 · 点击节点打开任务详情'),
    ).toBeInTheDocument()
    expect(
      await screen.findByText('查看任务依赖关系表'),
    ).toBeInTheDocument()
  })

  it('hides the import action for locked demo data', async () => {
    mockTaskDecomposition({
      ...taskDecompositionFixture,
      demo_locked: true,
    })
    renderIsland()

    await screen.findByRole('heading', { name: /课程管理系统 · V1/ })
    expect(
      screen.queryByRole('link', { name: '导入新规格' }),
    ).not.toBeInTheDocument()
  })
})
