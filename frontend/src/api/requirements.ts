import { requestJson } from './client'

export type JsonRecord = Record<string, any>
export type AnalysisProfile = 'quick' | 'standard' | 'rigorous'

export interface RequirementInput {
  input_id: string
  source: 'document' | 'directory' | 'zip' | 'data'
  name: string
  sha256: string
  size: number
  count: number
  characters: number
  baseline?: string[]
}

export function uploadRequirementInput(kind: 'documents' | 'projects', body: FormData) {
  return requestJson<RequirementInput>(`/api/requirements/${kind}`, { method: 'POST', body })
}

export interface RequirementRun {
  run_id: string
  idea: string
  mode: string
  stage: string
  at: string
  busy: boolean
}

export interface RequirementStage {
  kind: string
  status: string
  version?: number | null
  active: boolean
  artifact_status?: string | null
  rework?: boolean
  error?: string | null
}

export interface RequirementGate {
  artifact_id: string
  kind: string
  revision: number
  version: number
  validation_result?: unknown[]
}

export interface RequirementHandoff {
  kind?: string
  version?: number
  design_version?: number
  url?: string
  help?: string
  label?: string
  plan_id?: string
}

export interface RetryBudget {
  stage: string
  used: number
  limit: number
  configured_limit?: number | null
}

export interface RequirementsSnapshot {
  state: JsonRecord
  actions: string[]
  busy: boolean
  metrics: JsonRecord
  handoff: RequirementHandoff | null
  change_requests: JsonRecord[]
  profile?: string
  stages: RequirementStage[]
  gate: RequirementGate | null
  can_resume: boolean
  retry_budget: RetryBudget | null
  demo?: boolean
  demo_case?: JsonRecord
}

export interface RequirementArtifactDocument {
  artifact: JsonRecord
  content: string
  structured_data: JsonRecord
  editable: JsonRecord | null
  mode: string
}

export async function getRequirementExample(): Promise<string> {
  const payload = await requestJson<{ text: string }>(
    '/api/requirements/example',
  )
  return payload.text ?? ''
}

export async function getRequirementRuns(): Promise<RequirementRun[]> {
  const payload = await requestJson<{ runs: RequirementRun[] }>(
    '/api/requirements/runs',
  )
  return payload.runs ?? []
}

export async function createRequirementRun(payload: {
  idea: string
  mode: string
  profile?: AnalysisProfile | null
  project_kind?: 'new' | 'existing'
  project_id?: string
  document_ids?: string[]
  request_id?: string
}): Promise<{ run_id: string }> {
  return requestJson<{ run_id: string }>('/api/requirements/runs', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
}

export async function getRequirementSnapshot(
  runId: string,
): Promise<RequirementsSnapshot> {
  return requestJson<RequirementsSnapshot>(
    `/api/requirements/runs/${encodeURIComponent(runId)}`,
  )
}

export async function respondRequirementRun(
  runId: string,
  payload: JsonRecord,
): Promise<RequirementsSnapshot> {
  return requestJson<RequirementsSnapshot>(
    `/api/requirements/runs/${encodeURIComponent(runId)}/respond`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    },
  )
}

export async function resumeRequirementRun(
  runId: string,
  payload: JsonRecord,
): Promise<void> {
  await requestJson(
    `/api/requirements/runs/${encodeURIComponent(runId)}/resume`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    },
  )
}

export async function getRequirementEvents(runId: string): Promise<JsonRecord[]> {
  const payload = await requestJson<{ events: JsonRecord[] }>(
    `/api/requirements/runs/${encodeURIComponent(runId)}/events`,
  )
  return payload.events ?? []
}

export async function getRequirementArtifact(
  runId: string,
  kind: string,
  version: number,
): Promise<RequirementArtifactDocument> {
  return requestJson<RequirementArtifactDocument>(
    `/api/requirements/runs/${encodeURIComponent(runId)}/artifacts/${encodeURIComponent(kind)}/${version}`,
  )
}
