import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { WorkflowGraphWorkspace } from './WorkflowGraphWorkspace'
import { WorkflowGraphController } from './WorkflowGraphController'
import {
  workflowAgents,
  workflowGraphPlanFixture,
} from '../../test/fixtures/workflowGraph'

function createController() {
  return new WorkflowGraphController(
    workflowGraphPlanFixture,
    Object.values(workflowAgents),
  )
}

describe('WorkflowGraphWorkspace', () => {
  it('shows the toolbar, inspector overview and side panels', async () => {
    const controller = createController()
    render(<WorkflowGraphWorkspace controller={controller} />)

    expect(screen.getByLabelText('搜索任务')).toBeInTheDocument()
    expect(screen.getByText('4 个任务 · 3 个阶段')).toBeInTheDocument()
    expect(screen.getByText('执行阶段')).toBeInTheDocument()
    expect(screen.getByText('Agent 负载')).toBeInTheDocument()
    expect(screen.getByText('可并行任务')).toBeInTheDocument()
    expect(await screen.findByText(/A · 需求澄清/)).toBeInTheDocument()
  })

  it('renders a selected task form and saves task field changes', async () => {
    const controller = createController()
    render(<WorkflowGraphWorkspace controller={controller} />)
    fireEvent.click(await screen.findByText(/B · 架构设计/))

    expect(screen.getByText('编辑任务 · B')).toBeInTheDocument()
    const nameInput = screen.getByLabelText(/任务名称/)
    fireEvent.change(nameInput, { target: { value: '架构设计（新）' } })
    fireEvent.click(screen.getByRole('button', { name: '保存修改' }))

    await waitFor(() => {
      expect(
        controller.plan.nodes.find((node: any) => node.id === 'B').name,
      ).toBe('架构设计（新）')
    })
  })

  it('adds a task from the toolbar and selects the new task', async () => {
    const controller = createController()
    render(<WorkflowGraphWorkspace controller={controller} />)
    fireEvent.click(screen.getAllByRole('button', { name: '＋ 新增任务' })[0])

    await waitFor(() => {
      expect(controller.computed.nodes).toHaveLength(5)
    })
    expect(controller.selectedNodeId).toBe('T01')
    expect(screen.getByText('编辑任务 · T01')).toBeInTheDocument()
  })

  it('adds a dependency through link mode and exits link mode', async () => {
    const controller = createController()
    const { container } = render(
      <WorkflowGraphWorkspace controller={controller} />,
    )
    await screen.findByText(/C · 接口设计/)
    const nodeC = container.querySelector(
      '.react-flow__node[data-id="C"]',
    ) as HTMLElement
    const nodeB = container.querySelector(
      '.react-flow__node[data-id="B"]',
    ) as HTMLElement

    fireEvent.click(screen.getByRole('button', { name: '连线模式' }))
    expect(controller.linkMode).toBe(true)
    fireEvent.click(nodeC)
    expect(controller.linkSource).toBe('C')
    fireEvent.click(nodeB)

    await waitFor(() => {
      expect(controller.linkMode).toBe(false)
      expect(
        controller.computed.edges.some(
          (edge: any) => edge.from === 'C' && edge.to === 'B',
        ),
      ).toBe(true)
    })
  })
})
