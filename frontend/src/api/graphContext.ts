import { requestJson } from './client'

export interface GraphAgentMeta {
  id: string
  name: string
  color: string
  icon: string
  role?: string
  [key: string]: unknown
}

export interface GraphContextPayload {
  plan_id: string
  plan: Record<string, any>
  view: Record<string, any>
  agents_catalog: GraphAgentMeta[]
  read_only: boolean
}

export async function getGraphContext(
  planId: string,
): Promise<GraphContextPayload> {
  return requestJson<GraphContextPayload>(
    `/api/plan/${encodeURIComponent(planId)}/graph-context`,
  )
}
