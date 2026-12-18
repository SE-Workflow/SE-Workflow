import type { FormEvent } from 'react'
import { useCallback, useEffect, useRef, useState } from 'react'
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  MenuItem,
  Stack,
  TextField,
  Typography,
} from '@mui/material'
import {
  createRequirementRun,
  getRequirementExample,
  getRequirementRuns,
  getRequirementSnapshot,
  type RequirementRun,
  type RequirementsSnapshot,
} from '../api/requirements'
import { RequirementWorkspace } from './requirements/RequirementWorkspace'
import './requirements/requirements.css'

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : '未知错误'
}

function newRequestId(): string {
  return Array.from(
    crypto.getRandomValues(new Uint8Array(16)),
    (byte) => byte.toString(16).padStart(2, '0'),
  ).join('')
}

export function RequirementsPage() {
  const initialHash = window.location.hash.slice(1)
  const initialStage =
    new URLSearchParams(window.location.search).get('stage') || ''
  const [runs, setRuns] = useState<RequirementRun[]>([])
  const [example, setExample] = useState('')
  const [runId, setRunId] = useState(initialHash)
  const [stageHint, setStageHint] = useState(initialStage)
  const [data, setData] = useState<RequirementsSnapshot | null>(null)
  const [error, setError] = useState('')
  const [connection, setConnection] = useState('')
  const [createOpen, setCreateOpen] = useState(!initialHash)
  const [idea, setIdea] = useState('')
  const [mode, setMode] = useState('mock')
  const [creating, setCreating] = useState(false)
  const requestIdRef = useRef<string | undefined>(undefined)
  const runIdRef = useRef(initialHash)
  const dataRef = useRef<RequirementsSnapshot | null>(null)

  useEffect(() => {
    document.title = '需求与规格 · SE Workflow Studio'
  }, [])

  const applySnapshot = useCallback((next: RequirementsSnapshot) => {
    dataRef.current = next
    setData(next)
    setConnection(next.busy ? '运行中 · 每 3 秒刷新' : '已同步')
  }, [])

  const refreshSnapshot = useCallback(
    async (targetRunId = runIdRef.current) => {
      if (!targetRunId) return
      try {
        const next = await getRequirementSnapshot(targetRunId)
        if (runIdRef.current !== targetRunId) return
        if (
          dataRef.current &&
          next.state.revision < dataRef.current.state.revision
        ) {
          return
        }
        applySnapshot(next)
      } catch (reason) {
        if (runIdRef.current === targetRunId) {
          setError(errorMessage(reason))
        }
      }
    },
    [applySnapshot],
  )

  const loadRuns = useCallback(async () => {
    try {
      setRuns(await getRequirementRuns())
    } catch (reason) {
      setError(errorMessage(reason))
    }
  }, [])

  useEffect(() => {
    // oxlint-disable-next-line react/set-state-in-effect
    void loadRuns()
    getRequirementExample()
      .then(setExample)
      .catch(() => undefined)
  }, [loadRuns])

  useEffect(() => {
    if (!runId) return
    void refreshSnapshot(runId)
  }, [runId, refreshSnapshot])

  useEffect(() => {
    if (!runId) return
    const timer = window.setInterval(() => {
      if (!document.hidden) void refreshSnapshot(runIdRef.current)
    }, 3000)
    const onVisibility = () => {
      if (!document.hidden) void refreshSnapshot(runIdRef.current)
    }
    document.addEventListener('visibilitychange', onVisibility)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', onVisibility)
    }
  }, [runId, refreshSnapshot])

  function selectRun(next: string) {
    runIdRef.current = next
    setRunId(next)
    dataRef.current = null
    setData(null)
    setError('')
    setConnection('')
    setStageHint('')
    if (next) {
      window.location.hash = next
    } else {
      window.history.replaceState(
        null,
        '',
        window.location.pathname + window.location.search,
      )
    }
  }

  async function handleCreate(
    event: FormEvent<HTMLFormElement>,
  ) {
    event.preventDefault()
    if (creating) return
    setCreating(true)
    setError('')
    try {
      if (!requestIdRef.current) requestIdRef.current = newRequestId()
      const result = await createRequirementRun({
        idea: idea.trim(),
        mode,
        request_id: requestIdRef.current,
      })
      requestIdRef.current = undefined
      runIdRef.current = result.run_id
      setRunId(result.run_id)
      dataRef.current = null
      setData(null)
      setCreateOpen(false)
      setStageHint('')
      window.location.hash = result.run_id
      await loadRuns()
    } catch (reason) {
      setError(errorMessage(reason))
    } finally {
      setCreating(false)
    }
  }

  function resetRequestId() {
    requestIdRef.current = undefined
  }

  const demo = Boolean(data?.demo)
  const demoCase = data?.demo_case || {}
  const handoff = data?.handoff || null
  const demoScope =
    demoCase.scope_note ||
    (demoCase.scope === 'mvp'
      ? '需求讨论保留完整记录；后续代码执行聚焦首版 MVP：任务增删改、完成标记、页面打开时的一次性提醒与 SQLite 持久化。'
      : '')
  const nextStepHelp = data
    ? data.busy
      ? '后台正在运行。可查看已保存的工件和会议发言。'
      : data.gate && data.state.stage !== 'COMPLETED'
        ? '查看待处理工件后，在人工操作区提交决定。'
        : data.state.stage === 'FAILED'
          ? '流程已保存。可以处理错误后重试当前节点。'
          : '可查看阶段工件和历史记录。'
    : '新建需求流程，或选择已保存的记录继续。'
  const selectedRun = runs.some((row) => row.run_id === runId) ? runId : ''

  return (
    <Box>
      <Box
        sx={{
          display: 'flex',
          flexWrap: 'wrap',
          alignItems: 'flex-start',
          justifyContent: 'space-between',
          gap: 2,
          mb: 2,
        }}
      >
        <Box>
          <Typography
            variant="h3"
            component="h1"
            sx={{
              fontSize: { xs: 32, md: 42 },
              fontWeight: 600,
              letterSpacing: '-1px',
            }}
          >
            需求与设计规格
          </Typography>
          <Typography
            sx={{
              mt: 1,
              color: 'text.secondary',
              fontSize: 15,
              lineHeight: 1.8,
            }}
          >
            从项目想法到已确认的设计规格，查看每个阶段的决策与产物。
          </Typography>
        </Box>
        {!demo && (
          <Button
            variant="outlined"
            onClick={() => setCreateOpen((previous) => !previous)}
          >
            ＋ 新建需求流程
          </Button>
        )}
      </Box>

      {!demo && createOpen && (
        <Card sx={{ mb: 2.5 }}>
          <CardContent sx={{ p: { xs: 2.5, md: 3 } }}>
            <Box component="form" onSubmit={handleCreate}>
              <Box
                sx={{
                  display: 'grid',
                  gridTemplateColumns: { xs: '1fr', md: 'minmax(0, 1.4fr) minmax(280px, .6fr)' },
                  gap: 2.5,
                }}
              >
                <TextField
                  id="a-idea"
                  label="产品想法"
                  value={idea}
                  onChange={(event) => {
                    setIdea(event.target.value)
                    resetRequestId()
                  }}
                  multiline
                  minRows={5}
                  required
                  placeholder="描述目标、用户、首版范围、约束和验收条件"
                  slotProps={{ htmlInput: { maxLength: 20000 } }}
                  fullWidth
                />
                <Box>
                  <TextField
                    id="a-mode"
                    select
                    label="运行方式"
                    value={mode}
                    onChange={(event) => {
                      setMode(event.target.value)
                      resetRequestId()
                    }}
                    fullWidth
                  >
                    <MenuItem value="mock">Mock · 离线模拟</MenuItem>
                    <MenuItem value="model">真实模型</MenuItem>
                  </TextField>
                  <Typography
                    id="mode-help"
                    variant="body2"
                    color="text.secondary"
                    sx={{ mt: 1, lineHeight: 1.7 }}
                  >
                    {mode === 'mock'
                      ? '可填入课程案例，或用“名称：…、目标：…、用户：…、范围：…、验收：…”分行输入。Mock 使用离线模拟。'
                      : '使用 .env 中配置的模型连接，运行会产生 API 用量。'}
                  </Typography>
                  <Stack
                    direction="row"
                    spacing={1.5}
                    sx={{ mt: 1.5, flexWrap: 'wrap' }}
                  >
                    <Button type="submit" variant="contained" disabled={creating}>
                      开始分析 →
                    </Button>
                    <Button
                      type="button"
                      variant="outlined"
                      disabled={!example}
                      onClick={() => {
                        setIdea(example)
                        resetRequestId()
                      }}
                    >
                      填入课程案例
                    </Button>
                  </Stack>
                </Box>
              </Box>
            </Box>
          </CardContent>
        </Card>
      )}

      <Typography
        id="next-step-help"
        variant="body2"
        color="text.secondary"
        sx={{ mt: 1.5, lineHeight: 1.8 }}
      >
        {nextStepHelp}
      </Typography>

      {!demo && (
        <>
          <Stack
            direction={{ xs: 'column', sm: 'row' }}
            spacing={1}
            sx={{
              mt: 2.5,
              alignItems: { xs: 'flex-start', sm: 'baseline' },
              justifyContent: 'space-between',
            }}
          >
            <Typography variant="h6" component="h2" id="saved-runs-title" sx={{ fontWeight: 650 }}>
              已保存的需求流程
            </Typography>
            <Typography
              id="connection"
              variant="body2"
              color="text.secondary"
              role="status"
            >
              {connection}
            </Typography>
          </Stack>
          <TextField
            select
            label="选择已有需求流程"
            value={selectedRun}
            onChange={(event) => selectRun(event.target.value)}
            fullWidth
            size="small"
            sx={{ mt: 1 }}
          >
            <MenuItem value="">选择已保存流程…</MenuItem>
            {runs.map((row) => (
              <MenuItem key={row.run_id} value={row.run_id}>
                {`${row.idea.slice(0, 60)} · ${row.mode === 'mock' ? 'Mock' : '真实模型'}`}
              </MenuItem>
            ))}
          </TextField>
        </>
      )}

      {error && (
        <Alert severity="error" role="alert" sx={{ mt: 2 }}>
          {error}
        </Alert>
      )}

      {demo && (
        <Alert severity="info" sx={{ mt: 2 }}>
          <strong>演示案例 · {demoCase.title || ''}</strong> — 当前为只读回放，不能修改讨论、审批或重新生成。
          {demoScope ? ` ${demoScope}` : ''}{' '}
          {handoff?.url && (
            <a href={handoff.url} className="inline-link">
              {handoff.label || '下一步'}
            </a>
          )}
        </Alert>
      )}

      {runId && data && (
        <RequirementWorkspace
          key={runId}
          runId={runId}
          data={data}
          initialStage={stageHint}
          setPageError={setError}
          onSnapshot={applySnapshot}
          onRefreshSnapshot={() => refreshSnapshot(runIdRef.current)}
          onRunsRefresh={loadRuns}
        />
      )}
    </Box>
  )
}
