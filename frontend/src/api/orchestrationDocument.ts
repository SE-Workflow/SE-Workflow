import { requestJson } from './client'

export interface AgentDocument {
  markdown: string
  generated_at?: string
  updated_at?: string
  edited?: boolean
  stale?: boolean
}

export interface SourceDesignLink {
  label: string
  url: string
}

export interface OrchestrationDocumentPayload {
  document: AgentDocument
  read_only: boolean
  source_design: SourceDesignLink | null
}

export async function getOrchestrationDocument(
  planId: string,
): Promise<OrchestrationDocumentPayload> {
  return requestJson<OrchestrationDocumentPayload>(
    `/api/plan/${encodeURIComponent(planId)}/document`,
  )
}

export async function saveOrchestrationDocument(
  planId: string,
  markdown: string,
): Promise<{ ok: boolean; document: AgentDocument }> {
  return requestJson(
    `/api/plan/${encodeURIComponent(planId)}/document`,
    {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ markdown }),
    },
  )
}

export async function regenerateOrchestrationDocument(
  planId: string,
): Promise<{ ok: boolean; document: AgentDocument }> {
  return requestJson(
    `/api/plan/${encodeURIComponent(planId)}/document/regenerate`,
    { method: 'POST' },
  )
}
