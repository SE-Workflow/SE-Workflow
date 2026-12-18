import { describe, expect, it } from 'vitest'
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

describe('WorkflowGraphController', () => {
  it('computes visible nodes for search, agent and priority filters', () => {
    const controller = createController()
    expect(controller.computed.nodes).toHaveLength(4)
    expect([...controller.visibleMap.values()].every(Boolean)).toBe(true)

    controller.setFilters({ agent: 'qa' })
    expect(controller.visibleMap.get('D')).toBe(true)
    expect(controller.visibleMap.get('A')).toBe(false)
    expect(controller.visibleMap.get('B')).toBe(false)
    expect(controller.visibleMap.get('C')).toBe(false)

    controller.setFilters({ agent: '', priority: 'P1' })
    expect(controller.visibleMap.get('C')).toBe(true)
    expect(controller.visibleMap.get('A')).toBe(false)

    controller.setFilters({ q: '验收', priority: '' })
    expect(controller.visibleMap.get('D')).toBe(true)
    expect(controller.visibleMap.get('A')).toBe(false)
  })

  it('tracks node selection and related relationships', () => {
    const controller = createController()
    controller.selectNode('B')

    expect(controller.selectedNodeId).toBe('B')
    expect(controller.selectedEdgeId).toBeNull()
    expect([...controller.collectRelated('B')].sort()).toEqual([
      'A',
      'B',
      'D',
    ])

    controller.selectEdge('E001')
    expect(controller.selectedNodeId).toBeNull()
    expect(controller.selectedEdgeId).toBe('E001')
    controller.clearSelection()
    expect(controller.selectedNodeId).toBeNull()
    expect(controller.selectedEdgeId).toBeNull()
  })

  it('keeps the hierarchical positions and layout options in controller state', () => {
    const controller = createController()
    expect(controller.layout).toBe('hierarchical')
    expect(controller.essentialOnly).toBe(true)
    expect(controller.showCritical).toBe(true)
    expect(controller.computed.nodeMap.get('B')).toMatchObject({
      x: -112,
      y: 118,
    })

    controller.setEssentialOnly(false)
    controller.setShowCritical(false)
    controller.setLayout('force')
    expect(controller.essentialOnly).toBe(false)
    expect(controller.showCritical).toBe(false)
    expect(controller.layout).toBe('force')
  })

  it('stores execution state used for node status presentation', () => {
    const controller = createController()
    const before = controller.getVersion()
    controller.setExecution({
      tasks: {
        B: { id: 'B', status: 'running' },
      },
    })
    expect(controller.version).toBeGreaterThan(before)
    expect(controller.execution.tasks.B.status).toBe('running')
  })
})
