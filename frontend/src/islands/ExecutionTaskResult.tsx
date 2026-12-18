import { Box, Link, Typography } from '@mui/material'
import type {
  ExecutionCheck,
  ExecutionEvent,
  ExecutionTask,
} from '../api/execution'
import { EXEC_ROLE_LABELS, TOOL_LABELS } from './executionMeta'

function eventResultText(value: unknown): string {
  if (value === null || value === undefined) return ''
  if (typeof value === 'string') return value
  if (typeof value !== 'object') return String(value)
  const record = value as Record<string, unknown>
  if (record.error) return `错误：${String(record.error)}`
  if (typeof record.output === 'string' && record.output) return record.output
  if (typeof record.content === 'string' && record.content) return record.content
  if (Array.isArray(record.entries)) return record.entries.join('\n')
  if (Array.isArray(record.matches)) {
    return record.matches
      .map(
        (item) =>
          `${String((item as Record<string, unknown>).path || '')}:${String(
            (item as Record<string, unknown>).line || '',
          )} ${String((item as Record<string, unknown>).text || '')}`,
      )
      .join('\n')
  }
  return JSON.stringify(value, null, 2)
}

function AgentEvents({ events }: { events: ExecutionEvent[] }) {
  if (!events.length) {
    return (
      <Typography variant="body2" color="text.secondary">
        还没有工具调用记录。
      </Typography>
    )
  }
  return (
    <Box sx={{ display: 'grid', gap: 0.75 }}>
      {events.slice(-220).map((event, index) => {
        const role = EXEC_ROLE_LABELS[event.role || ''] || event.role || 'Agent'
        const tool = TOOL_LABELS[event.tool || ''] || event.tool || '步骤'
        const failed = event.ok === false
        const resultText = event.result
          ? eventResultText(event.result).slice(0, 3000)
          : ''
        return (
          <Box
            component="details"
            key={`${event.at || ''}-${event.tool || ''}-${index}`}
            sx={{
              border: 1,
              borderColor: failed ? 'error.light' : 'divider',
              borderRadius: 1.25,
              p: 1,
              bgcolor: failed ? '#fef2f2' : 'action.hover',
            }}
          >
            <summary style={{ cursor: 'pointer' }}>
              <Typography component="span" variant="caption" sx={{ fontWeight: 700 }}>
                {String(event.at || '').slice(11, 19)} · {role} · {tool}
              </Typography>
              <Typography
                component="span"
                variant="caption"
                sx={{ ml: 1, color: failed ? 'error.main' : 'success.main' }}
              >
                {failed ? '×' : '✓'}
              </Typography>
            </summary>
            <Box sx={{ pt: 1 }}>
              {event.detail && (
                <Typography variant="body2" sx={{ mb: 0.5 }}>
                  {event.detail}
                </Typography>
              )}
              {event.args?.path && (
                <Typography variant="caption" color="text.secondary" sx={{ display: 'block' }}>
                  <code>{event.args.path}</code>
                  {event.args.chars ? ` · ${event.args.chars} 字符` : ''}
                </Typography>
              )}
              {resultText && (
                <Box
                  component="pre"
                  sx={{
                    m: '8px 0 0',
                    p: 1,
                    borderRadius: 1,
                    bgcolor: '#0f172a',
                    color: '#cbd5e1',
                    maxHeight: 220,
                    overflow: 'auto',
                    fontSize: 11.5,
                    whiteSpace: 'pre-wrap',
                  }}
                >
                  {resultText}
                </Box>
              )}
            </Box>
          </Box>
        )
      })}
    </Box>
  )
}

function TaskHistory({ task }: { task: ExecutionTask }) {
  const history = task.history || []
  if (history.length <= 1) return null
  return (
    <Box component="details" sx={{ mt: 1 }}>
      <summary style={{ cursor: 'pointer' }}>
        尝试与返工记录（{history.length}）
      </summary>
      <Box component="ol" sx={{ m: 0, mt: 1, pl: 2.5 }}>
        {history.map((entry, index) => (
          <li key={index}>
            <Typography variant="body2" sx={{ fontWeight: 600 }}>
              第 {entry.attempt ?? index + 1} 次 · {entry.passed ? '验收通过' : '验收未通过'}
            </Typography>
            {entry.agent_summary && (
              <Typography variant="body2" color="text.secondary">
                执行摘要：{entry.agent_summary.slice(0, 700)}
              </Typography>
            )}
            {entry.error && (
              <Typography variant="body2" color="error.main">
                {entry.error.slice(0, 700)}
              </Typography>
            )}
            {entry.verification?.summary && (
              <Typography variant="body2" color="text.secondary">
                验收结论：{entry.verification.summary.slice(0, 700)}
              </Typography>
            )}
          </li>
        ))}
      </Box>
    </Box>
  )
}

export function ExecutionChecks({
  checks,
  emptyLabel,
}: {
  checks: ExecutionCheck[]
  emptyLabel?: string
}) {
  if (!checks.length) {
    return (
      <Typography variant="body2" color="text.secondary">
        {emptyLabel || '暂未回传验收项。'}
      </Typography>
    )
  }
  return (
    <Box component="ul" sx={{ m: 0, mt: 0.5, pl: 2.5 }}>
      {checks.map((check, index) => (
        <li key={index}>
          <Typography
            component="span"
            variant="body2"
            sx={{ color: check.passed ? 'success.main' : 'error.main', fontWeight: 600 }}
          >
            {check.passed ? '✓' : '×'} {check.item || '验收项'}
          </Typography>
          {check.error && (
            <Typography variant="body2" color="error.main" sx={{ ml: 1.5 }}>
              {check.error}
            </Typography>
          )}
          {check.evidence && (
            <Typography variant="caption" color="text.secondary" sx={{ display: 'block', ml: 1.5 }}>
              证据：{check.evidence.slice(0, 600)}
            </Typography>
          )}
        </li>
      ))}
    </Box>
  )
}

function Artifacts({
  planId,
  artifacts,
  backend,
  agent,
}: {
  planId: string
  artifacts: string[]
  backend: string
  agent: boolean
}) {
  if (!artifacts.length) {
    return (
      <Typography variant="body2" color="text.secondary">
        {backend === 'simulated'
          ? '模拟执行没有生成文件。'
          : agent
            ? '本次任务没有新增或修改文件。'
            : '执行服务尚未回传产物。'}
      </Typography>
    )
  }
  return (
    <Box component="ul" sx={{ m: 0, mt: 0.5, pl: 2.5 }}>
      {artifacts.map((artifact, index) => {
        const isUrl = /^https?:\/\/[^\s]+$/i.test(artifact)
        if (isUrl) {
          return (
            <li key={artifact}>
              <Link href={artifact} target="_blank" rel="noopener noreferrer">
                {artifact}
              </Link>
            </li>
          )
        }
        if (agent) {
          const base = `/api/plan/${encodeURIComponent(planId)}/execution/file?path=${encodeURIComponent(artifact)}`
          return (
            <li key={artifact}>
              <Link href={base} target="_blank" rel="noopener noreferrer">
                <code>{artifact}</code>
              </Link>
              <Link href={`${base}&download=1`} sx={{ ml: 1 }} title="下载文件">
                下载
              </Link>
            </li>
          )
        }
        return (
          <li key={`${artifact}-${index}`}>
            <code>{artifact}</code>
          </li>
        )
      })}
    </Box>
  )
}

export function ExecutionTaskResult({
  planId,
  task,
  backend,
  agent,
  events,
}: {
  planId: string
  task: ExecutionTask
  backend: string
  agent: boolean
  events: ExecutionEvent[]
}) {
  const result = task.result
  if (!result) {
    if (agent && task.status === 'running') {
      return (
        <>
          <Typography variant="body2" color="text.secondary">
            执行 Agent 正在工作；展开「执行过程」可查看实时工具调用。
          </Typography>
          <Box component="details" open={events.length > 0} sx={{ mt: 1 }}>
            <summary>执行过程（{events.length} 步）</summary>
            <Box sx={{ mt: 1 }}>
              <AgentEvents events={events} />
            </Box>
          </Box>
        </>
      )
    }
    return (
      <Typography variant="body2" color="text.secondary">
        暂无执行结果。
      </Typography>
    )
  }

  const checks = result.checks || []
  const artifacts = result.artifacts || []
  const verdict =
    backend === 'simulated'
      ? '模拟检查'
      : checks.some((check) => !check.passed)
        ? '验收未通过'
        : checks.length
          ? '验收项均通过'
          : '待验收 · 暂未回传检查'

  return (
    <>
      {result.summary && (
        <Typography variant="body2">{result.summary}</Typography>
      )}
      {result.verified === false && (
        <Typography variant="body2" color="text.secondary">
          未验证：不构成验收证据。
        </Typography>
      )}
      {result.output && (
        <Typography variant="body2" sx={{ whiteSpace: 'pre-wrap', mt: 0.5 }}>
          {result.output}
        </Typography>
      )}
      {agent && (task.attempts || 0) > 1 && (
        <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
          共尝试 {task.attempts} 次，自动返工 {task.retries || 0} 次。
        </Typography>
      )}
      <TaskHistory task={task} />
      <Box
        sx={{
          display: 'grid',
          gridTemplateColumns: { xs: '1fr', md: 'minmax(0, 1fr) minmax(0, 1fr)' },
          gap: 1.5,
          mt: 1,
        }}
      >
        <Box>
          <Typography variant="subtitle2" sx={{ fontWeight: 700 }}>
            交付物{agent ? ` · ${artifacts.length}` : ''}
          </Typography>
          <Artifacts
            planId={planId}
            artifacts={artifacts}
            backend={backend}
            agent={agent}
          />
        </Box>
        <Box>
          <Typography variant="subtitle2" sx={{ fontWeight: 700 }}>
            {verdict}
          </Typography>
          {checks.length > 0 && <ExecutionChecks checks={checks} />}
        </Box>
      </Box>
      {agent && (
        <Box component="details" open={task.status === 'running'} sx={{ mt: 1 }}>
          <summary>执行过程（{events.length} 步工具调用）</summary>
          <Box sx={{ mt: 1 }}>
            <AgentEvents events={events} />
          </Box>
        </Box>
      )}
      {result.error && (
        <Typography variant="body2" color="error.main" sx={{ mt: 1 }}>
          {result.error}
        </Typography>
      )}
    </>
  )
}
