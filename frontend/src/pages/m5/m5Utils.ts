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
  awaiting_repair_confirmation: '待确认修复提案',
  awaiting_repair_input: '待回答模型问题',
  running: '正在执行',
  waiting_confirmation: '待确认任务图',
  awaiting_approval: '待发布审批',
  published: '已发布',
  test_approved: '仅测试审批',
  cancelled: '已取消',
  interrupted: '已中断',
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
  repair: '请求模型修复',
  repair_answer: '提交回答并继续',
  repair_reject: '打回重新修改',
  repair_confirm: '确认修复并继续',
  repair_cancel: '取消本次修复',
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

export interface M5StageNotice {
  stage_id: string
  stage_name: string
  status: string
  messages: string[]
}

export interface M5AttentionItem {
  kind: 'problem' | 'repair' | 'confirmation' | 'approval' | 'warning'
  key: string
  title: string
  warning_count?: number
  stage_notices?: M5StageNotice[]
}

const NON_PASS_STAGE_STATUSES = new Set([
  'warning',
  'failed',
  'blocked',
  'rolled_back',
  'interrupted',
])
const TERMINAL_ATTENTION_STATUSES = new Set(['published', 'cancelled', 'test_approved', 'demo'])

export function canResumeGenerate(state: M5WorkflowState | null | undefined): boolean {
  if (!state) return false
  if (state.status !== 'interrupted' && state.status !== 'failed') return false
  const semStatus = state.stages?.semantics?.status
  return Boolean(
    state.source &&
      !state.generated &&
      (semStatus === 'passed' || semStatus === 'warning'),
  )
}

export function describeRunningStage(state: M5WorkflowState | null | undefined): string {
  if (!state) return '正在后台执行，页面将自动刷新进度…'
  if (state.cancel_requested) {
    const actor = state.cancel_requested.actor ? `（${state.cancel_requested.actor}）` : ''
    return `已登记取消意图${actor}，正在等待当前阶段安全停止…`
  }
  const stages = Object.values(state.stages ?? {})
  const activeStage = stages.find((st) => st?.status === 'running')
  const callCount = Array.isArray(state.calls) ? state.calls.length : 0
  const parts: string[] = []
  if (activeStage?.stage_name) {
    parts.push(`当前阶段：${activeStage.stage_name}`)
  } else {
    parts.push('正在后台执行任务流')
  }
  if (callCount > 0) {
    parts.push(`已发起 ${callCount} 次模型调用`)
  }
  return `${parts.join(' · ')}（页面将自动刷新进度）`
}

function normalizeNoticeMessages(raw: unknown): string[] {
  if (!Array.isArray(raw)) return []
  const messages: string[] = []
  for (const item of raw) {
    let text = ''
    if (typeof item === 'string') {
      text = item
    } else if (item && typeof item === 'object') {
      const record = item as Record<string, unknown>
      text = [record.code, record.evidence, record.message, record.detail]
        .filter((part): part is string => typeof part === 'string' && part.trim().length > 0)
        .join(' · ')
    }
    const clean = text.trim()
    if (clean) messages.push(clean)
  }
  return messages
}

export function collectStageNotices(state: M5WorkflowState): M5StageNotice[] {
  const notices: M5StageNotice[] = []
  const seen = new Set<string>()
  const stages = state.stages ?? {}
  for (const [stageId, stage] of Object.entries(stages)) {
    if (!stage) continue
    const status = stage.status || 'pending'
    const validation = stage.validation_result ?? {}
    const rawMessages = [
      ...normalizeNoticeMessages(stage.warnings),
      ...normalizeNoticeMessages(validation.warnings),
      ...normalizeNoticeMessages(stage.errors),
      ...normalizeNoticeMessages(validation.errors),
    ]
    if (stageId === 'semantics' && rawMessages.length === 0) {
      rawMessages.push(
        ...normalizeNoticeMessages(
          (state.semantic_review as Record<string, unknown> | undefined)?.warnings,
        ),
      )
    }
    if (stageId === 'review' && rawMessages.length === 0) {
      rawMessages.push(
        ...normalizeNoticeMessages(
          (state.review as Record<string, unknown> | undefined)?.warnings,
        ),
      )
    }
    const messages: string[] = []
    for (const message of rawMessages) {
      if (seen.has(message)) continue
      seen.add(message)
      messages.push(message)
    }
    if (messages.length === 0 && NON_PASS_STAGE_STATUSES.has(status)) {
      messages.push(`阶段状态为 ${STATUS_LABELS[status] ?? status}，请查看阶段质量详情。`)
      seen.add(messages[0])
    }
    if (messages.length === 0) continue
    notices.push({
      stage_id: stageId,
      stage_name: stage.stage_name || stageId,
      status,
      messages,
    })
  }

  const topLevel = normalizeNoticeMessages(state.warnings)
  const leftovers = topLevel.filter((message) => !seen.has(message))
  if (leftovers.length > 0) {
    for (const message of leftovers) seen.add(message)
    notices.push({
      stage_id: 'warnings',
      stage_name: '其他运行提醒',
      status: 'warning',
      messages: leftovers,
    })
  }
  if (notices.length === 0) {
    const diagnostics = normalizeNoticeMessages(
      (state.diagnostics as Record<string, unknown> | undefined)?.warnings,
    ).filter((message) => !seen.has(message))
    if (diagnostics.length > 0) {
      notices.push({
        stage_id: 'diagnostics',
        stage_name: '诊断提醒',
        status: 'warning',
        messages: diagnostics,
      })
    }
  }
  return notices
}

export function collectAttentionItems(state: M5WorkflowState): M5AttentionItem[] {
  if (
    state.status === 'running' ||
    state.status === 'interrupted' ||
    state.status === 'failed'
  ) {
    return []
  }
  const items: M5AttentionItem[] = []
  const baseKey = `${state.id}:${state.sequence}`
  const stageNotices = TERMINAL_ATTENTION_STATUSES.has(state.status)
    ? []
    : collectStageNotices(state)
  const warningCount = stageNotices.reduce(
    (total, notice) => total + notice.messages.length,
    0,
  )

  if (state.problem) {
    items.push({
      kind: 'problem',
      key: `${baseKey}:problem:${state.problem.stage_id ?? ''}`,
      title: `需要人工处理 · ${state.problem.stage_name}`,
    })
  }

  if (
    state.status === 'awaiting_repair_confirmation' ||
    state.status === 'awaiting_repair_input'
  ) {
    if (state.repair) {
      items.push({
        kind: 'repair',
        key: `${baseKey}:repair:${state.repair.id ?? 'current'}`,
        title:
          state.status === 'awaiting_repair_input'
            ? '模型需要补充信息'
            : '模型修复提案 · 待人工确认',
      })
    } else if (!state.problem) {
      items.push({
        kind: 'warning',
        key: `${baseKey}:repair-missing`,
        title: '等待模型修复 · 缺少修复数据',
        warning_count: 1,
        stage_notices: [
          {
            stage_id: 'repair',
            stage_name: '模型修复',
            status: 'warning',
            messages: ['当前状态需要处理模型修复，但快照中没有修复记录，请刷新快照或查看历史版本。'],
          },
        ],
      })
    }
  }

  if (state.status === 'waiting_confirmation') {
    items.push({
      kind: 'confirmation',
      key: `${baseKey}:confirmation`,
      title: '任务图待人工确认',
      warning_count: warningCount || undefined,
    })
  }

  if (state.status === 'awaiting_approval') {
    items.push({
      kind: 'approval',
      key: `${baseKey}:approval`,
      title: '发布审批待处理',
      warning_count: warningCount || undefined,
    })
  }

  if (!TERMINAL_ATTENTION_STATUSES.has(state.status)) {
    if (stageNotices.length > 0) {
      items.push({
        kind: 'warning',
        key: `${baseKey}:warning:${stageNotices.map((notice) => notice.stage_id).join('-')}:${warningCount}`,
        title: '运行提醒 · 非通过状态',
        warning_count: warningCount,
        stage_notices: stageNotices,
      })
    }
    if (!state.problem && state.status === 'blocked' && stageNotices.length === 0) {
      items.push({
        kind: 'warning',
        key: `${baseKey}:blocked`,
        title: '流程已阻塞 · 缺少阻塞详情',
        warning_count: 1,
        stage_notices: [
          {
            stage_id: 'workflow',
            stage_name: '任务流程',
            status: 'blocked',
            messages: ['流程状态为 blocked，但未返回具体阻塞详情，请刷新快照或查看版本与审批记录。'],
          },
        ],
      })
    }
  }

  return items
}
