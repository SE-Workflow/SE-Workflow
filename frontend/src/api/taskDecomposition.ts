import { requestJson } from './client'

export type TaskPlan = Record<string, any>

export interface TaskDecompositionDownloads {
  tasks_md: string
  orchestration_md: string
  json: string
}

export interface TaskDecompositionPayload {
  plan_id: string
  task_plan_id: string
  task_plan: TaskPlan | null
  is_demo: boolean
  demo_available: boolean
  design: Record<string, any> | null
  design_notice: string | null
  error: string
  origin: string
  demo_locked: boolean
  downloads: TaskDecompositionDownloads | null
  import_url: string
  demo_plan_url: string
}

export async function getTaskDecomposition(
  planId: string,
): Promise<TaskDecompositionPayload> {
  return requestJson<TaskDecompositionPayload>(
    `/api/plan/${encodeURIComponent(planId)}/task-decomposition`,
  )
}
