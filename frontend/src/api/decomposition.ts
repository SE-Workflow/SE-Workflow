import { requestJson } from './client'

export interface DecompositionDesignModule {
  design_id: string
  name: string
  requirement_ids: string[]
}

export interface DecompositionHandoff {
  design_artifact_id: string
  design_version: number | string
  requirements_artifact_id: string
  requirements_version: number | string
  run_mode: string
  design_modules: DecompositionDesignModule[]
}

export interface DecompositionContext {
  run_id: string
  version: string
  spec_version: number | string
  product_name: string
  source: string
  design_version: string
  handoff: DecompositionHandoff | null
  request_id: string
  manual_url: string
  source_url: string
  workflow_url: string
}

export async function getDecompositionContext(
  runId: string,
  version: string,
  designVersion?: string,
): Promise<DecompositionContext> {
  const params = new URLSearchParams({ run: runId, version })
  if (designVersion) params.set('design', designVersion)
  return requestJson<DecompositionContext>(
    `/api/planner/decomposition/context?${params.toString()}`,
  )
}
