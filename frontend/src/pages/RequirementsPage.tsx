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
  ToggleButton,
  ToggleButtonGroup,
  Typography,
} from '@mui/material'
import {
  createRequirementRun,
  getRequirementExample,
  getRequirementRuns,
  getRequirementSnapshot,
  type AnalysisProfile,
  type RequirementRun,
  type RequirementInput,
  type RequirementsSnapshot,
} from '../api/requirements'
import { RequirementWorkspace } from './requirements/RequirementWorkspace'
import { InputPicker } from './requirements/InputPicker'
import { GuidedStages } from './requirements/GuidedOverview'
import { PROFILE_NAMES } from './requirements/helpers'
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
  const [profile, setProfile] = useState<AnalysisProfile | 'auto'>('auto')
  const [advanced, setAdvanced] = useState(Boolean(initialStage))
  const [creating, setCreating] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [inputs, setInputs] = useState<RequirementInput[]>([])
  const documents = inputs.filter((item) => item.source === 'document')
  const project = inputs.find((item) => item.source !== 'document')
  const requestIdRef = useRef<string | undefined>(undefined)
  const runIdRef = useRef(initialHash)
  const dataRef = useRef<RequirementsSnapshot | null>(null)

  useEffect(() => {
    document.title = '需求与规格 · SE Workflow Studio'
  }, [])

  const applySnapshot = useCallback((next: RequirementsSnapshot) => {
    if (next.state.run_id && next.state.run_id !== runIdRef.current) return
    if (dataRef.current && next.state.revision < dataRef.current.state.revision) return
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
    setCreateOpen(!next)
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
    if (creating || uploading) return
    setCreating(true)
    setError('')
    try {
      if (!requestIdRef.current) requestIdRef.current = newRequestId()
      const result = await createRequirementRun({
        idea: idea.trim(),
        mode,
        profile: profile === 'auto' ? null : profile,
        document_ids: documents.map((item) => item.input_id),
        project_id: project?.input_id,
        project_kind: project ? 'existing' : 'new',
        request_id: requestIdRef.current,
      })
      requestIdRef.current = undefined
      runIdRef.current = result.run_id
      setRunId(result.run_id)
      dataRef.current = null
      setData(null)
      setCreateOpen(false)
      setInputs([])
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
  const guided = !advanced && (!data || data.profile === 'core')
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
        <Stack direction="row" spacing={1} useFlexGap sx={{ flexWrap: 'wrap' }}>
          {(!data || data.profile === 'core') && (
            <ToggleButtonGroup
              aria-label="工作台视图"
              exclusive
              value={advanced ? 'advanced' : 'guided'}
              onChange={(_, value) => {
                if (value) setAdvanced(value === 'advanced')
              }}
              size="small"
              color="primary"
            >
              <ToggleButton value="guided">引导视图</ToggleButton>
              <ToggleButton value="advanced">高级视图</ToggleButton>
            </ToggleButtonGroup>
          )}
          {!demo && (
            <Button
              variant="outlined"
              onClick={() => setCreateOpen((previous) => !previous)}
            >
              ＋ 新建需求流程
            </Button>
          )}
        </Stack>
      </Box>

      {!demo && createOpen && (
        <Card sx={{ mb: 2.5 }}>
          <CardContent sx={{ p: { xs: 2.5, md: 3 } }}>
            {guided && <GuidedStages />}
            <Box component="form" onSubmit={handleCreate}>
              <Box
                sx={{
                  display: 'grid',
                  gridTemplateColumns: { xs: 'minmax(0, 1fr)', md: 'minmax(0, 1.4fr) minmax(300px, .6fr)' },
                  gap: 2.5,
                }}
              >
                <Box sx={{ minWidth: 0 }}>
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
                  required={!documents.length}
                  placeholder={project ? '描述希望对已有项目做哪些改动' : '描述目标、用户、首版范围、约束和验收条件'}
                  slotProps={{ htmlInput: { maxLength: 20000 } }}
                  fullWidth
                />
                <InputPicker inputs={inputs} setUploading={setUploading} disabled={uploading || creating}
                  model={mode === 'model'} onChange={(next) => {
                    setInputs(next)
                    resetRequestId()
                  }} />
                </Box>
                <Box>
                  <TextField
                    select
                    label="分析深度"
                    value={profile}
                    onChange={(event) => {
                      setProfile(event.target.value as typeof profile)
                      resetRequestId()
                    }}
                    fullWidth
                    sx={{ mb: 2 }}
                    helperText={{
                      auto: '根据描述长度、约束和风险选择，可在这里手动指定。',
                      quick: '聚焦核心议题，保留必要的评审与确认。',
                      standard: '按常规范围讨论目标、方案和验收条件。',
                      rigorous: '扩展讨论范围，并额外复核需求内容。',
                    }[profile]}
                  >
                    <MenuItem value="auto">自动选择</MenuItem>
                    {Object.entries(PROFILE_NAMES).map(([key, label]) => (
                      <MenuItem key={key} value={key}>{label}</MenuItem>
                    ))}
                  </TextField>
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
                    <Button type="submit" variant="contained" disabled={creating || uploading}>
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

      {(!guided || !data) && <Typography
        id="next-step-help"
        variant="body2"
        color="text.secondary"
        sx={{ mt: 1.5, lineHeight: 1.8 }}
      >
        {nextStepHelp}
      </Typography>}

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
          guided={guided}
          onAdvanced={() => setAdvanced(true)}
          setPageError={setError}
          onSnapshot={applySnapshot}
          onRefreshSnapshot={() => refreshSnapshot(runIdRef.current)}
          onRunsRefresh={loadRuns}
        />
      )}
    </Box>
  )
}
