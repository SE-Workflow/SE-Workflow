import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type PointerEvent as ReactPointerEvent,
} from 'react'
import type {
  OrchestrationReportData,
  ReportAssignment,
} from '../../api/orchestrationReport'
import type { ReportTooltipApi, TooltipEvent } from './ReportTooltip'
import {
  agentColor,
  agentName,
  dagLayout,
  edgeEnd,
  edgeKey,
  edgePath,
  essentialEdgeKeys,
  fmt,
  taskName,
} from './reportModel'

interface Props {
  data: OrchestrationReportData
  assignments: Record<string, ReportAssignment>
  tooltip: ReportTooltipApi
  active: boolean
}

interface DragState {
  id: string
  pointerId: number
  startX: number
  startY: number
  origX: number
  origY: number
  element: HTMLElement
}

export function ScheduleReportDag({
  data,
  assignments,
  tooltip,
  active,
}: Props) {
  const plan = data.plan
  const layout = useMemo(() => dagLayout(plan), [plan])
  const [positions, setPositions] = useState(layout.positions)
  const [focusedId, setFocusedId] = useState<string | null>(null)
  const [essentialOnly, setEssentialOnly] = useState(true)
  const [flowing, setFlowing] = useState(false)
  const [draggingId, setDraggingId] = useState<string | null>(null)
  const dragRef = useRef<DragState | null>(null)

  const edges = useMemo(() => plan.edges || [], [plan.edges])
  const criticalPath = useMemo(
    () => new Set(plan.critical_path || []),
    [plan.critical_path],
  )
  const essentialKeys = useMemo(
    () => essentialEdgeKeys(plan, assignments),
    [plan, assignments],
  )
  const relatedIds = useMemo(() => {
    if (!focusedId) return null
    const ids = new Set([focusedId])
    for (const edge of edges) {
      if (edge.from === focusedId) ids.add(edge.to)
      if (edge.to === focusedId) ids.add(edge.from)
    }
    return ids
  }, [edges, focusedId])

  useEffect(() => {
    if (!draggingId) return undefined
    function onPointerMove(event: PointerEvent) {
      const drag = dragRef.current
      if (!drag || event.pointerId !== drag.pointerId) return
      setPositions((current) => ({
        ...current,
        [drag.id]: {
          x: drag.origX + event.clientX - drag.startX,
          y: drag.origY + event.clientY - drag.startY,
        },
      }))
    }
    function onPointerEnd(event: PointerEvent) {
      const drag = dragRef.current
      if (!drag || event.pointerId !== drag.pointerId) return
      try {
        drag.element.releasePointerCapture(event.pointerId)
      } catch {
        // Pointer capture may already be released.
      }
      dragRef.current = null
      setDraggingId(null)
    }
    window.addEventListener('pointermove', onPointerMove)
    window.addEventListener('pointerup', onPointerEnd)
    window.addEventListener('pointercancel', onPointerEnd)
    return () => {
      window.removeEventListener('pointermove', onPointerMove)
      window.removeEventListener('pointerup', onPointerEnd)
      window.removeEventListener('pointercancel', onPointerEnd)
    }
  }, [draggingId])

  const levelOf = layout.levels
  const criticalCount = edges.filter((edge) => edge.critical).length
  const essentialCount = edges.filter((edge) =>
    essentialKeys.has(edgeKey(edge.from, edge.to)),
  ).length

  return (
    <section
      className={`panel${active ? ' active' : ''}`}
      id="panel-dag"
      role="tabpanel"
      aria-labelledby="tab-dag"
    >
      <div className="card">
        <div className="view-guide">
          <b>怎么看：</b>任务从上往下执行，越靠上越早开始；卡片右上角 L1、L2
          表示它属于第几波。默认画<b>关键链 + 每个任务的主依赖</b>
          （前驱中完成最晚、真正决定它开始时间的那条），避免完整依赖图挤成一团；
          鼠标悬停任务会展开它的直接上下游，取消勾选“必要依赖”可查看全部依赖。
          可直接拖动卡片，圆点指向后续任务。
        </div>
        <div className="dag-toolbar">
          <label className="switch">
            <input
              type="checkbox"
              id="cpToggle"
              checked={essentialOnly}
              onChange={(event) => {
                setEssentialOnly(event.target.checked)
                setFocusedId(null)
                tooltip.hide()
              }}
            />{' '}
            必要依赖
          </label>
          <label className="switch">
            <input
              type="checkbox"
              id="flowToggle"
              checked={flowing}
              onChange={(event) => setFlowing(event.target.checked)}
            />{' '}
            流向动画
          </label>
          <button
            type="button"
            className="mini-btn"
            id="dagReset"
            onClick={() => {
              setPositions(layout.positions)
              setFocusedId(null)
              tooltip.hide()
            }}
          >
            重置布局
          </button>
          <span className="dag-hint" id="dagHint">
            精简显示 {essentialCount} 条（含 {criticalCount} 条关键链）；全部依赖{' '}
            {edges.length} 条，取消勾选查看；悬停任务展开上下游
          </span>
          <div className="legend">
            <span className="item">
              <span
                className="swatch"
                style={{ borderTopColor: '#94a3b8' }}
              />
              主依赖（悬停展开全部）
            </span>
            <span className="item">
              <span
                className="swatch"
                style={{ borderTopColor: '#f59e0b' }}
              />
              关键链（实际排期）
            </span>
          </div>
        </div>
        <div className="dag-scroll">
          <svg
            className={[
              'dag',
              essentialOnly ? 'essential-only' : '',
              focusedId ? 'focusing' : '',
              flowing ? 'flowing' : '',
            ]
              .filter(Boolean)
              .join(' ')}
            id="dagSvg"
            xmlns="http://www.w3.org/2000/svg"
            width={layout.width}
            height={layout.height}
            viewBox={`0 0 ${layout.width} ${layout.height}`}
          >
            <g>
              {edges.map((edge) => {
                const related =
                  focusedId != null &&
                  (edge.from === focusedId || edge.to === focusedId)
                const end = edgeEnd(edge.to, positions)
                return (
                  <g key={`${edge.from}-${edge.to}`}>
                    <path
                      className={[
                        'edge',
                        edge.kind || '',
                        edge.critical ? 'critical' : '',
                        essentialKeys.has(edgeKey(edge.from, edge.to))
                          ? 'essential'
                          : '',
                        related ? 'related' : '',
                      ]
                        .filter(Boolean)
                        .join(' ')}
                      d={edgePath(edge.from, edge.to, positions)}
                    />
                    {end ? (
                      <circle
                        className={[
                          'dot',
                          edge.kind || '',
                          edge.critical ? 'critical' : '',
                          essentialKeys.has(edgeKey(edge.from, edge.to))
                            ? 'essential'
                            : '',
                          related ? 'related' : '',
                        ]
                          .filter(Boolean)
                          .join(' ')}
                        cx={end.x}
                        cy={end.y - 3}
                        r={3}
                      />
                    ) : null}
                  </g>
                )
              })}
            </g>
            <g>
              {Object.keys(positions).map((id) => {
                const position = positions[id]
                const assignment = assignments[id]
                const agentId = assignment?.agent_id || ''
                const color = agentColor(data, agentId)
                const scheduleText =
                  assignment?.start != null
                    ? `HEFT ${fmt(assignment.start)}–${fmt(assignment.finish)}`
                    : '未排期'
                const related = relatedIds ? relatedIds.has(id) : false
                const nodeStyle = {
                  '--accent': color,
                } as CSSProperties
                const showTooltip = (event?: TooltipEvent) => {
                  if (draggingId) return
                  setFocusedId(id)
                  tooltip.showTask(id, event)
                }
                return (
                  <foreignObject
                    key={id}
                    className={related ? 'related' : undefined}
                    x={position.x}
                    y={position.y}
                    width={220}
                    height={96}
                  >
                    <div
                      className={[
                        'dag-node',
                        criticalPath.has(id) ? 'cp' : '',
                        draggingId === id ? 'dragging' : '',
                      ]
                        .filter(Boolean)
                        .join(' ')}
                      role="button"
                      tabIndex={0}
                      aria-label={`${id} ${taskName(data, id)}，${agentName(
                        data,
                        agentId,
                      )}，${scheduleText}`}
                      style={nodeStyle}
                      onMouseEnter={(event) => showTooltip(event)}
                      onMouseMove={(event) => tooltip.move(event)}
                      onMouseLeave={() => {
                        setFocusedId(null)
                        tooltip.hide()
                      }}
                      onFocus={() => showTooltip()}
                      onBlur={() => {
                        setFocusedId(null)
                        tooltip.hide()
                      }}
                      onKeyDown={(event) => {
                        if (event.key === 'Enter' || event.key === ' ') {
                          event.preventDefault()
                          showTooltip()
                        }
                      }}
                      onPointerDown={(
                        event: ReactPointerEvent<HTMLDivElement>,
                      ) => {
                        event.preventDefault()
                        tooltip.hide()
                        setFocusedId(null)
                        const origin = positions[id]
                        const element = event.currentTarget
                        dragRef.current = {
                          id,
                          pointerId: event.pointerId,
                          startX: event.clientX,
                          startY: event.clientY,
                          origX: origin.x,
                          origY: origin.y,
                          element,
                        }
                        try {
                          element.setPointerCapture(event.pointerId)
                        } catch {
                          // Pointer capture is optional.
                        }
                        setDraggingId(id)
                      }}
                    >
                      <div className="bar" />
                      <div className="nid-row">
                        <span className="nid">{id}</span>
                        <span className="lvl">
                          L{levelOf[id] ?? 1}
                        </span>
                      </div>
                      <div className="nname">{taskName(data, id)}</div>
                      <div className="nagent">
                        {data.agents[agentId]?.icon || '•'}{' '}
                        {agentName(data, agentId)}
                      </div>
                      <div className="ntime">{scheduleText}</div>
                    </div>
                  </foreignObject>
                )
              })}
            </g>
          </svg>
        </div>
      </div>
    </section>
  )
}
