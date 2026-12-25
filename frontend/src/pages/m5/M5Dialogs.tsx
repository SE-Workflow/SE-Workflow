import { useEffect, useState, type ReactNode } from 'react'
import {
  Alert,
  Box,
  Button,
  Checkbox,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControlLabel,
  IconButton,
  MenuItem,
  Stack,
  TextField,
  Typography,
} from '@mui/material'
import {
  RELEASE_GATE_BLOCKER_CODES,
  type M5Contract,
  type M5Dependency,
  type M5Graph,
  type M5WorkflowState,
} from '../../api/m5Workflow'
import {
  DEFAULT_ACTION_LABELS,
  DISPOSITIONS,
  REVIEW_CATEGORIES,
  STATUS_LABELS,
  computeSizeInfo,
  pendingReviewItems,
  type M5AttentionItem,
} from './m5Utils'

export interface ActionPromptRequest {
  action: string
  extra?: Record<string, unknown>
  titleOverride?: string
  reasonPrefix?: string
  reasonPlaceholder?: string
}

function M5DialogTitle({
  children,
  onClose,
}: {
  children: ReactNode
  onClose: () => void
}) {
  return (
    <DialogTitle sx={{ pr: 7, position: 'relative' }}>
      {children}
      <IconButton
        aria-label="关闭弹窗"
        size="small"
        onClick={onClose}
        sx={{ position: 'absolute', right: 12, top: 10 }}
      >
        <Box component="span" aria-hidden sx={{ fontSize: 22, lineHeight: 1 }}>
          ×
        </Box>
      </IconButton>
    </DialogTitle>
  )
}

interface M5DecisionDialogProps {
  open: boolean
  state: M5WorkflowState
  contract: M5Contract | null
  request: ActionPromptRequest | null
  onClose: () => void
  onSubmit: (action: string, payload: Record<string, unknown>) => void
}

export function M5DecisionDialog({
  open,
  state,
  contract,
  request,
  onClose,
  onSubmit,
}: M5DecisionDialogProps) {
  const [actor, setActor] = useState('')
  const [reason, setReason] = useState('')
  const [oversizedConfirmed, setOversizedConfirmed] = useState(false)
  const [decisions, setDecisions] = useState<
    Record<string, { disposition: string; rationale: string }>
  >({})
  const [formError, setFormError] = useState('')

  const action = request?.action ?? ''
  const adjudicating = action === 'adjudicate'
  const pending = adjudicating ? pendingReviewItems(state) : []
  const sizeInfo = computeSizeInfo(state)
  const needsOversized =
    action === 'confirm' &&
    sizeInfo.oversized.length > 0 &&
    sizeInfo.mode !== 'advisory'
  const isWaive = needsOversized && sizeInfo.mode === 'strict'

  useEffect(() => {
    if (open) {
      setActor('')
      setReason('')
      setOversizedConfirmed(false)
      setFormError('')
      const init: Record<string, { disposition: string; rationale: string }> = {}
      for (const item of pending) {
        init[item.item_id] = { disposition: '', rationale: '' }
      }
      setDecisions(init)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, action, state.sequence])

  if (!request) return null

  const actionLabels = { ...DEFAULT_ACTION_LABELS, ...(contract?.actions ?? {}) }
  const title =
    request.titleOverride ??
    actionLabels[isWaive ? 'waive' : action] ??
    action

  const handleConfirm = () => {
    if (!actor.trim() || !reason.trim()) {
      setFormError('请填写操作人和理由。')
      return
    }
    if (needsOversized && !isWaive && !oversizedConfirmed) {
      setFormError('请勾选确认保留超限任务。')
      return
    }
    const payload: Record<string, unknown> = {
      ...(request.extra ?? {}),
      actor: actor.trim(),
      reason: (request.reasonPrefix ?? '') + reason.trim(),
      confirmed: true,
    }
    if (isWaive) {
      payload.waived_tasks = sizeInfo.oversized.map((x) => x.task_id)
      payload.waiver_reason = payload.reason
    } else if (needsOversized) {
      payload.oversized_confirmed = true
    }
    if (adjudicating) {
      const list = []
      for (const item of pending) {
        const d = decisions[item.item_id]
        if (!d?.disposition || !d.rationale.trim()) {
          setFormError(`请为审查项 [${item.item_id}] 选择处置方式并填写依据。`)
          return
        }
        list.push({
          item_id: item.item_id,
          disposition: d.disposition,
          rationale: d.rationale.trim(),
        })
      }
      payload.decisions = list
    }
    onSubmit(action, payload)
  }

  return (
    <Dialog open={open} onClose={onClose} maxWidth="sm" fullWidth>
      <M5DialogTitle onClose={onClose}>{title}</M5DialogTitle>
      <DialogContent dividers>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
          当前版本 v{state.revision} · {state.source?.source_version || '—'}。操作将记入历史，已审批版本会保留。
        </Typography>

        {request.extra?.restore_sequence != null && (
          <Alert severity="info" sx={{ mb: 2 }}>
            从记录 #{String(request.extra.restore_sequence)} 恢复到{' '}
            {contract?.stages?.[String(request.extra.stage)] ?? String(request.extra.stage)}
            ，重新执行门禁并再次人工确认。
          </Alert>
        )}

        {action === 'refine' && (
          <Alert severity="info" sx={{ mb: 2 }}>
            基于当前图局部拆分超限任务并重新审查。本次操作会调用模型，保留当前版本和原粒度配置。
          </Alert>
        )}

        {needsOversized && (
          <Alert severity="warning" sx={{ mb: 2 }}>
            <Typography variant="body2" sx={{ fontWeight: 650, mb: 0.5 }}>
              以下任务仍超限，提交后将保留这些任务并排期：
            </Typography>
            {sizeInfo.oversized.map((x) => (
              <Typography key={x.task_id} variant="caption" sx={{ display: 'block' }}>
                • {x.message || x.task_id}
              </Typography>
            ))}
            {!isWaive && (
              <FormControlLabel
                sx={{ mt: 1 }}
                control={
                  <Checkbox
                    size="small"
                    checked={oversizedConfirmed}
                    onChange={(e) => setOversizedConfirmed(e.target.checked)}
                  />
                }
                label="我已核对并确认保留全部超限任务"
              />
            )}
          </Alert>
        )}

        {adjudicating && (
          <Stack spacing={1.5} sx={{ mb: 2 }}>
            <Typography variant="body2">
              请逐项核对原文并说明依据。提交后重新校验硬门禁，排期和发布仍需分别确认。
            </Typography>
            {pending.map((item) => (
              <Box
                key={item.item_id}
                sx={{ p: 1.5, borderRadius: 2, border: '1px solid', borderColor: 'divider' }}
              >
                <Typography variant="subtitle2" sx={{ fontWeight: 700 }}>
                  [{item.item_id}] {REVIEW_CATEGORIES[item.type ?? ''] ?? '审查意见'}{' '}
                  {item.nodes?.join('、')}
                </Typography>
                <Typography variant="body2" sx={{ my: 0.5 }}>
                  {item.message}
                </Typography>
                {item.fix_suggestion && (
                  <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mb: 1 }}>
                    建议：{item.fix_suggestion}
                  </Typography>
                )}
                <Stack spacing={1}>
                  <TextField
                    select
                    size="small"
                    label="处置方式"
                    value={decisions[item.item_id]?.disposition ?? ''}
                    onChange={(e) =>
                      setDecisions((prev) => ({
                        ...prev,
                        [item.item_id]: {
                          ...prev[item.item_id],
                          disposition: e.target.value,
                        },
                      }))
                    }
                    fullWidth
                  >
                    {Object.entries(DISPOSITIONS).map(([k, v]) => (
                      <MenuItem key={k} value={k}>{v}</MenuItem>
                    ))}
                  </TextField>
                  <TextField
                    size="small"
                    label="单条依据"
                    multiline
                    minRows={2}
                    value={decisions[item.item_id]?.rationale ?? ''}
                    onChange={(e) =>
                      setDecisions((prev) => ({
                        ...prev,
                        [item.item_id]: {
                          ...prev[item.item_id],
                          rationale: e.target.value,
                        },
                      }))
                    }
                    fullWidth
                  />
                </Stack>
              </Box>
            ))}
          </Stack>
        )}

        {formError && (
          <Alert severity="error" sx={{ mb: 1.5 }}>
            {formError}
          </Alert>
        )}

        <Stack spacing={1.5}>
          <TextField
            size="small"
            label="操作人"
            value={actor}
            onChange={(e) => setActor(e.target.value)}
            required
            fullWidth
          />
          <TextField
            size="small"
            label={
              adjudicating
                ? '裁决总理由'
                : isWaive
                  ? '豁免理由（适用于上列全部任务）'
                  : '理由或模型修订要求'
            }
            placeholder={request.reasonPlaceholder}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            multiline
            minRows={3}
            required
            fullWidth
          />
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>取消</Button>
        <Button variant="contained" onClick={handleConfirm}>
          {adjudicating
            ? '确认裁决并重新校验'
            : isWaive
              ? '确认豁免并排期'
              : '确认并执行'}
        </Button>
      </DialogActions>
    </Dialog>
  )
}

interface M5ProblemDialogProps {
  open: boolean
  state: M5WorkflowState
  contract: M5Contract | null
  onClose: () => void
  onAdjudicate: () => void
  onEditInput: () => void
  onRetryStage: () => void
  onPreviousStage: () => void
  onOpenHistory: () => void
  onRevise: () => void
  onRepair: () => void
  onCancelWorkflow: () => void
}

export function M5ProblemDialog({
  open,
  state,
  contract,
  onClose,
  onAdjudicate,
  onEditInput,
  onRetryStage,
  onPreviousStage,
  onOpenHistory,
  onRevise,
  onRepair,
  onCancelWorkflow,
}: M5ProblemDialogProps) {
  const p = state.problem
  if (!p) return null
  const review =
    p.stage_id === 'semantics'
      ? state.semantic_review
      : p.stage_id === 'review'
        ? state.review
        : null
  const blockers = review?.blockers ?? []
  const pending = pendingReviewItems(state)
  const upstreamLocked =
    ['input', 'design', 'semantics'].includes(p.stage_id) &&
    Boolean(state.input?.run_id)
  const releaseGateBlocked =
    RELEASE_GATE_BLOCKER_CODES.has(p.type) ||
    (state.diagnostics?.blockers ?? []).some((item) =>
      RELEASE_GATE_BLOCKER_CODES.has(item.code),
    )
  const autoReviseDisabled = !Boolean(state.source?.options?.auto_revise)

  return (
    <Dialog open={open} onClose={onClose} maxWidth="md" fullWidth>
      <M5DialogTitle onClose={onClose}>需要人工处理 · {p.stage_name}</M5DialogTitle>
      <DialogContent dividers>
        <Stack spacing={1} sx={{ mb: 2 }}>
          <Typography variant="body2">
            <strong>类型与级别：</strong>
            {blockers.length ? `模型审查 · ${blockers.length} 项阻塞` : `${p.type} · 阻塞`}
          </Typography>
          {!pending.length && !blockers.length && (
            <>
              <Typography variant="body2"><strong>具体问题：</strong>{p.detail}</Typography>
              <Typography variant="body2"><strong>原因：</strong>{p.cause}</Typography>
            </>
          )}
          {p.affected?.length > 0 && (
            <Typography variant="body2">
              <strong>影响范围：</strong>{p.affected.join('、')}
            </Typography>
          )}
          <Typography variant="body2"><strong>后续影响：</strong>{p.impact}</Typography>
          <Typography variant="body2"><strong>建议处理：</strong>{p.suggestion}</Typography>
          {p.rollback_stage && (
            <Typography variant="body2">
              <strong>建议回退：</strong>
              {contract?.stages?.[p.rollback_stage] ?? p.rollback_stage}
            </Typography>
          )}
        </Stack>

        {upstreamLocked && (
          <Alert severity="info" sx={{ mb: 2 }}>
            当前使用模块 1 审批版本，M5 不直接改写上游规格。请回到模块 1 修订并生成新审批版本，或重新导入本地 SDD 设计规格。
          </Alert>
        )}

        {releaseGateBlocked && autoReviseDisabled && (
          <Alert severity="warning" sx={{ mb: 2 }}>
            当前规格命中上线/发布范围要求，但未勾选「根据诊断与审查证据自动修订一次」。建议点击下方「让模型修复（需人工确认）」补齐发布门禁与测试收口闭环，或后续在任务规划页勾选自动修订。
          </Alert>
        )}

        {pending.length > 0 ? (
          <Stack spacing={1} sx={{ mb: 2 }}>
            {pending.map((item) => (
              <Alert key={item.item_id} severity="error">
                <Typography variant="subtitle2" sx={{ fontWeight: 700 }}>
                  [{item.item_id}] {REVIEW_CATEGORIES[item.type ?? ''] ?? '审查意见'}{' '}
                  {item.nodes?.join('、')}
                </Typography>
                <Typography variant="body2">{item.message}</Typography>
                {item.fix_suggestion && (
                  <Typography variant="caption" sx={{ display: 'block', mt: 0.5 }}>
                    建议：{item.fix_suggestion}
                  </Typography>
                )}
              </Alert>
            ))}
          </Stack>
        ) : (
          blockers.map((text, idx) => (
            <Alert key={idx} severity="error" sx={{ mb: 1 }}>
              问题 {idx + 1}：{text}
            </Alert>
          ))
        )}

        {review?.warnings && review.warnings.length > 0 && (
          <Box component="details" sx={{ mb: 1.5 }}>
            <Box component="summary" sx={{ cursor: 'pointer', fontWeight: 650 }}>
              非阻塞建议（{review.warnings.length}）
            </Box>
            {review.warnings.map((w, i) => (
              <Typography key={i} variant="body2" sx={{ fontSize: 12.5, pl: 1 }}>
                • {w}
              </Typography>
            ))}
          </Box>
        )}

        <Box component="details" sx={{ mb: 1.5 }}>
          <Box component="summary" sx={{ cursor: 'pointer', fontWeight: 650 }}>
            当前验证结果
          </Box>
          <Box
            component="pre"
            sx={{ p: 1, bgcolor: '#f8fafc', fontSize: 11, overflow: 'auto', maxHeight: 240 }}
          >
            {JSON.stringify(p.validation_result, null, 2)}
          </Box>
        </Box>
      </DialogContent>
      <DialogActions sx={{ flexWrap: 'wrap', gap: 1, px: 2, py: 1.5 }}>
        {!upstreamLocked && (
          <Button variant="contained" color="warning" onClick={onRepair}>
            让模型修复（需人工确认）
          </Button>
        )}
        {pending.length > 0 && (
          <Button variant="outlined" color="warning" onClick={onAdjudicate}>
            人工裁决并放行
          </Button>
        )}
        <Button variant="outlined" onClick={onRetryStage}>重试当前阶段</Button>
        <Button variant="outlined" onClick={onEditInput}>修改规格或输入</Button>
        <Button variant="outlined" onClick={onRevise}>重新调用模型</Button>
        <Button variant="outlined" onClick={onPreviousStage}>返回上一阶段</Button>
        <Button variant="outlined" onClick={onOpenHistory}>选择回退阶段</Button>
        <Button color="error" onClick={onCancelWorkflow}>取消任务</Button>
        <Button onClick={onClose}>关闭</Button>
      </DialogActions>
    </Dialog>
  )
}

interface M5RepairDialogProps {
  open: boolean
  state: M5WorkflowState
  contract: M5Contract | null
  busy: boolean
  onClose: () => void
  onSubmit: (action: string, payload: Record<string, unknown>) => void
}

export function M5RepairDialog({
  open,
  state,
  contract,
  busy,
  onClose,
  onSubmit,
}: M5RepairDialogProps) {
  const repair = state.repair
  const [actor, setActor] = useState('')
  const [feedback, setFeedback] = useState('')
  const [confirmReason, setConfirmReason] = useState('')
  const [answers, setAnswers] = useState<string[]>([])
  const [formError, setFormError] = useState('')
  const questionKey = (repair?.questions ?? []).join('\u0001')

  useEffect(() => {
    if (open && repair?.id) setActor('')
  }, [open, repair?.id])

  useEffect(() => {
    if (open) {
      setFormError('')
      setAnswers((repair?.questions ?? []).map(() => ''))
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, repair?.id, repair?.status, questionKey])

  useEffect(() => {
    if (open) setFeedback('')
  }, [open, repair?.id, repair?.summary])

  if (!repair) return null

  const actionLabels = { ...DEFAULT_ACTION_LABELS, ...(contract?.actions ?? {}) }
  const isQuestion = repair.status === 'needs_human' || state.status === 'awaiting_repair_input'
  const questions = repair.questions ?? []
  const content = repair.content
  const targetLabel =
    repair.target === 'sdd' ? '设计规格 SDD（design-v001 标准）' : '任务图'

  const submitCancel = () => {
    onSubmit('repair_cancel', { actor: actor.trim() || '用户' })
  }

  const submitConfirm = () => {
    if (!actor.trim()) {
      setFormError('请填写操作人。')
      return
    }
    onSubmit('repair_confirm', {
      actor: actor.trim(),
      reason: confirmReason.trim() || '确认模型修复提案并继续执行',
      confirmed: true,
      repair_id: repair.id,
    })
  }

  const submitReject = () => {
    if (!actor.trim()) {
      setFormError('请填写操作人。')
      return
    }
    if (!feedback.trim()) {
      setFormError('请填写打回修改要求，模型将按该要求重新生成提案。')
      return
    }
    onSubmit('repair_reject', {
      actor: actor.trim(),
      feedback: feedback.trim(),
      repair_id: repair.id,
    })
  }

  const submitAnswer = () => {
    if (!actor.trim()) {
      setFormError('请填写操作人。')
      return
    }
    if (!questions.length || answers.length !== questions.length || answers.some((a) => !a.trim())) {
      setFormError('请逐项回答模型提出的全部问题。')
      return
    }
    onSubmit('repair_answer', {
      actor: actor.trim(),
      answers: answers.map((a) => a.trim()),
      repair_id: repair.id,
    })
  }

  return (
    <Dialog open={open} onClose={onClose} maxWidth="md" fullWidth>
      <M5DialogTitle onClose={onClose}>
        {isQuestion ? '模型需要补充信息' : '模型修复提案 · 待人工确认'} · {repair.stage_name}
      </M5DialogTitle>
      <DialogContent dividers>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
          当前版本 v{state.revision} · 修改目标：{targetLabel}。所有修改必须经人工确认后才会应用。
        </Typography>

        {repair.error && (
          <Alert severity="error" sx={{ mb: 1.5 }}>
            上次模型修复请求未完成：{repair.error}。可调整后重试，或取消本次修复。
          </Alert>
        )}

        {isQuestion ? (
          <Stack spacing={1.5} sx={{ mb: 2 }}>
            <Alert severity="info">
              模型对如何修复存在不确定项，需要你补充后才能收敛。提交回答后仍只生成待确认提案，不会直接改正式工件。
            </Alert>
            {repair.summary && (
              <Typography variant="body2">
                <strong>原因说明：</strong>{repair.summary}
              </Typography>
            )}
            {questions.map((question, index) => (
              <Box
                key={index}
                sx={{ p: 1.5, borderRadius: 2, border: '1px solid', borderColor: 'divider' }}
              >
                <Typography variant="body2" sx={{ fontWeight: 650, mb: 1 }}>
                  问题 {index + 1}：{question}
                </Typography>
                <TextField
                  size="small"
                  label={`回答 ${index + 1}`}
                  value={answers[index] ?? ''}
                  onChange={(e) =>
                    setAnswers((prev) => {
                      const next = [...prev]
                      next[index] = e.target.value
                      return next
                    })
                  }
                  multiline
                  minRows={2}
                  required
                  fullWidth
                />
              </Box>
            ))}
          </Stack>
        ) : (
          <Stack spacing={1.5} sx={{ mb: 2 }}>
            <Alert severity="warning">
              模型仅生成修复提案，确认前不会修改正式工件；确认后将应用该提案并重新执行后续门禁。
            </Alert>
            {repair.summary && (
              <Typography variant="body2">
                <strong>修改说明：</strong>{repair.summary}
              </Typography>
            )}
            {typeof repair.attempts === 'number' && repair.attempts > 0 && (
              <Typography variant="caption" color="text.secondary">
                模型调用轮次：{repair.attempts} / 6
              </Typography>
            )}
            {repair.target === 'sdd' && typeof content === 'string' ? (
              <Box component="details">
                <Box component="summary" sx={{ cursor: 'pointer', fontWeight: 650 }}>
                  查看完整 SDD 提案（{content.length} 字符，确认前不会覆盖当前规格）
                </Box>
                <Box
                  component="pre"
                  sx={{
                    p: 1.5,
                    mt: 1,
                    bgcolor: '#f8fafc',
                    borderRadius: 1,
                    fontSize: 11.5,
                    overflow: 'auto',
                    maxHeight: 320,
                    whiteSpace: 'pre-wrap',
                  }}
                >
                  {content}
                </Box>
              </Box>
            ) : repair.target === 'graph' && typeof content === 'object' && content !== null ? (
              <Box component="details">
                <Box component="summary" sx={{ cursor: 'pointer', fontWeight: 650 }}>
                  查看任务图 JSON（{content.tasks?.length ?? 0} 个任务 /{' '}
                  {content.dependencies?.length ?? 0} 条依赖）
                </Box>
                <Box
                  component="pre"
                  sx={{
                    p: 1.5,
                    mt: 1,
                    bgcolor: '#f8fafc',
                    borderRadius: 1,
                    fontSize: 11,
                    overflow: 'auto',
                    maxHeight: 320,
                  }}
                >
                  {JSON.stringify(content, null, 2)}
                </Box>
              </Box>
            ) : null}
          </Stack>
        )}

        {formError && (
          <Alert severity="error" sx={{ mb: 1.5 }}>
            {formError}
          </Alert>
        )}

        <Stack spacing={1.5}>
          <TextField
            size="small"
            label="操作人"
            value={actor}
            onChange={(e) => setActor(e.target.value)}
            required
            fullWidth
          />
          {!isQuestion && (
            <>
              <TextField
                size="small"
                label="确认说明（选填）"
                placeholder="默认：确认模型修复提案并继续执行"
                value={confirmReason}
                onChange={(e) => setConfirmReason(e.target.value)}
                fullWidth
              />
              <TextField
                size="small"
                label="打回修改要求（打回重新修改时必填）"
                placeholder="例如：只修复问题 2，保留其余任务与既有验收，不要删除任何需求。"
                value={feedback}
                onChange={(e) => setFeedback(e.target.value)}
                multiline
                minRows={3}
                fullWidth
              />
            </>
          )}
        </Stack>
      </DialogContent>
      <DialogActions sx={{ flexWrap: 'wrap', gap: 1, px: 2, py: 1.5 }}>
        <Button onClick={onClose}>
          稍后处理
        </Button>
        <Button color="error" onClick={submitCancel} disabled={busy}>
          {actionLabels.repair_cancel}
        </Button>
        {isQuestion ? (
          <Button variant="contained" onClick={submitAnswer} disabled={busy}>
            {actionLabels.repair_answer}
          </Button>
        ) : (
          <>
            <Button
              variant="outlined"
              color="warning"
              onClick={submitReject}
              disabled={busy}
            >
              {actionLabels.repair_reject}
            </Button>
            <Button variant="contained" onClick={submitConfirm} disabled={busy}>
              {actionLabels.repair_confirm}
            </Button>
          </>
        )}
      </DialogActions>
    </Dialog>
  )
}

interface M5EditTaskDialogProps {
  open: boolean
  state: M5WorkflowState
  taskId: string | null
  onClose: () => void
  onSubmit: (nextGraph: M5Graph) => void
}

export function M5EditTaskDialog({
  open,
  state,
  taskId,
  onClose,
  onSubmit,
}: M5EditTaskDialogProps) {
  const task = state.graph?.tasks.find((t) => t.task_id === taskId)
  const [name, setName] = useState('')
  const [desc, setDesc] = useState('')
  const [priority, setPriority] = useState('P1')
  const [agent, setAgent] = useState('')
  const [roleReason, setRoleReason] = useState('')
  const [effort, setEffort] = useState('1')
  const [inputs, setInputs] = useState('')
  const [outputs, setOutputs] = useState('')
  const [deliverables, setDeliverables] = useState('')
  const [criteria, setCriteria] = useState('')
  const [verifyMethod, setVerifyMethod] = useState('')

  useEffect(() => {
    if (open && task) {
      setName(task.task_name)
      setDesc(task.task_description)
      setPriority(task.priority)
      setAgent(task.suggested_agent)
      setRoleReason(task.role_assignment_reason || '')
      setEffort(String(task.estimated_effort_person_days))
      setInputs(task.task_inputs.join('\n'))
      setOutputs(task.task_outputs.join('\n'))
      setDeliverables(task.deliverables.join('\n'))
      setCriteria(task.acceptance_criteria.join('\n'))
      setVerifyMethod(task.verification_method || '')
    }
  }, [open, task])

  if (!task || !state.graph) return null

  const splitLines = (v: string) =>
    v.split('\n').map((x) => x.trim()).filter(Boolean)

  const handleSave = () => {
    const next = structuredClone(state.graph!)
    const target = next.tasks.find((x) => x.task_id === task.task_id)
    if (!target) return
    target.task_name = name.trim()
    target.task_description = desc.trim()
    target.priority = priority
    target.suggested_agent = agent
    target.owner_role = state.agents?.[agent]?.role ?? target.owner_role
    target.role_assignment_reason = roleReason.trim()
    target.estimated_effort_person_days = Number(effort)
    target.task_inputs = splitLines(inputs)
    target.task_outputs = splitLines(outputs)
    target.deliverables = splitLines(deliverables)
    target.acceptance_criteria = splitLines(criteria)
    target.verification_method = verifyMethod.trim()
    onSubmit(next)
  }

  return (
    <Dialog open={open} onClose={onClose} maxWidth="sm" fullWidth>
      <M5DialogTitle onClose={onClose}>修订任务 · {task.task_id}</M5DialogTitle>
      <DialogContent dividers>
        <Stack spacing={1.5}>
          <TextField size="small" label="任务名称" value={name} onChange={(e) => setName(e.target.value)} fullWidth />
          <TextField size="small" label="任务说明" value={desc} onChange={(e) => setDesc(e.target.value)} multiline minRows={3} fullWidth />
          <Stack direction="row" spacing={1.5}>
            <TextField select size="small" label="优先级" value={priority} onChange={(e) => setPriority(e.target.value)} sx={{ width: 120 }}>
              {['P0', 'P1', 'P2', 'P3'].map((v) => <MenuItem key={v} value={v}>{v}</MenuItem>)}
            </TextField>
            <TextField select size="small" label="承接 Agent" value={agent} onChange={(e) => setAgent(e.target.value)} fullWidth>
              {Object.entries(state.agents ?? {}).map(([id, a]) => (
                <MenuItem key={id} value={id}>{a.name} · {id}</MenuItem>
              ))}
            </TextField>
          </Stack>
          <TextField
            size="small"
            type="number"
            label={`估算人日${task.optimistic_effort != null ? `（${task.optimistic_effort} 至 ${task.pessimistic_effort}）` : ''}`}
            value={effort}
            onChange={(e) => setEffort(e.target.value)}
            fullWidth
          />
          <TextField size="small" label="分配依据" value={roleReason} onChange={(e) => setRoleReason(e.target.value)} multiline minRows={2} fullWidth />
          <TextField size="small" label="任务输入（每行一条）" value={inputs} onChange={(e) => setInputs(e.target.value)} multiline minRows={2} fullWidth />
          <TextField size="small" label="任务输出（每行一条）" value={outputs} onChange={(e) => setOutputs(e.target.value)} multiline minRows={2} fullWidth />
          <TextField size="small" label="交付物（每行一条）" value={deliverables} onChange={(e) => setDeliverables(e.target.value)} multiline minRows={2} fullWidth />
          <TextField size="small" label="验收标准（每行一条）" value={criteria} onChange={(e) => setCriteria(e.target.value)} multiline minRows={3} fullWidth />
          <TextField size="small" label="验证方法" value={verifyMethod} onChange={(e) => setVerifyMethod(e.target.value)} multiline minRows={2} fullWidth />
          <Typography variant="caption" color="text.secondary">
            提交后会创建新版本并重新审查，保留原版本。
          </Typography>
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>取消</Button>
        <Button variant="contained" onClick={handleSave}>下一步 · 提交修订</Button>
      </DialogActions>
    </Dialog>
  )
}

interface M5EditEdgeDialogProps {
  open: boolean
  state: M5WorkflowState
  initialStart?: string
  initialEnd?: string
  onClose: () => void
  onSubmit: (nextGraph: M5Graph) => void
}

export function M5EditEdgeDialog({
  open,
  state,
  initialStart,
  initialEnd,
  onClose,
  onSubmit,
}: M5EditEdgeDialogProps) {
  const graph = state.graph
  const [selectedIdx, setSelectedIdx] = useState<string>('new')
  const [fromId, setFromId] = useState('')
  const [toId, setToId] = useState('')
  const [deliverable, setDeliverable] = useState('')
  const [successorIn, setSuccessorIn] = useState('')
  const [reason, setReason] = useState('')
  const [mapping, setMapping] = useState('')
  const [refIdx, setRefIdx] = useState(0)
  const [err, setErr] = useState('')

  const tasksMap = new Map((graph?.tasks ?? []).map((t) => [t.task_id, t]))

  const loadEdge = (idxStr: string, fallbackFrom?: string, fallbackTo?: string) => {
    if (!graph) return
    setSelectedIdx(idxStr)
    const edge = idxStr === 'new' ? undefined : graph.dependencies[Number(idxStr)]
    const f = edge?.source_task_id || fallbackFrom || graph.tasks[0]?.task_id || ''
    const t =
      edge?.target_task_id ||
      fallbackTo ||
      graph.tasks.find((x) => x.task_id !== f)?.task_id ||
      f
    setFromId(f)
    setToId(t)
    setDeliverable(edge?.predecessor_deliverable || tasksMap.get(f)?.deliverables[0] || '')
    setSuccessorIn(edge?.successor_input || tasksMap.get(t)?.task_inputs[0] || '')
    setReason(edge?.dependency_reason || '')
    setMapping(edge?.handoff_mapping || '')
    setRefIdx(0)
    setErr('')
  }

  useEffect(() => {
    if (open && graph) {
      loadEdge('new', initialStart, initialEnd)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, initialStart, initialEnd])

  if (!graph) return null

  const fromTask = tasksMap.get(fromId)
  const toTask = tasksMap.get(toId)
  const existingEdge = selectedIdx === 'new' ? undefined : graph.dependencies[Number(selectedIdx)]
  const refs = [
    ...(existingEdge?.source_refs ?? []),
    ...(fromTask?.source_refs ?? []),
    ...(toTask?.source_refs ?? []),
  ]

  const handleSave = () => {
    if (!fromId || !toId || fromId === toId) {
      setErr('请选择两个不同的任务。')
      return
    }
    if (!reason.trim()) {
      setErr('请填写依赖原因。')
      return
    }
    const next = structuredClone(graph)
    const nextEdge: M5Dependency = {
      source_task_id: fromId,
      target_task_id: toId,
      dependency_type: 'FS',
      dependency_reason: reason.trim(),
      predecessor_deliverable: deliverable,
      successor_input: successorIn,
      source_refs:
        existingEdge && refIdx === 0 && existingEdge.source_task_id === fromId && existingEdge.target_task_id === toId
          ? existingEdge.source_refs
          : refs[refIdx]
            ? [refs[refIdx]]
            : [],
    }
    if (mapping.trim()) nextEdge.handoff_mapping = mapping.trim()
    if (existingEdge) {
      next.dependencies[Number(selectedIdx)] = nextEdge
    } else {
      next.dependencies.push(nextEdge)
    }
    onSubmit(next)
  }

  const handleDelete = () => {
    if (selectedIdx === 'new') return
    const next = structuredClone(graph)
    next.dependencies.splice(Number(selectedIdx), 1)
    onSubmit(next)
  }

  return (
    <Dialog open={open} onClose={onClose} maxWidth="sm" fullWidth>
      <M5DialogTitle onClose={onClose}>编辑依赖与交接</M5DialogTitle>
      <DialogContent dividers>
        <Stack spacing={1.5}>
          {err && <Alert severity="error">{err}</Alert>}
          <TextField
            select
            size="small"
            label="选择依赖"
            value={selectedIdx}
            onChange={(e) => loadEdge(e.target.value)}
            fullWidth
          >
            <MenuItem value="new">新增依赖</MenuItem>
            {graph.dependencies.map((e, i) => (
              <MenuItem key={i} value={String(i)}>
                {e.source_task_id} → {e.target_task_id} · {e.predecessor_deliverable || e.dependency_reason}
              </MenuItem>
            ))}
          </TextField>
          <TextField
            select
            size="small"
            label="前置任务"
            value={fromId}
            onChange={(e) => {
              const id = e.target.value
              setFromId(id)
              setDeliverable(tasksMap.get(id)?.deliverables[0] || '')
            }}
            fullWidth
          >
            {graph.tasks.map((t) => (
              <MenuItem key={t.task_id} value={t.task_id}>
                {t.task_id} · {t.task_name}
              </MenuItem>
            ))}
          </TextField>
          <TextField
            select
            size="small"
            label="前置交付物"
            value={deliverable}
            onChange={(e) => setDeliverable(e.target.value)}
            fullWidth
          >
            {(fromTask?.deliverables ?? []).map((d) => (
              <MenuItem key={d} value={d}>{d}</MenuItem>
            ))}
          </TextField>
          <TextField
            select
            size="small"
            label="后续任务"
            value={toId}
            onChange={(e) => {
              const id = e.target.value
              setToId(id)
              setSuccessorIn(tasksMap.get(id)?.task_inputs[0] || '')
            }}
            fullWidth
          >
            {graph.tasks.map((t) => (
              <MenuItem key={t.task_id} value={t.task_id}>
                {t.task_id} · {t.task_name}
              </MenuItem>
            ))}
          </TextField>
          <TextField
            select
            size="small"
            label="后续输入"
            value={successorIn}
            onChange={(e) => setSuccessorIn(e.target.value)}
            fullWidth
          >
            {(toTask?.task_inputs ?? []).map((inp) => (
              <MenuItem key={inp} value={inp}>{inp}</MenuItem>
            ))}
          </TextField>
          <TextField size="small" label="依赖原因" value={reason} onChange={(e) => setReason(e.target.value)} multiline minRows={2} fullWidth />
          <TextField
            size="small"
            label="交接映射依据（选填）"
            value={mapping}
            onChange={(e) => setMapping(e.target.value)}
            multiline
            minRows={2}
            fullWidth
          />
          {refs.length > 0 && (
            <TextField
              select
              size="small"
              label="引用已核对的来源原文"
              value={refIdx}
              onChange={(e) => setRefIdx(Number(e.target.value))}
              fullWidth
            >
              {refs.map((r, i) => (
                <MenuItem key={i} value={i}>
                  {r.source_file} L{r.line} · {r.quote.slice(0, 60)}
                </MenuItem>
              ))}
            </TextField>
          )}
        </Stack>
      </DialogContent>
      <DialogActions>
        {selectedIdx !== 'new' && (
          <Button color="error" onClick={handleDelete} sx={{ mr: 'auto' }}>
            删除此依赖
          </Button>
        )}
        <Button onClick={onClose}>取消</Button>
        <Button variant="contained" onClick={handleSave}>提交修订</Button>
      </DialogActions>
    </Dialog>
  )
}

interface M5AttentionDialogProps {
  open: boolean
  item: M5AttentionItem | null
  state: M5WorkflowState
  primaryLabel?: string | null
  onPrimary?: (() => void) | null
  onOpenQuality?: (() => void) | null
  onClose: () => void
}

export function M5AttentionDialog({
  open,
  item,
  state,
  primaryLabel,
  onPrimary,
  onOpenQuality,
  onClose,
}: M5AttentionDialogProps) {
  if (!item) return null
  const isConfirmation = item.kind === 'confirmation'
  const isApproval = item.kind === 'approval'
  const sizeInfo = computeSizeInfo(state)
  return (
    <Dialog open={open} onClose={onClose} maxWidth="md" fullWidth>
      <M5DialogTitle onClose={onClose}>{item.title}</M5DialogTitle>
      <DialogContent dividers>
        {isConfirmation && (
          <Stack spacing={1.5}>
            <Alert severity="info">
              任务图已生成并通过门禁，当前等待人工确认；确认后才会进入排期与文档生成。你可以关闭本弹窗后继续查看页面，页面上的按钮可随时重新打开提示。
            </Alert>
            <Typography variant="body2">
              当前版本 v{state.revision} · 任务 {state.graph?.tasks?.length ?? 0} 个 · 依赖{' '}
              {state.graph?.dependencies?.length ?? 0} 条。
            </Typography>
            {sizeInfo.oversized.length > 0 && (
              <Alert severity={sizeInfo.mode === 'strict' ? 'warning' : 'info'}>
                粒度检查发现 {sizeInfo.oversized.length} 项超限任务（当前模式：{sizeInfo.mode}
                ）。{sizeInfo.mode === 'strict'
                  ? '严格模式下需要确认保留或先拆分超限任务。'
                  : '确认后仍可继续拆分或按建议处理。'}
              </Alert>
            )}
            {item.warning_count ? (
              <Typography variant="body2" color="text.secondary">
                当前另有 {item.warning_count} 条非阻塞提醒，可在关闭本弹窗后继续查看。
              </Typography>
            ) : null}
          </Stack>
        )}
        {isApproval && (
          <Stack spacing={1.5}>
            <Alert severity="info">
              任务图已确认并完成排期与文档生成，当前等待人工审批发布；审批后当前版本将冻结并允许进入执行。你可以关闭本弹窗后继续查看页面，页面上的按钮可随时重新打开提示。
            </Alert>
            <Typography variant="body2">
              当前版本 v{state.revision} · 预计工期{' '}
              {state.plan?.schedule?.makespan != null
                ? `${state.plan.schedule.makespan} 天`
                : '—'}{' '}
              · 总人天{' '}
              {state.plan?.schedule?.total_person_days != null
                ? `${state.plan.schedule.total_person_days}`
                : '—'}
              。
            </Typography>
            {item.warning_count ? (
              <Typography variant="body2" color="text.secondary">
                当前另有 {item.warning_count} 条非阻塞提醒，可在关闭本弹窗后继续查看。
              </Typography>
            ) : null}
          </Stack>
        )}
        {item.kind === 'warning' && (
          <Stack spacing={1.5}>
            <Alert severity="warning">
              当前流程存在未消除的非阻塞提醒或未通过阶段
              {item.warning_count ? `（共 ${item.warning_count} 条）` : ''}
              ，请核对以下内容；这些提醒不直接阻断流程，但建议在确认或审批前处理。
            </Alert>
            {(item.stage_notices ?? []).map((notice) => (
              <Alert
                key={notice.stage_id}
                severity={
                  notice.status === 'failed' || notice.status === 'blocked'
                    ? 'error'
                    : 'warning'
                }
              >
                <Typography variant="body2" sx={{ fontWeight: 650, mb: 0.5 }}>
                  {notice.stage_name} · {STATUS_LABELS[notice.status] ?? notice.status}
                </Typography>
                <Stack spacing={0.5}>
                  {notice.messages.map((message, index) => (
                    <Typography key={index} variant="body2">
                      · {message}
                    </Typography>
                  ))}
                </Stack>
              </Alert>
            ))}
          </Stack>
        )}
      </DialogContent>
      <DialogActions sx={{ flexWrap: 'wrap', gap: 1, px: 2, py: 1.5 }}>
        {item.kind === 'warning' && onOpenQuality && (
          <Button onClick={onOpenQuality}>查看阶段质量</Button>
        )}
        {primaryLabel && onPrimary && (
          <Button variant="contained" onClick={onPrimary}>
            {primaryLabel}
          </Button>
        )}
        <Button onClick={onClose}>关闭</Button>
      </DialogActions>
    </Dialog>
  )
}
