import type {
  ExecutionContext,
  ExecutionState,
  ExecutionWorkspace,
} from '../../api/execution'

export const executionPlanId = '80ceadb510be5fbc896c2216aca0784d'

export const executionContextFixture: ExecutionContext = {
  plan_id: executionPlanId,
  execution_backend: 'simulated',
  execution_block: null,
  execution_gate: null,
  http_gate: null,
  demo_locked: false,
  can_approve: false,
}

export const executionContextApprovalFixture: ExecutionContext = {
  ...executionContextFixture,
  http_gate: '需要人工放行后才能进入 HTTP 执行。',
  can_approve: true,
}

export const executionContextAgentFixture: ExecutionContext = {
  ...executionContextFixture,
  execution_backend: 'agent',
}

export const executionStateFixture: ExecutionState = {
  plan_id: executionPlanId,
  run_id: 'run-simulated-1',
  status: 'running',
  execution_mode: 'simulated',
  execution_backend: 'simulated',
  tasks: {
    T01: {
      id: 'T01',
      name: '设计总体架构',
      status: 'completed',
      attempts: 1,
      result: {
        summary: '「设计总体架构」模拟执行完成。',
        verified: false,
        output: '',
        artifacts: [],
        checks: [{ item: '接口契约可检查', passed: true }],
      },
    },
    T02: {
      id: 'T02',
      name: '实现课程管理接口',
      status: 'running',
      attempts: 1,
      result: null,
    },
  },
  events: [{ at: '2026-12-18 18:30:00', title: '执行开始', detail: '开始模拟执行。' }],
  summary: { total: 2, completed: 1, failed: 0, blocked: 0 },
  workspace: '',
  current_task: 'T02',
  human: null,
}

export const waitingHumanExecutionFixture: ExecutionState = {
  ...executionStateFixture,
  status: 'waiting_human',
  current_task: 'T02',
  human: {
    task_id: 'T02',
    task_name: '实现课程管理接口',
    problem: '连续调整后仍未通过验收',
    detail: '接口测试失败，需要人工决定。',
    attempts: 3,
    options: [
      { id: 'retry', label: '重试', description: '继续执行该任务。' },
      { id: 'skip', label: '跳过', description: '跳过当前任务。' },
    ],
  },
}

export const agentExecutionFixture: ExecutionState = {
  plan_id: executionPlanId,
  run_id: 'run-agent-1',
  status: 'completed',
  execution_mode: 'agent',
  execution_backend: 'agent',
  tasks: {
    T01: {
      id: 'T01',
      name: '设计总体架构',
      status: 'completed',
      attempts: 2,
      retries: 1,
      history: [
        {
          attempt: 1,
          passed: false,
          agent_summary: '第一次未通过',
          error: '缺少边界说明',
          verification: { summary: '验收未通过' },
        },
        {
          attempt: 2,
          passed: true,
          agent_summary: '第二次通过',
          verification: { summary: '验收通过' },
        },
      ],
      result: {
        summary: '完成总体架构设计。',
        output: '已写入设计文档。',
        verified: true,
        artifacts: ['docs/architecture.md'],
        checks: [
          { item: '已覆盖边界说明', passed: true, evidence: 'docs/architecture.md' },
        ],
      },
    },
  },
  events: [
    {
      at: '2026-12-18 18:30:00',
      role: 'executor',
      tool: 'write_file',
      args: { path: 'docs/architecture.md', chars: 1200 },
      result: { content: '已写入' },
      ok: true,
      task_id: 'T01',
      kind: 'tool',
    },
  ],
  summary: { total: 1, completed: 1, failed: 0, blocked: 0 },
  workspace: '/tmp/agent-workspace',
  current_task: null,
  delivery: {
    passed: true,
    summary: '交付验收通过。',
    checks: [{ item: '交付物齐全', passed: true }],
  },
  deliverable: { status: 'published', path: 'deliverables/agent.md' },
  usage: { total_tokens: 1234 },
  model: 'agent-model',
  human: null,
}

export const executionWorkspaceFixture: ExecutionWorkspace = {
  plan_id: executionPlanId,
  run_id: 'run-agent-1',
  workspace: '/tmp/agent-workspace',
  execution_mode: 'agent',
  files: [
    { path: 'docs/architecture.md', size: 1200 },
    { path: 'src/main.py', size: 900 },
  ],
}
