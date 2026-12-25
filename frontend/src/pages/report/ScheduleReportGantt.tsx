import { useEffect, useMemo, useRef, useState } from 'react'
import type {
  OrchestrationReportData,
  ReportAssignment,
} from '../../api/orchestrationReport'
import type { ReportTooltipApi, TooltipEvent } from './ReportTooltip'
import {
  agentColor,
  agentName,
  fmt,
  ganttTicks,
  packLanes,
  taskDeadline,
  taskName,
  waitLabel,
} from './reportModel'

interface Props {
  data: OrchestrationReportData
  assignments: Record<string, ReportAssignment>
  tooltip: ReportTooltipApi
  active: boolean
  traceTaskId: string | null
}

function quoteCsv(value: unknown): string {
  return `"${String(value ?? '').replace(/"/g, '""')}"`
}

export function ScheduleReportGantt({
  data,
  tooltip,
  active,
  traceTaskId,
}: Props) {
  const plan = data.plan
  const [showIdle, setShowIdle] = useState(false)
  const [showWait, setShowWait] = useState(true)
  const traceBlockRef = useRef<HTMLDivElement | null>(null)
  const timeline = useMemo(
    () => plan.timeline || {},
    [plan.timeline],
  )
  const allEntries = useMemo(
    () => Object.values(timeline).flat(),
    [timeline],
  )
  const deadlines = useMemo(
    () =>
      Object.values(data.tasks)
        .map((task) => taskDeadline(task))
        .filter((value): value is number => value != null),
    [data.tasks],
  )
  const makespan = Math.max(
    Number(plan.metrics?.makespan) || 0,
    ...allEntries.map((entry) => entry.finish || 0),
    1,
  )
  const axisMax = Math.max(makespan, ...deadlines, 1)
  const ticks = useMemo(
    () => ganttTicks(axisMax, makespan),
    [axisMax, makespan],
  )
  const agentIds = useMemo(
    () =>
      Object.keys(timeline).sort((left, right) => {
        const leftEntries = timeline[left] || []
        const rightEntries = timeline[right] || []
        const leftStart = leftEntries.length
          ? Math.min(...leftEntries.map((entry) => entry.start))
          : Infinity
        const rightStart = rightEntries.length
          ? Math.min(...rightEntries.map((entry) => entry.start))
          : Infinity
        return (
          leftStart - rightStart ||
          agentName(data, left).localeCompare(agentName(data, right))
        )
      }),
    [data, timeline],
  )
  const traceExists = traceTaskId
    ? allEntries.some((entry) => entry.task_id === traceTaskId)
    : false

  useEffect(() => {
    if (!traceTaskId || !active) return
    traceBlockRef.current?.scrollIntoView({
      block: 'nearest',
      inline: 'center',
    })
  }, [active, traceTaskId])

  const exportCsv = () => {
    const rows: unknown[][] = [
      [
        'task_id',
        'task_name',
        'agent',
        'start',
        'finish',
        'duration',
        'data_ready',
        'wait_kind',
        'wait_reason',
        'deadline',
      ],
    ]
    ;(plan.assignments || [])
      .slice()
      .sort((left, right) => left.start - right.start)
      .forEach((assignment) => {
        rows.push([
          assignment.task_id,
          taskName(data, assignment.task_id),
          agentName(data, assignment.agent_id),
          assignment.start,
          assignment.finish,
          assignment.duration,
          assignment.data_ready,
          assignment.wait_kind,
          assignment.wait_reason,
          taskDeadline(data.tasks[assignment.task_id]) ?? '',
        ])
      })
    const csv = rows
      .map((row) => row.map((cell) => quoteCsv(cell)).join(','))
      .join('\r\n')
    const blob = new Blob([`\ufeff${csv}`], {
      type: 'text/csv;charset=utf-8',
    })
    const link = document.createElement('a')
    link.href = URL.createObjectURL(blob)
    link.download = 'orchestration-schedule.csv'
    link.click()
    window.setTimeout(() => URL.revokeObjectURL(link.href), 1000)
  }

  const showTaskTip = (id: string, event?: TooltipEvent) => {
    tooltip.showTask(id, event)
  }
  const hideTip = () => tooltip.hide()

  return (
    <section
      className={`panel${active ? ' active' : ''}`}
      id="panel-gantt"
      role="tabpanel"
      aria-labelledby="tab-gantt"
    >
      <div className="card">
        <div className="view-guide">
          <b>怎么看：</b>
          每一行是一个角色，行高会随该角色同时承接的任务数自动增加子车道；
          彩色块是真实 HEFT 占用区间，<b>斜纹段</b>
          是等待（橙＝等并发槽/可用时间，红＝等 CPU 等多维资源），
          <b>红色虚线</b>是任务截止期。块上的“关键链”描边与 DAG 一致。
        </div>
        <div className="gantt-toolbar">
          <label className="switch">
            <input
              type="checkbox"
              id="ganttIdleToggle"
              checked={showIdle}
              onChange={(event) => setShowIdle(event.target.checked)}
            />{' '}
            显示未分配角色
          </label>
          <label className="switch">
            <input
              type="checkbox"
              id="ganttWaitToggle"
              checked={showWait}
              onChange={(event) => setShowWait(event.target.checked)}
            />{' '}
            显示等待段
          </label>
          <button
            type="button"
            className="mini-btn"
            id="ganttExport"
            onClick={exportCsv}
          >
            导出任务 CSV
          </button>
          <button
            type="button"
            className="mini-btn"
            id="reportPrint"
            onClick={() => window.print()}
          >
            打印 / 另存 PDF
          </button>
          <span className="dag-hint grow">
            时间单位：工作日；横轴终点固定为 HEFT 总工期
          </span>
        </div>
        <p
          className="sec-sub"
          id="ganttTaskLocation"
          role="status"
          hidden={!traceTaskId}
        >
          {traceTaskId
            ? traceExists
              ? `已定位：${traceTaskId} · ${taskName(data, traceTaskId)}`
              : `当前排期中没有任务 ${traceTaskId}。`
            : ''}
        </p>
        <div
          className={`gantt${showWait ? '' : ' hide-wait'}`}
          id="gantt"
        >
          <div className="gantt-scroll">
            <div className="gantt-canvas">
              <div className="g-head">
                <div className="g-label-col g-head-label">
                  角色 / 容量
                </div>
                <div className="g-track-area">
                  {ticks.map((tick) => (
                    <div
                      key={tick}
                      className={`tick${
                        Math.abs(tick - makespan) < 0.01 ? ' end' : ''
                      }`}
                      style={{ left: `${(tick / axisMax) * 100}%` }}
                    >
                      {fmt(tick)}
                    </div>
                  ))}
                  <span className="g-unit">工作日 →</span>
                </div>
              </div>
              {agentIds.map((agentId) => {
                const entries = timeline[agentId] || []
                if (!showIdle && !entries.length) return null
                const color = agentColor(data, agentId)
                const { placed, laneCount } = packLanes(entries)
                const rowHeight = Math.max(46, laneCount * 34 + 10)
                const guides = Array.from(
                  { length: Math.max(0, laneCount - 1) },
                  (_, index) => (
                    <div
                      key={`guide-${index}`}
                      className="lane-guide"
                      style={{ top: (index + 1) * 34 }}
                    />
                  ),
                )
                const deadlineValues = Array.from(
                  new Set(
                    entries
                      .map((entry) =>
                        taskDeadline(data.tasks[entry.task_id]),
                      )
                      .filter((value): value is number => value != null),
                  ),
                ).sort((left, right) => left - right)
                const deadlineMarks = deadlineValues.map((value) => (
                  <div
                    key={`deadline-${value}`}
                    className="deadline"
                    style={{ left: `${(value / axisMax) * 100}%` }}
                    title={`截止期：第 ${fmt(value)} 天`}
                  />
                ))
                const blocks = placed.map(({ entry, lane }) => {
                  const left = (entry.start / axisMax) * 100
                  const width = Math.max(
                    ((entry.finish - entry.start) / axisMax) * 100,
                    0.9,
                  )
                  const isCritical = (plan.critical_path || []).includes(
                    entry.task_id,
                  )
                  const deadline = taskDeadline(
                    data.tasks[entry.task_id],
                  )
                  const late =
                    deadline != null && entry.finish > deadline + 1e-6
                  const top = 6 + lane * 34
                  const waitStart = entry.data_ready ?? 0
                  const waitLeft = (waitStart / axisMax) * 100
                  const waitWidth = Math.max(
                    ((entry.start - waitStart) / axisMax) * 100,
                    0,
                  )
                  const waitReason = entry.wait_reason || ''
                  const wait = showWait && waitReason && waitWidth > 0.12
                  const traced = entry.task_id === traceTaskId
                  const label = `${entry.task_id}${
                    late ? ' ⚠' : ''
                  }`
                  return (
                    <div key={entry.task_id}>
                      {wait ? (
                        <div
                          className={`wait${
                            entry.wait_kind === 'resource'
                              ? ' resource'
                              : ''
                          }`}
                          style={{
                            left: `${waitLeft}%`,
                            width: `${waitWidth}%`,
                            top,
                          }}
                          data-id={entry.task_id}
                          title={waitReason}
                          onMouseEnter={(event) =>
                            tooltip.showWait(waitReason, event)
                          }
                          onMouseMove={(event) => tooltip.move(event)}
                          onMouseLeave={hideTip}
                        >
                          {waitLabel(entry.wait_kind)}
                        </div>
                      ) : null}
                      <div
                        ref={traced ? traceBlockRef : undefined}
                        className={[
                          'block',
                          isCritical ? 'cp' : '',
                          late ? 'late' : '',
                          traced ? 'is-traced' : '',
                        ]
                          .filter(Boolean)
                          .join(' ')}
                        style={{
                          left: `${left}%`,
                          width: `${width}%`,
                          top,
                          background: color,
                        }}
                        data-id={entry.task_id}
                        tabIndex={0}
                        aria-label={`${entry.task_id} ${taskName(
                          data,
                          entry.task_id,
                        )}，第 ${fmt(entry.start)} 到 ${fmt(
                          entry.finish,
                        )} 天${late ? '，已逾期' : ''}`}
                        onMouseEnter={(event) =>
                          showTaskTip(entry.task_id, event)
                        }
                        onMouseMove={(event) => tooltip.move(event)}
                        onMouseLeave={hideTip}
                        onFocus={() => showTaskTip(entry.task_id)}
                        onBlur={hideTip}
                      >
                        {label}
                      </div>
                    </div>
                  )
                })
                const taskCount = entries.length
                const peak = taskCount ? laneCount : 0
                const capacity = data.agents[agentId]?.capacity ?? '?'
                return (
                  <div
                    key={agentId}
                    className={`g-row${taskCount ? '' : ' idle'}`}
                    style={{ height: rowHeight }}
                  >
                    <div className="g-agent">
                      <span
                        className="g-dot"
                        style={{ background: color }}
                      />
                      <span className="g-name">
                        {agentName(data, agentId)}
                        <span className="g-sub">
                          并发 {peak}/{capacity} · {taskCount} 个任务
                        </span>
                      </span>
                    </div>
                    <div
                      className="g-lane"
                      style={{ height: rowHeight }}
                    >
                      {deadlineMarks}
                      {guides}
                      {blocks}
                    </div>
                  </div>
                )
              })}
            </div>
          </div>
          <div className="gantt-legend">
            <span className="lg">
              <span
                className="sw"
                style={{ background: '#1565c0' }}
              />
              任务占用
            </span>
            <span className="lg">
              <span
                className="sw"
                style={{
                  background:
                    'repeating-linear-gradient(135deg,#fef3c7,#fef3c7 4px,#fde68a 4px,#fde68a 8px)',
                }}
              />
              等待槽位 / 可用 / 前置
            </span>
            <span className="lg">
              <span
                className="sw"
                style={{
                  background:
                    'repeating-linear-gradient(135deg,#fee2e2,#fee2e2 4px,#fecaca 4px,#fecaca 8px)',
                }}
              />
              等待资源
            </span>
            <span className="lg">
              <span
                className="sw"
                style={{
                  background: '#fff',
                  border: '2px dashed #dc2626',
                }}
              />
              截止期
            </span>
            <span className="lg">
              <span
                className="sw"
                style={{
                  background: '#fff',
                  border: '2px solid #f59e0b',
                }}
              />
              关键链
            </span>
          </div>
        </div>
      </div>
    </section>
  )
}
