import { useCallback, useEffect, useRef, useState } from 'react'
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  Chip,
  CircularProgress,
  MenuItem,
  Stack,
  Tab,
  Tabs,
  TextField,
  Typography,
} from '@mui/material'
import {
  getM5Contract,
  getM5Workflow,
  LOCAL_M5_ACTIONS,
  runM5Action,
  type M5Contract,
  type M5Dependency,
  type M5Graph,
  type M5WorkflowState,
} from '../../api/m5Workflow'
import { getPlannerContext, type RecentPlan } from '../../api/planner'
import { M5DagCanvas } from './M5DagCanvas'
import {
  M5AttentionDialog,
  M5DecisionDialog,
  M5EditEdgeDialog,
  M5EditTaskDialog,
  M5ProblemDialog,
  M5RepairDialog,
  type ActionPromptRequest,
} from './M5Dialogs'
import {
  M5DocumentView,
  M5ExecutionView,
  M5HistoryView,
  M5QualityView,
  M5ScheduleView,
  M5SourceView,
  M5WbsView,
} from './M5SecondaryViews'
import {
  DEFAULT_ACTION_LABELS,
  STATUS_LABELS,
  canResumeGenerate,
  collectAttentionItems,
  computeSizeInfo,
  describeRunningStage,
  type M5AttentionItem,
} from './m5Utils'

const TABS: Array<{ key: string; label: string }> = [
  { key: 'graph', label: '工作流程图' },
  { key: 'decompose', label: '任务分解' },
  { key: 'documents', label: '任务文档' },
  { key: 'orchestration', label: '编排文档' },
  { key: 'schedule', label: 'Agent 排期' },
  { key: 'quality', label: '阶段质量' },
  { key: 'source', label: '输入与追溯' },
  { key: 'history', label: '版本与审批' },
  { key: 'execution', label: '执行任务' },
]

function isRepairWaiting(row: M5WorkflowState): boolean {
  return (
    row.status === 'awaiting_repair_confirmation' || row.status === 'awaiting_repair_input'
  )
}

function defaultTabFor(row: M5WorkflowState, hash: string): string {
  const cleanHash = hash.replace(/^#/, '') === 'document' ? 'orchestration' : hash.replace(/^#/, '')
  if (TABS.some((t) => t.key === cleanHash) && (row.graph || cleanHash !== 'decompose')) {
    return cleanHash
  }
  if (row.problem) return 'quality'
  if (row.graph) return 'graph'
  return 'quality'
}

export function M5WorkbenchPage({ workflowId }: { workflowId: string }) {
  const [contract, setContract] = useState<M5Contract | null>(null)
  const [state, setState] = useState<M5WorkflowState | null>(null)
  const [recentPlans, setRecentPlans] = useState<RecentPlan[]>([])
  const [activeTab, setActiveTab] = useState<string>('graph')
  const [focusTaskId, setFocusTaskId] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [busyMessage, setBusyMessage] = useState('')
  const [liveStageNote, setLiveStageNote] = useState('')
  const [error, setError] = useState<string | null>(null)
  const pollingInFlightRef = useRef(false)

  // Dialogs
  const [decisionReq, setDecisionReq] = useState<ActionPromptRequest | null>(null)
  const [problemOpen, setProblemOpen] = useState(false)
  const [repairOpen, setRepairOpen] = useState(false)
  const [noticeItem, setNoticeItem] = useState<M5AttentionItem | null>(null)
  const [editTaskId, setEditTaskId] = useState<string | null>(null)
  const [editEdgeOpen, setEditEdgeOpen] = useState(false)
  const [editEdgeInit, setEditEdgeInit] = useState<{ start?: string; end?: string }>({})
  const dismissedAttentionRef = useRef<string[]>([])

  const applyAttention = useCallback((row: M5WorkflowState, resetDismissed: boolean) => {
    if (resetDismissed) dismissedAttentionRef.current = []
    const next = collectAttentionItems(row).find(
      (item) => !dismissedAttentionRef.current.includes(item.key),
    )
    if (!next) {
      setProblemOpen(false)
      setRepairOpen(false)
      setNoticeItem(null)
    } else if (next.kind === 'problem') {
      setProblemOpen(true)
      setRepairOpen(false)
      setNoticeItem(null)
    } else if (next.kind === 'repair') {
      setProblemOpen(false)
      setRepairOpen(Boolean(row.repair))
      setNoticeItem(null)
    } else {
      setProblemOpen(false)
      setRepairOpen(false)
      setNoticeItem(next)
    }
  }, [])

  const dismissAttentionAndAdvance = (item: M5AttentionItem | null | undefined) => {
    if (item?.key && !dismissedAttentionRef.current.includes(item.key)) {
      dismissedAttentionRef.current = [...dismissedAttentionRef.current, item.key]
    }
    if (state) {
      applyAttention(state, false)
    } else {
      setProblemOpen(false)
      setRepairOpen(false)
      setNoticeItem(null)
    }
  }

  const openAttentionItem = (item: M5AttentionItem | null | undefined) => {
    if (!item) return
    if (item.kind === 'problem') {
      setProblemOpen(true)
      setRepairOpen(false)
      setNoticeItem(null)
    } else if (item.kind === 'repair' && state?.repair) {
      setProblemOpen(false)
      setRepairOpen(true)
      setNoticeItem(null)
    } else if (item.kind !== 'repair') {
      setProblemOpen(false)
      setRepairOpen(false)
      setNoticeItem(item)
    }
  }

  const loadWorkflow = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const [c, row, ctx] = await Promise.all([
        getM5Contract().catch(() => null),
        getM5Workflow(workflowId),
        getPlannerContext().catch(() => null),
      ])
      setContract(c)
      setState(row)
      setRecentPlans(ctx?.plans ?? [])
      applyAttention(row, true)
      const initialTab = defaultTabFor(row, window.location.hash)
      setActiveTab(initialTab)
      setFocusTaskId(row.graph?.tasks?.[0]?.task_id ?? null)
      const title = row.source?.project_name || '任务计划'
      document.title = `${title} · M5 任务工作台`
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载任务计划失败')
    } finally {
      setLoading(false)
    }
  }, [workflowId, applyAttention])

  useEffect(() => {
    void loadWorkflow()
  }, [loadWorkflow])

  const switchTab = useCallback((tab: string, anchorTaskId?: string) => {
    setActiveTab(tab)
    if (anchorTaskId) setFocusTaskId(anchorTaskId)
    window.history.replaceState({}, '', `${window.location.pathname}${window.location.search}#${tab}`)
  }, [])

  const isRunningState = state?.status === 'running'
  const shouldPoll = Boolean(isRunningState || busyMessage)

  useEffect(() => {
    if (!shouldPoll) {
      return
    }
    let cancelled = false
    const poll = async () => {
      if (pollingInFlightRef.current || cancelled) return
      pollingInFlightRef.current = true
      try {
        const fresh = await getM5Workflow(workflowId)
        if (cancelled) return
        if (busyMessage && !isRunningState) {
          setLiveStageNote(describeRunningStage(fresh))
          return
        }
        setState(fresh)
        if (fresh.status !== 'running') {
          setLiveStageNote('')
          setFocusTaskId((cur) =>
            cur && fresh.graph?.tasks.some((t) => t.task_id === cur)
              ? cur
              : (fresh.graph?.tasks?.[0]?.task_id ?? null),
          )
          applyAttention(fresh, false)
          if (fresh.plan) {
            switchTab('schedule')
          } else if (fresh.status === 'waiting_confirmation') {
            switchTab('graph')
          } else if (
            fresh.problem ||
            fresh.status === 'interrupted' ||
            fresh.status === 'failed'
          ) {
            switchTab('quality')
          }
          getPlannerContext()
            .then((ctx) => {
              if (!cancelled && ctx?.plans) setRecentPlans(ctx.plans)
            })
            .catch(() => {
              // ignore refresh error
            })
        }
      } catch {
        // Keep current snapshot on transient poll error; next tick will retry.
      } finally {
        pollingInFlightRef.current = false
      }
    }
    const timer = window.setInterval(() => {
      void poll()
    }, 2000)
    return () => {
      cancelled = true
      window.clearInterval(timer)
    }
  }, [shouldPoll, busyMessage, isRunningState, workflowId, applyAttention, switchTab])

  const executeAction = async (
    action: string,
    extra: Record<string, unknown> = {},
  ) => {
    if (!state || busyMessage) return
    if (state.status === 'running' && action !== 'cancel') return
    const actionLabels = { ...DEFAULT_ACTION_LABELS, ...(contract?.actions ?? {}) }
    const localActions = contract?.local_actions
      ? new Set(contract.local_actions)
      : LOCAL_M5_ACTIONS
    const useAsync = !localActions.has(action)
    setBusyMessage(`${actionLabels[action] ?? action} · 正在执行，请勿重复提交…`)
    setError(null)
    try {
      const next = await runM5Action(
        state.id,
        {
          ...extra,
          action,
          sequence: state.sequence,
        },
        {
          async: useAsync,
          onQueueWait: (attempt, maxAttempts) => {
            setBusyMessage(
              `${actionLabels[action] ?? action} · 生成服务忙，正在排队等待（第 ${attempt}/${maxAttempts} 次重试）…`,
            )
          },
        },
      )
      setState(next)
      if (!focusTaskId || !next.graph?.tasks.some((t) => t.task_id === focusTaskId)) {
        setFocusTaskId(next.graph?.tasks?.[0]?.task_id ?? null)
      }
      applyAttention(next, false)
      if (next.status !== 'running') {
        if (next.plan) {
          switchTab('schedule')
        } else if (next.status === 'waiting_confirmation') {
          switchTab('graph')
        }
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '操作未完成，请刷新后重试')
      try {
        const fresh = await getM5Workflow(state.id)
        setState(fresh)
        applyAttention(fresh, true)
      } catch {
        // keep current state
      }
    } finally {
      setBusyMessage('')
      setLiveStageNote('')
    }
  }

  const promptAction = (req: ActionPromptRequest) => {
    setProblemOpen(false)
    setRepairOpen(false)
    setNoticeItem(null)
    setDecisionReq(req)
  }

  if (loading && !state) {
    return (
      <Box sx={{ display: 'grid', placeItems: 'center', py: 8 }}>
        <CircularProgress size={28} />
        <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
          正在加载 M5 V2 任务工作台…
        </Typography>
      </Box>
    )
  }

  if (!state) {
    return (
      <Alert
        severity="error"
        action={
          <Button size="small" onClick={() => void loadWorkflow()}>
            重试
          </Button>
        }
      >
        {error || '未找到该 M5 任务计划'}
      </Alert>
    )
  }

  const isDemo = state.status === 'demo'
  const isRunning = state.status === 'running'
  const isCancelling = Boolean(isRunning && state.cancel_requested)
  const isInterruptedOrFailed = state.status === 'interrupted' || state.status === 'failed'
  const actionsLocked = Boolean(busyMessage) || isRunning
  const title = state.source?.project_name || '规格检查'
  const totalReqs = Object.keys(state.source?.requirements ?? {}).length
  const coveredReqs = isDemo
    ? Math.round((totalReqs * (state.plan?.validation_result?.requirement_coverage ?? 0)) / 100)
    : (state.stages?.trace?.validation_result?.covered as number | undefined)
  const sizeInfo = computeSizeInfo(state)
  const actionLabels = { ...DEFAULT_ACTION_LABELS, ...(contract?.actions ?? {}) }
  const primaryCmd =
    state.status === 'ready' || canResumeGenerate(state)
      ? 'generate'
      : state.status === 'waiting_confirmation'
        ? sizeInfo.mode === 'strict' && sizeInfo.oversized.length > 0
          ? 'waive'
          : 'confirm'
        : state.status === 'awaiting_approval'
          ? 'approve'
          : null
  const attentionItems = collectAttentionItems(state)
  const problemAttention = attentionItems.find((item) => item.kind === 'problem')
  const repairAttention = attentionItems.find((item) => item.kind === 'repair')
  const statusAttention = attentionItems.find(
    (item) => item.kind === 'confirmation' || item.kind === 'approval',
  )
  const warningAttention = attentionItems.find((item) => item.kind === 'warning')
  const noticePrimaryLabel =
    noticeItem?.kind === 'confirmation'
      ? actionLabels[primaryCmd === 'waive' ? 'waive' : 'confirm']
      : noticeItem?.kind === 'approval'
        ? actionLabels.approve
        : null
  const noticePrimaryAction =
    noticeItem?.kind === 'confirmation'
      ? () => promptAction({ action: primaryCmd === 'waive' ? 'waive' : 'confirm' })
      : noticeItem?.kind === 'approval'
        ? () => promptAction({ action: 'approve' })
        : null

  const metrics = [
    ['交付模块', state.graph?.modules?.length ?? '—'],
    ['工作包', state.graph?.work_packages?.length ?? '—'],
    ['可执行任务', state.graph?.tasks?.length ?? '—'],
    ['依赖关系', state.graph?.dependencies?.length ?? '—'],
    ['需求覆盖', totalReqs && coveredReqs != null ? `${coveredReqs} / ${totalReqs}` : '—'],
    ['预计工期', state.plan ? `${state.plan.schedule.makespan} 天` : '—'],
  ]

  const switchOptions = recentPlans.some((p) => p.plan_id === state.id)
    ? recentPlans
    : [
        { plan_id: state.id, title, demo: isDemo, kind: 'm5_v2' as const, status: state.status },
        ...recentPlans,
      ]

  const handleRetryStage = () => {
    const target = state.problem?.stage_id ?? ''
    if (['input', 'design', 'semantics'].includes(target)) {
      promptAction({ action: 'validate' })
    } else if (
      [
        'review',
        'estimate',
        'dag',
        'trace',
        'quality',
        'schedule',
        'tasks',
        'orchestration',
        'confirm',
        'approve',
      ].includes(target)
    ) {
      promptAction({ action: 'regenerate' })
    } else {
      promptAction({ action: 'revise' })
    }
  }

  const handlePreviousStage = () => {
    const order = contract?.order ?? []
    const idx = Math.max(0, order.indexOf(state.problem?.stage_id ?? '') - 1)
    const prevStage = order[idx] ?? 'input'
    promptAction({
      action: 'rollback',
      extra: { stage: prevStage, restore_sequence: state.sequence },
    })
  }

  return (
    <Box>
      {/* 顶部项目切换栏 */}
      <Stack
        direction={{ xs: 'column', sm: 'row' }}
        spacing={1.5}
        sx={{
          alignItems: { sm: 'center' },
          justifyContent: 'space-between',
          mb: 2,
        }}
      >
        <Typography
          variant="overline"
          sx={{ color: 'primary.main', fontWeight: 700, letterSpacing: 1.6 }}
        >
          M5 V2 · 正式任务图工作台
        </Typography>
        <Stack direction="row" spacing={1} sx={{ alignItems: 'center', flexWrap: 'wrap' }}>
          <TextField
            select
            size="small"
            label="切换项目"
            value={state.id}
            onChange={(e) => window.location.assign(`/result/${e.target.value}`)}
            sx={{ minWidth: 260, maxWidth: 420 }}
          >
            {switchOptions.map((p) => (
              <MenuItem key={p.plan_id} value={p.plan_id}>
                {p.title} · {p.plan_id.slice(0, 8)}
              </MenuItem>
            ))}
          </TextField>
          <Button component="a" href="/tools/planner" size="small" variant="outlined">
            新建计划
          </Button>
        </Stack>
      </Stack>

      {(busyMessage || isRunning) && (
        <Alert
          severity={isCancelling ? 'warning' : 'info'}
          icon={<CircularProgress size={18} color="inherit" />}
          sx={{ mb: 2 }}
        >
          {busyMessage
            ? liveStageNote
              ? `${busyMessage}（${liveStageNote}）`
              : busyMessage
            : describeRunningStage(state)}
        </Alert>
      )}
      {isInterruptedOrFailed && (
        <Alert
          severity={state.status === 'failed' ? 'error' : 'warning'}
          sx={{ mb: 2 }}
        >
          <Typography variant="body2" sx={{ fontWeight: 650 }}>
            {state.status === 'failed' ? '后台执行异常失败' : '上次执行已中断'}
            {state.interrupted?.stage_name ? `（阶段：${state.interrupted.stage_name}）` : ''}
          </Typography>
          <Typography variant="body2" sx={{ mt: 0.5 }}>
            {state.interrupted?.reason ||
              '本次运行未完成（非规格或门禁阻塞），可重新发起生成、重新验证输入或回退历史版本。'}
          </Typography>
        </Alert>
      )}
      {error && (
        <Alert severity="error" sx={{ mb: 2 }} onClose={() => setError(null)}>
          {error}
        </Alert>
      )}

      {/* 顶部总览卡片 */}
      <Card sx={{ mb: 2 }}>
        <CardContent sx={{ p: { xs: 2, md: 2.5 } }}>
          <Stack
            direction={{ xs: 'column', sm: 'row' }}
            spacing={1.5}
            sx={{ alignItems: { sm: 'center' }, flexWrap: 'wrap', mb: 2 }}
          >
            <Typography variant="h5" component="h1" sx={{ fontWeight: 700 }}>
              {title}
            </Typography>
            <Chip
              size="small"
              color={
                state.status === 'published'
                  ? 'success'
                  : state.status === 'blocked' || state.status === 'failed'
                    ? 'error'
                    : isRepairWaiting(state) || state.status === 'interrupted' || isCancelling
                      ? 'warning'
                      : 'primary'
              }
              label={`v${state.revision} · ${isCancelling ? '正在取消' : (STATUS_LABELS[state.status] ?? state.status)}${state.origin === 'test' ? ' · 测试数据' : ''}`}
            />
            {(state.plan?.lifecycle?.frozen || isDemo) && (
              <Button
                size="small"
                variant="contained"
                sx={{ ml: { sm: 'auto' } }}
                onClick={() => switchTab('execution')}
              >
                执行任务
              </Button>
            )}
          </Stack>

          {/* 6 项核心指标 */}
          <Box
            sx={{
              display: 'grid',
              gridTemplateColumns: { xs: 'repeat(3, 1fr)', md: 'repeat(6, 1fr)' },
              gap: 1.5,
              py: 1.5,
              borderTop: '1px solid',
              borderBottom: '1px solid',
              borderColor: 'divider',
              mb: 2,
            }}
          >
            {metrics.map(([label, val]) => (
              <Box key={String(label)}>
                <Typography variant="caption" color="text.secondary">
                  {label}
                </Typography>
                <Typography variant="h6" sx={{ fontWeight: 700, fontVariantNumeric: 'tabular-nums' }}>
                  {val}
                </Typography>
              </Box>
            ))}
          </Box>

          {/* 主操作栏 */}
          {!isDemo && (
            <Stack direction="row" spacing={1} sx={{ flexWrap: 'wrap', gap: 1 }}>
              {primaryCmd === 'generate' && (
                <Button
                  size="small"
                  variant="contained"
                  disabled={actionsLocked}
                  onClick={() => void executeAction('generate')}
                >
                  {actionLabels.generate}
                </Button>
              )}
              {(primaryCmd === 'confirm' || primaryCmd === 'waive') && (
                <Button
                  size="small"
                  variant="contained"
                  disabled={actionsLocked}
                  onClick={() => promptAction({ action: 'confirm' })}
                >
                  {actionLabels[primaryCmd]}
                </Button>
              )}
              {primaryCmd === 'approve' && (
                <Button
                  size="small"
                  variant="contained"
                  color="success"
                  disabled={actionsLocked}
                  onClick={() => promptAction({ action: 'approve' })}
                >
                  {actionLabels.approve}
                </Button>
              )}
              {isInterruptedOrFailed && (
                <Button
                  size="small"
                  variant="outlined"
                  disabled={actionsLocked}
                  onClick={() => promptAction({ action: 'validate' })}
                >
                  {actionLabels.validate}
                </Button>
              )}
              {state.problem && (
                <Button
                  size="small"
                  variant="contained"
                  color="error"
                  onClick={() => openAttentionItem(problemAttention)}
                >
                  查看阻塞详情
                </Button>
              )}
              {state.repair && isRepairWaiting(state) && (
                <Button
                  size="small"
                  variant="contained"
                  color="warning"
                  onClick={() => openAttentionItem(repairAttention)}
                >
                  {state.status === 'awaiting_repair_input'
                    ? '回答模型问题'
                    : '查看修复提案'}
                </Button>
              )}
              {statusAttention && (
                <Button
                  size="small"
                  variant="outlined"
                  color="info"
                  onClick={() => openAttentionItem(statusAttention)}
                >
                  查看待办提示
                </Button>
              )}
              {warningAttention && (
                <Button
                  size="small"
                  variant="outlined"
                  color="warning"
                  onClick={() => openAttentionItem(warningAttention)}
                >
                  查看运行提醒
                  {warningAttention.warning_count ? `（${warningAttention.warning_count}）` : ''}
                </Button>
              )}
              {state.granularity_report && (
                <Button
                  size="small"
                  variant="outlined"
                  onClick={() => switchTab('quality')}
                >
                  粒度检查 · {sizeInfo.oversized.length} 项超限
                </Button>
              )}
              {state.graph && (
                <Button
                  size="small"
                  variant="outlined"
                  disabled={actionsLocked}
                  onClick={() => promptAction({ action: 'revise' })}
                >
                  {actionLabels.revise}
                </Button>
              )}
              <Button
                size="small"
                variant="outlined"
                disabled={Boolean(busyMessage)}
                onClick={() => void loadWorkflow()}
              >
                刷新快照
              </Button>
              {!state.plan?.lifecycle?.frozen && state.status !== 'cancelled' && (
                <Button
                  size="small"
                  color="error"
                  variant="outlined"
                  disabled={Boolean(busyMessage) || isCancelling}
                  onClick={() => promptAction({ action: 'cancel' })}
                >
                  {isCancelling ? '取消中…' : '取消任务'}
                </Button>
              )}
            </Stack>
          )}
        </CardContent>
      </Card>

      {/* 视图切换 Tabs */}
      <Card>
        <Box sx={{ borderBottom: 1, borderColor: 'divider', px: 1 }}>
          <Tabs
            value={activeTab}
            onChange={(_, val: string) => switchTab(val)}
            variant="scrollable"
            scrollButtons="auto"
          >
            {TABS.map((t) => (
              <Tab key={t.key} value={t.key} label={t.label} sx={{ fontWeight: 650 }} />
            ))}
          </Tabs>
        </Box>

        <CardContent sx={{ p: { xs: 2, md: 2.5 } }}>
          {activeTab === 'graph' && (
            <M5DagCanvas
              state={state}
              focusTaskId={focusTaskId}
              onFocusTask={setFocusTaskId}
              onNavigateTab={switchTab}
              onEditTask={(id) => setEditTaskId(id)}
              onEditEdge={(start, end) => {
                setEditEdgeInit({ start, end })
                setEditEdgeOpen(true)
              }}
              onAddTask={() =>
                promptAction({
                  action: 'revise',
                  titleOverride: '新增任务 · 由模型修订任务图',
                  reasonPrefix: '新增任务并补齐依赖、交接及追溯。',
                  reasonPlaceholder:
                    '填写新任务的名称、所属工作包、目标、输入输出、前置依赖和验收条件。确认后将调用模型生成新版本。',
                })
              }
              onSubmitGraphJson={(nextGraph: M5Graph) =>
                promptAction({ action: 'edit', extra: { graph: nextGraph } })
              }
              onSubmitEdgesJson={(nextDeps: M5Dependency[]) => {
                if (!state.graph) return
                const nextGraph = structuredClone(state.graph)
                nextGraph.dependencies = nextDeps
                promptAction({ action: 'edit', extra: { graph: nextGraph } })
              }}
            />
          )}

          {activeTab === 'decompose' && (
            <M5WbsView
              state={state}
              focusTaskId={focusTaskId}
              onFocusTask={setFocusTaskId}
              onNavigateTab={switchTab}
              onEditTask={(id) => setEditTaskId(id)}
            />
          )}

          {activeTab === 'documents' && (
            <M5DocumentView
              state={state}
              docKey="tasks"
              onRegenerate={() => promptAction({ action: 'regenerate' })}
              onOpenHistory={() => switchTab('history')}
              onError={setError}
            />
          )}

          {activeTab === 'orchestration' && (
            <M5DocumentView
              state={state}
              docKey="orchestration"
              onRegenerate={() => promptAction({ action: 'regenerate' })}
              onOpenHistory={() => switchTab('history')}
              onError={setError}
            />
          )}

          {activeTab === 'schedule' && <M5ScheduleView state={state} />}

          {activeTab === 'quality' && (
            <M5QualityView
              state={state}
              contract={contract}
              onRefine={() => promptAction({ action: 'refine' })}
              onAdjudicate={() => promptAction({ action: 'adjudicate' })}
              onOpenManualEdit={() => switchTab('graph')}
            />
          )}

          {activeTab === 'source' && (
            <M5SourceView
              state={state}
              onValidate={() => promptAction({ action: 'validate' })}
            />
          )}

          {activeTab === 'history' && (
            <M5HistoryView
              state={state}
              contract={contract}
              onRollback={(restore_sequence, stage) =>
                promptAction({
                  action: 'rollback',
                  extra: { restore_sequence, stage },
                })
              }
              onError={setError}
            />
          )}

          {activeTab === 'execution' && (
            <M5ExecutionView state={state} onError={setError} />
          )}
        </CardContent>
      </Card>

      {/* 各类弹窗 */}
      <M5DecisionDialog
        open={Boolean(decisionReq)}
        state={state}
        contract={contract}
        request={decisionReq}
        onClose={() => setDecisionReq(null)}
        onSubmit={(action, payload) => {
          setDecisionReq(null)
          void executeAction(action, payload)
        }}
      />

      <M5ProblemDialog
        open={problemOpen}
        state={state}
        contract={contract}
        onClose={() => dismissAttentionAndAdvance(problemAttention)}
        onAdjudicate={() => promptAction({ action: 'adjudicate' })}
        onEditInput={() => {
          setProblemOpen(false)
          switchTab('source')
        }}
        onRetryStage={handleRetryStage}
        onPreviousStage={handlePreviousStage}
        onOpenHistory={() => {
          setProblemOpen(false)
          switchTab('history')
        }}
        onRevise={() => promptAction({ action: 'revise' })}
        onRepair={() => {
          setProblemOpen(false)
          void executeAction('repair')
        }}
        onCancelWorkflow={() => promptAction({ action: 'cancel' })}
      />

      <M5RepairDialog
        open={repairOpen && Boolean(state.repair)}
        state={state}
        contract={contract}
        busy={Boolean(busyMessage)}
        onClose={() => dismissAttentionAndAdvance(repairAttention)}
        onSubmit={(action, payload) => {
          void executeAction(action, payload)
        }}
      />

      <M5AttentionDialog
        open={Boolean(noticeItem)}
        item={noticeItem}
        state={state}
        primaryLabel={noticePrimaryLabel}
        onPrimary={noticePrimaryAction}
        onOpenQuality={
          noticeItem?.kind === 'warning'
            ? () => {
                dismissAttentionAndAdvance(noticeItem)
                switchTab('quality')
              }
            : null
        }
        onClose={() => dismissAttentionAndAdvance(noticeItem)}
      />

      <M5EditTaskDialog
        open={Boolean(editTaskId)}
        state={state}
        taskId={editTaskId}
        onClose={() => setEditTaskId(null)}
        onSubmit={(nextGraph) => {
          setEditTaskId(null)
          promptAction({ action: 'edit', extra: { graph: nextGraph } })
        }}
      />

      <M5EditEdgeDialog
        open={editEdgeOpen}
        state={state}
        initialStart={editEdgeInit.start}
        initialEnd={editEdgeInit.end}
        onClose={() => setEditEdgeOpen(false)}
        onSubmit={(nextGraph) => {
          setEditEdgeOpen(false)
          promptAction({ action: 'edit', extra: { graph: nextGraph } })
        }}
      />
    </Box>
  )
}
