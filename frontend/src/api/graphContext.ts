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
  demo_locked: boolean
  demo_case: Record<string, any> | null
  task_projects: Array<{
    id: string
    title: string
    demo: boolean
  }>
}

export async function getGraphContext(
  planId: string,
): Promise<GraphContextPayload> {
  return requestJson<GraphContextPayload>(
    `/api/plan/${encodeURIComponent(planId)}/graph-context`,
  )
}

export async function saveGraphPlan(
  planId: string,
  plan: Record<string, any>,
): Promise<{ plan: Record<string, any> }> {
  return requestJson<{ plan: Record<string, any> }>(
    `/api/plan/${encodeURIComponent(planId)}`,
    {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ plan }),
    },
  )
}
