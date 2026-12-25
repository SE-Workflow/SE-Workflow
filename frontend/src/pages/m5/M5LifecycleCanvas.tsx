import { useMemo, useRef, useState } from 'react'
import {
  Box,
  Button,
  Chip,
  MenuItem,
  Stack,
  TextField,
  Typography,
} from '@mui/material'
import type {
  M5StageFlow,
  M5WorkflowState,
} from '../../api/m5Workflow'

interface M5LifecycleCanvasProps {
  state: M5WorkflowState
  stageFlow: M5StageFlow
  criticalSet: Set<string>
  initialStageKey?: string
  onLocateTask: (taskId: string) => void
  onSelectStage?: (stageKey: string) => void
}

const CARD_W = 182
const CARD_H = 108
const SVG_W = 1086
const SVG_H = 538

export function M5LifecycleCanvas({
  state,
  stageFlow,
  criticalSet,
  initialStageKey,
  onLocateTask,
  onSelectStage,
}: M5LifecycleCanvasProps) {
  const graph = state.graph!
  const tasksMap = useMemo(
    () => new Map(graph.tasks.map((t) => [t.task_id, t])),
    [graph.tasks],
  )
  const stageMap = useMemo(
    () => new Map(stageFlow.stages.map((s) => [s.stage_key, s])),
    [stageFlow.stages],
  )
  const membersMap = useMemo(
    () =>
      new Map(
        stageFlow.nodes
          .filter((n) => n.node_type === 'task' && n.task_id)
          .map((n) => [n.task_id!, n]),
      ),
    [stageFlow.nodes],
  )

  const defaultKey =
    initialStageKey && stageMap.has(initialStageKey)
      ? initialStageKey
      : stageFlow.stages.find((s) => s.task_count > 0)?.stage_key ??
        stageFlow.stages[0].stage_key

  const [selectedKey, setSelectedKey] = useState(defaultKey)
  const [scale, setScale] = useState(1)
  const [wide, setWide] = useState(false)
  const mapRef = useRef<HTMLDivElement | null>(null)

  const points = useMemo(() => {
    const map = new Map<string, { x: number; y: number }>()
    for (const s of stageFlow.stages) {
      map.set(s.stage_key, {
        x: 28 + 212 * ((s.order - 1) % 5),
        y: 48 + 170 * Math.floor((s.order - 1) / 5),
      })
    }
    return map
  }, [stageFlow.stages])

  const { guides, dependencies } = useMemo(() => {
    const gPaths: Array<{ key: string; d: string }> = []
    const dPaths: Array<{
      key: string
      d: string
      adjacent: boolean
      title: string
    }> = []
    const tracks = new Map<string | number, number>()

    for (const s of stageFlow.stages) {
      const b = points.get(s.stage_key)!
      const prev = stageFlow.stages[s.order - 2]
      if (prev && !s.depends_on.includes(prev.stage_key)) {
        gPaths.push({
          key: `guide-${s.stage_key}`,
          d: `M${b.x - 23} ${b.y + 54} h16`,
        })
      }
      for (const k of s.depends_on) {
        const a = points.get(k)!
        const srcStage = stageMap.get(k)!
        const adjacent = srcStage.order + 1 === s.order
        let d: string
        if (adjacent) {
          const x = a.x + CARD_W + 3
          const y = a.y + 54
          d =
            a.y === b.y
              ? `M${x} ${y} H${b.x - 5}`
              : `M${x} ${y} H${SVG_W - 10} V${a.y + CARD_H + 43} H10 V${b.y + 54} H${b.x - 5}`
        } else {
          const crossing = a.y !== b.y
          const below = crossing || a.y > 48
          const track = crossing ? 'cross' : a.y
          const lane = tracks.get(track) ?? 0
          tracks.set(track, lane + 1)
          const y = below ? a.y + CARD_H : a.y
          const end = crossing ? b.y : b.y + (below ? CARD_H : 0)
          const route = y + (below ? 1 : -1) * (12 + lane * 7)
          d = `M${a.x + 64 + lane * 12} ${y} V${route} H${b.x + 64 + lane * 12} V${end + (crossing || !below ? -4 : 4)}`
        }
        dPaths.push({
          key: `${k}->${s.stage_key}`,
          d,
          adjacent,
          title: `${srcStage.label} → ${s.label}`,
        })
      }
    }
    return { guides: gPaths, dependencies: dPaths }
  }, [stageFlow.stages, points, stageMap])

  const selectedStage = stageMap.get(selectedKey) ?? stageFlow.stages[0]
  const nextStages = stageFlow.stages
    .filter((n) => n.depends_on.includes(selectedStage.stage_key))
    .map((n) => n.stage_key)

  const handlePickStage = (key: string) => {
    setSelectedKey(key)
    onSelectStage?.(key)
  }

  const adjustZoom = (next: number) => {
    setScale(Math.min(2, Math.max(0.4, Number(next.toFixed(2)))))
  }

  const summary = stageFlow.coverage_summary

  return (
    <Box
      sx={{
        ...(wide
          ? {
              width: '94vw',
              ml: 'calc(50% - 47vw)',
            }
          : {}),
      }}
    >
      <Stack
        direction={{ xs: 'column', sm: 'row' }}
        spacing={1.5}
        sx={{ alignItems: { sm: 'center' }, justifyContent: 'space-between', mb: 1.5 }}
      >
        <Typography variant="body2" color="text.secondary">
          {summary.total_stages} 个标准研发阶段 · {summary.covered_stages} 个有规格任务 ·{' '}
          {summary.mapped_tasks} 项任务 · {summary.total_effort_person_days} 人日
        </Typography>
        <Stack direction="row" spacing={1} sx={{ alignItems: 'center', flexWrap: 'wrap' }}>
          <TextField
            select
            size="small"
            label="定位研发阶段"
            value={selectedStage.stage_key}
            onChange={(e) => handlePickStage(e.target.value)}
            sx={{ minWidth: 200 }}
          >
            {stageFlow.stages.map((s) => (
              <MenuItem key={s.stage_key} value={s.stage_key}>
                {String(s.order).padStart(2, '0')} · {s.label}
              </MenuItem>
            ))}
          </TextField>
          <Button size="small" variant="outlined" onClick={() => adjustZoom(scale * 0.8)}>
            缩小
          </Button>
          <Typography variant="caption" sx={{ minWidth: 42, textAlign: 'center' }}>
            {Math.round(scale * 100)}%
          </Typography>
          <Button size="small" variant="outlined" onClick={() => adjustZoom(scale * 1.25)}>
            放大
          </Button>
          <Button size="small" variant="outlined" onClick={() => adjustZoom(1)}>
            适应窗口
          </Button>
          <Button size="small" variant="outlined" onClick={() => setWide((v) => !v)}>
            {wide ? '恢复宽度' : '加宽画布'}
          </Button>
        </Stack>
      </Stack>

      <Box
        sx={{
          display: 'grid',
          gridTemplateColumns: { xs: '1fr', lg: 'minmax(0, 1fr) 340px' },
          gap: 2,
          alignItems: 'start',
        }}
      >
        <Box
          ref={mapRef}
          sx={{
            overflow: 'auto',
            borderRadius: 3,
            border: '1px solid',
            borderColor: 'divider',
            bgcolor: '#fafbff',
            backgroundImage: 'radial-gradient(#d9ddeb 0.9px, transparent 1px)',
            backgroundSize: '16px 16px',
            p: 1.5,
            minHeight: 480,
            maxHeight: '72vh',
          }}
        >
          <svg
            xmlns="http://www.w3.org/2000/svg"
            viewBox={`0 0 ${SVG_W} ${SVG_H}`}
            aria-label="研发阶段依赖图"
            style={{
              display: 'block',
              width: `${Math.round(SVG_W * scale)}px`,
              height: 'auto',
              margin: '0 auto',
              userSelect: 'none',
            }}
          >
            <defs>
              <marker
                id="m5-phase-arrow"
                markerWidth="7"
                markerHeight="7"
                refX="6"
                refY="3.5"
                orient="auto"
                markerUnits="userSpaceOnUse"
              >
                <path d="M0 0 L7 3.5 L0 7 Z" fill="#607490" />
              </marker>
              <marker
                id="m5-guide-arrow"
                markerWidth="7"
                markerHeight="7"
                refX="6"
                refY="3.5"
                orient="auto"
                markerUnits="userSpaceOnUse"
              >
                <path d="M0 0 L7 3.5 L0 7 Z" fill="#b0bad0" />
              </marker>
            </defs>

            {dependencies.map((edge) => (
              <path
                key={edge.key}
                d={edge.d}
                fill="none"
                stroke={edge.adjacent ? '#607490' : '#98a7bf'}
                strokeWidth={edge.adjacent ? 2 : 1.25}
                strokeDasharray={edge.adjacent ? undefined : '5 4'}
                strokeLinejoin="round"
                markerEnd="url(#m5-phase-arrow)"
              >
                <title>{edge.title}</title>
              </path>
            ))}

            {guides.map((g) => (
              <path
                key={g.key}
                d={g.d}
                fill="none"
                stroke="#b0bad0"
                strokeWidth={1.6}
                markerEnd="url(#m5-guide-arrow)"
              />
            ))}

            {stageFlow.stages.map((s) => {
              const pt = points.get(s.stage_key)!
              const empty = s.status === 'template_only'
              const isAccept = s.stage_key === 'project_acceptance'
              const isCritical =
                Boolean(s.is_critical) ||
                (!state.plan && s.task_ids.some((id) => criticalSet.has(id)))
              const isSelected = s.stage_key === selectedStage.stage_key
              const info = empty
                ? '0 人日 · 规格未覆盖'
                : `${s.task_count} 项任务 · ${Number(s.total_effort_person_days.toFixed(4))} 人日`

              const fill = isSelected
                ? '#f1efff'
                : empty
                  ? '#f5f7fb'
                  : '#e9faf4'
              const stroke = isSelected
                ? '#5145c5'
                : empty
                  ? '#98a5ba'
                  : '#20866b'

              return (
                <g
                  key={s.stage_key}
                  transform={`translate(${pt.x} ${pt.y})`}
                  role="button"
                  tabIndex={0}
                  aria-label={`${s.label}，${info}`}
                  aria-pressed={isSelected}
                  onClick={() => handlePickStage(s.stage_key)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault()
                      handlePickStage(s.stage_key)
                    }
                  }}
                  style={{ cursor: 'pointer', outline: 'none' }}
                >
                  <title>{s.summary_note}</title>
                  <rect
                    width={CARD_W}
                    height={CARD_H}
                    rx={12}
                    fill={fill}
                    stroke={stroke}
                    strokeWidth={isSelected ? 2.5 : empty ? 1.5 : 2}
                    strokeDasharray={empty && !isSelected ? '5 4' : undefined}
                  />
                  <text
                    x={13}
                    y={26}
                    fill="#5240c7"
                    style={{
                      fontFamily:
                        'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
                      fontSize: 15,
                      fontWeight: 700,
                    }}
                  >
                    {String(s.order).padStart(2, '0')}
                  </text>
                  {isAccept && (
                    <>
                      <rect x={106} y={10} width={64} height={22} rx={11} fill="#184f88" />
                      <text x={114} y={25} fill="#ffffff" style={{ fontSize: 11, fontWeight: 600 }}>
                        独立验收
                      </text>
                    </>
                  )}
                  {isCritical && (
                    <text
                      x={45}
                      y={26}
                      fill="#994400"
                      style={{ fontSize: 11, fontWeight: 700 }}
                    >
                      关键路径
                    </text>
                  )}
                  <text
                    x={13}
                    y={57}
                    fill="#0f172a"
                    style={{ fontSize: 15, fontWeight: 700 }}
                  >
                    {s.label}
                  </text>
                  <text x={13} y={86} fill="#64748b" style={{ fontSize: 12 }}>
                    {info}
                  </text>
                </g>
              )
            })}
          </svg>
        </Box>

        <Box
          sx={{
            p: 2,
            borderRadius: 3,
            border: '1px solid',
            borderColor: 'divider',
            bgcolor: 'background.paper',
            maxHeight: '72vh',
            overflow: 'auto',
          }}
        >
          <Chip
            label={`阶段 ${String(selectedStage.order).padStart(2, '0')}`}
            size="small"
            sx={{
              mb: 1,
              bgcolor: '#f1efff',
              color: '#5145c5',
              fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
              fontWeight: 700,
            }}
          />
          <Typography variant="h6" sx={{ fontSize: 17, fontWeight: 700, mb: 0.75 }}>
            {selectedStage.label}
          </Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 0.75 }}>
            {selectedStage.summary}
          </Typography>
          <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mb: 1.5 }}>
            {selectedStage.summary_note}
          </Typography>

          <Box sx={{ mb: 1.5 }}>
            <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mb: 0.5 }}>
              前置阶段
            </Typography>
            <Stack direction="row" spacing={0.5} sx={{ flexWrap: 'wrap', gap: 0.5 }}>
              {selectedStage.depends_on.length ? (
                selectedStage.depends_on.map((k) => (
                  <Button
                    key={k}
                    size="small"
                    onClick={() => handlePickStage(k)}
                    sx={{ fontSize: 11, py: 0.2, px: 0.8, bgcolor: '#f1efff', color: '#5145c5' }}
                  >
                    {stageMap.get(k)?.label ?? k}
                  </Button>
                ))
              ) : (
                <Typography variant="caption" color="text.secondary">无</Typography>
              )}
            </Stack>
          </Box>

          <Box sx={{ mb: 1.5 }}>
            <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mb: 0.5 }}>
              后续阶段
            </Typography>
            <Stack direction="row" spacing={0.5} sx={{ flexWrap: 'wrap', gap: 0.5 }}>
              {nextStages.length ? (
                nextStages.map((k) => (
                  <Button
                    key={k}
                    size="small"
                    onClick={() => handlePickStage(k)}
                    sx={{ fontSize: 11, py: 0.2, px: 0.8, bgcolor: '#f1efff', color: '#5145c5' }}
                  >
                    {stageMap.get(k)?.label ?? k}
                  </Button>
                ))
              ) : (
                <Typography variant="caption" color="text.secondary">无</Typography>
              )}
            </Stack>
          </Box>

          {selectedStage.task_ids.length > 0 && (
            <Box>
              <Typography variant="subtitle2" sx={{ fontWeight: 700, mb: 1 }}>
                规格任务（点击定位到任务执行 DAG）
              </Typography>
              <Stack spacing={1}>
                {selectedStage.task_ids.map((tid) => {
                  const t = tasksMap.get(tid)
                  if (!t) return null
                  const reason = membersMap.get(tid)?.mapping_reason || '未记录'
                  return (
                    <Box
                      key={tid}
                      component="button"
                      type="button"
                      onClick={() => onLocateTask(tid)}
                      sx={{
                        textAlign: 'left',
                        width: '100%',
                        p: 1.25,
                        borderRadius: 2,
                        border: '1px solid',
                        borderColor: 'divider',
                        bgcolor: 'background.paper',
                        cursor: 'pointer',
                        '&:hover': {
                          bgcolor: '#f6f5ff',
                          borderColor: '#aa9be8',
                        },
                      }}
                    >
                      <Typography variant="body2" sx={{ fontWeight: 650 }}>
                        {t.task_name}
                      </Typography>
                      <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 0.25 }}>
                        {tid} · {t.owner_role} · {t.estimated_effort_person_days} 人日
                      </Typography>
                      <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 0.25 }}>
                        映射依据：{reason}
                      </Typography>
                    </Box>
                  )
                })}
              </Stack>
            </Box>
          )}
        </Box>
      </Box>

      <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1 }}>
        按序号从左到右阅读。{state.plan ? '' : '关键路径为排期前预估。'}
        浅色箭头引导阅读，深色箭头为标准前置，虚线连线为跨列前置。虚线卡片不计人日，排期以任务执行 DAG 为准。
      </Typography>

      {stageFlow.warnings && stageFlow.warnings.length > 0 && (
        <Box
          component="details"
          open
          sx={{
            mt: 1.5,
            p: 1.5,
            borderRadius: 2,
            border: '1px solid #fed7aa',
            bgcolor: '#fff7ed',
          }}
        >
          <Box component="summary" sx={{ cursor: 'pointer', fontWeight: 650, color: '#9a3412' }}>
            逆向跨阶段交接 · {stageFlow.warnings.length} 条
          </Box>
          <Box sx={{ mt: 1 }}>
            {stageFlow.warnings.map((w, i) => (
              <Typography key={i} variant="body2" sx={{ fontSize: 12.5, color: '#9a3412' }}>
                • {w}
              </Typography>
            ))}
          </Box>
        </Box>
      )}
    </Box>
  )
}
