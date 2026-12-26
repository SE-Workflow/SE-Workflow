import { requestJson } from './client'

export interface QualitySuite {
  name: string
  label: string
  collected: number
  passed: number
}

export interface QualitySummary {
  available: boolean
  error?: string
  schema_version?: number
  generated_at?: string
  suites?: QualitySuite[]
  total_collected?: number
  total_passed?: number
  skipped?: number
  failed?: boolean
}

export interface TestingRunStatus {
  running: boolean
  started_at?: string | null
  finished_at?: string | null
  exit_code?: number | null
  log_tail?: string
  command?: string
}

export function getTestingSummary(): Promise<QualitySummary> {
  return requestJson<QualitySummary>('/api/testing/summary')
}

export function getTestingRunStatus(): Promise<TestingRunStatus> {
  return requestJson<TestingRunStatus>('/api/testing/status')
}

export function startTestingRun(): Promise<TestingRunStatus> {
  return requestJson<TestingRunStatus>('/api/testing/run', { method: 'POST' })
}
