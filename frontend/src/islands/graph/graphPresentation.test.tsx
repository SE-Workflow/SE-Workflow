import { describe, expect, it } from 'vitest'
import { buildGraphElements } from './graphPresentation'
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

describe('graphPresentation', () => {
  it('builds React Flow nodes and only essential edges by default', () => {
    const controller = createController()
    const { nodes, edges } = buildGraphElements(controller)
    expect(nodes).toHaveLength(4)
    expect(edges.map((edge) => edge.id)).toEqual(['E001', 'E002', 'E003'])

    controller.setEssentialOnly(false)
    expect(buildGraphElements(controller).edges.map((edge) => edge.id)).toEqual([
      'E001',
      'E002',
      'E003',
      'E004',
    ])
  })

  it('fades unrelated nodes and keeps active edges when a node is selected', () => {
    const controller = createController()
    controller.selectNode('B')
    const { nodes, edges } = buildGraphElements(controller)

    const nodeC = nodes.find((node) => node.id === 'C')
    const nodeB = nodes.find((node) => node.id === 'B')
    expect(nodeC?.style?.background).toBe('#f8fafc')
    expect(nodeB?.style?.border).toContain('4px')
    expect(edges.map((edge) => edge.id)).toEqual(['E001', 'E002', 'E003'])

    controller.selectEdge('E001')
    const edgeElements = buildGraphElements(controller).edges
    expect(edgeElements.map((edge) => edge.id)).toEqual([
      'E001',
      'E002',
      'E003',
    ])
  })

  it('uses execution status colors on the matched task node', () => {
    const controller = createController()
    controller.setExecution({
      tasks: {
        B: { id: 'B', status: 'running' },
      },
    })
    const { nodes } = buildGraphElements(controller)
    const nodeB = nodes.find((node) => node.id === 'B')
    expect(nodeB?.style?.border).toContain('#2563eb')
    expect(nodeB?.style?.background).toBe('#dbeafe')
  })
})
