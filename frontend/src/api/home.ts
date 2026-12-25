import { requestJson } from './client'

export interface DemoCase {
  id: string
  title: string
  summary: string
  steps: string[]
  deliverable_label: string
}

export interface RequirementRun {
  at: string
  busy: boolean
  idea: string
  mode: string
  revision: number
  run_id: string
  stage: string
}

export async function getDemoCases(): Promise<DemoCase[]> {
  const payload = await requestJson<{ cases: DemoCase[] }>('/api/demo-cases')
  return payload.cases ?? []
}

export async function getRequirementRuns(): Promise<RequirementRun[]> {
  const payload = await requestJson<{ runs: RequirementRun[] }>(
    '/api/requirements/runs',
  )
  return payload.runs ?? []
}
