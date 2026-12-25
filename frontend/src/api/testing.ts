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

export function getTestingSummary(): Promise<QualitySummary> {
  return requestJson<QualitySummary>('/api/testing/summary')
}
