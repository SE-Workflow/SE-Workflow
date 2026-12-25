import { apiFetch } from './client'

export const M5_WORKFLOW_ID_RE = /^p[0-9a-f]{32}$/

export function isM5WorkflowId(planId: string): boolean {
  return M5_WORKFLOW_ID_RE.test(planId)
}

export interface M5SourceRef {
  source_file: string
  section?: string
  heading_path?: string[]
  line: number
  quote: string
  source_type?: string
}

export interface M5Module {
  module_id: string
  name: string
  objective?: string
}

export interface M5WorkPackage {
  module_id: string
  work_package_id: string
  name: string
}

export interface M5Task {
  task_id: string
  task_name: string
  task_description: string
  module_id: string
  work_package_id: string
  parent_task_id?: string | null
  task_type?: string
  task_phase?: string
  priority: string
  task_inputs: string[]
  task_outputs: string[]
  deliverables: string[]
  acceptance_criteria: string[]
  verification_method: string
  risks?: string[]
  assumptions?: string[]
  estimated_effort_person_days: number
  optimistic_effort?: number
  most_likely_effort?: number
  pessimistic_effort?: number
  estimate_confidence?: number
  estimate_basis?: string
  owner_role: string
  required_skills?: string[]
  suggested_agent: string
  resource_requirements?: string[]
  role_assignment_reason?: string
  requirement_ids: string[]
  design_ids: string[]
  acceptance_ids: string[]
  source_refs: M5SourceRef[]
  steps?: string[]
}

export interface M5Dependency {
  source_task_id: string
  target_task_id: string
  dependency_type: string
  dependency_reason: string
  predecessor_deliverable?: string
  successor_input?: string
  handoff_mapping?: string
  source_refs?: M5SourceRef[]
}

export interface M5Graph {
  modules: M5Module[]
  work_packages: M5WorkPackage[]
  tasks: M5Task[]
  dependencies: M5Dependency[]
}

export interface M5StageFlowStage {
  stage_key: string
  order: number
  label: string
  status: string
  summary: string
  summary_note: string
  depends_on: string[]
  task_ids: string[]
  task_count: number
  total_effort_person_days: number
  is_critical?: boolean
}

export interface M5StageFlowNode {
  node_type: string
  task_id?: string
  stage_key: string
  mapping_reason?: string
}

export interface M5StageFlow {
  schema_version: string
  stages: M5StageFlowStage[]
  nodes: M5StageFlowNode[]
  coverage_summary: {
    total_stages: number
    covered_stages: number
    mapped_tasks: number
    total_effort_person_days: number
  }
  warnings?: string[]
  cross_stage_back_edges?: unknown[]
}

export interface M5ReviewItem {
  item_id: string
  severity?: string
  type?: string
  nodes?: string[]
  message: string
  fix_suggestion?: string
  verification_status?: string
  verification_reason?: string
}

export interface M5Adjudication {
  actor: string
  at: string
  reason: string
  revision?: number
  decisions: Array<{
    item_id: string
    disposition: string
    rationale: string
  }>
}

export interface M5Review {
  passed?: boolean
  summary?: string
  review_mode?: string
  blockers?: string[]
  warnings?: string[]
  items?: M5ReviewItem[]
  filtered_items?: M5ReviewItem[]
  adjudication?: M5Adjudication
}

export interface M5DiagnosticIssue {
  severity: string
  code: string
  nodes: string[]
  evidence: string
}

export interface M5Diagnostics {
  passed: boolean
  metrics: {
    task_count: number
    edge_count: number
    micro_task_count: number
    micro_task_ratio: number
    micro_task_chain_count: number
    redundant_transitive_edge_count: number
    high_fan_in_count: number
    qa_effort_person_days?: number
    qa_effort_ratio?: number
    independent_qa_effort_person_days?: number
    independent_qa_effort_ratio?: number
    dev_tasks_with_test_deliverable_ratio?: number | null
    acceptance_scenario_coverage?: number | null
    has_integration_testing?: boolean
    has_regression_testing?: boolean
  }
  blockers: M5DiagnosticIssue[]
  warnings: M5DiagnosticIssue[]
}

export interface M5ScheduleAssignment {
  task_id: string
  agent_id: string
  owner_role?: string
  delegated?: boolean
  slot?: number
  start: number
  finish: number
  start_date?: string
  finish_date?: string
  wait?: number
  wait_for?: string
  wait_reason?: string
}

export interface M5BottleneckSim {
  agent_id?: string
  current_capacity?: number
  simulated_capacity?: number
  adjustments?: Array<{
    agent_id: string
    current_capacity: number
    simulated_capacity: number
  }>
  current_makespan: number
  simulated_makespan: number
  saved_workdays: number
  extra_saved_vs_best_single?: number | null
  assumption: string
}

export interface M5Plan {
  schedule: {
    order: string[]
    parallel: string[][]
    phases: Record<string, string[]>
    assignments: M5ScheduleAssignment[]
    makespan: number
    total_person_days: number
    critical_length: number
    completion_date?: string
    calendar_days?: number
    scheduler_strategy?: string
    calendar?: Record<string, unknown>
  }
  critical_path: string[]
  resource_plan: {
    agents: Record<
      string,
      {
        id: string
        name: string
        role: string
        capacity: number
        efficiency: number
      }
    >
    bottlenecks: string[]
    conflicts: string[]
    utilization: Record<string, number>
    bottleneck_simulations?: M5BottleneckSim[]
    combined_bottleneck_simulations?: M5BottleneckSim[]
  }
  documents?: {
    tasks_md?: string
    orchestration_md?: string
    hashes?: Record<string, string>
  }
  lifecycle: {
    state: string
    frozen: boolean
    history?: unknown[]
  }
  stage_flow?: M5StageFlow
  diagnostics?: M5Diagnostics
  validation_result?: {
    passed?: boolean
    requirement_coverage?: number
    issues?: unknown[]
  }
}

export interface M5GranularityFinding {
  task_id: string
  oversized?: boolean
  eligible?: boolean
  message: string
}

export interface M5GranularityReport {
  level?: string
  limits?: {
    label: string
    minimum: number
    maximum: number
    requirements: number
  }
  granularity_mode?: string
  automatic?: boolean
  configured_auto_refine?: boolean
  execution_status?: string
  skip_reason?: string
  total_tasks?: number
  oversized_count?: number
  eligible_count?: number
  findings?: M5GranularityFinding[]
  repairs?: string[]
  requests?: Array<{
    round: number
    targets?: string[]
    retry?: boolean
    request_id: string
  }>
  rounds?: Array<{
    changes?: Array<{
      original_task_id: string
      child_ids?: string[]
      before_days?: number
      after_days?: number
      reason: string
      repairs?: string[]
      inherited?: Array<{ task_id: string; field: string; item: string }>
    }>
  }>
}

export interface M5StageRecord {
  stage_id: string
  stage_name: string
  status: string
  started_at?: string | null
  completed_at?: string | null
  warnings?: string[]
  errors?: string[]
  validation_result?: Record<string, unknown>
}

export interface M5Problem {
  stage_id: string
  stage_name: string
  type: string
  detail: string
  cause: string
  affected: string[]
  impact: string
  suggestion: string
  rollback_stage: string
  validation_result?: unknown
}

export interface M5HistoryEntry {
  sequence: number
  revision: number
  action?: string
  actor?: string
  at?: string
  reason?: string
  feedback?: string
  version?: number
  source_version?: string
  created_at?: string
  status?: string
  repair?: {
    id?: string
    status?: string
    stage_id?: string
    target?: string
    summary?: string
    decision?: { actor?: string; reason?: string; at?: string; revision?: number }
    error?: string
  }
  auto_revisions?: Array<{
    status: string
    reasons: string[]
    error?: string
    request_id?: string
    before?: string
    after?: string
    fingerprints?: string[]
    revalidation?: Record<string, boolean>
  }>
}

export interface M5Repair {
  id: string
  status: 'generating' | 'proposal' | 'needs_human' | string
  stage_id: string
  stage_name: string
  target: 'sdd' | 'graph' | string
  problem?: M5Problem
  summary?: string
  content?: string | M5Graph | null
  questions?: string[]
  attempts?: number
  answers?: Array<{
    questions: string[]
    answers: string[]
    actor: string
    at: string
  }>
  rejections?: Array<{ feedback: string; actor: string; at: string }>
  error?: string | null
  created_at?: string
  updated_at?: string
}

export interface M5WorkflowState {
  id: string
  sequence: number
  revision: number
  status: string
  origin?: string
  generated?: boolean
  graph?: M5Graph | null
  graph_hash?: string
  input?: Record<string, unknown>
  repair?: M5Repair | null
  source?: {
    project_name?: string
    source_version?: string
    goal?: string
    scope?: string
    sha256?: string
    files?: Record<string, string>
    requirements?: Record<
      string,
      {
        name?: string
        statement?: string
        acceptance?: Record<string, string>
      }
    >
    designs?: unknown
    design_links?: unknown
    metadata?: Record<string, unknown>
    options?: Record<string, unknown>
    tree?: unknown
  } | null
  agents?: Record<
    string,
    { id: string; name: string; role: string; capacity?: number; efficiency?: number }
  >
  plan?: M5Plan | null
  stage_flow?: M5StageFlow | null
  diagnostics?: M5Diagnostics | null
  review?: M5Review | null
  semantic_review?: M5Review | null
  granularity_report?: M5GranularityReport | null
  stages: Record<string, M5StageRecord>
  history: M5HistoryEntry[]
  calls: Array<{
    purpose: string
    model: string
    status: string
    latency_ms: number
    provider_request_id?: string
    request_id?: string
  }>
  attempts?: Array<Record<string, unknown>>
  warnings?: string[]
  problem?: M5Problem | null
  cancel_requested?: {
    actor?: string
    reason?: string
    at?: string
  } | null
  interrupted?: {
    at?: string
    reason?: string
    stage_id?: string | null
    stage_name?: string | null
  } | null
}

export interface M5Contract {
  stages: Record<string, string>
  order: string[]
  actions: Record<string, string>
  local_actions?: string[]
  async_supported?: boolean
  granularities: Record<
    string,
    { label: string; minimum: number; maximum: number; requirements: number }
  >
  granularity_modes: Record<string, string>
  max_refinement_rounds: number
  max_refinement_requests: number
  routes: Record<
    string,
    { id?: string; model?: string; temperature?: number; max_tokens?: number } | null
  >
}

export interface M5ExecutionSession {
  run_id: string
  plan_id: string
  sequence: number
  revision: number
  status: string
  execution_mode: string
  current_task: string | null
  order: string[]
  tick: number
  workspace?: string
  started_at?: string
  finished_at?: string
  human?: {
    task_id?: string
    title?: string
    problem?: string
    detail?: string
    options?: string[]
  } | null
  summary: {
    total: number
    completed: number
    skipped: number
    blocked: number
    failed: number
    cancelled: number
    pending: number
    running: number
    waiting_human: number
    unverified: number
  }
  tasks: Record<
    string,
    {
      id: string
      name: string
      agent: string
      agent_name?: string
      status: string
      attempts?: number
      started_at?: string
      finished_at?: string
      result?: {
        summary?: string
        output?: string
        artifacts?: string[]
        checks?: Array<{
          acceptance_id?: string
          item: string
          passed: boolean
          error?: string
          evidence?: string
          tool_evidence?: Array<Record<string, unknown>>
        }>
        error?: string | null
        verified?: boolean
        mode?: string
      } | null
    }
  >
  events: Array<{ at?: string; title?: string; detail?: string }>
}

export interface M5ExecutionPayload {
  sequence: number
  session: M5ExecutionSession | null
  history: Array<{ run_id: string; sequence: number; status: string }>
  http_ready: boolean
  agent_ready?: boolean
  agent_model?: string
}

const WORKFLOW_BASE = '/api/v1/task-plans/workflows'

export const LOCAL_M5_ACTIONS = new Set([
  'confirm',
  'approve',
  'adjudicate',
  'cancel',
  'repair_cancel',
])

export const RELEASE_GATE_BLOCKER_CODES = new Set([
  'MISSING_RELEASE_GATE',
  'MISSING_QA_CLOSURE',
  'INCOMPLETE_RELEASE_COVERAGE',
  'PREMATURE_RELEASE',
])

const RELEASE_SCOPE_RE =
  /最终发布|打包发布|发布门禁|上线门禁|正式上线|生产部署|部署到生产|生产发布|生产站点|发布检查|发布回滚|final release|deploy to production/i
const RELEASE_NEGATION_RE =
  /不含|不包括|不包含|不涉及|无需|不要求|不在.{0,6}范围|不需要|不做|不负责|不支持|不发布|不部署|不提供|不执行|不进行|不纳入|不适用|仅作示例|\b(?:no|not|exclude)\b/i

export function detectsReleaseScope(text: string): boolean {
  if (!text) return false
  for (const clause of text.split(/[。；;\n]/)) {
    if (RELEASE_SCOPE_RE.test(clause) && !RELEASE_NEGATION_RE.test(clause)) {
      return true
    }
  }
  return false
}

export interface M5QueueOptions {
  maxQueueRetries?: number
  queueRetryDelayMs?: number
  onQueueWait?: (attempt: number, maxAttempts: number) => void
}

const DEFAULT_QUEUE_RETRIES = 6
const DEFAULT_QUEUE_DELAY_MS = 5000

function delayMs(ms: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, ms))
}

function isServiceBusy409(
  status: number,
  parsed: Record<string, unknown>,
  data: Record<string, unknown>,
): boolean {
  if (status !== 409) return false
  if (parsed.code === 'service_busy' || data?.code === 'service_busy') {
    return true
  }
  const err =
    (typeof parsed.error === 'string' && parsed.error) ||
    (typeof data?.error === 'string' && data.error) ||
    ''
  return err.includes('生成服务忙')
}

async function m5Request<T>(
  url: string,
  body?: Record<string, unknown>,
  queueOptions?: M5QueueOptions,
): Promise<T> {
  const maxRetries =
    body && queueOptions?.maxQueueRetries !== undefined
      ? queueOptions.maxQueueRetries
      : body
        ? DEFAULT_QUEUE_RETRIES
        : 0
  const retryDelay = queueOptions?.queueRetryDelayMs ?? DEFAULT_QUEUE_DELAY_MS

  for (let attempt = 0; ; attempt += 1) {
    const init: RequestInit = body
      ? {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
          body: JSON.stringify(body),
        }
      : { cache: 'no-store', headers: { Accept: 'application/json' } }

    const res = await apiFetch(url, init)
    const text = await res.text()
    let parsed: Record<string, unknown> = {}
    if (text) {
      try {
        parsed = JSON.parse(text) as Record<string, unknown>
      } catch {
        if (!res.ok) throw new Error(`请求失败（${res.status}）`)
      }
    }
    const data = (parsed.data ?? parsed) as Record<string, unknown>
    if (
      !res.ok &&
      attempt < maxRetries &&
      isServiceBusy409(res.status, parsed, data)
    ) {
      queueOptions?.onQueueWait?.(attempt + 1, maxRetries)
      await delayMs(retryDelay)
      continue
    }
    if (!res.ok && !(data && typeof data === 'object' && 'problem' in data && data.problem)) {
      const err =
        (typeof parsed.error === 'string' && parsed.error) ||
        (typeof data?.error === 'string' && data.error) ||
        `请求失败（${res.status}）`
      throw new Error(err)
    }
    return data as unknown as T
  }
}

export async function getM5Contract(): Promise<M5Contract> {
  return m5Request<M5Contract>(`${WORKFLOW_BASE}/contract`)
}

export async function getM5Workflow(
  id: string,
  sequence?: number,
): Promise<M5WorkflowState> {
  const qs = sequence ? `?sequence=${sequence}` : ''
  return m5Request<M5WorkflowState>(`${WORKFLOW_BASE}/${encodeURIComponent(id)}${qs}`)
}

export async function createM5Workflow(
  input: Record<string, unknown>,
  options?: { async?: boolean; generate?: boolean } & M5QueueOptions,
): Promise<M5WorkflowState> {
  const params = new URLSearchParams()
  if (options?.async) params.set('async', '1')
  if (options?.generate) params.set('generate', '1')
  const qs = params.toString()
  return m5Request<M5WorkflowState>(
    qs ? `${WORKFLOW_BASE}?${qs}` : WORKFLOW_BASE,
    input,
    options,
  )
}

export async function runM5Action(
  id: string,
  payload: Record<string, unknown>,
  options?: { async?: boolean } & M5QueueOptions,
): Promise<M5WorkflowState> {
  const qs = options?.async ? '?async=1' : ''
  return m5Request<M5WorkflowState>(
    `${WORKFLOW_BASE}/${encodeURIComponent(id)}${qs}`,
    payload,
    options,
  )
}

export async function getM5Execution(
  id: string,
  runId?: string,
): Promise<M5ExecutionPayload> {
  const qs = runId ? `?run_id=${encodeURIComponent(runId)}` : ''
  return m5Request<M5ExecutionPayload>(
    `${WORKFLOW_BASE}/${encodeURIComponent(id)}/execution${qs}`,
  )
}

export async function runM5ExecutionAction(
  id: string,
  payload: Record<string, unknown>,
): Promise<M5ExecutionPayload> {
  return m5Request<M5ExecutionPayload>(
    `${WORKFLOW_BASE}/${encodeURIComponent(id)}/execution`,
    payload,
  )
}

export async function downloadM5Artifact(
  id: string,
  sequence: number,
  kind: 'bundle' | 'json' | 'tasks' | 'orchestration',
): Promise<void> {
  const basePath =
    kind === 'bundle'
      ? `${WORKFLOW_BASE}/${encodeURIComponent(id)}/bundle`
      : `/api/v1/task-plans/${encodeURIComponent(id)}/documents/${
          kind === 'json' ? 'json' : `md?doc=${kind}`
        }`
  const sep = basePath.includes('?') ? '&' : '?'
  const res = await apiFetch(`${basePath}${sep}sequence=${sequence}`)
  if (!res.ok) {
    throw new Error('当前版本下载失败，请刷新检查状态')
  }
  const blob = await res.blob()
  const filename =
    kind === 'bundle'
      ? 'task-plan.zip'
      : kind === 'json'
        ? 'TaskPlan.json'
        : `${kind}.md`
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 10_000)
}
