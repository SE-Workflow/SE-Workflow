import type { PublicSettings, SettingsPrompts } from '../../api/settings'

export const settingsFixture: PublicSettings = {
  configured: true,
  mode: 'llm',
  mode_label: 'LLM 真实调用',
  model: 'deepseek-chat',
  base_url: 'https://api.deepseek.com/v1',
  api_key_masked: 'sk-1****abcd',
  llm_api_key_masked: 'sk-1****abcd',
  temperature: 0.2,
  timeout: 90,
  max_retries: 2,
  allow_mock: true,
  force_mock: false,
  execution_backend: 'simulated',
  execution_endpoint: '',
  execution_api_key_masked: '',
  execution_configured: true,
  execution_timeout: 300,
  coding_configured: true,
  coding_api_key_masked: 'sk-1****abcd',
  coding_base_url: 'https://api.deepseek.com/v1',
  coding_model: 'deepseek-chat',
  agent_max_turns: 80,
  agent_max_retries: 2,
  agent_allow_install: false,
  agent_workspace_root: 'C:/workspace',
  agent_tool_protocol: 'auto',
  api_auth_enabled: false,
  trust_proxy: false,
  api_access_key_masked: '',
  env_file: '.env',
  env_exists: true,
}

export const mockSettingsFixture: PublicSettings = {
  ...settingsFixture,
  configured: false,
  mode: 'mock',
  mode_label: 'Mock 模式（未配置 Key）',
  api_key_masked: '',
  llm_api_key_masked: '',
  coding_configured: false,
}

export const promptsFixture: SettingsPrompts = {
  prompt_version: 'test',
  decompose: {
    system: '阶段一 System Prompt',
    user: '阶段一 User Prompt',
  },
  orchestrate: {
    system: '阶段二 System Prompt',
    user: '阶段二 User Prompt',
  },
}
