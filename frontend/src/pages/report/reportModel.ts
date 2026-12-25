import type {
  OrchestrationReportData,
  ReportAssignment,
  ReportEdge,
  ReportStage,
  ReportTask,
  ReportTimelineEntry,
} from '../../api/orchestrationReport'

export const DAG_GEOMETRY = {
  NW: 220,
  NH: 96,
  GX: 28,
  GY: 56,
  PAD: 32,
} as const

export type ReportTabId = 'dag' | 'gantt' | 'waves' | 'float' | 'metrics'

export function fmt(value: number | null | undefined, digits = 1): string {
  const number = Number(value)
  return Number.isFinite(number) ? number.toFixed(digits) : '—'
}

export function percent(value: number | null | undefined, digits = 0): string {
  const number = Number(value)
  return Number.isFinite(number) ? (number * 100).toFixed(digits) : '—'
}

export function taskName(data: OrchestrationReportData, id: string): string {
  return data.tasks[id]?.name || id
}

export function agentName(data: OrchestrationReportData, id: string): string {
  return data.agents[id]?.name || id
}

export function agentColor(
  data: OrchestrationReportData,
  id: string,
  fallback = '#64748b',
): string {
  return data.agents[id]?.color || fallback
}

export function buildAssignmentMap(
  plan: OrchestrationReportData['plan'],
): Record<string, ReportAssignment> {
  const result: Record<string, ReportAssignment> = {}
  for (const assignment of plan.assignments || []) {
    if (assignment?.task_id) result[assignment.task_id] = assignment
  }
  return result
}

export function edgeKey(from: string, to: string): string {
  return `${from}\u0000${to}`
}

export function essentialEdgeKeys(
  plan: OrchestrationReportData['plan'],
  assignments: Record<string, ReportAssignment>,
): Set<string> {
  const edges = plan.edges || []
  if (edges.every((edge) => typeof edge.essential === 'boolean')) {
    return new Set(
      edges
        .filter((edge) => edge.essential)
        .map((edge) => edgeKey(edge.from, edge.to)),
    )
  }
  const keys = new Set<string>()
  for (const edge of edges) {
    if (edge.critical) keys.add(edgeKey(edge.from, edge.to))
  }
  const incoming = new Map<string, ReportEdge[]>()
  for (const edge of edges) {
    const group = incoming.get(edge.to) || []
    group.push(edge)
    incoming.set(edge.to, group)
  }
  const finishOf = (edge: ReportEdge) =>
    Number(assignments[edge.from]?.finish) || 0
  for (const group of incoming.values()) {
    const primary = group
      .slice()
      .sort(
        (left, right) =>
          finishOf(right) - finishOf(left) ||
          Number(Boolean(right.critical)) - Number(Boolean(left.critical)),
      )[0]
    if (primary) keys.add(edgeKey(primary.from, primary.to))
  }
  return keys
}

export interface DagLayout {
  positions: Record<string, { x: number; y: number }>
  width: number
  height: number
  levels: Record<string, number>
}

function stageRows(plan: OrchestrationReportData['plan']): {
  rows: string[][]
  levels: Record<string, number>
} {
  const rows = (plan.stages || [])
    .map((stage) => (Array.isArray(stage.nodes) ? stage.nodes : []))
    .filter((row) => row.length)
  const levels: Record<string, number> = {}
  if (rows.length) {
    (plan.stages || []).forEach((stage, index) => {
      for (const node of stage.nodes || []) levels[node] = index + 1
    })
    return { rows, levels }
  }
  const byLevel = new Map<number, string[]>()
  for (const node of plan.nodes || []) {
    if (!node?.id) continue
    const level = Number.isFinite(Number(node.level)) ? Number(node.level) : 0
    const group = byLevel.get(level) || []
    group.push(node.id)
    byLevel.set(level, group)
    levels[node.id] = level + 1
  }
  const fallbackRows = Array.from(byLevel.keys())
    .sort((left, right) => left - right)
    .map((level) => byLevel.get(level) || [])
  if (fallbackRows.length) return { rows: fallbackRows, levels }
  return {
    rows: [(plan.nodes || []).map((node) => node?.id).filter(Boolean) as string[]],
    levels,
  }
}

export function dagLayout(plan: OrchestrationReportData['plan']): DagLayout {
  const { rows, levels } = stageRows(plan)
  const { NW, NH, GX, GY, PAD } = DAG_GEOMETRY
  const rowWidths = rows.map(
    (nodes) => nodes.length * NW + Math.max(0, nodes.length - 1) * GX,
  )
  const maxWidth = Math.max(0, ...rowWidths)
  const positions: Record<string, { x: number; y: number }> = {}
  rows.forEach((nodes, rowIndex) => {
    const y = PAD + rowIndex * (NH + GY)
    const x0 = PAD + (maxWidth - rowWidths[rowIndex]) / 2
    nodes.forEach((id, nodeIndex) => {
      positions[id] = { x: x0 + nodeIndex * (NW + GX), y }
    })
  })
  return {
    positions,
    width: PAD * 2 + maxWidth,
    height: PAD * 2 + rows.length * NH + Math.max(0, rows.length - 1) * GY,
    levels,
  }
}

export function edgePath(
  from: string,
  to: string,
  positions: Record<string, { x: number; y: number }>,
): string {
  const { NW, NH } = DAG_GEOMETRY
  const start = positions[from]
  const end = positions[to]
  if (!start || !end) return ''
  const sx = start.x + NW / 2
  const sy = start.y + NH
  const tx = end.x + NW / 2
  const ty = end.y
  if (Math.abs(sx - tx) < 0.5) return `M ${sx} ${sy} L ${tx} ${ty}`
  const gap = Math.max(ty - sy, 1)
  const curve = Math.min(Math.max(gap * 0.5, 28), 90)
  return `M ${sx} ${sy} C ${sx} ${sy + curve}, ${tx} ${ty - curve}, ${tx} ${ty}`
}

export function edgeEnd(
  to: string,
  positions: Record<string, { x: number; y: number }>,
): { x: number; y: number } | null {
  const target = positions[to]
  if (!target) return null
  return { x: target.x + DAG_GEOMETRY.NW / 2, y: target.y }
}

export interface GanttPlacement {
  entry: ReportTimelineEntry
  lane: number
}

export function packLanes(entries: ReportTimelineEntry[]): {
  placed: GanttPlacement[]
  laneCount: number
} {
  const lanes: number[] = []
  const placed: GanttPlacement[] = []
  entries
    .slice()
    .sort(
      (left, right) =>
        left.start - right.start || left.finish - right.finish,
    )
    .forEach((entry) => {
      let lane = lanes.findIndex((lastFinish) => lastFinish <= entry.start + 1e-6)
      if (lane < 0) {
        lane = lanes.length
        lanes.push(entry.finish)
      } else {
        lanes[lane] = entry.finish
      }
      placed.push({ entry, lane })
    })
  return { placed, laneCount: Math.max(1, lanes.length) }
}

export function ganttTicks(axisMax: number, makespan: number): number[] {
  const rawStep = axisMax / 6
  const magnitude = 10 ** Math.floor(Math.log10(Math.max(rawStep, 0.1)))
  const residual = rawStep / magnitude
  const niceFactor = residual <= 1 ? 1 : residual <= 2 ? 2 : residual <= 5 ? 5 : 10
  const step = Math.max(0.1, niceFactor * magnitude)
  const tickSet = new Set<number>()
  for (let time = 0; time <= axisMax + 0.001; time += step) {
    tickSet.add(Math.round(time * 100) / 100)
  }
  tickSet.add(Math.round(makespan * 100) / 100)
  tickSet.add(Math.round(axisMax * 100) / 100)
  const minGap = Math.max(1, step * 0.45)
  return Array.from(tickSet)
    .sort((left, right) => left - right)
    .filter(
      (time) =>
        time === 0 ||
        time === axisMax ||
        time === makespan ||
        (Math.abs(time - makespan) >= minGap &&
          Math.abs(time - axisMax) >= minGap),
    )
}

export function waitLabel(kind?: string): string {
  if (kind === 'resource') return '等资源'
  if (kind === 'availability') return '等可用'
  if (kind === 'release') return '等到达'
  if (kind === 'dependency') return '等前置'
  return '等槽位'
}

export function waitKindForAssignment(assignment: ReportAssignment): string {
  return assignment.wait_kind || ''
}

export function groupedStages(plan: OrchestrationReportData['plan']): ReportStage[] {
  return plan.stages || []
}

export function taskTooltipRows(
  data: OrchestrationReportData,
  id: string,
  assignment: ReportAssignment | undefined,
): Array<[string, string]> {
  const task = data.tasks[id] || {}
  const rows: Array<[string, string]> = [
    ['模块', task.module || ''],
    ['优先级', task.priority || ''],
    ['工作量', task.effort ? `${task.effort} 人天` : ''],
    ['指派', assignment ? agentName(data, assignment.agent_id) : ''],
    [
      'HEFT 区间',
      assignment
        ? `第 ${fmt(assignment.start)}–${fmt(assignment.finish)} 天（${fmt(assignment.duration)} 天）`
        : '',
    ],
    [
      '数据就绪',
      assignment?.data_ready != null
        ? `第 ${fmt(assignment.data_ready)} 天`
        : '',
    ],
    ['等待', assignment?.wait_reason || ''],
    [
      '指派依据',
      assignment
        ? assignment.overridden
          ? `算法改派：${assignment.override_reason || ''}`
          : `沿用建议 / HEFT 评分 ${assignment.score?.total_score ?? '-'}`
        : '',
    ],
    [
      '截止期',
      task.deadline != null && task.deadline > 0
        ? `第 ${fmt(task.deadline)} 天`
        : '',
    ],
    [
      '资源',
      task.resources && Object.keys(task.resources).length
        ? Object.entries(task.resources)
            .map(([key, value]) => `${key}=${value}`)
            .join('、')
        : '',
    ],
    ['验收', task.acceptance || ''],
    ['描述', task.description || ''],
  ]
  return rows.filter(([, value]) => Boolean(value))
}

export function healthLevel(score: number | undefined): [string, string] {
  const value = Number(score ?? 0)
  if (value >= 0.8) return ['优秀', '#15803d']
  if (value >= 0.6) return ['良好', '#65a30d']
  if (value >= 0.4) return ['一般', '#ca8a04']
  return ['待优化', '#dc2626']
}

export function taskDeadline(task: ReportTask | undefined): number | null {
  if (task?.deadline == null) return null
  const value = Number(task.deadline)
  return Number.isFinite(value) && value > 0 ? value : null
}
