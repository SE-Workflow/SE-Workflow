export const schedulePlanId = '80ceadb510be5fbc896c2216aca0784d'

export const scheduleWorkflowState = {
  selectedNodeId: 'T01',
  computed: {
    nodeMap: {
      T01: { id: 'T01', name: '设计总体架构' },
      T02: { id: 'T02', name: '实现课程管理接口' },
    },
  },
  plan: {
    stats: { schedule_makespan: 24 },
    orchestration: { stale: false },
    meta: { orchestrator: { name: 'agent-orchestrator' } },
  },
  dirty: false,
}

export const scheduleWorkflowStateWithoutSnapshot = {
  ...scheduleWorkflowState,
  selectedNodeId: null,
  plan: {
    ...scheduleWorkflowState.plan,
    stats: { schedule_makespan: null },
    orchestration: { stale: true },
  },
}
