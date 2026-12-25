import type { FormEvent } from 'react'
import { useEffect, useRef, useState } from 'react'
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  Chip,
  MenuItem,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableRow,
  TextField,
  Typography,
} from '@mui/material'
import {
  getRequirementArtifact,
  getRequirementEvents,
  respondRequirementRun,
  resumeRequirementRun,
  uploadRequirementInput,
  type JsonRecord,
  type RequirementsSnapshot,
  type RequirementArtifactDocument,
  type RequirementGate,
} from '../../api/requirements'
import {
  ACTION_LABELS,
  IDEA_FIELDS,
  STAGE_NAMES,
  STATUS_LABELS,
  clarificationEntries,
  clarificationNote,
  dataChoiceNote,
  dataChoicePayload,
  decisionPanelHtml,
  ideaQuestions,
  liveDiscussionHtml,
  markdownHtml,
  pendingDataNeeds,
  prettyHtml,
  reviewIssuesHtml,
  type ClarificationDraft,
  type DataChoiceAction,
  type DataChoiceDraft,
  type DataNeedRecord,
} from './helpers'
import { RequirementIdeaDetail } from './RequirementIdeaDetail'
import { GuidedOverview, GuidedSummary } from './GuidedOverview'

interface Props {
  guided: boolean
  onAdvanced: () => void
  runId: string
  data: RequirementsSnapshot
  initialStage: string
  setPageError: (message: string) => void
  onSnapshot: (next: RequirementsSnapshot) => void
  onRefreshSnapshot: () => Promise<void> | void
  onRunsRefresh: () => Promise<void> | void
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : '未知错误'
}

function currentColor(kind: string): 'primary' | 'secondary' {
  return kind === 'design' ? 'secondary' : 'primary'
}

export function RequirementWorkspace({
  guided,
  onAdvanced,
  runId,
  data,
  initialStage,
  setPageError,
  onSnapshot,
  onRefreshSnapshot,
  onRunsRefresh,
}: Props) {
  const core = data.profile === 'core'
  const state = data.state
  const actions = (data.actions || []).filter((item) => !guided || item !== 'edit-artifact')
  const currentStage = data.stages.find((stage) => stage.active)
  const caption = currentStage
    ? `${STAGE_NAMES[currentStage.kind] || currentStage.kind} · ${STATUS_LABELS[currentStage.status] || currentStage.status}`
    : state.stage
  const title =
    state.specs?.at(-1)?.overview?.product_name ||
    state.brief?.fields?.title?.[0]?.value ||
    String(state.raw_idea || '').slice(0, 80) ||
    '未命名流程'
  const summary = `${state.meeting?.transcript?.length || 0} 条发言 · ${state.proposals?.length || 0} 版方案 · ${state.specs?.length || 0} 版需求 · ${state.designs?.length || 0} 版设计`
  const clarified = (state.human_decisions || []).some(
    (entry: any) => entry.action === 'clarify',
  )
  const rechecking =
    clarified && data.busy && state.stage === 'IDEA_CLARIFICATION'
  const ideaRows = ideaQuestions(state.brief)
  const dataNeeds = (state.data_needs || []) as DataNeedRecord[]
  const pendingData = pendingDataNeeds(dataNeeds)
  const pending =
    clarified && !rechecking
      ? ideaRows.reduce((total, row) => total + row.questions.length, 0) + pendingData.length
      : 0

  const [selectedTab, setSelectedTab] = useState(
    initialStage || currentStage?.kind || 'idea',
  )
  const [manualTab, setManualTab] = useState(Boolean(initialStage))
  const [selectedVersions, setSelectedVersions] = useState<
    Record<string, number | undefined>
  >({})
  const [preview, setPreview] = useState<RequirementArtifactDocument | null>(
    null,
  )
  const [previewFor, setPreviewFor] = useState('')
  const [detailErrorFor, setDetailErrorFor] = useState('')
  const [detailErrorMessage, setDetailErrorMessage] = useState('')
  const [events, setEvents] = useState<JsonRecord[]>([])
  const [eventsFor, setEventsFor] = useState('')
  // A running snapshot may only offer cancel. Never carry that default into a new gate.
  const [actionChoice, setActionChoice] = useState({ gate: '', value: '' })
  const [actor, setActor] = useState('')
  const [note, setNote] = useState('')
  const [versionValue, setVersionValue] = useState('')
  const [issueValue, setIssueValue] = useState('')
  const [artifactDraft, setArtifactDraft] = useState('')
  const [draftGate, setDraftGate] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [resuming, setResuming] = useState(false)
  const [resumeLimit, setResumeLimit] = useState('')
  const [clarification, setClarification] =
    useState<ClarificationDraft | null>(null)
  const [uploadingData, setUploadingData] = useState<string | null>(null)
  const [openQuestions, setOpenQuestions] = useState<Set<string>>(new Set())
  const [finalTab, setFinalTab] = useState('design')
  const completed = state.stage === 'COMPLETED'
  const tab = guided
    ? completed ? finalTab : data.gate?.kind || currentStage?.kind || 'idea'
    : manualTab ? selectedTab : currentStage?.kind || selectedTab

  const clarificationRef = useRef<ClarificationDraft | null>(null)
  const noteRef = useRef<HTMLTextAreaElement | null>(null)
  const artifactEditorRef = useRef<HTMLTextAreaElement | null>(null)
  const resumeInputRef = useRef<HTMLInputElement | null>(null)

  const recordKey = (gate: RequirementGate | null) =>
    gate ? `${runId}/${gate.artifact_id}/${gate.revision}` : ''
  const currentGateKey = recordKey(data.gate)
  const actionKey = currentGateKey || state.stage
  const setSelectedAction = (value: string) => setActionChoice({ gate: actionKey, value })
  const action = actionChoice.gate === actionKey && actions.includes(actionChoice.value)
    ? actionChoice.value
    : actions[0] || ''
  const versions: any[] = core
    ? (state.artifacts || [])
        .filter((item: any) => item.kind === tab)
        .reverse()
    : tab === 'requirements'
      ? [...(state.specs || [])].reverse()
      : []
  const selectedVersion = guided
    ? data.gate?.kind === tab ? data.gate.version : undefined
    : selectedVersions[tab]
  const choice =
    versions.find((item) => item.version === selectedVersion) || versions[0]
  const choiceVersion = choice?.version
  const detailKey = `${runId}/${tab}/${state.revision}/${choiceVersion ?? 'latest'}`
  const currentPreview = previewFor === detailKey ? preview : null
  const currentDetailError =
    detailErrorFor === detailKey ? detailErrorMessage : ''
  const read =
    Boolean(currentPreview && data.gate) &&
    currentPreview?.artifact.artifact_id === data.gate?.artifact_id &&
    currentPreview?.artifact.version === data.gate?.version
  const clarificationKey =
    data.busy || !actions.includes('clarify')
      ? null
      : core
        ? data.gate?.kind === 'idea'
          ? currentGateKey
          : null
        : `${runId}/idea/${state.revision}`
  const validClarification =
    clarification && clarification.key === clarificationKey
      ? clarification
      : null
  const ideaCanClarify =
    tab === 'idea' &&
    Boolean(clarificationKey) &&
    (!core || !choice || read)
  const editing = action === 'edit-artifact'
  const draftReady = editing && draftGate === currentGateKey

  const legacyIssue = action === 'decide-review'
  const reopens = action === 'return-discussion'
  const issueOptions: Array<{ value: string; label: string }> = legacyIssue
    ? (data.change_requests || []).map((row: any) => ({
        value: row.issue_id,
        label: `${row.issue_id} · ${row.reason}`,
      }))
    : reopens
      ? [
          { value: '', label: '新增议题' },
          ...(state.meeting?.consensus || [])
            .filter((row: any) => row.status === 'confirmed')
            .map((row: any) => ({
              value: row.decision_id,
              label: `${row.decision_id} · ${row.decision}`,
            })),
        ]
      : []
  const needsVersion =
    !core &&
    ['approve', 'reject-spec', 'reject-solution', 'revise-spec'].includes(action)
  const effectiveIssueValue =
    (legacyIssue || reopens) &&
    !issueOptions.some((option) => option.value === issueValue)
      ? issueOptions[0]?.value ?? ''
      : issueValue
  const effectiveVersion =
    needsVersion && !versionValue
      ? String(state.specs?.at(-1)?.version ?? '')
      : versionValue
  const needsRead = core && Boolean(data.gate) && Boolean(action) && action !== 'cancel'
  const answering = action === 'clarify' && Boolean(validClarification)
  const entered = validClarification
    ? [...validClarification.answers.values()].filter((answer) => answer.trim()).length +
      dataChoicePayload(validClarification).length
    : 0
  const hint: Record<string, string> = {
    clarify: answering
      ? '可先回答知道的事项。提交后会重新检查本轮还有哪些问题。'
      : '请填写补充内容，写清对应的范围、数值或约束。',
    'accept-idea':
      '请写明多方讨论先按什么条件进行，以及还有哪些事项需要在讨论中决定。',
    decide: '写明本议题最终采用的做法和条件。',
    defer: '说明尚缺的信息和确认责任人。',
    'return-discussion': '选择要复议的决策，并说明争议。',
    'edit-artifact': '编辑 JSON 后填写修改说明。',
  }
  const actionHint = hint[action] || ''
  const actionHelp = data.gate
    ? guided ? `请先核对${STAGE_NAMES[data.gate.kind]}第 ${data.gate.version} 版，再填写决定和说明。`
      : `${data.gate.artifact_id} · 已保存修订 ${data.gate.revision}`
    : data.busy
      ? '当前节点在后台执行。'
      : '本节点没有待审工件。'
  const noteLabel = answering ? '其他补充（选填）' : '补充信息或处理说明'
  const issueLabel = reopens ? '需要复议的决策' : '待裁决的评审问题'
  const handoff = data.handoff
  const handoffHelp =
    handoff?.help ||
    (handoff?.design_version
      ? `已加载第 ${handoff.design_version} 版设计和第 ${handoff.version} 版需求，进入后可选择生成。`
      : handoff?.kind === 'demo'
        ? '打开既有课程任务演示。'
        : handoff
          ? `使用已冻结的第 ${handoff.version} 版需求。`
          : core
            ? '设计规格获批后可以打开任务编排工作台。'
            : '审批冻结旧流程的规格后可以继续。')
  const handoffLabel = handoff?.label || '打开任务编排工作台 →'
  const decisionHtml = decisionPanelHtml(
    state,
    data.change_requests || [],
    actions,
  )
  const failure = state.error
  const budget = data.can_resume && data.retry_budget ? data.retry_budget : null
  const configuredBudget =
    budget &&
    typeof budget.configured_limit === 'number' &&
    budget.configured_limit > budget.used
  const downloadBase = `/api/requirements/runs/${encodeURIComponent(runId)}`
  const zipHref = `${downloadBase}/artifacts.zip`

  useEffect(() => {
    if (document.title === '需求与规格 · SE Workflow Studio') return
    document.title = '需求与规格 · SE Workflow Studio'
  }, [])

  useEffect(() => {
    let cancelled = false
    if (core && choiceVersion !== undefined) {
      getRequirementArtifact(runId, tab, choiceVersion)
        .then((document) => {
          if (cancelled) return
          setPreview(document)
          setPreviewFor(detailKey)
        })
        .catch((reason: unknown) => {
          if (cancelled) return
          setDetailErrorFor(detailKey)
          setDetailErrorMessage(errorMessage(reason))
        })
    }

    if (tab === 'events') {
      getRequirementEvents(runId)
        .then((nextEvents) => {
          if (cancelled) return
          setEvents(nextEvents)
          setEventsFor(detailKey)
        })
        .catch((reason: unknown) => {
          if (cancelled) return
          setPageError(errorMessage(reason))
          setEventsFor(detailKey)
        })
    }

    return () => {
      cancelled = true
    }
  }, [
    runId,
    tab,
    state.revision,
    core,
    choiceVersion,
    detailKey,
    setPageError,
  ])

  useEffect(() => {
    if (!clarificationKey) return
    if (!ideaRows.length && !pendingData.length) return
    if (clarificationRef.current?.key === clarificationKey) return
    if (!ideaCanClarify) return
    const draft: ClarificationDraft = {
      key: clarificationKey,
      rows: ideaRows,
      answers: new Map(),
      dataChoices: {},
    }
    clarificationRef.current = draft
    // The draft is local state keyed to the current gate and its saved record.
    // oxlint-disable-next-line react/set-state-in-effect
    setClarification(draft)
    setOpenQuestions(new Set())
  }, [clarificationKey, ideaRows, ideaCanClarify, pendingData])

  useEffect(() => {
    if (!editing || draftReady || !read || !currentPreview?.editable) return
    // loadDraft() mirrors the legacy action form when the artifact is read.
    // oxlint-disable-next-line react/set-state-in-effect
    setDraftGate(currentGateKey)
    setArtifactDraft(JSON.stringify(currentPreview.editable, null, 2))
  }, [
    editing,
    draftReady,
    read,
    currentPreview,
    currentGateKey,
  ])

  function jump(kind: string) {
    setManualTab(true)
    setSelectedTab(kind)
    setSelectedVersions((previous) => {
      const next = { ...previous }
      delete next[kind]
      return next
    })
  }

  function updateClarificationAnswer(id: string, value: string) {
    const current = clarificationRef.current
    if (!current) return
    const answers = new Map(current.answers)
    answers.set(id, value)
    const next = { ...current, answers }
    clarificationRef.current = next
    setClarification(next)
  }

  function updateDataChoice(needId: string, choice: DataChoiceDraft) {
    const current = clarificationRef.current
    if (!current) return
    const next = {
      ...current,
      dataChoices: { ...current.dataChoices, [needId]: choice },
    }
    clarificationRef.current = next
    setClarification(next)
  }

  function chooseDataAction(needId: string, action: DataChoiceAction) {
    updateDataChoice(needId, { action })
  }

  async function uploadDataForNeed(needId: string, file: File) {
    if (!clarificationRef.current || uploadingData) return
    setUploadingData(needId)
    setPageError('')
    try {
      const body = new FormData()
      body.append('file', file)
      const ref = await uploadRequirementInput('documents', body)
      updateDataChoice(needId, { action: 'provide', input_id: ref.input_id, name: ref.name })
    } catch (reason) {
      setPageError(errorMessage(reason))
    } finally {
      setUploadingData(null)
    }
  }

  function openQuestion(id: string) {
    setOpenQuestions((previous) => {
      const next = new Set(previous)
      next.add(id)
      return next
    })
  }

  async function submitResponse(actionToUse: string) {
    if (submitting) return
    const effectiveAction = actionToUse
    const reply =
      effectiveAction === 'clarify' ? validClarification : null
    const answeringNow = Boolean(reply)
    const extra = note.trim()
    const entries = reply ? clarificationEntries(reply) : []
    const dataChoices = reply ? dataChoicePayload(reply) : []
    const dataNote = reply ? dataChoiceNote(dataNeeds, reply.dataChoices) : ''
    const combinedNote = reply
      ? clarificationNote(entries, [extra, dataNote].filter(Boolean).join('\n'))
      : extra
    if ([...combinedNote].length > 20_000) {
      setPageError('汇总补充超过 20,000 字，请先缩短内容再提交。')
      return
    }
    if (!actor.trim()) {
      setPageError('请填写操作者姓名。')
      return
    }
    if (!combinedNote && !answeringNow) {
      setPageError('请填写补充信息或处理说明。')
      return
    }
    if (answeringNow && !combinedNote) {
      setPageError('请先填写至少一项补充，或写明其他补充。')
      return
    }
    if (effectiveAction === 'decide-review' && !effectiveIssueValue) {
      setPageError('请选择待裁决的评审问题。')
      return
    }
    const needsReadNow =
      core && Boolean(data.gate) && Boolean(effectiveAction) && effectiveAction !== 'cancel'
    if (
      needsReadNow &&
      !read &&
      !(effectiveAction === 'edit-artifact' && draftReady)
    ) {
      setPageError('请先查看待处理版本。')
      return
    }
    if (needsVersion && !effectiveVersion) {
      setPageError('请填写已审阅的规格版本。')
      return
    }
    const requested = runId
    const body: JsonRecord = {
      action: effectiveAction,
      actor,
      note: combinedNote,
    }
    if (core) Object.assign(body, data.gate || {})
    else if (effectiveVersion) body.version = Number(effectiveVersion)
    if (effectiveAction === 'clarify' && entries.length) {
      body.answers = entries.map(({ field, question, answer }) => ({
        field,
        question,
        answer,
      }))
    }
    if (effectiveAction === 'clarify' && dataChoices.length) {
      body.data_choices = dataChoices
    }
    if (effectiveAction === 'decide-review') body.issue_id = effectiveIssueValue
    if (effectiveAction === 'return-discussion') {
      body.decision_id = effectiveIssueValue || null
    }
    setSubmitting(true)
    setPageError('')
    try {
      if (effectiveAction === 'edit-artifact') {
        body.content = JSON.parse(artifactDraft)
      }
      const result = await respondRequirementRun(requested, body)
      if (requested !== runId) return
      onSnapshot(result)
      if (reply && clarification?.key === reply.key) {
        clarificationRef.current = null
        setClarification(null)
        setOpenQuestions(new Set())
      }
      setDraftGate('')
      setNote('')
      setManualTab(false)
      await onRunsRefresh()
    } catch (reason) {
      if (requested === runId) {
        setPageError(
          reason instanceof SyntaxError
            ? '请输入完整有效的 JSON。'
            : errorMessage(reason),
        )
      }
    } finally {
      setSubmitting(false)
    }
  }

  async function handleResume() {
    if (resuming || !data.can_resume) return
    const body: JsonRecord = {}
    if (budget) {
      if (resumeInputRef.current && !resumeInputRef.current.reportValidity()) return
      if (resumeLimit) body.max_stage_calls = Number(resumeLimit)
    }
    setResuming(true)
    setPageError('')
    try {
      await resumeRequirementRun(runId, body)
      setResumeLimit('')
      await onRefreshSnapshot()
    } catch (reason) {
      setPageError(errorMessage(reason))
    } finally {
      setResuming(false)
    }
  }

  function handleActionSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void submitResponse(action)
  }

  function handleLoadEdit() {
    if (!currentPreview?.editable || !actions.includes('edit-artifact')) return
    setSelectedAction('edit-artifact')
    setDraftGate(currentGateKey)
    setArtifactDraft(JSON.stringify(currentPreview.editable, null, 2))
    window.setTimeout(() => artifactEditorRef.current?.focus(), 0)
  }

  const ideationProgress = (() => {
    if (!core || !state.brief || !actions.includes('clarify')) return null
    const required: string[] = state.configuration?.workflow
      ?.required_core_fields || [
      'goals',
      'target_users',
      'scope',
      'success_criteria',
    ]
    const brief = state.brief
    const blockers: string[] = Array.from(
      new Set<string>(
        (brief.pending_items || [])
          .filter((entry: any) => entry.blocking_reason)
          .map((entry: any) => String(entry.field)),
      ),
    )
    const present = required.filter(
      (field) => brief.fields?.[field]?.length,
    )
    return { required, present, blockers, brief }
  })()

  const eventsContent = (
    <>
      {state.profile_history?.length > 0 && (
        <Box component="details" sx={{ mb: 2 }}>
          <summary>分析深度选择记录</summary>
          <pre style={{ overflowX: 'auto' }}>{JSON.stringify(state.profile_history, null, 2)}</pre>
        </Box>
      )}
      <Box
        sx={{
          display: 'grid',
          gridTemplateColumns: 'repeat(3, minmax(0, 1fr))',
          gap: 2,
          mb: 2,
        }}
      >
        {[
          ['请求次数', data.metrics?.model_calls],
          ['输入 Token', data.metrics?.prompt_tokens],
          ['输出 Token', data.metrics?.completion_tokens],
        ].map(([label, value]) => (
          <Box
            key={label as string}
            sx={{
              p: 2,
              border: 1,
              borderColor: 'divider',
              borderRadius: 2,
            }}
          >
            <Typography variant="h6" sx={{ fontWeight: 700 }}>
              {Number(value || 0).toLocaleString()}
            </Typography>
            <Typography variant="body2" color="text.secondary">
              {label}
            </Typography>
          </Box>
        ))}
      </Box>
      <Typography variant="body2" color="text.secondary">
        {state.mode === 'mock'
          ? 'Mock 用量为模拟计数'
          : 'Token 来自模型响应的用量回执'}
      </Typography>
      <Box component="details" sx={{ mt: 1.5 }}>
        <summary>分阶段用量与耗时</summary>
        {data.metrics?.stages ? (
          <Box sx={{ mt: 1, overflowX: 'auto' }}>
            <Table size="small" aria-label="六阶段指标" sx={{ whiteSpace: 'nowrap' }}>
              <TableHead>
                <TableRow>
                  {['阶段', '版本数', '调用次数', '输入 Token', '输出 Token', '耗时（秒）', '自动修订', '未关闭问题'].map(
                    (column, index) => <TableCell key={column} align={index ? 'right' : 'left'}>{column}</TableCell>,
                  )}
                </TableRow>
              </TableHead>
              <TableBody>
                {Object.entries(STAGE_NAMES).map(([kind, label]) => {
                  const row = data.metrics.stages[kind]
                  if (!row) return null
                  return (
                    <TableRow key={kind}>
                      <TableCell component="th" scope="row">{label}</TableCell>
                      {['versions', 'calls', 'input_tokens', 'output_tokens', 'active_seconds', 'automatic_revisions', 'open_issues'].map(
                        (field) => <TableCell key={field} align="right">{row[field] ?? '—'}</TableCell>,
                      )}
                    </TableRow>
                  )
                })}
              </TableBody>
            </Table>
          </Box>
        ) : <Box
          sx={{ mt: 1 }}
          dangerouslySetInnerHTML={{ __html: prettyHtml(data.metrics?.stage_usage) }}
        />}
      </Box>
      <Box component="details" sx={{ mt: 1 }}>
        <summary>人工决定</summary>
        <Box
          sx={{ mt: 1 }}
          dangerouslySetInnerHTML={{ __html: prettyHtml(state.human_decisions) }}
        />
      </Box>
      {eventsFor !== detailKey ? (
        <Typography variant="body2" color="text.secondary" sx={{ mt: 1.5 }}>
          正在读取事件记录…
        </Typography>
      ) : (
        events
          .slice(-80)
          .reverse()
          .map((event, index) => (
            <Box component="details" key={`${event.at}-${index}`} sx={{ mt: 1 }}>
              <summary>
                {event.at} · {event.kind}
              </summary>
              <pre style={{ whiteSpace: 'pre-wrap', overflowX: 'auto' }}>
                {JSON.stringify(event.data, null, 2)}
              </pre>
            </Box>
          ))
      )}
    </>
  )

  const detailContent = (() => {
    if (core && choice) {
      if (!currentPreview) {
        return currentDetailError ? (
          <Alert severity="error">{currentDetailError}</Alert>
        ) : (
          <Typography color="text.secondary">正在读取内容…</Typography>
        )
      }
      const article = currentPreview.structured_data || {}
      const incoming = (currentPreview.artifact.input_artifacts || [])
        .map((item: any) => item.artifact_id)
        .join('、')
      const validation = currentPreview.artifact.validation_result || []
      const articleBrief = article.brief
      const activeDiscussion = data.stages.some(
        (stage) => stage.kind === 'discussion' && stage.active,
      )
      const markdown = (
        <Box className="artifact-markdown" sx={{ overflowX: 'auto' }}
          dangerouslySetInnerHTML={{ __html: markdownHtml(currentPreview.content) }} />
      )
      return (
        <>
          {!guided && <Typography
            variant="caption"
            color="text.secondary"
            component="div"
            sx={{ mb: 1.5 }}
          >
            {currentPreview.artifact.artifact_id} ·{' '}
            {STATUS_LABELS[currentPreview.artifact.status] ||
              currentPreview.artifact.status}
            {incoming ? ` · 依据 ${incoming}` : ''}
          </Typography>}
          {validation.length > 0 && (
            <Alert severity="warning" sx={{ mb: 2 }}>
              {guided ? <details>
                <summary>还有 {validation.length} 项检查未通过，查看详情</summary>
                <Box dangerouslySetInnerHTML={{ __html: prettyHtml(validation) }} />
              </details> : <Box
                dangerouslySetInnerHTML={{ __html: prettyHtml(validation) }}
              />}
            </Alert>
          )}
          {tab === 'discussion' && activeDiscussion && (
            <Box
              className="artifact-discussion"
              dangerouslySetInnerHTML={{ __html: liveDiscussionHtml(state) }}
            />
          )}
          {!guided && tab === 'review' && (
            <Box
              className="review-issues"
              dangerouslySetInnerHTML={{
                __html: reviewIssuesHtml(article.issues || []),
              }}
            />
          )}
          {tab === 'idea' && articleBrief ? (
            <RequirementIdeaDetail
              article={article}
              canClarify={Boolean(
                ideaCanClarify && read,
              )}
              core={core}
              draft={
                validClarification &&
                data.gate?.artifact_id === currentPreview.artifact.artifact_id &&
                data.gate?.version === currentPreview.artifact.version
                  ? validClarification
                  : null
              }
              openQuestions={openQuestions}
              onOpenQuestion={openQuestion}
              onAnswer={updateClarificationAnswer}
              onDataChoice={chooseDataAction}
              onDataUpload={uploadDataForNeed}
              uploadingData={uploadingData}
              onSubmit={() => {
                setSelectedAction('clarify')
                void submitResponse('clarify')
              }}
              submitting={submitting}
            />
          ) : guided ? (
            <>
              <GuidedSummary kind={tab} article={article} />
              <Box component="details" sx={{ mt: 2 }}>
                <summary>查看完整{STAGE_NAMES[tab]}</summary>
                {markdown}
              </Box>
            </>
          ) : markdown}
          {!guided && <Box component="details" sx={{ mt: 2 }}>
            <summary>查看结构化内容</summary>
            <pre style={{ whiteSpace: 'pre-wrap', overflowX: 'auto' }}>
              {JSON.stringify(article, null, 2)}
            </pre>
          </Box>}
        </>
      )
    }

    if (choice) {
      return (
        <Box dangerouslySetInnerHTML={{ __html: prettyHtml(choice) }} />
      )
    }

    if (tab === 'idea') {
      return state.brief ? (
        <RequirementIdeaDetail
          article={{
            brief: state.brief,
            raw_idea: state.raw_idea,
            supplements: (state.human_decisions || []).filter(
              (entry: any) => entry.action === 'clarify',
            ),
            data_needs: state.data_needs || [],
            data_assets: state.data_assets || [],
          }}
          canClarify={Boolean(clarificationKey)}
          core={core}
          draft={validClarification}
          openQuestions={openQuestions}
          onOpenQuestion={openQuestion}
          onAnswer={updateClarificationAnswer}
          onDataChoice={chooseDataAction}
          onDataUpload={uploadDataForNeed}
          uploadingData={uploadingData}
          onSubmit={() => {
            setSelectedAction('clarify')
            void submitResponse('clarify')
          }}
          submitting={submitting}
        />
      ) : (
        <Typography>{state.raw_idea}</Typography>
      )
    }
    if (tab === 'discussion') {
      return (
        <Box
          className="artifact-discussion"
          dangerouslySetInnerHTML={{ __html: liveDiscussionHtml(state) }}
        />
      )
    }
    if (tab === 'proposal' || tab === 'review') {
      const rows =
        tab === 'proposal'
          ? [...(state.proposals || [])].reverse()
          : [...(state.scorecards || [])].reverse()
      if (!rows.length) {
        return (
          <Typography color="text.secondary">本阶段内容生成后可查看。</Typography>
        )
      }
      return rows.map((row: any, index: number) => (
        <Box component="details" key={row.proposal_id || row.scorecard_id || index}>
          <summary>{row.proposal_id || row.scorecard_id}</summary>
          <Box
            sx={{ mt: 1 }}
            dangerouslySetInnerHTML={{ __html: prettyHtml(row) }}
          />
        </Box>
      ))
    }
    if (tab === 'events') return eventsContent
    return (
      <Typography color="text.secondary">
        {!core && tab === 'design'
          ? '此历史流程的设计信息记录在需求规格中。'
          : '本阶段内容生成后可查看。'}
      </Typography>
    )
  })()

  return (
    <>
      <Card sx={{ my: 3 }}>
        <CardContent>
          {guided ? (
            <GuidedOverview data={data} title={title} onEvents={() => {
              onAdvanced()
              jump('events')
            }} />
          ) : <>
          <Stack
            direction={{ xs: 'column', md: 'row' }}
            spacing={2}
            sx={{ justifyContent: 'space-between', alignItems: 'flex-start' }}
          >
            <Box>
              <Typography variant="h5" component="h2" sx={{ fontWeight: 650 }}>
                {title}
              </Typography>
              <Typography variant="caption" color="text.secondary">
                {state.run_id}
              </Typography>
            </Box>
            <Chip
              label={`${state.mode === 'mock' ? 'Mock' : '真实模型'} · ${caption}`}
              color={currentColor(currentStage?.kind || 'idea')}
              variant="outlined"
            />
          </Stack>

          <Stack
            direction="row"
            spacing={1}
            sx={{ mt: 2.5, flexWrap: 'wrap', alignItems: 'stretch' }}
          >
            {data.stages.map((stage) => {
              const active = tab === stage.kind
              return (
                <Button
                  key={stage.kind}
                  variant={active ? 'contained' : 'outlined'}
                  onClick={() => jump(stage.kind)}
                  aria-current={stage.active ? 'step' : undefined}
                  sx={{
                    display: 'flex',
                    flexDirection: 'column',
                    alignItems: 'flex-start',
                    textAlign: 'left',
                    px: 1.5,
                    py: 1,
                    minWidth: 130,
                    borderRadius: 2,
                  }}
                >
                  <strong>{STAGE_NAMES[stage.kind] || stage.kind}</strong>
                  <span style={{ fontSize: 12, opacity: 0.85 }}>
                    {STATUS_LABELS[stage.status] || stage.status}
                    {stage.version ? ` · v${stage.version}` : ''}
                    {stage.rework && stage.status !== 'stale' ? ' · 返工' : ''}
                    {stage.artifact_status === 'approved' &&
                    !stage.rework &&
                    stage.status !== 'completed'
                      ? ' · 已确认'
                      : ''}
                  </span>
                </Button>
              )
            })}
          </Stack>

          <Stack
            direction={{ xs: 'column', sm: 'row' }}
            spacing={2}
            sx={{
              mt: 2,
              alignItems: { xs: 'flex-start', sm: 'center' },
              justifyContent: 'space-between',
            }}
          >
            <Typography variant="body2" color="text.secondary">
              {summary}{state.schema_version ? ` · 规格格式 v${state.schema_version}` : ''}
            </Typography>
            <Button
              variant={tab === 'events' ? 'contained' : 'outlined'}
              size="small"
              onClick={() => jump('events')}
            >
              事件与用量
            </Button>
          </Stack>

          <Box
            id="a-focus"
            aria-live="polite"
            sx={{ mt: 2, p: 2, borderRadius: 2, bgcolor: 'action.hover' }}
          >
            <Typography variant="h6" component="h3" sx={{ fontWeight: 650 }}>
              {caption}
            </Typography>
            {rechecking ? (
              <Typography sx={{ mt: 0.75 }}>
                补充已提交，正在重新检查待确认事项。
              </Typography>
            ) : actions.includes('clarify') ? (
              <Typography sx={{ mt: 0.75 }}>
                {pending ? `当前还有 ${pending} 项待确认。` : ''}
                请在「想法」中逐项填写后汇总提交。
              </Typography>
            ) : data.gate ? (
              <Typography sx={{ mt: 0.75 }}>
                当前工件 {data.gate.artifact_id} · v{data.gate.version}
              </Typography>
            ) : null}

            {ideationProgress && (
              <Box sx={{ mt: 1.5 }}>
                <Typography variant="body2" sx={{ fontWeight: 650 }}>
                  进入多方讨论 · 关键资料已有{' '}
                  {ideationProgress.present.length}/{ideationProgress.required.length} 类
                </Typography>
                <Box component="ul" sx={{ m: '6px 0', pl: 2.5 }}>
                  {ideationProgress.required.map((field: string) => (
                    <li key={field}>
                      {IDEA_FIELDS[field] || field} ·{' '}
                      {ideationProgress.present.includes(field)
                        ? '已有信息'
                        : '待补充'}
                    </li>
                  ))}
                </Box>
                {ideationProgress.blockers.length > 0 && (
                  <Typography variant="body2">
                    当前卡在{' '}
                    {ideationProgress.blockers
                      .map((field: string) => IDEA_FIELDS[field] || field)
                      .join('、')}
                    。详情见「想法」中的待确认事项。
                  </Typography>
                )}
                {actions.includes('accept-idea') && (
                  <>
                    <Typography variant="body2" sx={{ mt: 1 }}>
                      暂时答不全时，可以写明首版按什么边界讨论，以及哪些事项留到讨论中决定。
                    </Typography>
                    <Button
                      sx={{ mt: 1 }}
                      variant="outlined"
                      size="small"
                      onClick={() => {
                        jump('idea')
                        setSelectedAction('accept-idea')
                        window.setTimeout(() => noteRef.current?.focus(), 0)
                      }}
                    >
                      确认暂定边界并进入讨论
                    </Button>
                  </>
                )}
              </Box>
            )}

            {clarified &&
              state.brief &&
              !rechecking &&
              !actions.includes('clarify') &&
              !['FAILED', 'CANCELLED'].includes(state.stage) && (
                <Typography variant="body2" sx={{ mt: 1 }}>
                  {pending
                    ? `「想法」仍记录 ${pending} 项待确认事项，可回看对应版本。`
                    : '当前想法没有待确认事项。'}
                </Typography>
              )}
          </Box>

          </>}
          {failure && (
            <Alert severity="error" sx={{ mt: 2 }}>
              {failure}
            </Alert>
          )}

          {budget && (
            <Box sx={{ mt: 2 }}>
              <TextField
                id="retry-max-stage-calls"
                label="本流程的阶段调用上限"
                type="number"
                size="small"
                value={resumeLimit}
                onChange={(event) => setResumeLimit(event.target.value)}
                inputRef={resumeInputRef}
                slotProps={{
                  htmlInput: {
                    min: budget.used + 1,
                    step: 1,
                    inputMode: 'numeric',
                  },
                }}
                required={!configuredBudget}
                placeholder={
                  configuredBudget
                    ? String(budget.configured_limit)
                    : undefined
                }
                helperText={
                  `${
                    STAGE_NAMES[budget.stage] || budget.stage
                  }已用 ${budget.used}/${budget.limit} 次模型调用。` +
                  (configuredBudget
                    ? `留空时按配置上限 ${budget.configured_limit} 次恢复。`
                    : `请输入大于 ${budget.used} 的整数。`)
                }
                fullWidth
              />
            </Box>
          )}

          {data.can_resume && (
            <Button
              sx={{ mt: 1.5 }}
              variant="outlined"
              onClick={() => void handleResume()}
              disabled={resuming}
            >
              重试 / 恢复流程
            </Button>
          )}
        </CardContent>
      </Card>

      <Box
        sx={{
          display: 'grid',
          gridTemplateColumns: { xs: 'minmax(0, 1fr)', lg: 'minmax(0, 1fr) 360px' },
          overflowWrap: 'anywhere',
          gap: 3,
          alignItems: 'start',
        }}
      >
        <Card>
          <CardContent>
            {guided && completed && (
              <Stack direction="row" spacing={1} sx={{ mb: 2 }}>
                {['requirements', 'design'].map((kind) => (
                  <Button key={kind} variant={tab === kind ? 'contained' : 'outlined'}
                    onClick={() => setFinalTab(kind)}>查看{STAGE_NAMES[kind]}</Button>
                ))}
              </Stack>
            )}
            {decisionHtml && (
              <Box
                className="decision-context"
                sx={{ p: 2, mb: 2, borderRadius: 2, bgcolor: 'action.hover' }}
                dangerouslySetInnerHTML={{ __html: decisionHtml }}
              />
            )}

            {choice && (
              <Box
                sx={{
                  display: 'flex',
                  flexWrap: 'wrap',
                  gap: 1,
                  alignItems: 'center',
                  mb: 2,
                }}
              >
                {guided ? <Typography variant="h6" component="h3">
                  {STAGE_NAMES[tab]} · 第 {choice.version} 版
                </Typography> : <TextField
                  select
                  size="small"
                  label="产物版本"
                  value={choice.version}
                  onChange={(event) =>
                    setSelectedVersions((previous) => ({
                      ...previous,
                      [tab]: Number(event.target.value),
                    }))
                  }
                  sx={{ minWidth: 180 }}
                >
                  {versions.map((version) => (
                    <MenuItem key={version.version} value={version.version}>
                      v{version.version} ·{' '}
                      {STATUS_LABELS[version.status] || version.status}
                    </MenuItem>
                  ))}
                </TextField>}
                <Button
                  component="a"
                  href={
                    core
                      ? `${downloadBase}/artifacts/${tab}/${choice.version}?format=md`
                      : `${downloadBase}/spec.md?version=${choice.version}`
                  }
                  variant="outlined"
                  size="small"
                >
                  Markdown
                </Button>
                {!guided && <Button
                  component="a"
                  href={
                    core
                      ? `${downloadBase}/artifacts/${tab}/${choice.version}?format=json`
                      : `${downloadBase}/spec.json?version=${choice.version}`
                  }
                  variant="outlined"
                  size="small"
                >
                  JSON
                </Button>}
                {core &&
                  currentPreview?.editable &&
                  data.gate?.kind === tab &&
                  actions.includes('edit-artifact') && (
                    <Button
                      variant="outlined"
                      size="small"
                      onClick={handleLoadEdit}
                    >
                      载入为修订草案
                    </Button>
                  )}
              </Box>
            )}

            <Box id="a-detail">{detailContent}</Box>

            {editing && (
              <Box
                id="artifact-editor"
                sx={{
                  mt: 3,
                  p: 2,
                  border: 1,
                  borderColor: 'divider',
                  borderRadius: 2,
                }}
              >
                <Typography variant="h6" component="h3" sx={{ fontWeight: 650 }}>
                  编辑工件
                </Typography>
                <Typography
                  variant="body2"
                  color="text.secondary"
                  sx={{ mt: 0.75, mb: 1.5 }}
                >
                  提交后生成新版本并重新校验。系统会重新生成编号映射、校验结果和审批信息。
                </Typography>
                <TextField
                  label="结构化内容（JSON）"
                  value={artifactDraft}
                  onChange={(event) => setArtifactDraft(event.target.value)}
                  multiline
                  minRows={16}
                  fullWidth
                  inputRef={artifactEditorRef}
                  spellCheck={false}
                  sx={{
                    '& textarea': {
                      fontFamily:
                        'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
                    },
                  }}
                />
              </Box>
            )}
          </CardContent>
        </Card>

        <Box sx={{ display: 'grid', gap: 2 }}>
          {(!guided || handoff) && <Card>
            <CardContent>
              <Typography variant="h6" component="h3" sx={{ fontWeight: 650 }}>
                任务分解与编排
              </Typography>
              <Typography
                variant="body2"
                color="text.secondary"
                sx={{ mt: 1, mb: 2, lineHeight: 1.7 }}
              >
                {handoffHelp}
              </Typography>
              {handoff?.url && (
                <Button
                  component="a"
                  href={handoff.url}
                  variant="contained"
                  fullWidth
                >
                  {handoffLabel}
                </Button>
              )}
            </CardContent>
          </Card>}

          {(!guided || actions.length > 0) && <Card>
            <CardContent>
              <Typography variant="h6" component="h3" sx={{ fontWeight: 650 }}>
                {guided ? (completed || !data.gate ? '流程操作' : '需要你确认') : '人工操作'}
              </Typography>
              <Typography
                variant="body2"
                color="text.secondary"
                sx={{ mt: 1, lineHeight: 1.7 }}
              >
                {actionHelp}
              </Typography>
              {actionHint && (
                <Typography
                  variant="body2"
                  color="primary.main"
                  sx={{ mt: 1, lineHeight: 1.7 }}
                  role="status"
                >
                  {actionHint}
                </Typography>
              )}
              {needsRead && !read && (
                <Button
                  sx={{ mt: 1.5 }}
                  variant="outlined"
                  size="small"
                  onClick={() => data.gate && (guided ? setFinalTab(data.gate.kind) : jump(data.gate.kind))}
                >
                  查看待处理版本
                </Button>
              )}
              {actions.length > 0 && (
                <Box
                  component="form"
                  noValidate
                  onSubmit={handleActionSubmit}
                  sx={{ display: 'grid', gap: 1.5, mt: 2 }}
                >
                  <TextField
                    select
                    size="small"
                    label="操作"
                    value={action}
                    onChange={(event) => setSelectedAction(event.target.value)}
                    fullWidth
                  >
                    {actions.map((item) => (
                      <MenuItem key={item} value={item}>
                        {ACTION_LABELS[item] || item}
                      </MenuItem>
                    ))}
                  </TextField>
                  {(legacyIssue || reopens) && (
                    <TextField
                      select
                      size="small"
                      label={issueLabel}
                      value={effectiveIssueValue}
                      onChange={(event) => setIssueValue(event.target.value)}
                      required={legacyIssue}
                      fullWidth
                    >
                      {issueOptions.map((option) => (
                        <MenuItem key={option.value} value={option.value}>
                          {option.label}
                        </MenuItem>
                      ))}
                    </TextField>
                  )}
                  <TextField
                    label="操作者姓名"
                    value={actor}
                    onChange={(event) => setActor(event.target.value)}
                    required
                    size="small"
                    slotProps={{ htmlInput: { maxLength: 80 } }}
                    fullWidth
                  />
                  <TextField
                    label={noteLabel}
                    value={note}
                    onChange={(event) => setNote(event.target.value)}
                    required={!answering}
                    multiline
                    minRows={4}
                    slotProps={{ htmlInput: { maxLength: 20000 } }}
                    inputRef={noteRef}
                    fullWidth
                  />
                  {needsVersion && (
                    <TextField
                      label="已审阅的规格版本"
                      type="number"
                      value={effectiveVersion}
                      onChange={(event) => setVersionValue(event.target.value)}
                      required
                      size="small"
                      slotProps={{ htmlInput: { min: 1 } }}
                      fullWidth
                    />
                  )}
                  <Button
                    type="submit"
                    variant="contained"
                    disabled={
                      submitting ||
                      !action ||
                      (answering && entered === 0 && !note.trim()) ||
                      (needsRead && !read && !(editing && draftReady))
                    }
                  >
                    {answering ? '汇总提交补充' : guided ? ACTION_LABELS[action] || '提交决定' : '提交决定'}
                  </Button>
                </Box>
              )}
            </CardContent>
          </Card>}

          <Card>
            <CardContent>
              <Typography variant="h6" component="h3" sx={{ fontWeight: 650 }}>
                流程档案
              </Typography>
              {guided && completed && data.stages.map(({ kind, version }) =>
                version && ['requirements', 'design'].includes(kind) && (
                  <Button key={kind} component="a" fullWidth sx={{ mt: 1 }}
                    href={`${downloadBase}/artifacts/${kind}/${version}?format=md`}>
                    下载{STAGE_NAMES[kind]}
                  </Button>
                ))}
              <Button
                component="a"
                href={zipHref}
                variant="outlined"
                fullWidth
                sx={{ mt: 1.5 }}
              >
                下载阶段产物 ZIP
              </Button>
            </CardContent>
          </Card>
        </Box>
      </Box>
    </>
  )
}
