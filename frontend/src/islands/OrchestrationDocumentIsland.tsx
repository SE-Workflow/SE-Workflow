import { useCallback, useEffect, useRef, useState } from 'react'
import type { ChangeEvent } from 'react'
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  Snackbar,
  Stack,
  Typography,
} from '@mui/material'
import {
  getOrchestrationDocument,
  regenerateOrchestrationDocument,
  saveOrchestrationDocument,
  type AgentDocument,
  type SourceDesignLink,
} from '../api/orchestrationDocument'
import { MarkdownPreview } from './MarkdownPreview'

interface Props {
  planId: string
}

type ToastSeverity = 'success' | 'error' | 'info' | 'warning'

interface ToastState {
  message: string
  severity: ToastSeverity
}

function documentStateText(
  loading: boolean,
  error: string,
  dirty: boolean,
  agentDocument: AgentDocument | null,
) {
  if (loading) return { text: '正在读取编排文档…', color: 'text.secondary' }
  if (error) return { text: `文档读取失败：${error}`, color: 'error.main' }
  if (dirty) return { text: '有未保存修改', color: 'warning.main' }
  if (!agentDocument) return { text: '', color: 'text.secondary' }
  const generated = agentDocument.generated_at
    ? `生成于 ${agentDocument.generated_at}`
    : ''
  if (agentDocument.stale) {
    return {
      text: [generated, '任务图已修改，建议重新生成']
        .filter(Boolean)
        .join(' · '),
      color: 'warning.main',
    }
  }
  if (agentDocument.edited) {
    return {
      text: [
        generated,
        `已人工编辑 ${agentDocument.updated_at || ''}`.trim(),
      ]
        .filter(Boolean)
        .join(' · '),
      color: 'success.main',
    }
  }
  return { text: generated, color: 'success.main' }
}

export function OrchestrationDocumentIsland({ planId }: Props) {
  const [agentDocument, setAgentDocument] = useState<AgentDocument | null>(null)
  const [markdown, setMarkdown] = useState('')
  const [dirty, setDirty] = useState(false)
  const [readOnly, setReadOnly] = useState(false)
  const [sourceDesign, setSourceDesign] = useState<SourceDesignLink | null>(
    null,
  )
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [regenerating, setRegenerating] = useState(false)
  const [error, setError] = useState('')
  const [toast, setToast] = useState<ToastState | null>(null)
  const dirtyRef = useRef(false)
  const aliveRef = useRef(true)
  const loadSequence = useRef(0)
  const rootRef = useRef<HTMLElement | null>(null)

  const setDirtyState = useCallback((next: boolean) => {
    dirtyRef.current = next
    setDirty(next)
  }, [])

  const notify = useCallback((message: string, severity: ToastSeverity) => {
    setToast({ message, severity })
  }, [])

  const applyDocument = useCallback(
    (document: AgentDocument) => {
      setAgentDocument(document)
      setMarkdown(document.markdown || '')
      setDirtyState(false)
      setError('')
      window.dispatchEvent(
        new CustomEvent('se:result-document-updated', {
          detail: { planId, document },
        }),
      )
    },
    [planId, setDirtyState],
  )

  const loadDocument = useCallback(async () => {
    const sequence = ++loadSequence.current
    try {
      const payload = await getOrchestrationDocument(planId)
      if (!aliveRef.current || sequence !== loadSequence.current) return
      setReadOnly(payload.read_only)
      setSourceDesign(payload.source_design)
      applyDocument(payload.document)
    } catch (reason) {
      if (!aliveRef.current || sequence !== loadSequence.current) return
      setError(
        reason instanceof Error ? reason.message : '读取编排文档失败',
      )
    } finally {
      if (aliveRef.current && sequence === loadSequence.current) {
        setLoading(false)
      }
    }
  }, [planId, applyDocument])

  useEffect(() => {
    aliveRef.current = true
    return () => {
      aliveRef.current = false
      loadSequence.current += 1
    }
  }, [])

  useEffect(() => {
    // oxlint-disable-next-line react/set-state-in-effect
    void loadDocument()
  }, [loadDocument])

  useEffect(() => {
    function onPlanSaved(event: Event) {
      const detail = (event as CustomEvent<{ planId?: string }>).detail
      if (detail?.planId && detail.planId !== planId) return
      if (dirtyRef.current) return
      void loadDocument()
    }
    window.addEventListener('se:result-plan-saved', onPlanSaved)
    return () => window.removeEventListener('se:result-plan-saved', onPlanSaved)
  }, [planId, loadDocument])

  const handleSave = useCallback(async () => {
    if (readOnly) {
      notify('演示案例为只读回放，不能修改内容。', 'error')
      return false
    }
    if (saving || regenerating) return false
    if (!markdown.trim()) {
      notify('文档内容不能为空', 'error')
      return false
    }
    setSaving(true)
    try {
      const response = await saveOrchestrationDocument(planId, markdown)
      applyDocument(response.document)
      notify('编排文档已保存', 'success')
      return true
    } catch (reason) {
      notify(
        `文档保存失败：${reason instanceof Error ? reason.message : '网络错误'}`,
        'error',
      )
      return false
    } finally {
      setSaving(false)
    }
  }, [applyDocument, markdown, notify, planId, readOnly, regenerating, saving])

  const handleRegenerate = useCallback(async () => {
    if (readOnly) {
      notify('演示案例为只读回放，不能修改内容。', 'error')
      return
    }
    if (saving || regenerating) return
    if (!window.confirm('重新生成会覆盖当前文档内容，确定继续吗？')) return
    setRegenerating(true)
    try {
      const response = await regenerateOrchestrationDocument(planId)
      applyDocument(response.document)
      notify('已按当前任务图重新生成文档', 'success')
    } catch (reason) {
      notify(
        `重新生成失败：${reason instanceof Error ? reason.message : '网络错误'}`,
        'error',
      )
    } finally {
      setRegenerating(false)
    }
  }, [applyDocument, notify, planId, readOnly, regenerating, saving])

  useEffect(() => {
    function onBeforeUnload(event: BeforeUnloadEvent) {
      if (!dirtyRef.current) return
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', onBeforeUnload)
    return () => window.removeEventListener('beforeunload', onBeforeUnload)
  }, [])

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (
        !(event.ctrlKey || event.metaKey) ||
        event.key.toLowerCase() !== 's'
      ) {
        return
      }
      const pane = rootRef.current?.closest<HTMLElement>('#pane-document')
      if (pane?.hidden) return
      event.preventDefault()
      void handleSave()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [handleSave])

  function handleEditorChange(event: ChangeEvent<HTMLTextAreaElement>) {
    setMarkdown(event.target.value)
    setDirtyState(true)
  }

  function handleDownload() {
    const blob = new Blob([markdown], {
      type: 'text/markdown;charset=utf-8',
    })
    const url = URL.createObjectURL(blob)
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = `agent-work-document-${planId}.md`
    document.body.appendChild(anchor)
    anchor.click()
    anchor.remove()
    URL.revokeObjectURL(url)
    notify('已导出 Markdown 文档', 'success')
  }

  const state = documentStateText(loading, error, dirty, agentDocument)

  return (
    <Card
      component="section"
      id="orchestration-document"
      ref={rootRef}
      aria-labelledby="orchestration-document-title"
      sx={{ boxShadow: '0 10px 30px rgba(15, 23, 42, .08)' }}
    >
      <CardContent sx={{ p: { xs: 2.5, md: 3.5 } }}>
        <Stack
          direction={{ xs: 'column', lg: 'row' }}
          spacing={2}
          sx={{
            alignItems: { xs: 'flex-start', lg: 'flex-start' },
            justifyContent: 'space-between',
          }}
        >
          <Box sx={{ maxWidth: 780 }}>
            <Typography
              variant="overline"
              color="primary"
              sx={{ fontWeight: 700, letterSpacing: 1.2 }}
            >
              AGENT WORK DOCUMENT
            </Typography>
            <Typography
              variant="h5"
              component="h2"
              id="orchestration-document-title"
              sx={{ fontWeight: 650 }}
            >
              Agent 编排任务文档
            </Typography>
            <Typography
              variant="body2"
              color="text.secondary"
              sx={{ mt: 0.75, lineHeight: 1.75 }}
            >
              按 Agent 汇总每个子 Agent
              的工作任务、依赖、计划时间、验收标准与交接关系。文档可直接编辑，保存后会随方案一起持久化。
            </Typography>
          </Box>
          <Stack
            direction="row"
            spacing={1}
            useFlexGap
            sx={{ flexWrap: 'wrap', alignItems: 'center' }}
          >
            {sourceDesign?.url && (
              <Button
                component="a"
                href={sourceDesign.url}
                variant="text"
              >
                下载来源设计 {sourceDesign.label}
              </Button>
            )}
            {!readOnly && (
              <Button
                variant="outlined"
                onClick={() => void handleRegenerate()}
                disabled={saving || regenerating}
              >
                {regenerating ? '正在生成…' : '重新生成'}
              </Button>
            )}
            <Button variant="outlined" onClick={handleDownload}>
              导出 Markdown
            </Button>
            {!readOnly && (
              <Button
                variant="contained"
                onClick={() => void handleSave()}
                disabled={saving || regenerating}
              >
                {saving ? '正在保存…' : '保存文档'}
              </Button>
            )}
          </Stack>
        </Stack>

        <Typography
          variant="caption"
          sx={{ display: 'block', minHeight: 18, my: 1.25, color: state.color }}
        >
          {state.text}
        </Typography>

        {error && (
          <Alert severity="error" sx={{ mb: 1.5 }}>
            文档读取失败：{error}
          </Alert>
        )}

        {loading ? (
          <Box sx={{ py: 5, textAlign: 'center' }}>
            <Typography color="text.secondary">
              正在读取编排文档…
            </Typography>
          </Box>
        ) : (
          <>
            <Box
              sx={{
                display: 'grid',
                gridTemplateColumns: {
                  xs: 'minmax(0, 1fr)',
                  md: 'minmax(0, 1fr) minmax(0, 1fr)',
                },
                gap: 2,
              }}
            >
              <Box
                sx={{
                  display: 'flex',
                  flexDirection: 'column',
                  minWidth: 0,
                  overflow: 'hidden',
                  border: 1,
                  borderColor: 'divider',
                  borderRadius: 2,
                }}
              >
                <Box
                  sx={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                    gap: 1,
                    px: 1.75,
                    py: 1.1,
                    bgcolor: 'action.hover',
                    borderBottom: 1,
                    borderColor: 'divider',
                  }}
                >
                  <Typography variant="caption" sx={{ fontWeight: 700 }}>
                    Markdown 编辑
                  </Typography>
                  <Typography variant="caption" color="text.secondary">
                    {markdown.length} 字符
                  </Typography>
                </Box>
                <Box
                  component="textarea"
                  aria-label="Agent 编排任务文档编辑器"
                  spellCheck={false}
                  readOnly={readOnly}
                  value={markdown}
                  onChange={handleEditorChange}
                  sx={{
                    display: 'block',
                    width: '100%',
                    flex: 1,
                    height: 'clamp(480px, 60vh, 720px)',
                    boxSizing: 'border-box',
                    p: 2,
                    border: 0,
                    outline: 'none',
                    resize: 'vertical',
                    bgcolor: readOnly ? 'action.hover' : '#fbfcff',
                    color: 'text.primary',
                    fontFamily:
                      'Consolas, "SFMono-Regular", Menlo, monospace',
                    fontSize: 12.5,
                    lineHeight: 1.75,
                    '&:focus': { bgcolor: '#fff' },
                  }}
                />
              </Box>

              <Box
                sx={{
                  display: 'flex',
                  flexDirection: 'column',
                  minWidth: 0,
                  overflow: 'hidden',
                  border: 1,
                  borderColor: 'divider',
                  borderRadius: 2,
                }}
              >
                <Box
                  sx={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                    gap: 1,
                    px: 1.75,
                    py: 1.1,
                    bgcolor: 'action.hover',
                    borderBottom: 1,
                    borderColor: 'divider',
                  }}
                >
                  <Typography variant="caption" sx={{ fontWeight: 700 }}>
                    预览
                  </Typography>
                  <Typography variant="caption" color="text.secondary">
                    轻量 Markdown 渲染
                  </Typography>
                </Box>
                <Box
                  sx={{
                    flex: 1,
                    height: 'clamp(480px, 60vh, 720px)',
                    overflow: 'auto',
                    p: '16px 20px',
                    color: 'text.primary',
                    fontSize: 13,
                    lineHeight: 1.75,
                    bgcolor: '#fff',
                  }}
                >
                  <MarkdownPreview markdown={markdown} />
                </Box>
              </Box>
            </Box>
            <Typography
              variant="caption"
              color="text.secondary"
              sx={{ display: 'block', mt: 1.25 }}
            >
              提示：保存文档不会改变任务图；如果任务图已修改，建议点「重新生成」再用编辑后的版本覆盖。
            </Typography>
          </>
        )}
      </CardContent>

      <Snackbar
        open={Boolean(toast)}
        autoHideDuration={4000}
        onClose={() => setToast(null)}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'center' }}
      >
        {toast ? (
          <Alert
            severity={toast.severity}
            variant="filled"
            onClose={() => setToast(null)}
          >
            {toast.message}
          </Alert>
        ) : undefined}
      </Snackbar>
    </Card>
  )
}
