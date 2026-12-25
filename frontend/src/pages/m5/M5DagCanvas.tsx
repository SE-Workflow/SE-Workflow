import type { PointerEvent as ReactPointerEvent, WheelEvent as ReactWheelEvent } from 'react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  Alert,
  Box,
  Button,
  Chip,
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
import type {
  M5Dependency,
  M5Graph,
  M5WorkflowState,
} from '../../api/m5Workflow'
import { M5LifecycleCanvas } from './M5LifecycleCanvas'
import { M5TaskInspector } from './M5TaskInspector'
import {
  assignModuleColors,
  buildTopologicalLanes,
  computeCriticalPath,
  computeNeighborhood,
  getValidStageFlow,
  shortText,
} from './m5Utils'

interface M5DagCanvasProps {
  state: M5WorkflowState
  focusTaskId: string | null
  onFocusTask: (id: string | null) => void
  onNavigateTab: (tab: string, anchorTaskId?: string) => void
  onEditTask: (id: string) => void
  onEditEdge: (start?: string, end?: string) => void
  onAddTask: () => void
  onSubmitGraphJson: (nextGraph: M5Graph) => void
  onSubmitEdgesJson: (nextDeps: M5Dependency[]) => void
}

const NODE_W = 216
const NODE_H = 80
const COL_STEP = 267
const ROW_STEP = 112

export function M5DagCanvas({
  state,
  focusTaskId,
  onFocusTask,
  onNavigateTab,
  onEditTask,
  onEditEdge,
  onAddTask,
  onSubmitGraphJson,
  onSubmitEdgesJson,
}: M5DagCanvasProps) {
  const graph = state.graph
  const isDemo = state.status === 'demo'
  const stageFlow = useMemo(() => getValidStageFlow(state), [state])

  const [viewMode, setViewMode] = useState<'dag' | 'lifecycle'>('dag')
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [fullscreen, setFullscreen] = useState(false)
  const [wide, setWide] = useState(false)

  // Filters & Focus modes
  const [search, setSearch] = useState('')
  const [agentFilter, setAgentFilter] = useState('')
  const [priorityFilter, setPriorityFilter] = useState('')
  const [moduleFilter, setModuleFilter] = useState('')
  const [stageFilterKey, setStageFilterKey] = useState('')
  const [focusMode, setFocusMode] = useState<'' | 'critical' | 'neighbors'>('')

  // Connect mode
  const [connecting, setConnecting] = useState(false)
  const [connectStart, setConnectStart] = useState<string | null>(null)

  // Raw JSON editors
  const [graphJsonText, setGraphJsonText] = useState('')
  const [edgeJsonText, setEdgeJsonText] = useState('')
  const [jsonError, setJsonError] = useState<string | null>(null)

  useEffect(() => {
    if (graph) {
      setGraphJsonText(JSON.stringify(graph, null, 2))
      setEdgeJsonText(JSON.stringify(graph.dependencies, null, 2))
      setJsonError(null)
    }
  }, [graph, state.sequence])

  const order = useMemo(() => {
    const dagOrder = state.stages?.dag?.validation_result?.order
    if (Array.isArray(dagOrder) && dagOrder.length) {
      return dagOrder.map(String)
    }
    return graph?.tasks.map((t) => t.task_id) ?? []
  }, [state.stages, graph])

  const lanes = useMemo(() => {
    if (!graph || !order.length) return []
    return buildTopologicalLanes(graph, order)
  }, [graph, order])

  const svgWidth = Math.max(600, lanes.length * COL_STEP + 24)
  const svgHeight = Math.max(
    340,
    ...lanes.map((lane) => lane.length * ROW_STEP + 72),
  )

  const defaultPositions = useMemo(() => {
    const map = new Map<string, { x: number; y: number }>()
    lanes.forEach((lane, colIdx) => {
      lane.forEach((id, rowIdx) => {
        map.set(id, {
          x: colIdx * COL_STEP + 28,
          y: svgHeight / 2 + (rowIdx - (lane.length - 1) / 2) * ROW_STEP - NODE_H / 2,
        })
      })
    })
    return map
  }, [lanes, svgHeight])

  const [positions, setPositions] = useState<Map<string, { x: number; y: number }>>(
    () => new Map(),
  )

  useEffect(() => {
    setPositions(new Map(defaultPositions))
  }, [defaultPositions])

  const moduleColors = useMemo(() => assignModuleColors(graph), [graph])
  const criticalPath = useMemo(
    () => computeCriticalPath(state, order),
    [state, order],
  )
  const criticalSet = useMemo(() => new Set(criticalPath), [criticalPath])
  const criticalEdgePairs = useMemo(() => {
    const set = new Set<string>()
    for (let i = 0; i < criticalPath.length - 1; i++) {
      set.add(`${criticalPath[i]}>${criticalPath[i + 1]}`)
    }
    return set
  }, [criticalPath])

  const uniqueEdges = useMemo(() => {
    if (!graph) return []
    const seen = new Set<string>()
    const list: Array<{ dep: M5Dependency; index: number; pair: string }> = []
    graph.dependencies.forEach((dep, index) => {
      const pair = `${dep.source_task_id}>${dep.target_task_id}`
      if (seen.has(pair)) return
      seen.add(pair)
      list.push({ dep, index, pair })
    })
    return list
  }, [graph])

  const agentsList = useMemo(
    () =>
      Array.from(
        new Set((graph?.tasks ?? []).map((t) => t.suggested_agent).filter(Boolean)),
      ).sort(),
    [graph],
  )
  const prioritiesList = useMemo(
    () =>
      Array.from(
        new Set((graph?.tasks ?? []).map((t) => t.priority).filter(Boolean)),
      ).sort(),
    [graph],
  )
  const moduleNameMap = useMemo(
    () => new Map((graph?.modules ?? []).map((m) => [m.module_id, m.name])),
    [graph],
  )
  const moduleTaskCounts = useMemo(() => {
    const counts = new Map<string, number>()
    for (const t of graph?.tasks ?? []) {
      counts.set(t.module_id, (counts.get(t.module_id) ?? 0) + 1)
    }
    return counts
  }, [graph])

  const activeStage = useMemo(
    () => stageFlow?.stages.find((s) => s.stage_key === stageFilterKey) ?? null,
    [stageFlow, stageFilterKey],
  )

  const branch = useMemo(() => {
    if (focusMode !== 'neighbors' || !focusTaskId || !graph) return null
    return computeNeighborhood(graph, focusTaskId)
  }, [focusMode, focusTaskId, graph])

  const visibleTaskIds = useMemo(() => {
    if (!graph) return new Set<string>()
    const term = search.trim().toLowerCase()
    const visible = new Set<string>()
    for (const t of graph.tasks) {
      if (agentFilter && t.suggested_agent !== agentFilter) continue
      if (priorityFilter && t.priority !== priorityFilter) continue
      if (moduleFilter && t.module_id !== moduleFilter) continue
      if (activeStage && !activeStage.task_ids.includes(t.task_id)) continue
      if (focusMode === 'critical' && !criticalSet.has(t.task_id)) continue
      if (branch && !branch.nodes.has(t.task_id)) continue
      if (term) {
        const hay = [
          t.task_id,
          t.task_name,
          t.module_id,
          moduleNameMap.get(t.module_id) ?? '',
          t.work_package_id,
          ...t.requirement_ids,
        ]
          .join(' ')
          .toLowerCase()
        if (!hay.includes(term)) continue
      }
      visible.add(t.task_id)
    }
    return visible
  }, [
    graph,
    search,
    agentFilter,
    priorityFilter,
    moduleFilter,
    activeStage,
    focusMode,
    criticalSet,
    branch,
    moduleNameMap,
  ])

  // Zoom, Pan & Drag
  const viewportRef = useRef<HTMLDivElement | null>(null)
  const [scale, setScale] = useState(0.85)
  const dragRef = useRef<{
    taskId: string | null
    startX: number
    startY: number
    originX: number
    originY: number
    moved: boolean
    pointerId: number
  } | null>(null)

  const fitCanvas = useCallback(() => {
    const vp = viewportRef.current
    if (!vp) return
    const next = Math.min(vp.clientWidth / svgWidth, vp.clientHeight / svgHeight)
    const clamped = Math.min(1.2, Math.max(0.25, next * 0.94))
    setScale(Number(clamped.toFixed(2)))
  }, [svgWidth, svgHeight])

  const resetView = useCallback(() => {
    setPositions(new Map(defaultPositions))
    setModuleFilter('')
    setStageFilterKey('')
    setFocusMode('')
    setSearch('')
    setAgentFilter('')
    setPriorityFilter('')
    const vp = viewportRef.current
    if (vp) {
      const ratio = vp.clientWidth / svgWidth
      const initial = ratio >= 0.61 ? Math.min(1, ratio) : 0.85
      setScale(Number(initial.toFixed(2)))
      vp.scrollTo(0, 0)
    }
  }, [defaultPositions, svgWidth])

  const centerOnTask = useCallback(
    (taskId: string) => {
      const vp = viewportRef.current
      const pos = positions.get(taskId) ?? defaultPositions.get(taskId)
      if (!vp || !pos) return
      const targetLeft = (pos.x + NODE_W / 2) * scale - vp.clientWidth / 2
      const targetTop = (pos.y + NODE_H / 2) * scale - vp.clientHeight / 2
      vp.scrollTo({
        left: Math.max(0, targetLeft),
        top: Math.max(0, targetTop),
        behavior: 'smooth',
      })
    },
    [positions, defaultPositions, scale],
  )

  useEffect(() => {
    const vp = viewportRef.current
    if (!vp) return
    const ratio = vp.clientWidth / svgWidth
    setScale(Number((ratio >= 0.61 ? Math.min(1, ratio) : 0.85).toFixed(2)))
  }, [svgWidth, state.id, state.sequence])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (fullscreen) {
          setDrawerOpen(false)
          setFullscreen(false)
        } else if (drawerOpen) {
          setDrawerOpen(false)
        }
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [fullscreen, drawerOpen])

  const handleWheel = (e: ReactWheelEvent<HTMLDivElement>) => {
    if (!e.ctrlKey && !e.metaKey) return
    e.preventDefault()
    const next = Math.min(2, Math.max(0.25, scale * Math.exp(-e.deltaY * 0.002)))
    setScale(Number(next.toFixed(2)))
  }

  const handlePointerDown = (
    e: ReactPointerEvent<HTMLDivElement>,
    taskId: string | null = null,
  ) => {
    if (e.button !== 0 || !e.isPrimary) return
    const vp = viewportRef.current
    if (!vp) return
    if (taskId) {
      e.stopPropagation()
      const pos = positions.get(taskId) ?? defaultPositions.get(taskId)
      if (!pos) return
      dragRef.current = {
        taskId,
        startX: e.clientX,
        startY: e.clientY,
        originX: pos.x,
        originY: pos.y,
        moved: false,
        pointerId: e.pointerId,
      }
    } else {
      dragRef.current = {
        taskId: null,
        startX: e.clientX,
        startY: e.clientY,
        originX: vp.scrollLeft,
        originY: vp.scrollTop,
        moved: false,
        pointerId: e.pointerId,
      }
    }
    ;(e.currentTarget as HTMLElement).setPointerCapture(e.pointerId)
  }

  const handlePointerMove = (e: ReactPointerEvent<HTMLDivElement>) => {
    const drag = dragRef.current
    if (!drag || drag.pointerId !== e.pointerId) return
    const dx = e.clientX - drag.startX
    const dy = e.clientY - drag.startY
    if (!drag.moved && Math.abs(dx) + Math.abs(dy) < 4) return
    drag.moved = true

    if (drag.taskId) {
      const nextX = Math.min(svgWidth - NODE_W - 8, Math.max(8, drag.originX + dx / scale))
      const nextY = Math.min(svgHeight - NODE_H - 8, Math.max(8, drag.originY + dy / scale))
      setPositions((prev) => {
        const copy = new Map(prev)
        copy.set(drag.taskId!, { x: nextX, y: nextY })
        return copy
      })
    } else if (viewportRef.current) {
      viewportRef.current.scrollTo(drag.originX - dx, drag.originY - dy)
    }
  }

  const handlePointerUp = (e: ReactPointerEvent<HTMLDivElement>) => {
    const drag = dragRef.current
    if (drag && drag.pointerId === e.pointerId) {
      dragRef.current = null
    }
  }

  const handleNodeClick = (taskId: string) => {
    if (dragRef.current?.moved) return
    onFocusTask(taskId)
    if (connecting) {
      if (connectStart && connectStart !== taskId) {
        onEditEdge(connectStart, taskId)
        setConnecting(false)
        setConnectStart(null)
      } else {
        setConnectStart(taskId)
      }
      return
    }
    setDrawerOpen(true)
  }

  const handleLocateFromLifecycle = (taskId: string) => {
    setViewMode('dag')
    setModuleFilter('')
    setStageFilterKey('')
    setFocusMode('')
    setSearch('')
    setAgentFilter('')
    setPriorityFilter('')
    onFocusTask(taskId)
    setDrawerOpen(true)
    window.setTimeout(() => centerOnTask(taskId), 60)
  }

  if (!graph) {
    return (
      <Alert severity="info">
        当前尚未生成任务图，请先验证设计规格并执行「生成任务图」。
      </Alert>
    )
  }

  return (
    <Box
      sx={{
        ...(fullscreen
          ? {
              position: 'fixed',
              inset: 0,
              zIndex: 1300,
              bgcolor: 'background.paper',
              p: 2,
              overflow: 'auto',
              display: 'flex',
              flexDirection: 'column',
            }
          : {}),
      }}
    >
      {/* 顶部模式切换栏 */}
      <Stack
        direction={{ xs: 'column', sm: 'row' }}
        spacing={1}
        sx={{
          alignItems: { sm: 'center' },
          justifyContent: 'space-between',
          mb: 1.5,
          flexWrap: 'wrap',
          gap: 1,
        }}
      >
        <Stack direction="row" spacing={1} sx={{ alignItems: 'center', flexWrap: 'wrap' }}>
          <Typography variant="h6" sx={{ fontWeight: 700, mr: 1 }}>
            工作流程图
          </Typography>
          {stageFlow && (
            <Stack direction="row" spacing={0.75}>
              <Button
                size="small"
                variant={viewMode === 'dag' ? 'contained' : 'outlined'}
                onClick={() => setViewMode('dag')}
              >
                任务执行 DAG
              </Button>
              <Button
                size="small"
                variant={viewMode === 'lifecycle' ? 'contained' : 'outlined'}
                onClick={() => {
                  setConnecting(false)
                  setConnectStart(null)
                  setViewMode('lifecycle')
                }}
              >
                全生命周期阶段图（15 阶段）
              </Button>
            </Stack>
          )}
        </Stack>

        <Stack direction="row" spacing={1} sx={{ flexWrap: 'wrap' }}>
          {viewMode === 'dag' && (
            <Button
              size="small"
              variant={drawerOpen ? 'contained' : 'outlined'}
              onClick={() => setDrawerOpen((v) => !v)}
            >
              {drawerOpen ? '收起任务详情' : '任务详情'}
            </Button>
          )}
          <Button
            size="small"
            variant="outlined"
            onClick={() => setFullscreen((v) => !v)}
          >
            {fullscreen ? '退出全屏' : '全屏画布'}
          </Button>
        </Stack>
      </Stack>

      {viewMode === 'lifecycle' && stageFlow ? (
        <M5LifecycleCanvas
          state={state}
          stageFlow={stageFlow}
          criticalSet={criticalSet}
          initialStageKey={stageFilterKey}
          onLocateTask={handleLocateFromLifecycle}
          onSelectStage={setStageFilterKey}
        />
      ) : (
        <Box
          sx={{
            ...(wide && !fullscreen
              ? { width: '94vw', ml: 'calc(50% - 47vw)' }
              : {}),
          }}
        >
          {/* 操作与筛选栏 */}
          {!fullscreen && (
            <Stack spacing={1.25} sx={{ mb: 1.5 }}>
              <Stack direction="row" spacing={1} sx={{ flexWrap: 'wrap', gap: 1 }}>
                <Button size="small" variant="outlined" onClick={() => onNavigateTab('decompose')}>
                  WBS 任务树
                </Button>
                {!isDemo && (
                  <>
                    <Button size="small" variant="outlined" onClick={onAddTask}>
                      新增任务
                    </Button>
                    <Button
                      size="small"
                      variant={connecting ? 'contained' : 'outlined'}
                      color={connecting ? 'secondary' : 'primary'}
                      onClick={() => {
                        setConnecting((v) => !v)
                        setConnectStart(null)
                        if (!connecting) setDrawerOpen(false)
                      }}
                    >
                      {connecting ? '取消连线' : '连线模式'}
                    </Button>
                    <Button size="small" variant="outlined" onClick={() => onEditEdge()}>
                      编辑依赖
                    </Button>
                  </>
                )}
                <Button size="small" variant="outlined" onClick={() => onNavigateTab('orchestration')}>
                  编排文档 →
                </Button>
              </Stack>

              <Stack
                direction={{ xs: 'column', sm: 'row' }}
                spacing={1}
                sx={{ alignItems: { sm: 'center' }, flexWrap: 'wrap' }}
              >
                <TextField
                  size="small"
                  placeholder="搜索任务、模块、需求编号"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  sx={{ minWidth: 230, flex: 1 }}
                />
                <TextField
                  select
                  size="small"
                  label="全部 Agent"
                  value={agentFilter}
                  onChange={(e) => setAgentFilter(e.target.value)}
                  sx={{ minWidth: 140 }}
                >
                  <MenuItem value="">全部 Agent</MenuItem>
                  {agentsList.map((a) => (
                    <MenuItem key={a} value={a}>{a}</MenuItem>
                  ))}
                </TextField>
                <TextField
                  select
                  size="small"
                  label="全部优先级"
                  value={priorityFilter}
                  onChange={(e) => setPriorityFilter(e.target.value)}
                  sx={{ minWidth: 120 }}
                >
                  <MenuItem value="">全部优先级</MenuItem>
                  {prioritiesList.map((p) => (
                    <MenuItem key={p} value={p}>{p}</MenuItem>
                  ))}
                </TextField>
                <Button size="small" variant="outlined" onClick={resetView}>
                  清除筛选
                </Button>
                <Typography variant="caption" color="text.secondary">
                  {visibleTaskIds.size} / {graph.tasks.length} 项
                </Typography>
              </Stack>

              {connecting && (
                <Alert severity="info" sx={{ py: 0.25 }}>
                  {connectStart
                    ? `已选择前置任务 ${connectStart}，请点击另一个任务作为后续任务。`
                    : '连线模式：请先点击前置任务，再点击后续任务。'}
                </Alert>
              )}
            </Stack>
          )}

          {/* 画布缩放 & 聚焦工具栏 */}
          <Stack
            direction="row"
            spacing={0.75}
            sx={{ alignItems: 'center', flexWrap: 'wrap', gap: 0.75, mb: 1 }}
          >
            <Button
              size="small"
              variant="outlined"
              onClick={() => setScale((s) => Math.max(0.25, Number((s / 1.22).toFixed(2))))}
            >
              缩小
            </Button>
            <Typography variant="caption" sx={{ minWidth: 42, textAlign: 'center' }}>
              {Math.round(scale * 100)}%
            </Typography>
            <Button
              size="small"
              variant="outlined"
              onClick={() => setScale((s) => Math.min(2, Number((s * 1.22).toFixed(2))))}
            >
              放大
            </Button>
            <Button size="small" variant="outlined" onClick={fitCanvas}>
              适应窗口
            </Button>
            <Button size="small" variant="outlined" onClick={resetView}>
              重置视图
            </Button>
            {!fullscreen && (
              <Button size="small" variant="outlined" onClick={() => setWide((v) => !v)}>
                {wide ? '恢复宽度' : '加宽画布'}
              </Button>
            )}
            <Button
              size="small"
              variant={focusMode === 'critical' ? 'contained' : 'outlined'}
              onClick={() =>
                setFocusMode((m) => (m === 'critical' ? '' : 'critical'))
              }
            >
              关键路径聚焦
            </Button>
            <Button
              size="small"
              variant={focusMode === 'neighbors' ? 'contained' : 'outlined'}
              onClick={() =>
                setFocusMode((m) => (m === 'neighbors' ? '' : 'neighbors'))
              }
            >
              上下游聚焦
            </Button>
            <Typography variant="caption" color="text.secondary" sx={{ ml: 0.5 }}>
              色条为模块 · 橙框为{state.plan ? '' : '预估'}关键路径 · 紫框为选中任务
            </Typography>
          </Stack>

          {/* 按模块聚焦图例 */}
          <Stack
            direction="row"
            spacing={0.75}
            sx={{ flexWrap: 'wrap', gap: 0.75, mb: 1.25 }}
          >
            {activeStage && (
              <Chip
                size="small"
                color="primary"
                label={`当前联动阶段：${activeStage.label} · ${activeStage.task_count} 项`}
                onDelete={() => setStageFilterKey('')}
              />
            )}
            <Chip
              size="small"
              label={`全部模块 · ${graph.tasks.length}`}
              variant={moduleFilter === '' ? 'filled' : 'outlined'}
              color={moduleFilter === '' ? 'primary' : 'default'}
              onClick={() => setModuleFilter('')}
            />
            {graph.modules.map((m) => {
              const active = moduleFilter === m.module_id
              const color = moduleColors.get(m.module_id) || '#64748b'
              return (
                <Chip
                  key={m.module_id}
                  size="small"
                  variant={active ? 'filled' : 'outlined'}
                  color={active ? 'primary' : 'default'}
                  onClick={() => {
                    const next = active ? '' : m.module_id
                    setModuleFilter(next)
                    if (next) {
                      const first = graph.tasks.find((t) => t.module_id === next)
                      if (first) {
                        onFocusTask(first.task_id)
                        centerOnTask(first.task_id)
                      }
                    }
                  }}
                  icon={
                    <Box
                      component="span"
                      sx={{
                        display: 'inline-block',
                        width: 8,
                        height: 12,
                        borderRadius: 0.75,
                        bgcolor: color,
                        ml: 0.75,
                      }}
                    />
                  }
                  label={`${m.name} ${moduleTaskCounts.get(m.module_id) ?? 0}`}
                />
              )
            })}
          </Stack>

          {/* 主画布 + 右侧详情抽屉 */}
          <Box
            sx={{
              display: 'grid',
              gridTemplateColumns:
                drawerOpen && !fullscreen
                  ? { xs: '1fr', lg: 'minmax(0, 1fr) 390px' }
                  : drawerOpen && fullscreen
                    ? 'minmax(0, 1fr) 390px'
                    : '1fr',
              gap: 2,
              flex: fullscreen ? 1 : undefined,
              minHeight: fullscreen ? 0 : undefined,
            }}
          >
            <Box
              ref={viewportRef}
              onWheel={handleWheel}
              onPointerDown={(e) => handlePointerDown(e, null)}
              onPointerMove={handlePointerMove}
              onPointerUp={handlePointerUp}
              onPointerCancel={handlePointerUp}
              sx={{
                overflow: 'auto',
                height: fullscreen ? '100%' : '68vh',
                minHeight: 460,
                borderRadius: 3,
                border: '1px solid',
                borderColor: 'divider',
                bgcolor: '#fafbff',
                backgroundImage: 'radial-gradient(#d9ddeb 0.9px, transparent 1px)',
                backgroundSize: '16px 16px',
                cursor: 'grab',
                '&:active': { cursor: 'grabbing' },
                p: 2,
              }}
            >
              <svg
                xmlns="http://www.w3.org/2000/svg"
                viewBox={`0 0 ${svgWidth} ${svgHeight}`}
                aria-label="任务依赖 DAG"
                style={{
                  display: 'block',
                  width: `${Math.round(svgWidth * scale)}px`,
                  height: `${Math.round(svgHeight * scale)}px`,
                  userSelect: 'none',
                }}
              >
                <defs>
                  <marker
                    id="m5-dag-arrow"
                    markerWidth="9"
                    markerHeight="9"
                    refX="8"
                    refY="4"
                    orient="auto"
                    markerUnits="userSpaceOnUse"
                  >
                    <path d="M0 0 L8 4 L0 8 Z" fill="#8593ac" />
                  </marker>
                  <marker
                    id="m5-dag-key-arrow"
                    markerWidth="9"
                    markerHeight="9"
                    refX="8"
                    refY="4"
                    orient="auto"
                    markerUnits="userSpaceOnUse"
                  >
                    <path d="M0 0 L8 4 L0 8 Z" fill="#c35b0c" />
                  </marker>
                  <marker
                    id="m5-dag-active-arrow"
                    markerWidth="9"
                    markerHeight="9"
                    refX="8"
                    refY="4"
                    orient="auto"
                    markerUnits="userSpaceOnUse"
                  >
                    <path d="M0 0 L8 4 L0 8 Z" fill="#6355d8" />
                  </marker>
                </defs>

                {/* 依赖连线 */}
                {uniqueEdges.map(({ dep, index, pair }) => {
                  const a = positions.get(dep.source_task_id) ?? defaultPositions.get(dep.source_task_id)
                  const b = positions.get(dep.target_task_id) ?? defaultPositions.get(dep.target_task_id)
                  if (!a || !b) return null
                  const x = a.x + NODE_W
                  const y = a.y + NODE_H / 2
                  const z = b.x - 9
                  const h = b.y + NODE_H / 2
                  const route = 12 + (index % 5) * 4
                  const d =
                    z - x > 298
                      ? `M${x} ${y} H${x + 21} V${route} H${z - 19} V${h} H${z}`
                      : `M${x} ${y} C${x + 30} ${y} ${z - 30} ${h} ${z} ${h}`

                  const isKey = criticalEdgePairs.has(pair)
                  const match =
                    visibleTaskIds.has(dep.source_task_id) &&
                    visibleTaskIds.has(dep.target_task_id) &&
                    (!branch || branch.edges.has(pair)) &&
                    (focusMode !== 'critical' || isKey)
                  const active =
                    match &&
                    (Boolean(branch) ||
                      dep.source_task_id === focusTaskId ||
                      dep.target_task_id === focusTaskId)

                  const stroke = isKey ? '#c35b0c' : active ? '#6355d8' : '#a1acc2'
                  const strokeWidth = isKey ? 3 : active ? 2.5 : 1.6
                  const markerId = isKey
                    ? 'm5-dag-key-arrow'
                    : active
                      ? 'm5-dag-active-arrow'
                      : 'm5-dag-arrow'

                  return (
                    <path
                      key={pair}
                      d={d}
                      fill="none"
                      stroke={stroke}
                      strokeWidth={strokeWidth}
                      strokeLinejoin="round"
                      opacity={match ? 1 : 0.14}
                      markerEnd={`url(#${markerId})`}
                    >
                      <title>
                        {dep.source_task_id} → {dep.target_task_id} {dep.dependency_reason}
                      </title>
                    </path>
                  )
                })}

                {/* 任务节点 */}
                {graph.tasks.map((t) => {
                  const pos = positions.get(t.task_id) ?? defaultPositions.get(t.task_id)
                  if (!pos) return null
                  const isKey = criticalSet.has(t.task_id)
                  const isSelected = t.task_id === focusTaskId
                  const match = visibleTaskIds.has(t.task_id)
                  const modColor = moduleColors.get(t.module_id) || '#64748b'

                  return (
                    <g
                      key={t.task_id}
                      transform={`translate(${pos.x} ${pos.y})`}
                      role="button"
                      tabIndex={0}
                      aria-label={`${t.task_id} ${t.task_name} · ${t.suggested_agent}${isKey ? ' · 关键路径' : ''}`}
                      opacity={match ? 1 : 0.22}
                      onPointerDown={(e) =>
                        handlePointerDown(e as unknown as ReactPointerEvent<HTMLDivElement>, t.task_id)
                      }
                      onClick={() => handleNodeClick(t.task_id)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.preventDefault()
                          handleNodeClick(t.task_id)
                        }
                      }}
                      style={{ cursor: 'pointer', outline: 'none' }}
                    >
                      <title>
                        {t.task_id} {t.task_name} · {t.suggested_agent} ({t.estimated_effort_person_days} 人日)
                      </title>
                      <rect
                        x={-5}
                        y={-5}
                        width={NODE_W + 10}
                        height={NODE_H + 10}
                        rx={14}
                        fill="none"
                        stroke={isSelected ? '#6746db' : 'transparent'}
                        strokeWidth={3}
                      />
                      <rect
                        width={NODE_W}
                        height={NODE_H}
                        rx={10}
                        fill="#ffffff"
                        stroke={isKey ? '#db7213' : '#bac5d9'}
                        strokeWidth={isKey ? 3 : 1.5}
                      />
                      <rect
                        x={5}
                        y={8}
                        width={5}
                        height={64}
                        rx={2.5}
                        fill={modColor}
                      />
                      <text
                        x={18}
                        y={21}
                        fill="#5240c7"
                        style={{ fontSize: 12, fontWeight: 700 }}
                      >
                        {shortText(t.task_id, isKey ? 13 : 19)} · {t.priority}
                      </text>
                      {isKey && (
                        <>
                          <rect x={149} y={7} width={59} height={19} rx={5} fill="#fff0d6" />
                          <text
                            x={156}
                            y={21}
                            fill="#994400"
                            style={{ fontSize: 11, fontWeight: 700 }}
                          >
                            关键路径
                          </text>
                        </>
                      )}
                      <text
                        x={18}
                        y={45}
                        fill="#0f172a"
                        style={{ fontSize: 13.5, fontWeight: 650 }}
                      >
                        {shortText(t.task_name, 13)}
                      </text>
                      <text x={18} y={66} fill="#64748b" style={{ fontSize: 12 }}>
                        {shortText(t.suggested_agent, 16)} · {t.estimated_effort_person_days} 人日
                      </text>
                    </g>
                  )
                })}
              </svg>
            </Box>

            {drawerOpen && (
              <Box
                sx={{
                  p: 2,
                  borderRadius: 3,
                  border: '1px solid',
                  borderColor: 'divider',
                  bgcolor: 'background.paper',
                  height: fullscreen ? '100%' : '68vh',
                  minHeight: 460,
                  overflow: 'auto',
                }}
              >
                <Stack
                  direction="row"
                  sx={{
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    pb: 1,
                    mb: 1.5,
                    borderBottom: '1px solid',
                    borderColor: 'divider',
                  }}
                >
                  <Typography variant="subtitle2" sx={{ fontWeight: 700 }}>
                    节点详情
                  </Typography>
                  <Button size="small" onClick={() => setDrawerOpen(false)}>
                    关闭
                  </Button>
                </Stack>
                <M5TaskInspector
                  state={state}
                  taskId={focusTaskId}
                  mode="graph"
                  onPickTask={(id) => {
                    onFocusTask(id)
                    centerOnTask(id)
                  }}
                  onNavigateTab={onNavigateTab}
                  onEditTask={onEditTask}
                />
              </Box>
            )}
          </Box>

          {!fullscreen && (
            <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1 }}>
              拖动空白处平移，按住 Ctrl / ⌘ 滚轮缩放（25%–200%）。点击任务查看详情，拖动任务可调整布局。
            </Typography>
          )}

          {/* 底部依赖明细与完整 JSON 修订编辑器 */}
          {!fullscreen && (
            <Stack spacing={1.5} sx={{ mt: 2 }}>
              <Box
                component="details"
                sx={{
                  p: 1.5,
                  borderRadius: 2,
                  border: '1px solid',
                  borderColor: 'divider',
                }}
              >
                <Box component="summary" sx={{ cursor: 'pointer', fontWeight: 650 }}>
                  依赖与交接明细 · {graph.dependencies.length} 条
                </Box>
                <TableContainer sx={{ maxHeight: 360, mt: 1 }}>
                  <Table size="small" stickyHeader>
                    <TableHead>
                      <TableRow>
                        <TableCell>前置</TableCell>
                        <TableCell>后置</TableCell>
                        <TableCell>交付物 → 输入</TableCell>
                        <TableCell>映射依据</TableCell>
                        <TableCell>依赖原因</TableCell>
                      </TableRow>
                    </TableHead>
                    <TableBody>
                      {graph.dependencies.map((e, i) => (
                        <TableRow key={i}>
                          <TableCell>{e.source_task_id}</TableCell>
                          <TableCell>{e.target_task_id}</TableCell>
                          <TableCell>
                            {e.predecessor_deliverable
                              ? `${e.predecessor_deliverable} → ${e.successor_input}`
                              : '原计划未列出'}
                          </TableCell>
                          <TableCell>{e.handoff_mapping || '—'}</TableCell>
                          <TableCell>{e.dependency_reason}</TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                </TableContainer>
              </Box>

              {!isDemo && (
                <>
                  {jsonError && <Alert severity="error">{jsonError}</Alert>}
                  <Box
                    component="details"
                    sx={{
                      p: 1.5,
                      borderRadius: 2,
                      border: '1px solid',
                      borderColor: 'divider',
                    }}
                  >
                    <Box component="summary" sx={{ cursor: 'pointer', fontWeight: 650 }}>
                      逐条编辑依赖及交接（JSON）
                    </Box>
                    <TextField
                      multiline
                      minRows={10}
                      maxRows={20}
                      fullWidth
                      value={edgeJsonText}
                      onChange={(e) => setEdgeJsonText(e.target.value)}
                      sx={{
                        mt: 1.5,
                        '& textarea': {
                          fontFamily:
                            'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
                          fontSize: 12,
                        },
                      }}
                    />
                    <Button
                      variant="outlined"
                      size="small"
                      sx={{ mt: 1 }}
                      onClick={() => {
                        try {
                          const parsed = JSON.parse(edgeJsonText) as M5Dependency[]
                          if (!Array.isArray(parsed)) throw new Error('依赖列表必须是 JSON 数组')
                          setJsonError(null)
                          onSubmitEdgesJson(parsed)
                        } catch (err) {
                          setJsonError(err instanceof Error ? err.message : 'JSON 解析失败')
                        }
                      }}
                    >
                      修改依赖并重审
                    </Button>
                  </Box>

                  <Box
                    component="details"
                    sx={{
                      p: 1.5,
                      borderRadius: 2,
                      border: '1px solid',
                      borderColor: 'divider',
                    }}
                  >
                    <Box component="summary" sx={{ cursor: 'pointer', fontWeight: 650 }}>
                      修订完整任务图 JSON（含任务、依赖、工期和角色）
                    </Box>
                    <TextField
                      multiline
                      minRows={14}
                      maxRows={24}
                      fullWidth
                      value={graphJsonText}
                      onChange={(e) => setGraphJsonText(e.target.value)}
                      sx={{
                        mt: 1.5,
                        '& textarea': {
                          fontFamily:
                            'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
                          fontSize: 12,
                        },
                      }}
                    />
                    <Button
                      variant="contained"
                      size="small"
                      sx={{ mt: 1 }}
                      onClick={() => {
                        try {
                          const parsed = JSON.parse(graphJsonText) as M5Graph
                          if (!parsed || typeof parsed !== 'object') {
                            throw new Error('任务图必须是 JSON 对象')
                          }
                          setJsonError(null)
                          onSubmitGraphJson(parsed)
                        } catch (err) {
                          setJsonError(err instanceof Error ? err.message : 'JSON 解析失败')
                        }
                      }}
                    >
                      提交修订并重审
                    </Button>
                  </Box>
                </>
              )}
            </Stack>
          )}
        </Box>
      )}
    </Box>
  )
}
