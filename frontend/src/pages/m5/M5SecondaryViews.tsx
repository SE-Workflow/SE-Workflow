import { useEffect, useMemo, useState } from 'react'
import {
  Alert,
  Box,
  Button,
  Chip,
  LinearProgress,
  MenuItem,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  TextField,
  Typography,
} from '@mui/material'
import {
  downloadM5Artifact,
  getM5Execution,
  getM5Workflow,
  runM5ExecutionAction,
  type M5Contract,
  type M5ExecutionPayload,
  type M5WorkflowState,
} from '../../api/m5Workflow'
import { M5TaskInspector } from './M5TaskInspector'
import {
  DEFAULT_ACTION_LABELS,
  DISPOSITIONS,
  REVIEW_CATEGORIES,
  STATUS_LABELS,
  STRATEGY_LABELS,
  computeSizeInfo,
  pendingReviewItems,
  saveTextFile,
} from './m5Utils'

/* -------------------------------------------------------------------------- */
/* 1. WBS 任务分解树                                                           */
/* -------------------------------------------------------------------------- */
export function M5WbsView({
  state,
  focusTaskId,
  onFocusTask,
  onNavigateTab,
  onEditTask,
}: {
  state: M5WorkflowState
  focusTaskId: string | null
  onFocusTask: (id: string) => void
  onNavigateTab: (tab: string, anchorTaskId?: string) => void
  onEditTask: (id: string) => void
}) {
  const graph = state.graph
  const [search, setSearch] = useState('')
  const [agent, setAgent] = useState('')
  const [priority, setPriority] = useState('')
  const [expandAll, setExpandAll] = useState(true)

  const agents = useMemo(
    () => Array.from(new Set((graph?.tasks ?? []).map((t) => t.suggested_agent))).sort(),
    [graph],
  )
  const priorities = useMemo(
    () => Array.from(new Set((graph?.tasks ?? []).map((t) => t.priority))).sort(),
    [graph],
  )
  const modNames = useMemo(
    () => new Map((graph?.modules ?? []).map((m) => [m.module_id, m.name])),
    [graph],
  )

  const matchedIds = useMemo(() => {
    if (!graph) return new Set<string>()
    const term = search.trim().toLowerCase()
    const set = new Set<string>()
    for (const t of graph.tasks) {
      if (agent && t.suggested_agent !== agent) continue
      if (priority && t.priority !== priority) continue
      if (term) {
        const hay = [
          t.task_id,
          t.task_name,
          t.module_id,
          modNames.get(t.module_id) ?? '',
          t.work_package_id,
          ...t.requirement_ids,
        ]
          .join(' ')
          .toLowerCase()
        if (!hay.includes(term)) continue
      }
      set.add(t.task_id)
    }
    return set
  }, [graph, search, agent, priority, modNames])

  if (!graph) {
    return <Alert severity="info">尚未生成任务图，请先验证并生成任务图。</Alert>
  }

  return (
    <Box>
      <Stack
        direction="row"
        spacing={1}
        sx={{ alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', mb: 1.5 }}
      >
        <Typography variant="h6" sx={{ fontWeight: 700 }}>WBS 任务树</Typography>
        <Stack direction="row" spacing={1}>
          <Button size="small" variant="outlined" onClick={() => setExpandAll(true)}>全部展开</Button>
          <Button size="small" variant="outlined" onClick={() => setExpandAll(false)}>全部收起</Button>
          <Button size="small" variant="contained" onClick={() => onNavigateTab('graph')}>
            工作流程图 →
          </Button>
        </Stack>
      </Stack>

      <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1} sx={{ mb: 2, alignItems: { sm: 'center' } }}>
        <TextField
          size="small"
          placeholder="搜索任务、模块、需求编号"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          sx={{ flex: 1, minWidth: 220 }}
        />
        <TextField select size="small" label="全部 Agent" value={agent} onChange={(e) => setAgent(e.target.value)} sx={{ minWidth: 140 }}>
          <MenuItem value="">全部 Agent</MenuItem>
          {agents.map((a) => <MenuItem key={a} value={a}>{a}</MenuItem>)}
        </TextField>
        <TextField select size="small" label="全部优先级" value={priority} onChange={(e) => setPriority(e.target.value)} sx={{ minWidth: 120 }}>
          <MenuItem value="">全部优先级</MenuItem>
          {priorities.map((p) => <MenuItem key={p} value={p}>{p}</MenuItem>)}
        </TextField>
        <Button size="small" variant="outlined" onClick={() => { setSearch(''); setAgent(''); setPriority('') }}>
          清除筛选
        </Button>
        <Typography variant="caption" color="text.secondary">
          {matchedIds.size} / {graph.tasks.length} 项
        </Typography>
      </Stack>

      <Box
        sx={{
          display: 'grid',
          gridTemplateColumns: { xs: '1fr', lg: 'minmax(0, 1.24fr) minmax(320px, 1fr)' },
          gap: 2,
          alignItems: 'start',
        }}
      >
        <Box sx={{ maxHeight: '72vh', overflow: 'auto', pr: 0.5 }}>
          {graph.modules.map((m, idx) => {
            const packs = graph.work_packages.filter((w) => w.module_id === m.module_id)
            const modTasks = graph.tasks.filter(
              (t) => t.module_id === m.module_id && matchedIds.has(t.task_id),
            )
            if (modTasks.length === 0) return null
            return (
              <Box
                key={`${m.module_id}-${expandAll}`}
                component="details"
                open={expandAll}
                sx={{
                  mb: 1.25,
                  borderRadius: 2.5,
                  border: '1px solid',
                  borderColor: 'divider',
                  overflow: 'hidden',
                }}
              >
                <Box
                  component="summary"
                  sx={{
                    p: 1.5,
                    bgcolor: '#f7f8fc',
                    cursor: 'pointer',
                    fontWeight: 650,
                  }}
                >
                  <Box component="span" sx={{ color: 'primary.main', mr: 1, fontFamily: 'monospace' }}>
                    {String(idx + 1).padStart(2, '0')}
                  </Box>
                  {m.name}
                  <Typography component="span" variant="caption" color="text.secondary" sx={{ ml: 1 }}>
                    {m.module_id} · {packs.length} 个工作包
                  </Typography>
                </Box>
                <Box sx={{ p: 1.25 }}>
                  {packs.map((w) => {
                    const wTasks = graph.tasks.filter(
                      (t) => t.work_package_id === w.work_package_id && matchedIds.has(t.task_id),
                    )
                    if (!wTasks.length) return null
                    return (
                      <Box
                        key={`${w.work_package_id}-${expandAll}`}
                        component="details"
                        open={expandAll}
                        sx={{
                          mb: 1,
                          pl: 1.5,
                          borderLeft: '2px solid #e3e5fb',
                        }}
                      >
                        <Box component="summary" sx={{ py: 0.5, cursor: 'pointer', fontSize: 13.5, fontWeight: 600 }}>
                          {w.name}{' '}
                          <Typography component="span" variant="caption" color="text.secondary">
                            {w.work_package_id}
                          </Typography>
                        </Box>
                        <Stack spacing={0.5} sx={{ mt: 0.5 }}>
                          {wTasks.map((t) => {
                            const selected = t.task_id === focusTaskId
                            return (
                              <Box
                                key={t.task_id}
                                component="button"
                                type="button"
                                onClick={() => onFocusTask(t.task_id)}
                                sx={{
                                  display: 'grid',
                                  gridTemplateColumns: 'auto 1fr auto',
                                  alignItems: 'center',
                                  gap: 1.25,
                                  width: '100%',
                                  textAlign: 'left',
                                  p: 1,
                                  borderRadius: 2,
                                  border: '1px solid',
                                  borderColor: selected ? '#c9c5ff' : 'transparent',
                                  bgcolor: selected ? '#f6f5ff' : 'background.paper',
                                  cursor: 'pointer',
                                  '&:hover': { bgcolor: '#f6f5ff', borderColor: '#c9c5ff' },
                                }}
                              >
                                <Typography
                                  variant="caption"
                                  sx={{ fontFamily: 'monospace', fontWeight: 700, color: '#5145c5' }}
                                >
                                  {t.task_id}
                                </Typography>
                                <Box>
                                  <Typography variant="body2" sx={{ fontWeight: 600 }}>
                                    {t.task_name}
                                  </Typography>
                                  <Typography variant="caption" color="text.secondary">
                                    {state.agents?.[t.suggested_agent]?.name || t.owner_role} · {t.suggested_agent}
                                  </Typography>
                                </Box>
                                <Typography variant="caption" color="text.secondary">
                                  {t.priority} · {t.estimated_effort_person_days} 人日
                                </Typography>
                              </Box>
                            )
                          })}
                        </Stack>
                      </Box>
                    )
                  })}
                </Box>
              </Box>
            )
          })}
          {matchedIds.size === 0 && (
            <Typography variant="body2" color="text.secondary">
              没有匹配任务，请调整筛选条件。
            </Typography>
          )}
        </Box>

        <Box
          sx={{
            p: 2,
            borderRadius: 3,
            border: '1px solid',
            borderColor: 'divider',
            maxHeight: '72vh',
            overflow: 'auto',
          }}
        >
          <M5TaskInspector
            state={state}
            taskId={focusTaskId}
            mode="decompose"
            onPickTask={onFocusTask}
            onNavigateTab={onNavigateTab}
            onEditTask={onEditTask}
          />
        </Box>
      </Box>
    </Box>
  )
}

/* -------------------------------------------------------------------------- */
/* 2. 任务文档 / 编排文档                                                       */
/* -------------------------------------------------------------------------- */
export function M5DocumentView({
  state,
  docKey,
  onRegenerate,
  onOpenHistory,
  onError,
}: {
  state: M5WorkflowState
  docKey: 'tasks' | 'orchestration'
  onRegenerate: () => void
  onOpenHistory: () => void
  onError: (msg: string) => void
}) {
  const raw =
    docKey === 'tasks'
      ? state.plan?.documents?.tasks_md
      : state.plan?.documents?.orchestration_md
  const isDemo = state.status === 'demo'
  const storageKey = `studio.doc.${state.id}.${state.sequence}.${state.graph_hash || ''}.${docKey}`
  const [mode, setMode] = useState<'preview' | 'raw' | 'draft'>('preview')
  const [draft, setDraft] = useState('')
  const [draftStatus, setDraftStatus] = useState(
    '副本仅保存在此浏览器，不修改版本、审批和正式下载内容。',
  )

  useEffect(() => {
    if (!raw) return
    try {
      setDraft(window.localStorage.getItem(storageKey) || raw)
    } catch {
      setDraft(raw)
    }
  }, [raw, storageKey])

  const toc = useMemo(() => {
    if (!raw) return []
    const items: Array<{ id: string; title: string }> = []
    raw.split(/\r?\n/).forEach((line, i) => {
      const m = line.match(/^##\s+(.+)$/)
      if (m) items.push({ id: `m5-doc-h-${i}`, title: m[1] })
    })
    return items
  }, [raw])

  if (!raw) {
    return (
      <Alert severity="info">
        确认任务图并完成排期后，系统会生成任务文档与编排文档。
      </Alert>
    )
  }

  const handleDownload = async (kind: 'bundle' | 'json' | 'tasks' | 'orchestration') => {
    if (isDemo && (kind === 'tasks' || kind === 'orchestration')) {
      saveTextFile(`${kind}.md`, raw)
      return
    }
    try {
      await downloadM5Artifact(state.id, state.sequence, kind)
    } catch (err) {
      onError(err instanceof Error ? err.message : '下载失败')
    }
  }

  return (
    <Box>
      <Stack
        direction="row"
        spacing={1}
        sx={{ alignItems: 'center', flexWrap: 'wrap', gap: 1, mb: 2 }}
      >
        <Typography variant="h6" sx={{ fontWeight: 700, mr: 'auto' }}>
          {docKey === 'tasks' ? '任务文档（tasks.md）' : '编排文档（orchestration.md）'}
        </Typography>
        <Button size="small" variant={mode === 'preview' ? 'contained' : 'outlined'} onClick={() => setMode('preview')}>
          阅读
        </Button>
        <Button size="small" variant={mode === 'raw' ? 'contained' : 'outlined'} onClick={() => setMode('raw')}>
          Markdown 原文
        </Button>
        <Button size="small" variant={mode === 'draft' ? 'contained' : 'outlined'} onClick={() => setMode('draft')}>
          编辑副本
        </Button>
        <Button size="small" variant="contained" onClick={() => void handleDownload(docKey)}>
          下载 Markdown
        </Button>
        <Button size="small" variant="outlined" onClick={() => void handleDownload('json')}>
          TaskPlan.json
        </Button>
        {!isDemo && (
          <>
            <Button size="small" variant="outlined" onClick={() => void handleDownload('bundle')}>
              下载任务计划包
            </Button>
            <Button size="small" variant="outlined" onClick={onRegenerate}>
              新版本重新生成
            </Button>
            <Button size="small" variant="outlined" onClick={onOpenHistory}>
              对比历史文档
            </Button>
          </>
        )}
      </Stack>

      {mode === 'raw' && (
        <Box
          component="pre"
          sx={{
            p: 2,
            borderRadius: 2,
            bgcolor: '#f8fafc',
            border: '1px solid',
            borderColor: 'divider',
            whiteSpace: 'pre-wrap',
            fontSize: 12.5,
            maxHeight: '72vh',
            overflow: 'auto',
          }}
        >
          {raw}
        </Box>
      )}

      {mode === 'draft' && (
        <Box>
          <Stack direction="row" spacing={1} sx={{ alignItems: 'center', mb: 1.5, flexWrap: 'wrap' }}>
            <Button
              size="small"
              variant="contained"
              onClick={() => {
                try {
                  window.localStorage.setItem(storageKey, draft)
                  setDraftStatus('副本已保存到此浏览器，原文未变。')
                } catch {
                  setDraftStatus('浏览器存储不可用，请直接导出副本。')
                }
              }}
            >
              保存本机副本
            </Button>
            <Button size="small" variant="outlined" onClick={() => saveTextFile(`${docKey}-draft.md`, draft)}>
              导出副本
            </Button>
            <Button size="small" variant="outlined" onClick={() => setDraft(raw)}>
              还原原文
            </Button>
            <Typography variant="caption" color="text.secondary">{draftStatus}</Typography>
          </Stack>
          <TextField
            multiline
            minRows={20}
            maxRows={32}
            fullWidth
            value={draft}
            onChange={(e) => {
              setDraft(e.target.value)
              setDraftStatus('有未保存的编辑，请保存本机副本。')
            }}
            sx={{
              '& textarea': {
                fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
                fontSize: 12.5,
              },
            }}
          />
        </Box>
      )}

      {mode === 'preview' && (
        <Box
          sx={{
            display: 'grid',
            gridTemplateColumns: { xs: '1fr', md: '220px minmax(0, 1fr)' },
            gap: 2.5,
            alignItems: 'start',
          }}
        >
          <Box
            sx={{
              position: { md: 'sticky' },
              top: 88,
              maxHeight: '72vh',
              overflow: 'auto',
              borderRight: { md: '1px solid' },
              borderColor: 'divider',
              pr: 1.5,
            }}
          >
            <Typography variant="subtitle2" sx={{ fontWeight: 700, mb: 1 }}>
              章节目录
            </Typography>
            <Stack spacing={0.5}>
              {toc.map((item) => (
                <Button
                  key={item.id}
                  size="small"
                  onClick={() =>
                    document.getElementById(item.id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
                  }
                  sx={{ justifyContent: 'flex-start', textAlign: 'left', fontSize: 12.5, color: 'text.secondary' }}
                >
                  {item.title}
                </Button>
              ))}
            </Stack>
          </Box>
          <Box sx={{ maxHeight: '72vh', overflow: 'auto', pr: 1 }}>
            {raw.split(/\r?\n/).map((line, i) => {
              if (!line.trim()) return null
              const h = line.match(/^(#{1,4})\s+(.+)$/)
              if (h) {
                const lvl = h[1].length
                return (
                  <Typography
                    key={i}
                    id={lvl === 2 ? `m5-doc-h-${i}` : undefined}
                    variant={lvl === 1 ? 'h5' : lvl === 2 ? 'h6' : 'subtitle1'}
                    sx={{
                      fontWeight: 700,
                      mt: lvl <= 2 ? 2.5 : 1.5,
                      mb: 0.75,
                      pb: lvl === 2 ? 0.5 : 0,
                      borderBottom: lvl === 2 ? '1px solid' : 'none',
                      borderColor: 'divider',
                    }}
                  >
                    {h[2]}
                  </Typography>
                )
              }
              return (
                <Typography
                  key={i}
                  variant="body2"
                  sx={{
                    fontSize: 13.5,
                    lineHeight: 1.75,
                    pl: line.startsWith('    ') ? 3 : line.startsWith('- ') ? 1 : 0,
                    fontFamily: line.startsWith('|') ? 'ui-monospace, monospace' : 'inherit',
                    whiteSpace: 'pre-wrap',
                  }}
                >
                  {line}
                </Typography>
              )
            })}
          </Box>
        </Box>
      )}
    </Box>
  )
}

/* -------------------------------------------------------------------------- */
/* 3. Agent 排期与瓶颈扩容仿真                                                  */
/* -------------------------------------------------------------------------- */
export function M5ScheduleView({ state }: { state: M5WorkflowState }) {
  const plan = state.plan
  if (!plan) {
    return <Alert severity="info">任务图确认后将按工作日历和 Agent 容量生成排期。</Alert>
  }
  const s = plan.schedule
  const r = plan.resource_plan
  const names = new Map((state.graph?.tasks ?? []).map((t) => [t.task_id, t.task_name]))
  const simulations = [
    ...(r.bottleneck_simulations ?? []),
    ...(r.combined_bottleneck_simulations ?? []),
  ]
  const criticalSet = new Set(plan.critical_path)

  return (
    <Stack spacing={2.5}>
      <Box>
        <Typography variant="h6" sx={{ fontWeight: 700, mb: 0.75 }}>资源排期</Typography>
        <Typography variant="body2">
          总工作量 <strong>{s.total_person_days} 人日</strong> · 实际工期 <strong>{s.makespan} 工作日</strong>
          {s.completion_date ? ` · ${s.calendar_days} 自然日 · 预计 ${s.completion_date} 完成` : ''}
        </Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
          关键路径：{plan.critical_path.join(' → ')}（{s.critical_length} 工作日）
        </Typography>
        {s.scheduler_strategy && (
          <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 0.5 }}>
            选用排期策略：{STRATEGY_LABELS[s.scheduler_strategy] ?? s.scheduler_strategy}（{s.scheduler_strategy}）
          </Typography>
        )}
      </Box>

      {simulations.length > 0 && (
        <Box>
          <Typography variant="subtitle1" sx={{ fontWeight: 700, mb: 1 }}>瓶颈扩容仿真</Typography>
          <TableContainer sx={{ border: '1px solid', borderColor: 'divider', borderRadius: 2 }}>
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell>方案</TableCell>
                  <TableCell>角色及并发槽位</TableCell>
                  <TableCell>工期（工作日）</TableCell>
                  <TableCell>预计节省</TableCell>
                  <TableCell>比最优单角色多节省</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {simulations.map((sim, idx) => (
                  <TableRow key={idx}>
                    <TableCell>{sim.adjustments ? '双角色组合' : '单角色'}</TableCell>
                    <TableCell>
                      {(sim.adjustments ?? [{ agent_id: sim.agent_id, current_capacity: sim.current_capacity, simulated_capacity: sim.simulated_capacity }])
                        .map((a) => `${a.agent_id} ${a.current_capacity} → ${a.simulated_capacity}`)
                        .join('、')}
                    </TableCell>
                    <TableCell>{sim.current_makespan} → {sim.simulated_makespan}</TableCell>
                    <TableCell>{sim.saved_workdays} 天</TableCell>
                    <TableCell>{sim.extra_saved_vs_best_single ?? '—'}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </TableContainer>
        </Box>
      )}

      {/* 工作日甘特图 */}
      <Box>
        <Typography variant="subtitle1" sx={{ fontWeight: 700, mb: 1 }}>
          工作日甘特图（橙色为关键路径）
        </Typography>
        <Box
          sx={{
            p: 1.5,
            borderRadius: 2,
            border: '1px solid',
            borderColor: 'divider',
            overflowX: 'auto',
            maxHeight: 460,
          }}
        >
          <Stack spacing={0.75} sx={{ minWidth: 680 }}>
            {s.assignments.map((a) => {
              const leftPct = s.makespan > 0 ? (100 * a.start) / s.makespan : 0
              const widthPct = s.makespan > 0 ? Math.max(0.8, (100 * (a.finish - a.start)) / s.makespan) : 2
              const isCrit = criticalSet.has(a.task_id)
              return (
                <Box
                  key={a.task_id}
                  sx={{
                    display: 'grid',
                    gridTemplateColumns: '110px 140px 1fr 90px',
                    alignItems: 'center',
                    gap: 1,
                    fontSize: 12,
                  }}
                >
                  <Typography variant="caption" sx={{ fontFamily: 'monospace', fontWeight: 700 }}>
                    {a.task_id}
                  </Typography>
                  <Typography variant="caption" color="text.secondary" noWrap>
                    {a.agent_id} / {a.slot ?? '—'}
                  </Typography>
                  <Box
                    sx={{
                      position: 'relative',
                      height: 16,
                      borderRadius: 1,
                      bgcolor: '#f1f5f9',
                      overflow: 'hidden',
                    }}
                    title={`${names.get(a.task_id) || a.task_id} · ${a.start_date ?? a.start} → ${a.finish_date ?? a.finish}`}
                  >
                    <Box
                      sx={{
                        position: 'absolute',
                        top: 2,
                        bottom: 2,
                        left: `${leftPct}%`,
                        width: `${widthPct}%`,
                        borderRadius: 0.75,
                        bgcolor: isCrit ? '#ea580c' : '#3b82f6',
                      }}
                    />
                  </Box>
                  <Typography variant="caption" color="text.secondary" sx={{ textAlign: 'right' }}>
                    {a.start} → {a.finish}
                  </Typography>
                </Box>
              )
            })}
          </Stack>
        </Box>
      </Box>

      {/* 排期明细表 */}
      <TableContainer sx={{ maxHeight: 380, border: '1px solid', borderColor: 'divider', borderRadius: 2 }}>
        <Table size="small" stickyHeader>
          <TableHead>
            <TableRow>
              <TableCell>编号</TableCell>
              <TableCell>任务</TableCell>
              <TableCell>起始</TableCell>
              <TableCell>完成</TableCell>
              <TableCell>等待工作日</TableCell>
              <TableCell>等待资源</TableCell>
            </TableRow>
          </TableHead>
          <TableBody>
            {s.assignments.map((a) => (
              <TableRow key={a.task_id}>
                <TableCell sx={{ fontFamily: 'monospace' }}>{a.task_id}</TableCell>
                <TableCell>
                  {names.get(a.task_id) || a.task_id}
                  {a.delegated ? ` · 主责 ${a.owner_role} · 实际 ${a.agent_id}（技能分担）` : ''}
                </TableCell>
                <TableCell>{a.start_date ?? a.start}</TableCell>
                <TableCell>{a.finish_date ?? a.finish}</TableCell>
                <TableCell>{a.wait ?? '—'}</TableCell>
                <TableCell>{a.wait_for || a.wait_reason || '—'}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </TableContainer>

      {/* 资源占用 */}
      <Box>
        <Typography variant="subtitle1" sx={{ fontWeight: 700, mb: 1 }}>
          资源占用与瓶颈（{r.bottlenecks.join(' / ') || '无'}）
        </Typography>
        <TableContainer sx={{ border: '1px solid', borderColor: 'divider', borderRadius: 2 }}>
          <Table size="small">
            <TableHead>
              <TableRow>
                <TableCell>Agent</TableCell>
                <TableCell>并发容量</TableCell>
                <TableCell>效率</TableCell>
                <TableCell>利用率</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {Object.values(r.agents).map((a) => (
                <TableRow key={a.id}>
                  <TableCell>{a.id}（{a.name}）</TableCell>
                  <TableCell>{a.capacity}</TableCell>
                  <TableCell>{a.efficiency}</TableCell>
                  <TableCell>{Math.round(100 * (r.utilization[a.id] ?? 0))}%</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </TableContainer>
      </Box>
    </Stack>
  )
}

/* -------------------------------------------------------------------------- */
/* 4. 阶段质量、图诊断、独立审查与粒度检查                                      */
/* -------------------------------------------------------------------------- */
export function M5QualityView({
  state,
  contract,
  onRefine,
  onAdjudicate,
  onOpenManualEdit,
}: {
  state: M5WorkflowState
  contract: M5Contract | null
  onRefine: () => void
  onAdjudicate: () => void
  onOpenManualEdit: () => void
}) {
  const [selectedStageId, setSelectedStageId] = useState<string | null>(null)
  const diag = state.diagnostics ?? state.plan?.diagnostics ?? null
  const pending = pendingReviewItems(state)
  const sizeInfo = computeSizeInfo(state)
  const order = contract?.order ?? Object.keys(state.stages ?? {})
  const rows = order.map((k) => state.stages[k]).filter(Boolean)
  const pct = (v: number | null | undefined) =>
    v == null ? '—' : `${(100 * v).toFixed(1)}%`

  return (
    <Stack spacing={2.5}>
      <Box>
        <Typography variant="h6" sx={{ fontWeight: 700, mb: 0.75 }}>
          阶段质量（{rows.length} 项检查）
        </Typography>
        <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1 }}>
          {rows.map((st, idx) => (
            <Chip
              key={st.stage_id}
              clickable
              onClick={() =>
                setSelectedStageId((cur) => (cur === st.stage_id ? null : st.stage_id))
              }
              label={`${String(idx + 1).padStart(2, '0')} ${st.stage_name} · ${STATUS_LABELS[st.status] ?? st.status}`}
              color={
                st.status === 'passed'
                  ? 'success'
                  : st.status === 'blocked' || st.status === 'failed'
                    ? 'error'
                    : st.status === 'warning' || st.status === 'interrupted'
                      ? 'warning'
                      : st.status === 'running'
                        ? 'primary'
                        : 'default'
              }
              variant={selectedStageId === st.stage_id ? 'filled' : 'outlined'}
            />
          ))}
        </Box>
        {selectedStageId && state.stages[selectedStageId] && (
          <Box
            component="pre"
            sx={{
              mt: 1.5,
              p: 1.5,
              borderRadius: 2,
              bgcolor: '#f8fafc',
              border: '1px solid',
              borderColor: 'divider',
              fontSize: 12,
              overflow: 'auto',
              maxHeight: 280,
            }}
          >
            {JSON.stringify(state.stages[selectedStageId], null, 2)}
          </Box>
        )}
      </Box>

      {diag && (
        <Box>
          <Typography variant="subtitle1" sx={{ fontWeight: 700, mb: 0.75 }}>
            图健康诊断 · {diag.blockers.length} 项阻塞 · {diag.warnings.length} 条提醒
          </Typography>
          <Typography variant="body2" sx={{ mb: 1 }}>
            {diag.metrics.task_count} 项任务 · {diag.metrics.edge_count} 条依赖 · 微任务{' '}
            {diag.metrics.micro_task_count} 项（{pct(diag.metrics.micro_task_ratio)}） · 冗余传递边{' '}
            {diag.metrics.redundant_transitive_edge_count} 条 · 高扇入 {diag.metrics.high_fan_in_count} 项 · 独立测试验收{' '}
            {diag.metrics.independent_qa_effort_person_days ?? diag.metrics.qa_effort_person_days ?? 0} 人日（
            {pct(diag.metrics.independent_qa_effort_ratio ?? diag.metrics.qa_effort_ratio)}）
          </Typography>
          <TableContainer sx={{ border: '1px solid', borderColor: 'divider', borderRadius: 2, mb: 1.5 }}>
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell>开发任务内嵌测试</TableCell>
                  <TableCell>验收场景有验证方法</TableCell>
                  <TableCell>集成或端到端测试</TableCell>
                  <TableCell>回归或整体验收</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                <TableRow>
                  <TableCell>{pct(diag.metrics.dev_tasks_with_test_deliverable_ratio)}</TableCell>
                  <TableCell>{pct(diag.metrics.acceptance_scenario_coverage)}</TableCell>
                  <TableCell>{diag.metrics.has_integration_testing ? '有' : '无'}</TableCell>
                  <TableCell>{diag.metrics.has_regression_testing ? '有' : '无'}</TableCell>
                </TableRow>
              </TableBody>
            </Table>
          </TableContainer>
          {(diag.blockers.length > 0 || diag.warnings.length > 0) && (
            <TableContainer sx={{ border: '1px solid', borderColor: 'divider', borderRadius: 2 }}>
              <Table size="small">
                <TableHead>
                  <TableRow>
                    <TableCell>级别</TableCell>
                    <TableCell>诊断码</TableCell>
                    <TableCell>相关任务</TableCell>
                    <TableCell>证据</TableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {[...diag.blockers, ...diag.warnings].map((item, i) => (
                    <TableRow key={i}>
                      <TableCell>{item.severity === 'blocker' ? '阻塞' : '提醒'}</TableCell>
                      <TableCell sx={{ fontFamily: 'monospace' }}>{item.code}</TableCell>
                      <TableCell>{item.nodes.join('、') || '全图'}</TableCell>
                      <TableCell>{item.evidence}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </TableContainer>
          )}
        </Box>
      )}

      {state.review && (
        <Box>
          <Stack direction="row" spacing={1.5} sx={{ alignItems: 'center', mb: 1 }}>
            <Typography variant="subtitle1" sx={{ fontWeight: 700 }}>
              独立模型审查 · {state.review.review_mode === 'incremental' ? '增量审查' : '完整审查'}
            </Typography>
            {pending.length > 0 && (
              <Button size="small" variant="contained" color="warning" onClick={onAdjudicate}>
                人工裁决审查意见（{pending.length}）
              </Button>
            )}
          </Stack>
          {state.review.summary && (
            <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
              {state.review.summary}
            </Typography>
          )}
          {pending.map((item) => (
            <Alert key={item.item_id} severity="error" sx={{ mb: 1 }}>
              <strong>[{item.item_id}] {REVIEW_CATEGORIES[item.type ?? ''] ?? '审查意见'}</strong>{' '}
              {item.nodes?.join('、')}：{item.message}
            </Alert>
          ))}
          {state.review.adjudication && (
            <Alert severity="info" sx={{ mt: 1 }}>
              人工裁决 · {state.review.adjudication.actor}（{state.review.adjudication.at}）：
              {state.review.adjudication.reason}
              {state.review.adjudication.decisions.map((d) => (
                <Typography key={d.item_id} variant="caption" sx={{ display: 'block' }}>
                  • [{d.item_id}] {DISPOSITIONS[d.disposition] ?? d.disposition} — {d.rationale}
                </Typography>
              ))}
            </Alert>
          )}
        </Box>
      )}

      {state.granularity_report && (
        <Box>
          <Typography variant="subtitle1" sx={{ fontWeight: 700, mb: 0.75 }}>
            任务粒度检查
          </Typography>
          <Stack direction="row" spacing={1} sx={{ mb: 1, flexWrap: 'wrap' }}>
            <Button
              size="small"
              variant="contained"
              disabled={['running', 'cancelled'].includes(state.status) || !sizeInfo.eligible}
              onClick={onRefine}
            >
              继续拆分超限任务（可拆分 {sizeInfo.eligible}）
            </Button>
            <Button size="small" variant="outlined" onClick={onOpenManualEdit}>
              手动修订任务图
            </Button>
          </Stack>
          <Typography variant="body2" color="text.secondary">
            当前超限 {sizeInfo.oversized.length} 项 · 已执行 {sizeInfo.rounds.length} / {contract?.max_refinement_rounds ?? 2} 轮
          </Typography>
        </Box>
      )}

      <Box>
        <Typography variant="subtitle1" sx={{ fontWeight: 700, mb: 1 }}>
          模型请求记录（{state.calls.length}）
        </Typography>
        <TableContainer sx={{ border: '1px solid', borderColor: 'divider', borderRadius: 2 }}>
          <Table size="small">
            <TableHead>
              <TableRow>
                <TableCell>用途</TableCell>
                <TableCell>模型</TableCell>
                <TableCell>状态</TableCell>
                <TableCell>耗时 ms</TableCell>
                <TableCell>请求 ID</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {state.calls.map((c, idx) => (
                <TableRow key={idx}>
                  <TableCell>{c.purpose}</TableCell>
                  <TableCell>{c.model}</TableCell>
                  <TableCell>{STATUS_LABELS[c.status] ?? c.status}</TableCell>
                  <TableCell>{c.latency_ms}</TableCell>
                  <TableCell sx={{ fontFamily: 'monospace', fontSize: 11.5 }}>
                    {c.provider_request_id || c.request_id || '—'}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </TableContainer>
      </Box>
    </Stack>
  )
}

/* -------------------------------------------------------------------------- */
/* 5. 输入与追溯                                                               */
/* -------------------------------------------------------------------------- */
export function M5SourceView({
  state,
  onValidate,
}: {
  state: M5WorkflowState
  onValidate: () => void
}) {
  const files = state.source?.files ?? (state.input?.files as Record<string, string> | undefined) ?? {}
  return (
    <Stack spacing={2}>
      <Stack direction="row" spacing={1} sx={{ alignItems: 'center', justifyContent: 'space-between' }}>
        <Typography variant="h6" sx={{ fontWeight: 700 }}>输入文件与规格追溯</Typography>
        {state.status !== 'demo' && (
          <Button size="small" variant="outlined" onClick={onValidate}>
            重验 SDD 规格
          </Button>
        )}
      </Stack>

      <Box component="details" sx={{ p: 1.5, border: '1px solid', borderColor: 'divider', borderRadius: 2 }}>
        <Box component="summary" sx={{ cursor: 'pointer', fontWeight: 650 }}>
          SDD 规格验证结果
        </Box>
        <Box component="pre" sx={{ fontSize: 12, overflow: 'auto', maxHeight: 300, mt: 1 }}>
          {JSON.stringify(state.stages?.design?.validation_result ?? {}, null, 2)}
        </Box>
      </Box>

      {Object.entries(files).map(([name, text]) => (
        <Box
          key={name}
          component="details"
          sx={{ p: 1.5, border: '1px solid', borderColor: 'divider', borderRadius: 2 }}
        >
          <Box component="summary" sx={{ cursor: 'pointer', fontWeight: 650 }}>
            {name}（{text.length} 字符）
          </Box>
          <Box
            component="pre"
            sx={{ fontSize: 12, whiteSpace: 'pre-wrap', overflow: 'auto', maxHeight: 360, mt: 1 }}
          >
            {text}
          </Box>
        </Box>
      ))}

      <Box component="details" sx={{ p: 1.5, border: '1px solid', borderColor: 'divider', borderRadius: 2 }}>
        <Box component="summary" sx={{ cursor: 'pointer', fontWeight: 650 }}>
          解析后的需求、验收与设计结构
        </Box>
        <Box component="pre" sx={{ fontSize: 12, overflow: 'auto', maxHeight: 360, mt: 1 }}>
          {JSON.stringify(
            state.source
              ? {
                  metadata: state.source.metadata,
                  requirements: state.source.requirements,
                  designs: state.source.designs,
                }
              : state.input,
            null,
            2,
          )}
        </Box>
      </Box>
    </Stack>
  )
}

/* -------------------------------------------------------------------------- */
/* 6. 版本、审批与回退                                                         */
/* -------------------------------------------------------------------------- */
export function M5HistoryView({
  state,
  contract,
  onRollback,
  onError,
}: {
  state: M5WorkflowState
  contract: M5Contract | null
  onRollback: (restoreSequence: number, stage: string) => void
  onError: (msg: string) => void
}) {
  const actionLabels = { ...DEFAULT_ACTION_LABELS, ...(contract?.actions ?? {}) }
  const reversed = [...(state.history ?? [])].reverse()
  const [selectedSeq, setSelectedSeq] = useState<number>(
    reversed[0]?.sequence ?? state.sequence,
  )
  const [selectedStage, setSelectedStage] = useState<string>(
    contract?.order?.[0] ?? 'structure',
  )
  const [diffText, setDiffText] = useState<Record<string, string> | null>(null)
  const [comparing, setComparing] = useState(false)

  const handleCompare = async () => {
    setComparing(true)
    try {
      const other = await getM5Workflow(state.id, selectedSeq)
      const diffs: Record<string, string> = {}
      for (const k of ['tasks_md', 'orchestration_md', 'graph'] as const) {
        const linesOf = (r: M5WorkflowState) =>
          (k === 'graph'
            ? JSON.stringify(r.graph ?? {}, null, 2)
            : (r.plan?.documents?.[k] ?? '')
          ).split('\n')
        const a = linesOf(other)
        const b = linesOf(state)
        const prev = new Set(a)
        const curr = new Set(b)
        const delta = a
          .filter((x) => !curr.has(x))
          .map((x) => `- ${x}`)
          .concat(b.filter((x) => !prev.has(x)).map((x) => `+ ${x}`))
        diffs[k] = delta.slice(0, 400).join('\n') || '内容一致'
      }
      setDiffText(diffs)
    } catch (err) {
      onError(err instanceof Error ? err.message : '对比版本失败')
    } finally {
      setComparing(false)
    }
  }

  return (
    <Stack spacing={2}>
      <Typography variant="h6" sx={{ fontWeight: 700 }}>版本、审批与回退</Typography>

      {state.status !== 'demo' && (
        <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1.5} sx={{ alignItems: { sm: 'center' }, flexWrap: 'wrap' }}>
          <TextField
            select
            size="small"
            label="选择历史记录"
            value={selectedSeq}
            onChange={(e) => setSelectedSeq(Number(e.target.value))}
            sx={{ minWidth: 220 }}
          >
            {reversed.map((h) => (
              <MenuItem key={h.sequence} value={h.sequence}>
                #{h.sequence} · v{h.revision} {actionLabels[h.action ?? ''] ?? '导入'}
              </MenuItem>
            ))}
          </TextField>
          <TextField
            select
            size="small"
            label="恢复到阶段"
            value={selectedStage}
            onChange={(e) => setSelectedStage(e.target.value)}
            sx={{ minWidth: 180 }}
          >
            {(contract?.order ?? []).map((k) => (
              <MenuItem key={k} value={k}>
                {contract?.stages?.[k] ?? k}
              </MenuItem>
            ))}
          </TextField>
          <Button
            size="small"
            variant="contained"
            onClick={() => onRollback(selectedSeq, selectedStage)}
          >
            恢复此版本到所选阶段
          </Button>
          <Button size="small" variant="outlined" disabled={comparing} onClick={() => void handleCompare()}>
            {comparing ? '对比中…' : '对比此版本'}
          </Button>
        </Stack>
      )}

      {diffText && (
        <Stack spacing={1}>
          {Object.entries(diffText).map(([key, body]) => (
            <Box key={key} component="details" open sx={{ p: 1.5, border: '1px solid', borderColor: 'divider', borderRadius: 2 }}>
              <Box component="summary" sx={{ cursor: 'pointer', fontWeight: 650 }}>
                差异对比：{key}
              </Box>
              <Box component="pre" sx={{ fontSize: 12, overflow: 'auto', maxHeight: 280, mt: 1 }}>
                {body}
              </Box>
            </Box>
          ))}
        </Stack>
      )}

      <TableContainer sx={{ border: '1px solid', borderColor: 'divider', borderRadius: 2 }}>
        <Table size="small">
          <TableHead>
            <TableRow>
              <TableCell>记录</TableCell>
              <TableCell>版本</TableCell>
              <TableCell>操作</TableCell>
              <TableCell>操作人</TableCell>
              <TableCell>时间</TableCell>
              <TableCell>原因</TableCell>
            </TableRow>
          </TableHead>
          <TableBody>
            {(state.history ?? []).map((h, i) => (
              <TableRow key={i}>
                <TableCell>#{h.sequence}</TableCell>
                <TableCell>v{h.revision ?? h.version}</TableCell>
                <TableCell>{actionLabels[h.action ?? ''] ?? '导入'}</TableCell>
                <TableCell>{h.actor || '—'}</TableCell>
                <TableCell>{h.at || h.created_at || '—'}</TableCell>
                <TableCell>{h.reason || '—'}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </TableContainer>
    </Stack>
  )
}

/* -------------------------------------------------------------------------- */
/* 7. 执行任务（模拟 / 内置 Agent / HTTP Agent）                             */
/* -------------------------------------------------------------------------- */
export function M5ExecutionView({
  state,
  onError,
}: {
  state: M5WorkflowState
  onError: (msg: string) => void
}) {
  const [execData, setExecData] = useState<M5ExecutionPayload | null>(null)
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState('')
  const [actionError, setActionError] = useState<string | null>(null)

  const load = async (runId?: string) => {
    try {
      const data = await getM5Execution(state.id, runId)
      setExecData(data)
    } catch (err) {
      const message = err instanceof Error ? err.message : '读取执行状态失败'
      setActionError(message)
      onError(message)
    }
  }

  useEffect(() => {
    void load()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state.id, state.sequence])

  const session = execData?.session ?? null
  const active = session?.status === 'running' || session?.status === 'stopping'

  useEffect(() => {
    if (!active) return
    const timer = window.setInterval(() => {
      void load()
    }, 1200)
    return () => window.clearInterval(timer)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active, state.id])

  const send = async (payload: Record<string, unknown>) => {
    setBusy(true)
    setActionError(null)
    try {
      const data = await runM5ExecutionAction(state.id, {
        sequence: state.sequence,
        ...payload,
      })
      setExecData(data)
      setNote('')
    } catch (err) {
      const message = err instanceof Error ? err.message : '执行操作失败'
      setActionError(message)
      onError(message)
    } finally {
      setBusy(false)
    }
  }

  const frozen = Boolean(state.plan?.lifecycle?.frozen) || state.status === 'demo'

  if (!frozen) {
    return (
      <Alert severity="info">
        当前计划状态为「{STATUS_LABELS[state.status] ?? state.status}」，请先完成确认排期与「审批发布」冻结后再执行任务。
      </Alert>
    )
  }

  const total = session?.summary?.total ?? 0
  const done =
    (session?.summary?.completed ?? 0) + (session?.summary?.skipped ?? 0)
  const pct = total > 0 ? Math.round((100 * done) / total) : 0

  return (
    <Stack spacing={2}>
      <Stack direction="row" spacing={1} sx={{ alignItems: 'center', flexWrap: 'wrap' }}>
        <Typography variant="h6" sx={{ fontWeight: 700, mr: 'auto' }}>
          任务执行
        </Typography>
        <Button
          size="small"
          variant="contained"
          disabled={busy || active || session?.status === 'waiting_human'}
          onClick={() =>
            void send({
              action: 'start',
              mode: 'simulated',
              previous_run: session?.run_id ?? null,
            })
          }
        >
          开始模拟执行
        </Button>
        {execData?.agent_ready && (
          <Button
            size="small"
            variant="contained"
            color="success"
            disabled={busy || active || session?.status === 'waiting_human'}
            title={execData.agent_model ? `内置模型：${execData.agent_model}` : undefined}
            onClick={() =>
              void send({
                action: 'start',
                mode: 'agent',
                confirmed: true,
                previous_run: session?.run_id ?? null,
              })
            }
          >
            真实 Agent 执行
          </Button>
        )}
        {execData?.http_ready && (
          <Button
            size="small"
            variant="outlined"
            color="secondary"
            disabled={busy || active || session?.status === 'waiting_human'}
            onClick={() =>
              void send({
                action: 'start',
                mode: 'http',
                confirmed: true,
                previous_run: session?.run_id ?? null,
              })
            }
          >
            真实 HTTP 执行
          </Button>
        )}
        {active && session && (
          <Button
            size="small"
            color="error"
            variant="outlined"
            disabled={busy}
            onClick={() =>
              void send({
                action: 'stop',
                mode: session.execution_mode,
                run_id: session.run_id,
              })
            }
          >
            停止执行
          </Button>
        )}
        {session && (
          <Button
            size="small"
            variant="outlined"
            onClick={() =>
              saveTextFile(
                `m5-execution-${session.run_id.slice(0, 8)}.json`,
                JSON.stringify(session, null, 2),
              )
            }
          >
            下载执行记录
          </Button>
        )}
      </Stack>

      {actionError && (
        <Alert severity="error" onClose={() => setActionError(null)}>
          {actionError}
        </Alert>
      )}

      {session && (
        <>
          <Box>
            <Typography variant="body2" sx={{ mb: 0.75 }}>
              运行号 <code>{session.run_id.slice(0, 8)}</code> · 状态{' '}
              <strong>{STATUS_LABELS[session.status] ?? session.status}</strong>
              {' · '}方式{' '}
              {session.execution_mode === 'agent'
                ? '真实 Agent 执行'
                : session.execution_mode === 'http'
                  ? '真实 HTTP 执行'
                  : session.execution_mode === 'simulated'
                    ? '模拟执行'
                    : session.execution_mode}
              {' · '}进度 {done} / {total}（{pct}%）
            </Typography>
            {session.workspace && (
              <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mb: 0.75 }}>
                工作区：<code>{session.workspace}</code>
              </Typography>
            )}
            <LinearProgress variant="determinate" value={pct} />
          </Box>

          {session.status === 'waiting_human' && session.human && (
            <Alert severity="warning">
              <Typography variant="subtitle2" sx={{ fontWeight: 700 }}>
                需要人工决定：{session.human.title || session.current_task}
              </Typography>
              {session.human.problem && (
                <Typography variant="body2" color="error" sx={{ my: 0.5, fontWeight: 600 }}>
                  {session.human.problem}
                </Typography>
              )}
              {session.human.detail && (
                <Typography variant="body2" sx={{ my: 0.5 }}>
                  {session.human.detail}
                </Typography>
              )}
              {(() => {
                const taskId = session.human?.task_id || session.current_task || ''
                const failedChecks = (session.tasks[taskId]?.result?.checks ?? []).filter(
                  (item) => !item.passed && item.error,
                )
                if (failedChecks.length === 0) return null
                const uniqueReasons = Array.from(
                  new Set(failedChecks.map((item) => item.error!.trim()).filter(Boolean)),
                )
                if (uniqueReasons.length === 0) return null
                return (
                  <Box sx={{ mt: 0.5, mb: 0.75 }}>
                    {uniqueReasons.slice(0, 4).map((reason, idx) => (
                      <Typography
                        key={idx}
                        variant="caption"
                        color="text.secondary"
                        component="div"
                      >
                        失败原因：{reason}
                      </Typography>
                    ))}
                  </Box>
                )
              })()}
              <Stack direction="row" spacing={1} sx={{ mt: 1, flexWrap: 'wrap' }}>
                <TextField
                  size="small"
                  label="补充说明"
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                  sx={{ minWidth: 240 }}
                />
                {(['retry', 'skip', 'abort'] as const).map((act) => (
                  <Button
                    key={act}
                    size="small"
                    variant={act === 'retry' ? 'contained' : 'outlined'}
                    color={act === 'abort' ? 'error' : 'primary'}
                    disabled={busy}
                    onClick={() =>
                      void send({
                        action: act,
                        mode: session.execution_mode,
                        run_id: session.run_id,
                        tick: session.tick,
                        note,
                        ...(act !== 'abort' &&
                        (session.execution_mode === 'agent' ||
                          session.execution_mode === 'http')
                          ? { confirmed: true }
                          : {}),
                      })
                    }
                  >
                    {act === 'retry' ? '重试' : act === 'skip' ? '跳过' : '终止'}
                  </Button>
                ))}
              </Stack>
            </Alert>
          )}

          <TableContainer sx={{ maxHeight: 360, border: '1px solid', borderColor: 'divider', borderRadius: 2 }}>
            <Table size="small" stickyHeader>
              <TableHead>
                <TableRow>
                  <TableCell>任务</TableCell>
                  <TableCell>Agent</TableCell>
                  <TableCell>状态</TableCell>
                  <TableCell>结果摘要</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {session.order.map((tid) => {
                  const t = session.tasks[tid]
                  if (!t) return null
                  return (
                    <TableRow key={tid}>
                      <TableCell sx={{ fontFamily: 'monospace' }}>{tid} · {t.name}</TableCell>
                      <TableCell>{t.agent_name || t.agent}</TableCell>
                      <TableCell>{STATUS_LABELS[t.status] ?? t.status}</TableCell>
                      <TableCell>
                        {t.result?.summary || t.result?.error || '—'}
                        {Array.isArray(t.result?.artifacts) && t.result.artifacts.length > 0 && (
                          <Typography
                            variant="caption"
                            color="text.secondary"
                            component="div"
                            sx={{ mt: 0.25 }}
                          >
                            产物：{t.result.artifacts.slice(0, 4).join('、')}
                            {t.result.artifacts.length > 4
                              ? ` 等 ${t.result.artifacts.length} 个文件`
                              : ''}
                          </Typography>
                        )}
                      </TableCell>
                    </TableRow>
                  )
                })}
              </TableBody>
            </Table>
          </TableContainer>
        </>
      )}
    </Stack>
  )
}
