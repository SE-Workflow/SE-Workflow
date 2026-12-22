import { useEffect, useState } from 'react'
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
  MenuItem,
  Stack,
  TextField,
  Typography,
} from '@mui/material'
import type {
  M5Contract,
  M5Dependency,
  M5Graph,
  M5WorkflowState,
} from '../../api/m5Workflow'
import {
  DEFAULT_ACTION_LABELS,
  DISPOSITIONS,
  REVIEW_CATEGORIES,
  computeSizeInfo,
  pendingReviewItems,
} from './m5Utils'

export interface ActionPromptRequest {
  action: string
  extra?: Record<string, unknown>
  titleOverride?: string
  reasonPrefix?: string
  reasonPlaceholder?: string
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
      <DialogTitle>{title}</DialogTitle>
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

  return (
    <Dialog open={open} onClose={onClose} maxWidth="md" fullWidth>
      <DialogTitle>需要人工处理 · {p.stage_name}</DialogTitle>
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
        {pending.length > 0 && (
          <Button variant="contained" color="warning" onClick={onAdjudicate}>
            人工裁决并放行
          </Button>
        )}
        <Button variant="contained" onClick={onRetryStage}>重试当前阶段</Button>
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
      <DialogTitle>修订任务 · {task.task_id}</DialogTitle>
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
      <DialogTitle>编辑依赖与交接</DialogTitle>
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
