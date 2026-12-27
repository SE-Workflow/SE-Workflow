import { requestJson } from './client'

export interface RequirementRun {
  at: string
  busy: boolean
  idea: string
  mode: string
  revision: number
  run_id: string
  stage: string
}

export async function getRequirementRuns(): Promise<RequirementRun[]> {
  const payload = await requestJson<{ runs: RequirementRun[] }>(
    '/api/requirements/runs',
  )
  return payload.runs ?? []
}
