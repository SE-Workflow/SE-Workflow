import type {
  M5Graph,
  M5ReviewItem,
  M5StageFlow,
  M5WorkflowState,
} from '../../api/m5Workflow'

export const STATUS_LABELS: Record<string, string> = {
  demo: '课程演示',
  ready: '门禁通过',
  blocked: '已阻塞',
  running: '正在执行',
  waiting_confirmation: '待确认任务图',
  awaiting_approval: '待发布审批',
  published: '已发布',
  test_approved: '仅测试审批',
  cancelled: '已取消',
  pending: '未开始',
  passed: '已通过',
  warning: '有提醒',
  failed: '失败',
  waiting_human: '待人工确认',
  rolled_back: '已回退',
}

export const DEFAULT_ACTION_LABELS: Record<string, string> = {
  validate: '重新验证输入',
  generate: '生成任务图',
  revise: '重新调用模型',
  refine: '继续拆分超限任务',
  edit: '提交修订并重审',
  regenerate: '重新生成文档',
  confirm: '确认任务图并排期',
  waive: '申请保留超限任务',
  approve: '审批发布',
  rollback: '确认回退',
  cancel: '取消本次任务',
  adjudicate: '人工裁决审查意见',
}

export const REVIEW_CATEGORIES: Record<string, string> = {
  cycle: '循环依赖',
  missing_dependency: '缺失依赖',
  logic_gap: '逻辑缺口',
  responsibility_overlap: '职责重叠',
  redundancy: '冗余依赖边',
  optimization: '优化建议',
}

export const DISPOSITIONS: Record<string, string> = {
  downgrade_to_warning: '降级为提醒',
  dismiss: '驳回误报',
  accept_risk: '接受风险',
}

export const STRATEGY_LABELS: Record<string, string> = {
  bottom_level: '最长剩余路径优先',
  earliest_first: '最早开工优先',
  slack_first: '最小松弛时间优先',
}

export const MODULE_PALETTE = [
  '#00756d',
  '#2864c6',
  '#ba3156',
  '#7043ae',
  '#936300',
  '#0085a6',
  '#af4622',
  '#52751e',
  '#a02e87',
  '#344d74',
]

export function assignModuleColors(graph: M5Graph | null | undefined): Map<string, string> {
  const colors = new Map<string, string>()
  if (!graph?.tasks) return colors
  const used = new Set<number>()
  const moduleIds = Array.from(
    new Set(
      graph.tasks
        .map((t) => t.module_id)
        .filter((id): id is string => typeof id === 'string' && id.length > 0),
    ),
  ).sort()
  for (const id of moduleIds) {
    let hash = 0
    for (const ch of id) {
      hash = (Math.imul(hash, 31) + ch.charCodeAt(0)) >>> 0
    }
    let slot = hash % MODULE_PALETTE.length
    while (used.size < MODULE_PALETTE.length && used.has(slot)) {
      slot = (slot + 1) % MODULE_PALETTE.length
    }
    used.add(slot)
    colors.set(id, MODULE_PALETTE[slot])
  }
  return colors
}

export function relatedTasks(
  graph: M5Graph,
  taskId: string,
  upstream: boolean,
): string[] {
  return Array.from(
    new Set(
      graph.dependencies
        .filter((e) => (upstream ? e.target_task_id : e.source_task_id) === taskId)
        .map((e) => (upstream ? e.source_task_id : e.target_task_id)),
    ),
  )
}

export function computeCriticalPath(
  state: M5WorkflowState,
  order: string[],
): string[] {
  if (state.plan?.critical_path?.length) {
    return state.plan.critical_path
  }
  const graph = state.graph
  if (!graph) return []
  const taskMap = new Map(graph.tasks.map((t) => [t.task_id, t]))
  const lengths = new Map<string, number>()
  const next = new Map<string, string>()
  let start = ''

  for (const id of [...order].reverse()) {
    const t = taskMap.get(id)
    if (!t) continue
    let tail = 0
    for (const child of relatedTasks(graph, id, false).sort()) {
      const childLen = lengths.get(child) ?? 0
      if (childLen > tail) {
        tail = childLen
        next.set(id, child)
      }
    }
    const efficiency = state.agents?.[t.suggested_agent]?.efficiency || 1
    const length =
      tail +
      Math.round((t.estimated_effort_person_days / efficiency) * 1e8) / 1e8
    lengths.set(id, length)
    if (!start || length >= (lengths.get(start) ?? 0)) {
      start = id
    }
  }
  const path: string[] = []
  let cur: string | undefined = start
  while (cur) {
    path.push(cur)
    cur = next.get(cur)
  }
  return path
}

export function computeNeighborhood(
  graph: M5Graph,
  taskId: string,
): { nodes: Set<string>; edges: Set<string> } {
  const nodes = new Set<string>([taskId])
  const edges = new Set<string>()
  for (const upstream of [true, false]) {
    const pending = [taskId]
    const seen = new Set(pending)
    while (pending.length) {
      const current = pending.pop()!
      for (const other of relatedTasks(graph, current, upstream)) {
        edges.add(upstream ? `${other}>${current}` : `${current}>${other}`)
        if (!seen.has(other)) {
          seen.add(other)
          nodes.add(other)
          pending.push(other)
        }
      }
    }
  }
  return { nodes, edges }
}

export function buildTopologicalLanes(
  graph: M5Graph,
  order: string[],
): string[][] {
  const columns = new Map<string, number>()
  const lanes: string[][] = []
  for (const id of order) {
    const preds = relatedTasks(graph, id, true)
    const col = Math.max(
      0,
      ...preds.map((p) => (columns.get(p) ?? 0) + 1),
    )
    if (!lanes[col]) lanes[col] = []
    lanes[col].push(id)
    columns.set(id, col)
  }
  return lanes
}

export function getValidStageFlow(state: M5WorkflowState): M5StageFlow | null {
  const data = state.stage_flow ?? state.plan?.stage_flow ?? null
  if (
    !data ||
    data.schema_version !== '1.0.0' ||
    !Array.isArray(data.nodes) ||
    !data.coverage_summary ||
    !Array.isArray(data.stages) ||
    data.stages.length !== 15
  ) {
    return null
  }
  const taskIds = new Set((state.graph?.tasks ?? []).map((t) => t.task_id))
  const seen = new Set<string>()
  for (const s of data.stages) {
    if (
      !s?.stage_key ||
      !Array.isArray(s.depends_on) ||
      !s.depends_on.every((k) => seen.has(k)) ||
      !Array.isArray(s.task_ids) ||
      !s.task_ids.every((id) => taskIds.has(id))
    ) {
      return null
    }
    seen.add(s.stage_key)
  }
  return data
}

export function pendingReviewItems(state: M5WorkflowState): M5ReviewItem[] {
  const r = state.review
  if (
    state.status !== 'blocked' ||
    state.problem?.stage_id !== 'review' ||
    state.diagnostics?.passed === false ||
    !state.generated ||
    !state.graph ||
    !r?.blockers?.length
  ) {
    return []
  }
  if (r.items?.length) {
    return r.items.filter((i) => i.severity === 'blocker')
  }
  return r.blockers.map((message, idx) => ({
    item_id: `B${idx + 1}`,
    message,
  }))
}

export function computeSizeInfo(state: M5WorkflowState) {
  const r = state.granularity_report ?? {}
  const findings = r.findings ?? []
  const inputMode = (state.input?.granularity_mode ??
    state.source?.options?.granularity_mode) as string | undefined
  const autoRefine = Boolean(
    r.automatic ?? state.input?.auto_refine ?? state.source?.options?.auto_refine,
  )
  const mode =
    r.granularity_mode ??
    (inputMode && ['auto', 'strict', 'advisory'].includes(inputMode)
      ? inputMode
      : autoRefine
        ? 'auto'
        : 'advisory')
  const oversized = findings.filter((x) => x.oversized)
  const eligible = r.eligible_count ?? oversized.filter((x) => x.eligible).length
  const rounds = r.rounds ?? []
  const requests = r.requests ?? []
  const configured = r.configured_auto_refine ?? mode !== 'advisory'
  const status =
    r.execution_status ??
    (rounds.length
      ? 'executed'
      : r.automatic && !oversized.length
        ? 'not_needed'
        : 'skipped')
  const change = state.history?.find((h) => h.revision === state.revision)?.action
  const reasonMap: Record<string, string> = {
    edit: 'manual_edit',
    rollback: 'rollback',
    regenerate: 'regenerate',
  }
  const reason =
    r.skip_reason ??
    (change && reasonMap[change]) ??
    (!configured
      ? 'auto_refine_disabled'
      : !eligible
        ? 'no_eligible_tasks'
        : null)
  return {
    mode,
    findings,
    oversized,
    eligible,
    rounds,
    requests,
    configured,
    status,
    reason,
  }
}

export function shortText(value: string, maxChars: number): string {
  const chars = Array.from(value || '')
  return chars.length > maxChars ? `${chars.slice(0, maxChars - 1).join('')}…` : value
}

export function saveTextFile(filename: string, content: string): void {
  const blob = new Blob([content], { type: 'text/markdown;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 10_000)
}
