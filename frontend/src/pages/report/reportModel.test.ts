import { describe, expect, it } from 'vitest'
import { orchestrationReportFixture } from '../../test/fixtures/orchestrationReport'
import {
  buildAssignmentMap,
  dagLayout,
  edgeKey,
  edgePath,
  essentialEdgeKeys,
  ganttTicks,
  healthLevel,
  packLanes,
  taskDeadline,
  taskTooltipRows,
} from './reportModel'

describe('report model', () => {
  const data = orchestrationReportFixture
  const plan = data.plan

  it('uses backend essential flags and falls back to the primary incoming edge', () => {
    const assignments = buildAssignmentMap(plan)
    const expected = essentialEdgeKeys(plan, assignments)
    expect(expected.size).toBe(10)
    expect(expected.has(edgeKey('T01', 'T02'))).toBe(true)

    const withoutFlags = {
      ...plan,
      edges: (plan.edges || []).map((edge) => ({
        ...edge,
        essential: undefined,
      })),
    }
    expect(essentialEdgeKeys(withoutFlags, assignments)).toEqual(expected)
  })

  it('builds a layered DAG layout and edge paths', () => {
    const layout = dagLayout(plan)
    expect(layout.positions.T01).toBeDefined()
    expect(layout.levels.T01).toBe(1)
    expect(layout.levels.T02).toBe(2)
    expect(layout.width).toBeGreaterThan(0)
    expect(layout.height).toBeGreaterThan(0)
    expect(edgePath('T01', 'T02', layout.positions)).toMatch(/^M /)
  })

  it('packs overlapping Gantt entries into separate lanes', () => {
    const entries = [
      {
        task_id: 'A',
        start: 0,
        finish: 2,
        wait_kind: '',
        wait_reason: '',
        data_ready: 0,
      },
      {
        task_id: 'B',
        start: 1,
        finish: 3,
        wait_kind: '',
        wait_reason: '',
        data_ready: 0,
      },
      {
        task_id: 'C',
        start: 2,
        finish: 4,
        wait_kind: '',
        wait_reason: '',
        data_ready: 0,
      },
    ]
    const { laneCount } = packLanes(entries)
    expect(laneCount).toBe(2)
  })

  it('creates sorted Gantt ticks including the axis end and makespan', () => {
    const ticks = ganttTicks(15.19, 15.19)
    expect(ticks[0]).toBe(0)
    expect(ticks).toContain(15.19)
    expect(ticks).toEqual([...ticks].sort((left, right) => left - right))
  })

  it('builds task tooltip rows and health labels', () => {
    const assignments = buildAssignmentMap(plan)
    const rows = taskTooltipRows(data, 'T01', assignments.T01)
    expect(rows).toContainEqual(['模块', '接口与契约'])
    expect(rows.some(([label]) => label === 'HEFT 区间')).toBe(true)
    expect(taskDeadline(data.tasks.T01)).toBeNull()
    expect(healthLevel(0.85)[0]).toBe('优秀')
  })
})
