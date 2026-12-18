import type { ExecutionState } from '../api/execution'

export interface ExecutionStatusMeta {
  label: string
  icon: string
  border: string
  background: string
}

export const EXECUTION_META: Record<string, ExecutionStatusMeta> = {
  pending: { label: '待执行', icon: '○', border: '#cbd5e1', background: '#ffffff' },
  running: { label: '执行中', icon: '▶', border: '#2563eb', background: '#dbeafe' },
  completed: { label: '已完成', icon: '✓', border: '#16a34a', background: '#dcfce7' },
  failed: { label: '失败', icon: '!', border: '#dc2626', background: '#fee2e2' },
  blocked: { label: '阻塞', icon: '⊘', border: '#d97706', background: '#fef3c7' },
  skipped: { label: '已跳过', icon: '⤼', border: '#94a3b8', background: '#f1f5f9' },
  waiting_human: { label: '待人工', icon: '?', border: '#ea580c', background: '#ffedd5' },
  cancelled: { label: '已停止', icon: '×', border: '#94a3b8', background: '#f1f5f9' },
}

export const EXEC_ROLE_LABELS: Record<string, string> = {
  executor: '执行 Agent',
  verifier: '验收 Agent',
  delivery: '交付验收',
}

export const TOOL_LABELS: Record<string, string> = {
  list_files: '查看文件',
  read_file: '读取文件',
  write_file: '写入文件',
  edit_file: '修改文件',
  search_files: '搜索',
  run_command: '执行命令',
  submit_task: '提交任务',
  submit_verification: '提交验收',
}

export function isAgentExecution(
  execution: Pick<ExecutionState, 'execution_mode' | 'execution_backend'> | null | undefined,
): boolean {
  return Boolean(
    execution &&
      (execution.execution_mode || execution.execution_backend) === 'agent',
  )
}

export function executionStatusMeta(status?: string): ExecutionStatusMeta {
  if (status && EXECUTION_META[status]) return EXECUTION_META[status]
  if (status === 'completed_with_issues') {
    return {
      label: '完成但有阻塞',
      icon: '!',
      border: '#d97706',
      background: '#fef3c7',
    }
  }
  return {
    label: status || '未知状态',
    icon: '•',
    border: '#64748b',
    background: '#ffffff',
  }
}
