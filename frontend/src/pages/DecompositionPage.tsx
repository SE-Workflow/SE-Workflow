import {
  useEffect,
  useState,
  type FormEvent,
} from 'react'
import { useSearchParams } from 'react-router-dom'
import {
  Accordion,
  AccordionDetails,
  AccordionSummary,
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  Chip,
  CircularProgress,
  Stack,
  Typography,
} from '@mui/material'
import {
  getDecompositionContext,
  type DecompositionContext,
} from '../api/decomposition'
import {
  createM5Workflow,
  isM5WorkflowId,
  runM5Action,
} from '../api/m5Workflow'

interface SavedAttempt {
  status?: string
  url?: string
  requestId?: string
  workflowId?: string
}

interface FormState {
  requestId: string
  saved: SavedAttempt | null
  title: string
  statusText: string
  buttonVisible: boolean
  buttonLabel: string
  busy: boolean
  redirectTarget: string | null
}

function safeResultTarget(value: string | undefined): string | null {
  if (!value) return null
  try {
    const target = new URL(value, window.location.href)
    const match = target.pathname.match(/^\/result\/([^/]+)\/?$/)
    if (
      target.origin !== window.location.origin ||
      !match ||
      !isM5WorkflowId(match[1])
    ) {
      return null
    }
    return `${target.origin}${target.pathname.replace(/\/$/, '')}`
  } catch {
    return null
  }
}

function readSaved(key: string): SavedAttempt | null {
  try {
    const value = JSON.parse(window.sessionStorage.getItem(key) || 'null')
    return value && typeof value === 'object' ? value : null
  } catch {
    return null
  }
}

function writeSaved(key: string, value: SavedAttempt) {
  try {
    window.sessionStorage.setItem(key, JSON.stringify(value))
  } catch {
    // Storage may be disabled; keep the page usable.
  }
}

function initialStatus(context: DecompositionContext): string {
  if (!context.handoff) {
    return '当前需求版本没有已审批的设计（SDD）。请前往任务分解与编排页粘贴或载入模块 1 SDD 标准文档后再生成 M5 V2 任务计划。'
  }
  if (context.handoff.run_mode === 'mock') {
    return '将通过 M5 V2 正式工作流使用 Mock 配置生成任务图、独立审查与 15 阶段任务编排。'
  }
  return '提交后通过 M5 V2 正式工作流校验模块 1 SDD，并调用大模型生成任务图、独立审查与 15 阶段任务编排。'
}

function initialFormState(context: DecompositionContext): FormState {
  const key = `task-generation:${context.source}:${context.design_version || ''}`
  const saved = readSaved(key)
  const redirectTarget =
    saved?.status === 'completed' ? safeResultTarget(saved.url) : null
  const requestId = saved?.requestId || context.request_id
  if (redirectTarget) {
    return {
      requestId,
      saved,
      title: '任务计划已生成',
      statusText: '正在打开任务分解工作台…',
      buttonVisible: false,
      buttonLabel: '',
      busy: false,
      redirectTarget,
    }
  }
  if (!context.handoff) {
    return {
      requestId,
      saved: null,
      title: '缺少已审批的设计规格',
      statusText: initialStatus(context),
      buttonVisible: false,
      buttonLabel: '',
      busy: false,
      redirectTarget: null,
    }
  }
  if (saved) {
    return {
      requestId,
      saved,
      title: '这份规格已发起过任务分解',
      statusText: '之前的请求可能仍在处理中。确认结束后，可以重新尝试生成。',
      buttonVisible: true,
      buttonLabel: '重新尝试生成',
      busy: false,
      redirectTarget: null,
    }
  }
  return {
    requestId,
    saved: null,
    title: '生成任务计划',
    statusText: initialStatus(context),
    buttonVisible: true,
    buttonLabel: '开始任务分解',
    busy: false,
    redirectTarget: null,
  }
}

function DecompositionForm({ context }: { context: DecompositionContext }) {
  const storageKey = `task-generation:${context.source}:${context.design_version || ''}`
  const [state, setState] = useState<FormState>(() =>
    initialFormState(context),
  )

  useEffect(() => {
    document.title = `任务分解 · ${context.product_name}`
  }, [context.product_name])

  useEffect(() => {
    if (state.redirectTarget) {
      window.location.replace(state.redirectTarget)
    }
  }, [state.redirectTarget])

  const handleGenerate = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (state.busy || !context.handoff) return
    if (
      state.saved &&
      !window.confirm('确认前一次请求已经结束，再重新尝试生成。')
    ) {
      return
    }
    const requestId = state.requestId
    writeSaved(storageKey, { status: 'running', requestId })
    setState((current) => ({
      ...current,
      busy: true,
      buttonVisible: false,
      saved: { status: 'running', requestId },
    }))
    try {
      const payload: Record<string, unknown> = {
        run_id: context.run_id,
        version: context.version,
        project_name: context.product_name,
      }
      if (context.design_version) {
        payload.design_version = context.design_version
      }
      const handleQueueWait = (attempt: number, maxAttempts: number) => {
        setState((current) => ({
          ...current,
          statusText: `生成服务忙，正在排队等待空余槽位（第 ${attempt}/${maxAttempts} 次重试）…`,
        }))
      }
      let row = await createM5Workflow(payload, {
        async: true,
        generate: true,
        onQueueWait: handleQueueWait,
      })
      if (row.problem) {
        throw new Error(
          row.problem.detail || row.problem.cause || 'M5 V2 工作流创建失败。',
        )
      }
      if (row.status === 'ready') {
        row = await runM5Action(
          row.id,
          {
            action: 'generate',
            sequence: row.sequence,
          },
          { async: true, onQueueWait: handleQueueWait },
        )
        if (row.problem) {
          throw new Error(
            row.problem.detail || row.problem.cause || 'M5 V2 任务图生成失败。',
          )
        }
      }
      if (!isM5WorkflowId(row.id)) {
        throw new Error('生成结果的计划编号无效，请重试。')
      }
      const targetUrl = new URL(`/result/${row.id}`, window.location.href)
      if (targetUrl.origin !== window.location.origin) {
        throw new Error('生成结果的跳转地址无效，请重试。')
      }
      const target = targetUrl.href
      writeSaved(storageKey, {
        status: 'completed',
        url: target,
        requestId,
        workflowId: row.id,
      })
      setState((current) => ({
        ...current,
        busy: false,
        saved: {
          status: 'completed',
          url: target,
          requestId,
          workflowId: row.id,
        },
        redirectTarget: target,
      }))
      return
    } catch (reason) {
      const message =
        reason instanceof Error ? reason.message : '网络错误'
      const saved = { status: 'uncertain', requestId }
      writeSaved(storageKey, saved)
      setState((current) => ({
        ...current,
        busy: false,
        title: '任务计划尚未生成',
        statusText: `${message} 请修正输入后重新尝试；若工作流已创建，可到任务工作台列表中继续处理。`,
        buttonVisible: true,
        buttonLabel: '重新尝试生成',
        saved,
        redirectTarget: null,
      }))
    }
  }

  return (
    <Box>
      <Box
        sx={{
          display: 'flex',
          flexWrap: 'wrap',
          alignItems: 'flex-start',
          justifyContent: 'space-between',
          gap: 2,
          mb: 3,
        }}
      >
        <Box sx={{ maxWidth: 860 }}>
          <Typography
            variant="overline"
            sx={{ color: 'primary.main', fontWeight: 700, letterSpacing: 1.6 }}
          >
            M5 V2 · 任务分解 + 编排
          </Typography>
          <Typography
            component="h1"
            variant="h3"
            sx={{
              mt: 0.5,
              fontSize: { xs: 32, md: 44 },
              fontWeight: 600,
              letterSpacing: '-1.2px',
              overflowWrap: 'anywhere',
            }}
          >
            {context.product_name}
          </Typography>
          <Typography
            color="text.secondary"
            sx={{ mt: 1.25, fontSize: 15, lineHeight: 1.8 }}
          >
            {context.handoff
              ? `已加载设计 ${context.handoff.design_artifact_id} 与需求 ${context.handoff.requirements_artifact_id} · 输入标准：模块 1 SDD`
              : `已加载确认的需求规格 v${context.spec_version} · 尚未关联已审批设计（SDD）`}
          </Typography>
        </Box>
        <Button
          component="a"
          href={context.manual_url}
          variant="outlined"
        >
          手动输入模块 1 SDD
        </Button>
      </Box>

      <Stack
        direction="row"
        spacing={1}
        useFlexGap
        sx={{ mb: 2.5, flexWrap: 'wrap' }}
      >
        <Chip label="任务分解 · M5 V2" color="primary" />
        <Chip label="工作流程图 · V2 生成后可用" variant="outlined" />
        <Chip label="编排文档 · V2 生成后可用" variant="outlined" />
      </Stack>

      <Card>
        <CardContent sx={{ p: { xs: 2.5, md: 3.5 } }}>
          <Typography
            id="generation-title"
            component="h2"
            variant="h5"
            sx={{ fontWeight: 700 }}
          >
            {state.title}
          </Typography>
          <Typography
            id="generation-status"
            role="status"
            sx={{ mt: 1.25, color: 'text.secondary', lineHeight: 1.75 }}
          >
            {state.statusText}
          </Typography>

          {context.handoff?.design_modules.length ? (
            <Accordion
              disableGutters
              elevation={0}
              sx={{
                mt: 2,
                border: 1,
                borderColor: 'divider',
                borderRadius: 2,
                '&::before': { display: 'none' },
              }}
            >
              <AccordionSummary expandIcon={<span aria-hidden>▾</span>}>
                <Typography sx={{ fontWeight: 650 }}>
                  设计模块与需求编号
                </Typography>
              </AccordionSummary>
              <AccordionDetails>
                <Box component="ul" sx={{ m: 0, pl: 2.5 }}>
                  {context.handoff.design_modules.map((module) => (
                    <li key={module.design_id}>
                      <Typography variant="body2">
                        {module.design_id} · {module.name} ·{' '}
                        {module.requirement_ids.join('、')}
                      </Typography>
                    </li>
                  ))}
                </Box>
              </AccordionDetails>
            </Accordion>
          ) : null}

          {!context.handoff ? (
            <Alert severity="info" sx={{ mt: 2 }}>
              当前历史需求没有已审批的设计。请前往任务分解与编排页粘贴或载入模块 1 SDD
              标准文档（design-v001 格式），系统会通过 M5 V2 正式工作流生成任务图与编排。
            </Alert>
          ) : null}

          <Box
            component="form"
            id="generation-form"
            onSubmit={(event) => void handleGenerate(event)}
            sx={{ mt: 2.5 }}
          >
            {state.busy || state.redirectTarget ? (
              <CircularProgress size={24} aria-label="正在生成任务计划" />
            ) : state.buttonVisible ? (
              <Button
                id="generation-retry"
                type="submit"
                variant="contained"
                disabled={state.busy}
              >
                {state.buttonLabel}
              </Button>
            ) : !context.handoff ? (
              <Button
                component="a"
                href={context.manual_url}
                variant="contained"
              >
                前往任务分解与编排粘贴 SDD
              </Button>
            ) : null}
          </Box>
          <Button
            component="a"
            href={context.source_url}
            variant="text"
            sx={{ mt: 1.5 }}
          >
            查看来源规格
          </Button>
        </CardContent>
      </Card>
    </Box>
  )
}

export function DecompositionPage() {
  const [searchParams] = useSearchParams()
  const runId = searchParams.get('run') || ''
  const version = searchParams.get('version') || ''
  const design = searchParams.get('design') || undefined
  const hasSourceParams = Boolean(runId.trim() && version.trim())
  const contextKey = `${runId}:${version}:${design || ''}`
  const [state, setState] = useState<{
    key: string
    context?: DecompositionContext
    error?: string
  } | null>(null)
  const [reloadKey, setReloadKey] = useState(0)

  useEffect(() => {
    if (!hasSourceParams) {
      document.title = '任务分解 · SE Workflow Studio'
      return
    }
    let active = true
    getDecompositionContext(runId, version, design)
      .then((context) => {
        if (!active) return
        setState({ key: contextKey, context })
      })
      .catch((reason: unknown) => {
        if (!active) return
        setState({
          key: contextKey,
          error:
            reason instanceof Error
              ? reason.message
              : '任务分解上下文加载失败。',
        })
      })
    return () => {
      active = false
    }
  }, [hasSourceParams, runId, version, design, contextKey, reloadKey])

  if (!hasSourceParams) {
    return (
      <Box sx={{ maxWidth: 860 }}>
        <Typography
          variant="overline"
          color="primary"
          sx={{ fontWeight: 700, letterSpacing: 1.6 }}
        >
          M5 V2 · 任务分解 + 编排
        </Typography>
        <Typography
          component="h1"
          variant="h4"
          sx={{ mt: 0.5, mb: 2, fontWeight: 650 }}
        >
          任务分解
        </Typography>
        <Card>
          <CardContent sx={{ p: { xs: 2.5, md: 3.5 } }}>
            <Typography component="h2" variant="h6" sx={{ fontWeight: 650 }}>
              请选择已审批的设计规格，或直接粘贴 SDD 文档
            </Typography>
            <Typography
              color="text.secondary"
              sx={{ mt: 1.25, lineHeight: 1.8 }}
            >
              本页用于承接模块 1（需求与设计）审批完成后的自动交接。如需直接粘贴或载入模块 1
              SDD 标准文档（design-v001.md）生成 M5 V2 任务计划，请前往「任务分解与编排」页；
              如需从想法开始形成规格，请先前往「需求与规格」页。
            </Typography>
            <Stack
              direction={{ xs: 'column', sm: 'row' }}
              spacing={1.5}
              sx={{ mt: 2.5 }}
            >
              <Button component="a" href="/tools/planner" variant="contained">
                前往任务分解与编排
              </Button>
              <Button component="a" href="/requirements" variant="outlined">
                前往需求与规格
              </Button>
            </Stack>
          </CardContent>
        </Card>
      </Box>
    )
  }

  const current = state?.key === contextKey ? state : null

  if (!current) {
    return (
      <Box sx={{ display: 'grid', placeItems: 'center', py: 8 }}>
        <CircularProgress size={28} />
        <Typography color="text.secondary" sx={{ mt: 1 }}>
          正在读取已审批的需求与设计…
        </Typography>
      </Box>
    )
  }

  if (current.error) {
    return (
      <Box sx={{ maxWidth: 860 }}>
        <Typography
          variant="overline"
          color="primary"
          sx={{ fontWeight: 700, letterSpacing: 1.6 }}
        >
          M5 V2 · 任务分解 + 编排
        </Typography>
        <Typography
          component="h1"
          variant="h4"
          sx={{ mt: 0.5, mb: 2, fontWeight: 650 }}
        >
          任务分解
        </Typography>
        <Alert
          severity="error"
          action={
            <Button
              size="small"
              onClick={() => {
                setState(null)
                setReloadKey((value) => value + 1)
              }}
            >
              重试
            </Button>
          }
        >
          {current.error}
        </Alert>
        <Button component="a" href="/requirements" sx={{ mt: 2 }}>
          返回需求与规格
        </Button>
      </Box>
    )
  }

  if (!current.context) return null
  return <DecompositionForm key={contextKey} context={current.context} />
}