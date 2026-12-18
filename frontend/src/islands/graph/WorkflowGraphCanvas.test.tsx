import { act, fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { WorkflowGraphCanvas } from './WorkflowGraphCanvas'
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

describe('WorkflowGraphCanvas', () => {
  it('renders React Flow nodes and selects a task on click', async () => {
    const controller = createController()
    render(<WorkflowGraphCanvas controller={controller} height={400} />)

    expect(screen.getByLabelText('工作流程图')).toBeInTheDocument()
    const nodeLabel = await screen.findByText(/B · 架构设计/)
    fireEvent.click(nodeLabel)
    expect(controller.selectedNodeId).toBe('B')
  })

  it('updates the rendered nodes when a filter changes', async () => {
    const controller = createController()
    render(<WorkflowGraphCanvas controller={controller} height={400} />)
    await screen.findByText(/A · 需求澄清/)

    act(() => {
      controller.setFilters({ agent: 'qa' })
    })

    expect(screen.queryByText(/A · 需求澄清/)).not.toBeInTheDocument()
    expect(screen.getByText(/D · 集成验收/)).toBeInTheDocument()
  })
})
