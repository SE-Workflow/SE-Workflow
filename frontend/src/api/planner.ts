import { requestJson } from './client'

export interface PlannerForm {
  spec_text: string
  project_name: string
  source_name: string
  input_mode: string
  granularity: string
  acceptance_contract: string
  verification_plan: string
  scope_map: string
}

export interface PlannerOption {
  value: string
  label: string
}

export interface ApprovedDesignOption {
  value: string
  name: string
  version: number
  count: number
  design?: number | null
}

export interface RecentPlan {
  plan_id: string
  title: string
  demo: boolean
  kind?: 'm5_v2' | 'studio'
  status?: string
}

export interface PlannerContext {
  form: PlannerForm
  granularities: PlannerOption[]
  input_modes: PlannerOption[]
  max_chars: number
  plans: RecentPlan[]
  approved_designs?: ApprovedDesignOption[]
  m5_model?: string
}

export interface PlannerGenerationResult {
  plan_id: string
  redirect: string
}

export async function getPlannerContext(): Promise<PlannerContext> {
  return requestJson<PlannerContext>('/api/planner/context')
}

export async function generatePlannerPlan(
  payload: FormData,
): Promise<PlannerGenerationResult> {
  return requestJson<PlannerGenerationResult>('/api/planner/generate', {
    method: 'POST',
    body: payload,
  })
}
