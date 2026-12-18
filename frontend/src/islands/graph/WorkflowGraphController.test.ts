import { describe, expect, it, vi } from 'vitest'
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

  it('rejects duplicate, self and cyclic edges and supports link mode', () => {
    const controller = createController()
    expect(controller.addEdge('A', 'A')).toBe(false)
    expect(controller.addEdge('A', 'B')).toBe(false)
    expect(controller.addEdge('D', 'A')).toBe(false)
    expect(controller.computed.edges).toHaveLength(4)

    controller.setLinkMode(true)
    expect(controller.linkMode).toBe(true)
    controller.handleLinkClick('C')
    expect(controller.linkSource).toBe('C')
    expect(controller.selectedNodeId).toBe('C')
    controller.handleLinkClick('B')
    expect(controller.linkMode).toBe(false)
    expect(controller.linkSource).toBeNull()
    expect(controller.computed.edges.some((edge: any) => edge.from === 'C' && edge.to === 'B')).toBe(true)
  })

  it('adds a node from the selected task, updates it, and deletes it', () => {
    const controller = createController()
    controller.selectNode('C')
    const id = controller.addNode()
    expect(id).toBe('T01')
    expect(controller.selectedNodeId).toBe('T01')
    expect(controller.dirty).toBe(true)
    expect(
      controller.computed.edges.some(
        (edge: any) => edge.from === 'C' && edge.to === 'T01',
      ),
    ).toBe(true)

    expect(
      controller.updateNode('T01', {
        name: '新任务名称',
        effort: 99,
        priority: 'P9',
        agent: 'missing',
        role: '',
        description: '描述',
        acceptance: '验收',
      }),
    ).toBe(true)
    expect(controller.computed.nodeMap.get('T01')).toMatchObject({
      name: '新任务名称',
      effort: 15,
      priority: 'P1',
      agent: 'pm',
      description: '描述',
      acceptance: '验收',
    })
    expect(controller.plan.meta.schedule_stale).toBe(true)

    expect(controller.deleteNode('T01')).toBe(true)
    expect(controller.computed.nodeMap.has('T01')).toBe(false)
    expect(controller.selectedNodeId).toBeNull()
  })

  it('relayouts, keeps pinned positions, and resets to the initial plan', () => {
    const controller = createController()
    controller.setNodePosition('B', 42, 64)
    expect(controller.computed.nodeMap.get('B')).toMatchObject({
      x: 42,
      y: 64,
      pinned: true,
    })

    controller.relayout()
    expect(controller.computed.nodeMap.get('B')).toMatchObject({
      x: -112,
      y: 118,
      pinned: false,
    })

    controller.updateNode('C', { name: '修改后的任务' })
    expect(controller.plan.nodes.find((node: any) => node.id === 'C').name).toBe(
      '修改后的任务',
    )
    controller.reset()
    expect(controller.plan.nodes.find((node: any) => node.id === 'C').name).toBe(
      '接口设计',
    )
    expect(controller.dirty).toBe(false)
  })

  it('produces finite, changed coordinates for force layout', () => {
    const controller = createController()
    const before = { ...controller.computed.nodeMap.get('B') }
    controller.setLayout('force')
    const after = controller.computed.nodeMap.get('B')
    expect(Number.isFinite(after.x)).toBe(true)
    expect(Number.isFinite(after.y)).toBe(true)
    expect([after.x, after.y]).not.toEqual([before.x, before.y])
  })

  it('saves the plan and refreshes the initial-plan baseline', async () => {
    const controller = new WorkflowGraphController(
      workflowGraphPlanFixture,
      Object.values(workflowAgents),
      { planId: 'plan-1' },
    )
    controller.updateNode('B', { name: '架构设计（保存后）' })
    const savedPlan = JSON.parse(JSON.stringify(controller.plan))
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ plan: savedPlan }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    )
    vi.stubGlobal('fetch', fetchMock)
    try {
      expect(await controller.save()).toBe(true)
      expect(fetchMock).toHaveBeenCalledTimes(1)
      expect(fetchMock.mock.calls[0][0]).toBe('/api/plan/plan-1')
      expect(controller.dirty).toBe(false)
      expect(
        controller.initialPlan.nodes.find((node: any) => node.id === 'B').name,
      ).toBe('架构设计（保存后）')
    } finally {
      vi.unstubAllGlobals()
    }
  })
})
