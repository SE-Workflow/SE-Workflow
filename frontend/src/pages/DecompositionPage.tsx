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
  generateDecomposition,
  getDecompositionContext,
  type DecompositionContext,
} from '../api/decomposition'

interface SavedAttempt {
  status?: string
  url?: string
  requestId?: string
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
    if (
      target.origin !== window.location.origin ||
      !target.pathname.startsWith('/result/')
    ) {
      return null
    }
    return target.href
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
  if (context.handoff?.run_mode === 'mock') {
    return 'Mock 将根据这份设计在本地生成任务分解与编排（不调用模型）。'
  }
  return '提交时在进程内完成 Spec2Plan 任务分解与资源受限排期，不调用大模型。'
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
      statusText: '正在打开任务分解结果…',
      buttonVisible: false,
      buttonLabel: '',
      busy: false,
      redirectTarget,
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
    if (state.busy) return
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
      const result = await generateDecomposition({
        source: context.source,
        request_id: requestId,
        design_version: context.design_version || undefined,
      })
      const targetUrl = new URL(result.redirect, window.location.href)
      if (
        targetUrl.origin !== window.location.origin ||
        !targetUrl.pathname.startsWith('/result/')
      ) {
        throw new Error('生成结果的跳转地址无效，请重试。')
      }
      targetUrl.hash = 'decompose'
      const target = targetUrl.href
      writeSaved(storageKey, { status: 'completed', url: target, requestId })
      setState((current) => ({
        ...current,
        busy: false,
        saved: { status: 'completed', url: target, requestId },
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
        statusText: `${message} 网络中断时后台可能仍在处理，请先核对结果，避免重复调用。`,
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
            M5 · 任务分解 + Spec2Plan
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
              ? `已加载设计 ${context.handoff.design_artifact_id} 与需求 ${context.handoff.requirements_artifact_id}`
              : `已加载确认的需求规格 v${context.spec_version}`}
          </Typography>
        </Box>
        <Button
          component="a"
          href={context.manual_url}
          variant="outlined"
        >
          手动输入任务需求
        </Button>
      </Box>

      <Stack
        direction="row"
        spacing={1}
        useFlexGap
        sx={{ mb: 2.5, flexWrap: 'wrap' }}
      >
        <Chip label="任务分解" color="primary" />
        <Chip label="工作流程图 · 等待生成" variant="outlined" />
        <Chip label="编排文档 · 等待生成" variant="outlined" />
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

          <Box
            component="form"
            id="generation-form"
            onSubmit={(event) => void handleGenerate(event)}
            sx={{ mt: 2.5 }}
          >
            {state.buttonVisible ? (
              <Button
                id="generation-retry"
                type="submit"
                variant="contained"
                disabled={state.busy}
              >
                {state.buttonLabel}
              </Button>
            ) : (
              <CircularProgress size={24} aria-label="正在生成任务计划" />
            )}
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
  const contextKey = `${runId}:${version}:${design || ''}`
  const [state, setState] = useState<{
    key: string
    context?: DecompositionContext
    error?: string
  } | null>(null)
  const [reloadKey, setReloadKey] = useState(0)

  useEffect(() => {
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
  }, [runId, version, design, contextKey, reloadKey])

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
          M5 · 任务分解 + Spec2Plan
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
