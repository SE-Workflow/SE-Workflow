import { requestJson } from './client'

export interface ReportTask {
  id: string
  name?: string
  description?: string
  module?: string
  priority?: string
  effort?: number | null
  acceptance?: string
  suggested_agent?: string
  required_skills?: string[]
  resources?: Record<string, number>
  release_time?: number | null
  deadline?: number | null
  optimistic?: number | null
  pessimistic?: number | null
  cost?: number | null
  wbs_code?: string
}

export interface ReportAgent {
  id: string
  name?: string
  role?: string
  color?: string
  icon?: string
  capacity?: number
  efficiency?: number
  enabled?: boolean
  resource_capacity?: Record<string, number>
  cost_weight?: number
  available_from?: number
}

export interface ReportScore {
  total_score?: number
  reasons?: string[]
}

export interface ReportAssignment {
  task_id: string
  agent_id: string
  start: number
  finish: number
  duration?: number
  data_ready?: number
  wait_reason?: string
  wait_kind?: string
  overridden?: boolean
  override_reason?: string
  score?: ReportScore
}

export interface ReportEdge {
  from: string
  to: string
  kind?: string
  label?: string
  critical?: boolean
  essential?: boolean
}

export interface ReportStage {
  level?: number
  name?: string
  nodes?: string[]
  parallel?: boolean
  effort?: number
  start?: number | null
  finish?: number | null
  peak?: number
  waiting?: number
}

export interface ReportTimelineEntry {
  task_id: string
  start: number
  finish: number
  data_ready?: number
  wait_kind?: string
  wait_reason?: string
  resources?: Record<string, number>
}

export interface ReportFloat {
  es?: number
  ef?: number
  ls?: number
  lf?: number
  tf?: number
  ff?: number
  is_critical?: boolean
  actual_start?: number | null
  actual_finish?: number | null
  start_delta?: number | null
  finish_delta?: number | null
  schedule_free_float?: number | null
  deadline?: number | null
  deadline_slack?: number | null
  is_late?: boolean
  wait_kind?: string
  wait_reason?: string
  schedule_critical?: boolean
}

export interface ReportParallelism {
  avg_parallelism?: number
  avg_concurrency?: number
  peak_concurrency?: number
  critical_tasks?: number
  critical_links?: number
  parallel_time_ratio?: number
}

export interface ReportUtilization {
  mean?: number
  mean_all?: number
  mean_engaged?: number
  agents_total?: number
  agents_engaged?: number
  agents_idle?: number
}

export interface ReportLoadBalance {
  cv?: number
  cv_all?: number
  gini?: number
}

export interface ReportAgentStat {
  tasks?: number
  effort?: number
  busy_time?: number
  allocated_time?: number
  utilization?: number
  slot_utilization?: number
  capacity?: number
}

export interface ReportMetrics {
  makespan?: number
  total_effort?: number
  health_score?: number
  critical_path_length?: number
  parallelism?: ReportParallelism
  utilization?: ReportUtilization
  load_balance?: ReportLoadBalance
  agent_stats?: Record<string, ReportAgentStat>
  deadlines?: Record<string, unknown>
  capacity_utilization?: Record<string, unknown>
  cost?: Record<string, unknown>
}

export interface ReportMeta {
  mode?: string
  requested_mode?: string
  llm_attempts?: number
  duration_ms?: number
  summary?: string
}

export interface ReportNode {
  id?: string
  level?: number
}

export interface ReportPlan {
  requirement?: string
  policy?: string
  schema_version?: string
  critical_path?: string[]
  critical_links?: string[]
  edges?: ReportEdge[]
  assignments?: ReportAssignment[]
  stages?: ReportStage[]
  timeline?: Record<string, ReportTimelineEntry[]>
  float_analysis?: Record<string, ReportFloat>
  metrics?: ReportMetrics
  meta?: ReportMeta
  warnings?: string[]
  nodes?: ReportNode[]
  stats?: {
    cpm_makespan?: number | null
  }
}

export interface OrchestrationReportData {
  plan: ReportPlan
  tasks: Record<string, ReportTask>
  agents: Record<string, ReportAgent>
  extras?: Record<string, unknown>
}

export async function getOrchestrationReport(
  planId: string,
): Promise<OrchestrationReportData> {
  return requestJson<OrchestrationReportData>(
    `/api/plan/${encodeURIComponent(planId)}/orchestration-report`,
  )
}
