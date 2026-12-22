import { useCallback, useEffect, useRef, useState } from 'react'
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  Checkbox,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControlLabel,
  Stack,
  TextField,
  Typography,
} from '@mui/material'
import type {
  ExecutionContext,
  ExecutionState,
  ExecutionWorkspaceFile,
  HumanOption,
} from '../api/execution'
import {
  approveExecutionPlan,
  getExecutionContext,
  getExecutionWorkspace,
} from '../api/execution'
import { ExecutionRecord } from './ExecutionRecord'
import { executionStatusMeta, isAgentExecution } from './executionMeta'

interface WorkflowNode {
  id?: string
  name?: string
}

type WorkflowNodeMap =
  | Map<string, WorkflowNode>
  | Record<string, WorkflowNode>

interface WorkflowState {
  selectedNodeId?: string | null
  computed?: {
    nodeMap?: WorkflowNodeMap
  }
  execution?: ExecutionState | null
}

interface WorkflowBridge {
  state?: WorkflowState
  startExecution?: (
    injectConflict?: boolean,
  ) => Promise<unknown> | unknown
  stopExecution?: () => Promise<unknown> | unknown
  decideHuman?: (option: string, note?: string) => Promise<unknown> | unknown
  resumeExecution?: (runId?: string) => Promise<unknown> | unknown
}

interface WorkflowWindow extends Window {
  __SE_WORKFLOW__?: WorkflowBridge
}

function getBridge(): WorkflowBridge | undefined {
  return (window as WorkflowWindow).__SE_WORKFLOW__
}

function readExecution(): ExecutionState | null {
  return getBridge()?.state?.execution || null
}

function readSelectedNode(): WorkflowNode | null {
  const state = getBridge()?.state
  const nodeId = state?.selectedNodeId
  if (!state || !nodeId) return null
  const nodeMap = state.computed?.nodeMap
  if (!nodeMap) return null
  if (nodeMap instanceof Map) return nodeMap.get(nodeId) || null
  return nodeMap[nodeId] || null
}

function backendLabel(backend: string) {
  if (backend === 'agent') return '内置代码 Agent（真实执行）'
  if (backend === 'http') return 'HTTP 执行'
  return '模拟执行'
}

function humanAttemptsText(execution: ExecutionState, human: {
  attempts?: number
  category?: string
}) {
  if (isAgentExecution(execution)) {
    if (human.category === 'llm_error' || human.category === 'runtime_error') {
      return `当前任务已累计尝试 ${human.attempts || 1} 次，执行调用失败。请选择下一步：`
    }
    return `当前任务已累计尝试 ${human.attempts || 1} 次，仍未通过独立验收。请选择下一步：`
  }
  return `系统已连续自我调整 ${human.attempts || 3} 次，仍未解决。请选择下一步：`
}

function shortText(value: string | undefined, limit = 160) {
  const text = (value || '').trim()
  return text.length > limit ? `${text.slice(0, limit)}…` : text
}

export function ExecutionIsland({
  planId,
  onShowTask,
}: {
  planId: string
  onShowTask?: (nodeId: string) => void
}) {
  const [context, setContext] = useState<ExecutionContext | null>(null)
  const [contextError, setContextError] = useState('')
  const [execution, setExecution] = useState<ExecutionState | null>(() =>
    readExecution(),
  )
  const [selectedNode, setSelectedNode] = useState<WorkflowNode | null>(() =>
    readSelectedNode(),
  )
  const [openTasks, setOpenTasks] = useState<Set<string>>(new Set())
  const [workspaceFiles, setWorkspaceFiles] = useState<ExecutionWorkspaceFile[]>([])
  const [workspaceLoading, setWorkspaceLoading] = useState(false)
  const [workspaceError, setWorkspaceError] = useState(false)
  const [humanModalOpen, setHumanModalOpen] = useState(false)
  const [humanNote, setHumanNote] = useState('')
  const [approvalReviewer, setApprovalReviewer] = useState('')
  const [approvalScope, setApprovalScope] = useState('')
  const [approvalStatus, setApprovalStatus] = useState('')
  const [approving, setApproving] = useState(false)
  const [actionBusy, setActionBusy] = useState(false)
  const [injectConflict, setInjectConflict] = useState(false)
  const rootRef = useRef<HTMLElement | null>(null)
  const waitingHuman = Boolean(
    execution?.status === 'waiting_human' && execution?.human,
  )
  const humanKey = execution?.human
    ? `${execution.human.task_id || ''}:${execution.human.attempts || 0}`
    : ''

  useEffect(() => {
    let cancelled = false
    getExecutionContext(planId)
      .then((nextContext) => {
        if (cancelled) return
        setContext(nextContext)
        setContextError('')
        setExecution(readExecution())
        setSelectedNode(readSelectedNode())
      })
      .catch((reason: unknown) => {
        if (!cancelled) {
          setContextError(
            reason instanceof Error ? reason.message : '读取执行配置失败',
          )
        }
      })
    return () => {
      cancelled = true
    }
  }, [planId])

  useEffect(() => {
    const pane = rootRef.current?.closest<HTMLElement>('#pane-execution')

    function sync() {
      setSelectedNode(readSelectedNode())
    }

    // oxlint-disable-next-line react/set-state-in-effect
    sync()
    if (!pane) return undefined
    const observer = new MutationObserver(sync)
    observer.observe(pane, { attributes: true, attributeFilter: ['hidden'] })
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    function onExecution(event: Event) {
      const detail = (event as CustomEvent<{
        planId?: string
        execution?: ExecutionState | null
      }>).detail
      if (detail?.planId && detail.planId !== planId) return
      setExecution(detail?.execution || null)
      setSelectedNode(readSelectedNode())
    }
    function onPlanSaved(event: Event) {
      const detail = (event as CustomEvent<{ planId?: string }>).detail
      if (detail?.planId && detail.planId !== planId) return
      setExecution(null)
      setHumanModalOpen(false)
    }
    window.addEventListener('se:result-execution', onExecution)
    window.addEventListener('se:result-plan-saved', onPlanSaved)
    return () => {
      window.removeEventListener('se:result-execution', onExecution)
      window.removeEventListener('se:result-plan-saved', onPlanSaved)
    }
  }, [planId])

  useEffect(() => {
    if (!selectedNode?.id) return
    // oxlint-disable-next-line react/set-state-in-effect
    setOpenTasks((previous) => {
      if (previous.has(selectedNode.id || '')) return previous
      const next = new Set(previous)
      next.add(selectedNode.id || '')
      return next
    })
  }, [selectedNode?.id])

  useEffect(() => {
    if (waitingHuman) {
      // oxlint-disable-next-line react/set-state-in-effect
      setHumanModalOpen(true)
      setHumanNote('')
    } else {
      // oxlint-disable-next-line react/set-state-in-effect
      setHumanModalOpen(false)
    }
  }, [waitingHuman, humanKey])

  const executionAgent = isAgentExecution(execution)
  const executionRunId = execution?.run_id
  const resumableRunId = executionRunId || context?.resumable_run_id || ''
  const resumableStatus =
    execution?.status || (context?.resumable_run_id ? 'interrupted' : '')
  const resumable = Boolean(
    executionAgent &&
      resumableRunId &&
      !context?.demo_locked &&
      ['cancelled', 'failed', 'completed_with_issues', 'interrupted'].includes(
        resumableStatus,
      ),
  )
  const executionActive =
    execution?.status === 'running' ||
    execution?.status === 'waiting_human'
  const executionPolling =
    execution?.status === 'running' ||
    execution?.deliverable?.status === 'publishing'

  useEffect(() => {
    if (!executionAgent || !executionRunId) {
      // oxlint-disable-next-line react/set-state-in-effect
      setWorkspaceFiles([])
      // oxlint-disable-next-line react/set-state-in-effect
      setWorkspaceLoading(false)
      // oxlint-disable-next-line react/set-state-in-effect
      setWorkspaceError(false)
      return undefined
    }
    let cancelled = false
    let timer: number | undefined

    async function loadFiles() {
      try {
        const workspace = await getExecutionWorkspace(planId)
        if (cancelled) return
        setWorkspaceFiles(workspace.files || [])
        setWorkspaceError(false)
      } catch {
        if (!cancelled) setWorkspaceError(true)
      } finally {
        if (!cancelled) setWorkspaceLoading(false)
      }
    }

    // oxlint-disable-next-line react/set-state-in-effect
    setWorkspaceLoading(true)
    void loadFiles()
    if (executionPolling) {
      timer = window.setInterval(() => void loadFiles(), 1500)
    }
    return () => {
      cancelled = true
      if (timer) window.clearInterval(timer)
    }
  }, [
    executionAgent,
    executionPolling,
    executionRunId,
    planId,
  ])

  const handleStart = useCallback(async () => {
    if (actionBusy) return
    const bridge = getBridge()
    if (!bridge?.startExecution) return
    setActionBusy(true)
    try {
      await bridge.startExecution(injectConflict)
    } finally {
      setActionBusy(false)
    }
  }, [actionBusy, injectConflict])

  const handleStop = useCallback(async () => {
    if (actionBusy) return
    const bridge = getBridge()
    if (!bridge?.stopExecution) return
    setActionBusy(true)
    try {
      await bridge.stopExecution()
    } finally {
      setActionBusy(false)
    }
  }, [actionBusy])

  const handleHumanDecision = useCallback(
    (option: HumanOption) => {
      const bridge = getBridge()
      if (!bridge?.decideHuman) return
      void bridge.decideHuman(option.id, humanNote.trim())
    },
    [humanNote],
  )

  const handleResume = useCallback(async () => {
    if (actionBusy) return
    const bridge = getBridge()
    if (!bridge?.resumeExecution) return
    setActionBusy(true)
    try {
      await bridge.resumeExecution(resumableRunId || undefined)
    } finally {
      setActionBusy(false)
    }
  }, [actionBusy, resumableRunId])

  const handleApprove = useCallback(async () => {
    if (approving) return
    if (!approvalReviewer.trim() || !approvalScope.trim()) {
      setApprovalStatus('请填写 reviewer 和 scope')
      return
    }
    setApproving(true)
    setApprovalStatus('正在提交…')
    try {
      await approveExecutionPlan(
        planId,
        approvalReviewer.trim(),
        approvalScope.trim(),
      )
      setApprovalStatus('已放行，正在刷新…')
      window.setTimeout(() => window.location.reload(), 400)
    } catch (reason) {
      setApprovalStatus(
        `放行失败：${reason instanceof Error ? reason.message : '网络错误'}`,
      )
      setApproving(false)
    }
  }, [approvalReviewer, approvalScope, approving, planId])

  const human = execution?.human
  const humanOptions = human?.options || []
  const backend =
    context?.execution_backend ||
    execution?.execution_mode ||
    execution?.execution_backend ||
    'simulated'
  const isSimulated =
    context?.execution_backend === 'simulated' ||
    (!context &&
      (execution?.execution_mode || execution?.execution_backend) ===
        'simulated')
  const startHidden = Boolean(context?.demo_locked) || executionActive
  const stopHidden = Boolean(context?.demo_locked) || !executionActive
  const startDisabled =
    !context ||
    Boolean(contextError) ||
    Boolean(context.execution_block) ||
    Boolean(context.execution_gate) ||
    actionBusy
  const selectedTask = selectedNode?.id
    ? execution?.tasks?.[selectedNode.id]
    : undefined
  const selectedTaskLabel = selectedNode?.id
    ? selectedTask
      ? `执行状态：${executionStatusMeta(selectedTask.status).label}`
      : '暂无此任务的执行记录。'
    : ''
  const modeDescription = (() => {
    if (!context) return '正在读取执行配置…'
    const block = context.execution_block
    if (block) {
      return `${block.error}${block.hint ? `。${block.hint}` : ''}`
    }
    if (context.execution_gate) {
      return `计划未通过执行就绪门禁。${context.execution_gate}`
    }
    if (context.execution_backend === 'agent') {
      return '每个任务由内置子 Agent 在独立工作区真实读写文件、执行命令并运行测试；完成后由独立验收 Agent 核验，通过后记录 git checkpoint。验收失败会自动返工，超过上限才进入人工干预。'
    }
    if (context.execution_backend === 'http') {
      return '服务地址已配置。任务将发送给执行服务，验收区会显示服务回传的检查结果。'
    }
    return `按任务依赖推进，显示模拟检查记录和人工处理过程。实际交付物需由执行服务生成。${
      context.http_gate ? `\n切换到 HTTP 执行前需先处理就绪缺口。${context.http_gate}` : ''
    }`
  })()

  return (
    <>
      <Box sx={{ display: 'grid', gap: 3 }}>
        <Card
          component="section"
          id="execution-panel"
          ref={rootRef}
          sx={{ boxShadow: '0 10px 30px rgba(15, 23, 42, .08)' }}
        >
          <CardContent sx={{ p: { xs: 2.5, md: 3.5 } }}>
            <Typography variant="h5" component="h2" sx={{ fontWeight: 650 }}>
              执行任务
            </Typography>

            {selectedNode && (
              <Box
                id="execution-task-context"
                sx={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  gap: 2,
                  p: 1.5,
                  mt: 1.5,
                  borderRadius: 2,
                  bgcolor: '#eff6ff',
                  border: 1,
                  borderColor: 'divider',
                }}
              >
                <Box>
                  <Typography variant="body2" sx={{ fontWeight: 700 }}>
                    {selectedNode.id} · {selectedNode.name || ''}
                  </Typography>
                  <Typography variant="caption" color="text.secondary">
                    {selectedTaskLabel}
                  </Typography>
                </Box>
                <Button
                  size="small"
                  variant="outlined"
                  data-trace-view="graph"
                  onClick={() => {
                    if (selectedNode?.id) onShowTask?.(selectedNode.id)
                  }}
                >
                  返回任务详情
                </Button>
              </Box>
            )}

            <Alert
              severity={
                contextError || context?.execution_block
                  ? 'error'
                  : context?.execution_gate
                    ? 'warning'
                    : 'info'
              }
              sx={{ mt: 2 }}
            >
              <strong>当前执行方式 · {backendLabel(backend)}</strong>
              <Typography variant="body2" sx={{ mt: 0.5, whiteSpace: 'pre-line' }}>
                {contextError
                  ? `执行配置读取失败：${contextError}`
                  : modeDescription}
              </Typography>
            </Alert>

            {context?.can_approve && (
              <Stack
                direction={{ xs: 'column', md: 'row' }}
                spacing={1}
                sx={{ mt: 1.5, alignItems: { xs: 'stretch', md: 'center' } }}
              >
                <TextField
                  size="small"
                  placeholder="reviewer"
                  slotProps={{ htmlInput: { 'aria-label': 'reviewer' } }}
                  value={approvalReviewer}
                  onChange={(event) => setApprovalReviewer(event.target.value)}
                />
                <TextField
                  size="small"
                  placeholder="scope（放行范围）"
                  slotProps={{ htmlInput: { 'aria-label': 'scope（放行范围）' } }}
                  value={approvalScope}
                  onChange={(event) => setApprovalScope(event.target.value)}
                />
                <Button
                  variant="outlined"
                  onClick={() => void handleApprove()}
                  disabled={approving}
                >
                  人工放行
                </Button>
                <Typography variant="caption" color="text.secondary" role="status">
                  {approvalStatus}
                </Typography>
              </Stack>
            )}

            <Box
              component="ol"
              sx={{ mt: 2, mb: 1, pl: 2.5, lineHeight: 2, color: 'text.secondary' }}
            >
              <li>先在“工作流程图”中检查任务依赖和负责人。</li>
              <li>点击下方“开始执行”，查看进度；需要你决定时会暂停提示。</li>
              <li>完成后展开任务查看结果，也可下载本次执行记录。</li>
            </Box>

            <Stack
              direction="row"
              spacing={1.5}
              useFlexGap
              sx={{ mt: 2, alignItems: 'center', flexWrap: 'wrap' }}
            >
              {resumable && (
                <Button
                  variant="contained"
                  onClick={() => void handleResume()}
                  disabled={actionBusy || Boolean(context?.execution_block) || Boolean(context?.execution_gate)}
                >
                  继续执行未完成任务（保留已完成）
                </Button>
              )}
              {!startHidden && (
                <Button
                  variant={resumable ? 'outlined' : 'contained'}
                  onClick={() => void handleStart()}
                  disabled={startDisabled}
                >
                  {execution
                    ? resumable
                      ? '重新开始（全量）'
                      : '▶ 再次执行'
                    : '▶ 开始执行'}
                </Button>
              )}
              {!stopHidden && (
                <Button
                  variant="outlined"
                  color="warning"
                  onClick={() => void handleStop()}
                  disabled={actionBusy}
                >
                  ■ 停止
                </Button>
              )}
              {isSimulated && (
                <FormControlLabel
                  control={
                    <Checkbox
                      checked={injectConflict}
                      onChange={(event) =>
                        setInjectConflict(event.target.checked)
                      }
                      slotProps={{ input: { id: 'exec-inject-conflict' } }}
                    />
                  }
                  label="模拟冲突"
                />
              )}
              {execution && (
                <Typography
                  variant="body2"
                  color="text.secondary"
                  role="status"
                >
                  {executionStatusMeta(execution.status).icon}{' '}
                  {executionStatusMeta(execution.status).label}
                </Typography>
              )}
            </Stack>

            {!execution ? (
              <Typography variant="body2" color="text.secondary" sx={{ mt: 1.5 }}>
                尚未开始执行。点击“开始执行”后，这里会显示任务进度和结果。
              </Typography>
            ) : (
              <Button
                component="a"
                href={`/api/plan/${encodeURIComponent(planId)}/execution`}
                download="execution.json"
                variant="text"
                sx={{ mt: 1.25 }}
              >
                下载本次执行记录
              </Button>
            )}
          </CardContent>
        </Card>

        {execution && (
          <ExecutionRecord
            planId={planId}
            execution={execution}
            workspaceFiles={workspaceFiles}
            workspaceLoading={workspaceLoading}
            workspaceError={workspaceError}
            openTasks={openTasks}
            onToggleTask={(taskId, open) => {
              setOpenTasks((previous) => {
                if (previous.has(taskId) === open) return previous
                const next = new Set(previous)
                if (open) next.add(taskId)
                else next.delete(taskId)
                return next
              })
            }}
            selectedNodeId={selectedNode?.id || ''}
            onOpenHuman={() => setHumanModalOpen(true)}
          />
        )}

        <Card component="section" sx={{ boxShadow: '0 10px 30px rgba(15, 23, 42, .08)' }}>
          <CardContent sx={{ p: { xs: 2.5, md: 3 } }}>
            <Typography variant="h6" component="h3" sx={{ fontWeight: 650 }}>
              执行之后：测试交付物
            </Typography>
            <Typography variant="body2" color="text.secondary" sx={{ mt: 1, lineHeight: 1.75 }}>
              {context?.execution_backend === 'agent'
                ? '真实执行完成后，每个任务都会保留独立验收结果、工具调用记录和改动文件；通过的任务可下载产物，整体交付验收结果会显示在执行记录中。'
                : '项目产物的自动验收待接入。现有“测试与质量”用于检查平台接口和流程。'}
            </Typography>
            <Button component="a" href="/testing" variant="text" sx={{ mt: 1 }}>
              查看平台自检说明
            </Button>
          </CardContent>
        </Card>
      </Box>

      <Dialog
        open={humanModalOpen && Boolean(human)}
        onClose={() => setHumanModalOpen(false)}
        maxWidth="md"
        fullWidth
      >
        {human && (
          <>
            <DialogTitle>需要人工干预</DialogTitle>
            <DialogContent dividers>
              <Typography variant="overline" color="primary" component="p">
                {human.task_id || ''} · {human.task_name || ''}
              </Typography>
              <Typography variant="h6" component="h3" sx={{ fontWeight: 650 }}>
                {human.headline || shortText(human.problem, 120) || '执行遇到无法自动解决的冲突'}
              </Typography>
              {human.raw_passed === true && (
                <Alert severity="warning" sx={{ mt: 1.5 }}>
                  独立验收 Agent 已判定通过，卡在平台证据校验环节
                  {human.category === 'evidence_validation_breaker'
                    ? '，已停止自动返工以避免继续消耗 Token'
                    : ''}
                  。
                </Alert>
              )}
              {human.detail && (
                <Typography variant="body2" color="text.secondary" sx={{ mt: 1.25 }}>
                  {human.detail}
                </Typography>
              )}
              <Typography variant="body2" color="text.secondary" sx={{ mt: 0.75 }}>
                {humanAttemptsText(execution || { status: 'waiting_human' }, human)}
              </Typography>

              {human.failed_checks && human.failed_checks.length > 0 ? (
                <Stack spacing={1.25} sx={{ mt: 2 }}>
                  {human.failed_checks.map((check, index) => {
                    const tool = check.failed_tool
                    const toolSummary = tool
                      ? [
                          tool.tool && `工具：${tool.tool}`,
                          tool.turn != null && `第 ${tool.turn} 轮`,
                          tool.exit_code != null && `exit_code=${tool.exit_code}`,
                          tool.timed_out && '超时',
                        ]
                          .filter(Boolean)
                          .join(' · ')
                      : ''
                    return (
                      <Box
                        key={`${check.acceptance_id || 'check'}-${index}`}
                        sx={{
                          p: 1.5,
                          borderRadius: 1.5,
                          border: 1,
                          borderColor: 'divider',
                          bgcolor: 'background.default',
                        }}
                      >
                        <Typography
                          component="span"
                          sx={{ fontFamily: 'monospace', fontSize: 12, fontWeight: 700 }}
                        >
                          {check.acceptance_id || `验收项 ${index + 1}`}
                        </Typography>
                        <Typography variant="body2" sx={{ mt: 0.5, fontWeight: 600 }}>
                          {check.error || '未通过'}
                        </Typography>
                        {tool && (tool.command || tool.path || tool.output_preview) && (
                          <Box
                            component="pre"
                            sx={{
                              m: 0,
                              mt: 1,
                              p: 1,
                              borderRadius: 1,
                              bgcolor: 'grey.100',
                              fontFamily: 'monospace',
                              fontSize: 12,
                              whiteSpace: 'pre-wrap',
                              wordBreak: 'break-word',
                            }}
                          >
                            {toolSummary ? `${toolSummary}\n` : ''}
                            {tool.command || tool.path || ''}
                            {tool.output_preview ? `\n${tool.output_preview}` : ''}
                          </Box>
                        )}
                        {check.item && (
                          <Box component="details" sx={{ mt: 1 }}>
                            <Typography
                              component="summary"
                              variant="caption"
                              color="text.secondary"
                              sx={{ cursor: 'pointer' }}
                            >
                              查看验收标准原文
                            </Typography>
                            <Typography
                              variant="body2"
                              color="text.secondary"
                              sx={{ mt: 0.5, whiteSpace: 'pre-wrap' }}
                            >
                              {check.item}
                            </Typography>
                          </Box>
                        )}
                      </Box>
                    )
                  })}
                </Stack>
              ) : (
                <Typography variant="body2" sx={{ mt: 2 }}>
                  {human.problem || '执行遇到无法自动解决的冲突'}
                </Typography>
              )}

              {human.blocked_downstream && human.blocked_downstream.length > 0 && (
                <Alert severity="info" sx={{ mt: 2 }}>
                  若选择跳过，将会阻塞以下任务：
                  {human.blocked_downstream.join('、')}
                </Alert>
              )}

              <Stack spacing={1} sx={{ mt: 2 }}>
                {humanOptions.map((option) => (
                  <Button
                    key={option.id}
                    variant="outlined"
                    onClick={() => handleHumanDecision(option)}
                    sx={{
                      justifyContent: 'flex-start',
                      textAlign: 'left',
                      flexDirection: 'column',
                      alignItems: 'flex-start',
                      py: 1.25,
                    }}
                  >
                    <Typography component="span" variant="body2" sx={{ fontWeight: 700 }}>
                      {option.label}
                    </Typography>
                    {option.description && (
                      <Typography component="span" variant="caption" color="text.secondary">
                        {option.description}
                      </Typography>
                    )}
                  </Button>
                ))}
              </Stack>
              <TextField
                id="human-note"
                label="补充说明（可选）"
                multiline
                minRows={2}
                fullWidth
                value={humanNote}
                onChange={(event) => setHumanNote(event.target.value)}
                slotProps={{ htmlInput: { maxLength: 500 } }}
                sx={{ mt: 2 }}
              />
            </DialogContent>
            <DialogActions>
              <Button onClick={() => setHumanModalOpen(false)}>稍后处理</Button>
            </DialogActions>
          </>
        )}
      </Dialog>
    </>
  )
}
