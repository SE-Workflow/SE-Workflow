import { describe, expect, it } from 'vitest'
import { computePlan, layoutNodes } from './graphCompute'
import {
  workflowAgents,
  workflowGraphPlanFixture,
} from '../../test/fixtures/workflowGraph'

function planClone() {
  return JSON.parse(JSON.stringify(workflowGraphPlanFixture))
}

describe('graphCompute', () => {
  it('cleans invalid edges and computes the critical path', () => {
    const plan = planClone()
    const computed = computePlan(plan, { agents: workflowAgents, dirty: false })

    expect(computed.stats.nodes).toBe(4)
    expect(computed.stats.edges).toBe(4)
    expect(plan.edges.map((edge: any) => edge.id)).toEqual([
      'E001',
      'E002',
      'E003',
      'E004',
    ])
    expect(computed.levels.get('A')).toBe(0)
    expect(computed.levels.get('B')).toBe(1)
    expect(computed.levels.get('C')).toBe(1)
    expect(computed.levels.get('D')).toBe(2)
    expect(computed.stats.cpm_makespan).toBe(4)
    expect(computed.stats.critical_nodes).toBe(3)
    expect(computed.criticalPath).toEqual(['A', 'B', 'D'])
    expect(plan.cpm_critical_path).toEqual(['A', 'B', 'D'])
    expect(computed.nodeMap.get('B').cpm_critical).toBe(true)
    expect(computed.nodeMap.get('C').cpm_critical).toBe(false)
    expect(computed.edgeMap.get('E001').critical).toBe(true)
    expect(computed.edgeMap.get('E002').critical).toBe(false)
    expect(computed.edgeMap.get('E003').critical).toBe(true)
    expect(computed.edgeMap.get('E004').critical).toBe(false)
    expect(computed.edgeMap.get('E001').essential).toBe(true)
    expect(computed.edgeMap.get('E004').essential).toBe(false)
    expect(computed.stages.map((stage: any) => stage.name)).toEqual([
      '规划与需求',
      '设计与架构',
      '基础研发',
    ])
    expect(computed.agents.map((agent: any) => agent.id)).toEqual([
      'backend',
      'pm',
      'qa',
    ])
  })

  it('normalizes node fields with the legacy defaults', () => {
    const plan = planClone()
    plan.nodes[1].name = ''
    plan.nodes[1].effort = 99
    plan.nodes[1].priority = 'P9'
    plan.nodes[1].agent = 'missing'

    computePlan(plan, { agents: workflowAgents, dirty: false })

    const node = plan.nodes[1]
    expect(node.name).toBe('任务 2')
    expect(node.effort).toBe(15)
    expect(node.priority).toBe('P1')
    expect(node.agent).toBe('pm')
    expect(node.agent_name).toBe('PM Agent')
  })

  it('lays out stages with barycentric ordering and preserves pinned nodes', () => {
    const plan = planClone()
    const computed = computePlan(plan, { agents: workflowAgents, dirty: false })
    layoutNodes(computed)

    expect(computed.nodeMap.get('A')).toMatchObject({ x: 0, y: 0 })
    expect(computed.nodeMap.get('B')).toMatchObject({ x: -112, y: 118 })
    expect(computed.nodeMap.get('C')).toMatchObject({ x: 112, y: 118 })
    expect(computed.nodeMap.get('D')).toMatchObject({ x: 0, y: 236 })

    const pinnedPlan = planClone()
    pinnedPlan.nodes[1].pinned = true
    pinnedPlan.nodes[1].x = 42
    pinnedPlan.nodes[1].y = 64
    const pinnedComputed = computePlan(pinnedPlan, {
      agents: workflowAgents,
      dirty: false,
    })
    layoutNodes(pinnedComputed)
    expect(pinnedComputed.nodeMap.get('B')).toMatchObject({ x: 42, y: 64 })
  })

  it('uses the orchestration snapshot for schedule-critical data', () => {
    const plan = planClone()
    plan.orchestration = {
      stale: false,
      assignments: [
        {
          task_id: 'A',
          start: 0,
          finish: 1,
          duration: 1,
          data_ready: 0,
          wait_reason: '',
          wait_kind: '',
          source: 'heft',
          score: { total_score: 0.9 },
          overridden: false,
          override_reason: '',
        },
        {
          task_id: 'B',
          start: 1,
          finish: 3,
          duration: 2,
          data_ready: 1,
          wait_reason: '',
          wait_kind: '',
          source: 'heft',
          score: { total_score: 0.8 },
          overridden: false,
          override_reason: '',
        },
        {
          task_id: 'C',
          start: 1,
          finish: 2,
          duration: 1,
          data_ready: 0.5,
          wait_reason: '等待架构设计',
          wait_kind: 'data_ready',
          source: 'heft',
          score: { total_score: 0.7 },
          overridden: false,
          override_reason: '',
        },
        {
          task_id: 'D',
          start: 3,
          finish: 4,
          duration: 1,
          data_ready: 3,
          wait_reason: '',
          wait_kind: '',
          source: 'heft',
          score: { total_score: 0.6 },
          overridden: false,
          override_reason: '',
        },
      ],
      critical_path: ['A', 'B', 'D'],
      critical_links: [
        { from: 'A', to: 'B' },
        { from: 'B', to: 'D' },
      ],
      metrics: { parallelism: { avg_concurrency: 1.5 } },
    }

    const computed = computePlan(plan, { agents: workflowAgents, dirty: false })

    expect(computed.nodeMap.get('B')).toMatchObject({
      scheduled_start: 1,
      scheduled_finish: 3,
      schedule_critical: true,
      critical: true,
      assignment_source: 'heft',
      assignment_score: 0.8,
    })
    expect(computed.nodeMap.get('C').critical).toBe(false)
    expect(computed.nodeMap.get('C').wait_kind).toBe('data_ready')
    expect(computed.criticalPath).toEqual(['A', 'B', 'D'])
    expect(computed.edgeMap.get('E001').critical).toBe(true)
    expect(computed.edgeMap.get('E002').critical).toBe(false)
    expect(computed.stats.schedule_makespan).toBe(4)
    expect(computed.stats.heft_assigned).toBe(4)
    expect(computed.stats.avg_parallelism).toBe(1.5)
    expect(computed.stages[1]).toMatchObject({
      level: 1,
      parallel: true,
      peak: 2,
      start: 1,
      finish: 3,
    })
    expect(computed.stages[1].waiting).toBe(1)
  })
})
