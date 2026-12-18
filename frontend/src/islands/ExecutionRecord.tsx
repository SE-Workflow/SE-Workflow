import {
  Box,
  Button,
  Card,
  CardContent,
  Chip,
  LinearProgress,
  Link,
  Stack,
  Typography,
} from '@mui/material'
import type {
  ExecutionState,
  ExecutionTask,
  ExecutionWorkspaceFile,
} from '../api/execution'
import { ExecutionChecks, ExecutionTaskResult } from './ExecutionTaskResult'
import { executionStatusMeta, isAgentExecution } from './executionMeta'

function WorkspaceFiles({
  planId,
  workspace,
  files,
  loading,
  error,
}: {
  planId: string
  workspace?: string
  files: ExecutionWorkspaceFile[]
  loading: boolean
  error: boolean
}) {
  return (
    <Box
      sx={{
        mt: 1.5,
        p: 1.5,
        border: 1,
        borderColor: 'divider',
        borderRadius: 2,
        bgcolor: 'action.hover',
      }}
    >
      <Stack
        direction="row"
        spacing={1}
        sx={{ alignItems: 'center', flexWrap: 'wrap' }}
      >
        <Typography variant="subtitle2" sx={{ fontWeight: 700 }}>
          工作区文件
        </Typography>
        <Typography variant="caption" color="text.secondary">
          {workspace || ''}
        </Typography>
        <Button
          component="a"
          href={`/api/plan/${encodeURIComponent(planId)}/execution/workspace.zip`}
          download
          size="small"
          variant="outlined"
          sx={{ ml: 'auto' }}
        >
          下载工作区 ZIP
        </Button>
      </Stack>
      {loading ? (
        <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
          正在读取工作区文件…
        </Typography>
      ) : error ? (
        <Typography variant="body2" color="error.main" sx={{ mt: 1 }}>
          工作区文件读取失败。
        </Typography>
      ) : files.length === 0 ? (
        <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
          工作区目前为空。
        </Typography>
      ) : (
        <Box
          component="ul"
          sx={{ m: 0, mt: 1, pl: 2.5, maxHeight: 200, overflow: 'auto' }}
        >
          {files.slice(0, 300).map((file) => {
            const base = `/api/plan/${encodeURIComponent(planId)}/execution/file?path=${encodeURIComponent(file.path)}`
            return (
              <li key={file.path}>
                <Link
                  href={base}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  <code>{file.path}</code>
                </Link>
                <Typography component="span" variant="caption" color="text.secondary" sx={{ ml: 1 }}>
                  {Number(file.size || 0).toLocaleString()} B
                </Typography>
                <Link href={`${base}&download=1`} sx={{ ml: 1 }} title="下载文件">
                  下载
                </Link>
              </li>
            )
          })}
        </Box>
      )}
    </Box>
  )
}

function DeliveryVerification({
  delivery,
}: {
  delivery: NonNullable<ExecutionState['delivery']>
}) {
  const passed = Boolean(delivery.passed)
  return (
    <Box
      sx={{
        mt: 1.5,
        p: 1.5,
        border: 1,
        borderColor: passed ? '#86efac' : '#fecaca',
        borderRadius: 2,
        bgcolor: passed ? '#f0fdf4' : '#fef2f2',
      }}
    >
      <Typography variant="subtitle2" sx={{ fontWeight: 700 }}>
        最终交付验收 · {passed ? '通过' : '未通过'}
      </Typography>
      {delivery.summary && (
        <Typography variant="body2" sx={{ mt: 0.5 }}>
          {delivery.summary}
        </Typography>
      )}
      <ExecutionChecks
        checks={delivery.checks || []}
        emptyLabel="还没有交付验收记录。"
      />
    </Box>
  )
}

export function ExecutionRecord({
  planId,
  execution,
  workspaceFiles,
  workspaceLoading,
  workspaceError,
  openTasks,
  onToggleTask,
  selectedNodeId,
  onOpenHuman,
}: {
  planId: string
  execution: ExecutionState
  workspaceFiles: ExecutionWorkspaceFile[]
  workspaceLoading: boolean
  workspaceError: boolean
  openTasks: Set<string>
  onToggleTask: (taskId: string, open: boolean) => void
  selectedNodeId: string
  onOpenHuman: () => void
}) {
  const backend =
    execution.execution_mode || execution.execution_backend || 'simulated'
  const agent = isAgentExecution(execution)
  const tasks: ExecutionTask[] = Object.values(execution.tasks || {})
  const events = execution.events || []
  const completed = tasks.filter((task) => task.status === 'completed').length
  const failed = tasks.filter((task) =>
    ['failed', 'blocked'].includes(task.status || ''),
  ).length
  const waiting = tasks.filter((task) => task.status === 'waiting_human').length
  const percent = tasks.length
    ? Math.round((completed / tasks.length) * 100)
    : 0
  const statusMeta = executionStatusMeta(execution.status)
  const usage = execution.usage || {}
  const tokenText = usage.total_tokens
    ? ` · Token ${Number(usage.total_tokens).toLocaleString()}`
    : ''
  const modelText = agent && execution.model ? ` · 模型 ${execution.model}` : ''
  const gaps = Array.isArray(execution.acceptance_gaps)
    ? execution.acceptance_gaps
    : []

  return (
    <Card
      component="section"
      id="execution-record"
      sx={{ boxShadow: '0 10px 30px rgba(15, 23, 42, .08)' }}
    >
      <CardContent sx={{ p: { xs: 2.5, md: 3 } }}>
        <Stack
          direction="row"
          spacing={1.5}
          sx={{ alignItems: 'center', justifyContent: 'space-between', mb: 1 }}
        >
          <Typography variant="h5" component="h2" sx={{ fontWeight: 650 }}>
            {backend === 'simulated'
              ? '模拟执行记录'
              : agent
                ? '内置 Agent 执行记录'
                : 'HTTP 执行记录'}
          </Typography>
          <Chip
            size="small"
            label={`${statusMeta.icon} ${statusMeta.label}`}
            sx={{
              color: statusMeta.border,
              borderColor: statusMeta.border,
              fontWeight: 700,
            }}
            variant="outlined"
          />
        </Stack>
        <LinearProgress
          variant="determinate"
          value={percent}
          sx={{ height: 7, borderRadius: 999, mt: 1, mb: 0.75 }}
        />
        <Typography variant="body2" color="text.secondary">
          {completed}/{tasks.length} 完成
          {failed ? ` · ${failed} 异常` : ''}
          {waiting ? ` · ${waiting} 待人工` : ''}
          {execution.summary?.unverified
            ? ` · ${execution.summary.unverified} 未验证`
            : ''}
          {tokenText}
          {modelText}
        </Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
          {backend === 'simulated'
            ? `模拟执行：仅验证结构与依赖推进，自检项不是真实验收证据${
                gaps.length ? `；${gaps.length} 个任务缺验收契约` : ''
              }。`
            : agent
              ? `真实执行：每个任务由独立子 Agent 在工作区内读写文件、执行命令；完成后由独立验收 Agent 核验。执行记录：${execution.workspace || ''}`
              : `真实执行：${execution.executor_endpoint || '外部执行服务'} 返回自检与证据。`}
        </Typography>

        {agent && (
          <WorkspaceFiles
            planId={planId}
            workspace={execution.workspace}
            files={workspaceFiles}
            loading={workspaceLoading}
            error={workspaceError}
          />
        )}
        {execution.delivery && (
          <DeliveryVerification delivery={execution.delivery} />
        )}
        {execution.deliverable?.status === 'published' && (
          <Typography variant="body2" sx={{ mt: 1 }}>
            正常交付物已自动保存到{' '}
            <code>{execution.deliverable.path || ''}</code>
          </Typography>
        )}
        {execution.deliverable?.status === 'publishing' && (
          <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
            正在自动保存正常交付物到 deliverables/ …
          </Typography>
        )}
        {execution.deliverable?.status === 'failed' && (
          <Typography variant="body2" color="error.main" sx={{ mt: 1 }}>
            交付物自动保存失败：{execution.deliverable.error || ''}
          </Typography>
        )}
        {execution.status === 'waiting_human' && (
          <Button
            size="small"
            variant="contained"
            sx={{ mt: 1.5 }}
            onClick={onOpenHuman}
          >
            处理人工干预
          </Button>
        )}
        <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1 }}>
          {execution.current_task
            ? `当前：${execution.current_task}`
            : '当前无运行任务'}
          {execution.phase === 'delivery_verification'
            ? ' · 正在执行最终交付验收'
            : ''}
        </Typography>

        <Box sx={{ display: 'grid', gap: 0.75, mt: 1.25, maxHeight: 620, overflow: 'auto' }}>
          {tasks.map((task, index) => {
            const id = task.id || `task-${index}`
            const meta = executionStatusMeta(task.status)
            const traced = id === selectedNodeId
            const taskEvents = events.filter(
              (event) => event.task_id === id && event.kind === 'tool',
            )
            return (
              <Box
                component="details"
                key={id}
                data-execution-task-id={id}
                open={openTasks.has(id)}
                onToggle={(event) => {
                  const open = (event.currentTarget as HTMLDetailsElement).open
                  if (open !== openTasks.has(id)) onToggleTask(id, open)
                }}
                sx={{
                  border: 1,
                  borderColor: traced ? 'primary.main' : 'divider',
                  borderRadius: 1.5,
                  bgcolor: traced ? 'rgba(21, 101, 192, .04)' : 'action.hover',
                  p: 1,
                }}
              >
                <summary style={{ cursor: 'pointer' }}>
                  <Typography component="span" variant="caption" sx={{ fontWeight: 700 }}>
                    {id}
                  </Typography>
                  <Typography component="span" variant="body2" sx={{ ml: 1 }}>
                    {task.name || ''}
                  </Typography>
                  <Typography
                    component="span"
                    variant="caption"
                    sx={{ ml: 1, color: meta.border, fontWeight: 650 }}
                  >
                    {meta.icon} {meta.label}
                  </Typography>
                </summary>
                <Box sx={{ pt: 1.25 }}>
                  <ExecutionTaskResult
                    planId={planId}
                    task={task}
                    backend={backend}
                    agent={agent}
                    events={taskEvents}
                  />
                </Box>
              </Box>
            )
          })}
        </Box>
      </CardContent>
    </Card>
  )
}
