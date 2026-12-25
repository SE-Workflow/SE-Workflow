import { requestJson } from './client'

export interface PublicSettings {
  configured: boolean
  mode: 'mock' | 'llm'
  mode_label: string
  model: string
  base_url: string
  api_key_masked: string
  llm_api_key_masked: string
  temperature: number
  timeout: number
  max_retries: number
  allow_mock: boolean
  force_mock: boolean
  execution_backend: string
  execution_endpoint: string
  execution_api_key_masked: string
  execution_configured: boolean
  execution_timeout: number
  coding_configured: boolean
  coding_api_key_masked: string
  coding_base_url: string
  coding_model: string
  agent_max_turns: number
  agent_max_retries: number
  agent_allow_install: boolean
  agent_workspace_root: string
  agent_tool_protocol: string
  api_auth_enabled: boolean
  trust_proxy: boolean
  api_access_key_masked: string
  env_file: string
  env_exists: boolean
}

export interface PromptPair {
  system: string
  user: string
}

export interface SettingsPrompts {
  prompt_version: string
  decompose: PromptPair
  orchestrate: PromptPair
}

export interface LlmConnectionTestResult {
  ok: boolean
  model: string
  base_url: string
  latency_ms: number
  reply?: string
}

export function getSettings(): Promise<PublicSettings> {
  return requestJson<PublicSettings>('/api/settings')
}

export function getSettingsPrompts(): Promise<SettingsPrompts> {
  return requestJson<SettingsPrompts>('/api/settings/prompts')
}

export function testLlmConnection(): Promise<LlmConnectionTestResult> {
  return requestJson<LlmConnectionTestResult>('/api/llm/test', {
    method: 'POST',
  })
}
