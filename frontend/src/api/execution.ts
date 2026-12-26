import { requestJson } from './client'

export interface ExecutionBlock {
  error: string
  hint?: string
}

export interface ExecutionContext {
  plan_id: string
  execution_backend: string
  execution_block: ExecutionBlock | null
  execution_gate: string | null
  http_gate: string | null
  demo_locked: boolean
  can_approve: boolean
  approval?: unknown
  resumable_run_id?: string | null
}

export interface ExecutionCheck {
  item?: string
  passed?: boolean
  error?: string
  evidence?: string
}

export interface ExecutionHistoryEntry {
  attempt?: number
  passed?: boolean
  agent_summary?: string
  error?: string
  verification?: {
    summary?: string
  }
}

export interface ExecutionResult {
  summary?: string
  output?: string
  verified?: boolean
  artifacts?: string[]
  checks?: ExecutionCheck[]
  error?: string
  mode?: string
  agent?: string
  needs_human?: boolean
}

export interface ExecutionTask {
  id?: string
  name?: string
  status?: string
  agent?: string
  agent_name?: string
  attempts?: number
  retries?: number
  adjustments?: number
  result?: ExecutionResult | null
  history?: ExecutionHistoryEntry[]
  description?: string
  acceptance?: string
  priority?: string
}

export interface ExecutionEvent {
  at?: string
  role?: string
  tool?: string
  args?: {
    path?: string
    chars?: number
    [key: string]: unknown
  }
  result?: unknown
  detail?: string
  ok?: boolean
  task_id?: string
  kind?: string
  title?: string
}

export interface HumanOption {
  id: string
  label: string
  description?: string
}

export interface HumanFailedTool {
  tool?: string
  turn?: number
  exit_code?: number | null
  timed_out?: boolean
  command?: string
  path?: string
  output_preview?: string
}

export interface HumanFailedCheck {
  acceptance_id?: string
  item?: string
  error?: string
  failed_tool?: HumanFailedTool | null
}

export interface ExecutionHuman {
  task_id?: string
  task_name?: string
  headline?: string
  category?: string
  raw_passed?: boolean
  problem?: string
  detail?: string
  failed_checks?: HumanFailedCheck[]
  blocked_downstream?: string[]
  attempts?: number
  options?: HumanOption[]
}

export interface ExecutionDelivery {
  passed?: boolean
  summary?: string
  checks?: ExecutionCheck[]
}

export interface ExecutionDeliverable {
  status?: string
  path?: string
  error?: string
}

export interface ExecutionState {
  plan_id?: string
  run_id?: string
  status: string
  execution_mode?: string
  execution_backend?: string
  executor_endpoint?: string
  tasks?: Record<string, ExecutionTask>
  events?: ExecutionEvent[]
  order?: string[]
  summary?: {
    total?: number
    completed?: number
    failed?: number
    blocked?: number
    unverified?: number
  }
  acceptance_gaps?: unknown[]
  workspace?: string
  current_task?: string | null
  phase?: string
  human?: ExecutionHuman | null
  deliverable?: ExecutionDeliverable | null
  delivery?: ExecutionDelivery | null
  usage?: {
    total_tokens?: number
  }
  model?: string
  started_at?: string
  finished_at?: string
  requirement?: string
}

export interface ExecutionHumanDecisionResult {
  plan_id?: string
  run_id?: string
  status?: string
  [key: string]: unknown
}

export interface ExecutionWorkspaceFile {
  path: string
  size?: number
}

export interface ExecutionWorkspace {
  plan_id?: string
  run_id?: string
  workspace?: string
  execution_mode?: string
  files?: ExecutionWorkspaceFile[]
}

export async function getExecutionContext(
  planId: string,
): Promise<ExecutionContext> {
  return requestJson<ExecutionContext>(
    `/api/plan/${encodeURIComponent(planId)}/execution-context`,
  )
}

export async function approveExecutionPlan(
  planId: string,
  reviewer: string,
  scope: string,
): Promise<unknown> {
  return requestJson(
    `/api/plan/${encodeURIComponent(planId)}/approval`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ reviewer, scope }),
    },
  )
}

export async function getExecutionWorkspace(
  planId: string,
): Promise<ExecutionWorkspace> {
  return requestJson<ExecutionWorkspace>(
    `/api/plan/${encodeURIComponent(planId)}/execution/workspace`,
  )
}

export async function getExecution(
  planId: string,
): Promise<ExecutionState> {
  return requestJson<ExecutionState>(
    `/api/plan/${encodeURIComponent(planId)}/execution`,
  )
}

export async function startExecution(
  planId: string,
  injectConflict = false,
): Promise<ExecutionState> {
  return requestJson<ExecutionState>(
    `/api/plan/${encodeURIComponent(planId)}/execution/start`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ inject_conflict: injectConflict }),
    },
  )
}

export async function stepExecution(
  planId: string,
): Promise<ExecutionState> {
  return requestJson<ExecutionState>(
    `/api/plan/${encodeURIComponent(planId)}/execution/step`,
    { method: 'POST' },
  )
}

export async function stopExecution(
  planId: string,
): Promise<ExecutionState> {
  return requestJson<ExecutionState>(
    `/api/plan/${encodeURIComponent(planId)}/execution/stop`,
    { method: 'POST' },
  )
}

export async function decideExecutionHuman(
  planId: string,
  option: string,
  note = '',
): Promise<ExecutionState> {
  return requestJson<ExecutionState>(
    `/api/plan/${encodeURIComponent(planId)}/execution/decision`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ option, note }),
    },
  )
}

export async function resumeExecutionRun(
  runId: string,
): Promise<ExecutionState> {
  return requestJson<ExecutionState>(
    `/api/execution/runs/${encodeURIComponent(runId)}/resume`,
    { method: 'POST' },
  )
}
