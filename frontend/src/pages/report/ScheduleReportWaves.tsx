import type {
  OrchestrationReportData,
  ReportAssignment,
} from '../../api/orchestrationReport'
import {
  agentColor,
  agentName,
  buildAssignmentMap,
  fmt,
  taskName,
} from './reportModel'

interface Props {
  data: OrchestrationReportData
  active: boolean
}

export function ScheduleReportWaves({ data, active }: Props) {
  const assignments: Record<string, ReportAssignment> = buildAssignmentMap(
    data.plan,
  )
  return (
    <section
      className={`panel${active ? ' active' : ''}`}
      id="panel-waves"
      role="tabpanel"
      aria-labelledby="tab-waves"
    >
      <div className="card">
        <div className="view-guide">
          <b>怎么看：</b>
          「波次」是按依赖分出的同层任务组，不是“所有成员一定能同时做”。
          标签显示该层在真实排期里的峰值并发；若显示“同层（实际无重叠）”，
          说明它们虽无依赖，但被 Agent 容量或资源串行化了。
        </div>
        <div className="waves" id="waves">
          {(data.plan.stages || []).map((stage, index) => {
            const nodes = stage.nodes || []
            const tasks = nodes.map((id) => {
              const assignment = assignments[id] || {}
              const agentId = assignment.agent_id || ''
              const wait = assignment.wait_reason ? (
                <div className="t-sub" style={{ color: '#b45309' }}>
                  ⏳ {assignment.wait_reason}
                </div>
              ) : null
              return (
                <div className="w-task" key={id}>
                  <div className="t-name">
                    {id} · {taskName(data, id)}
                  </div>
                  <div className="t-sub">
                    <span
                      className="mini-dot"
                      style={{ background: agentColor(data, agentId) }}
                    />
                    {agentName(data, agentId)} ·{' '}
                    {assignment.start != null
                      ? `第 ${fmt(assignment.start)}–${fmt(
                          assignment.finish,
                        )} 天`
                      : '未排期'}
                  </div>
                  {wait}
                </div>
              )
            })
            const peak = stage.parallel ? stage.peak || 0 : 0
            const label =
              peak > 1 ? `同层并发 ${peak}` : '同层（实际无重叠）'
            return (
              <div className="wave" key={`${stage.name}-${index}`}>
                <div className="w-head">
                  <span className="w-name">{stage.name}</span>
                  <span className={`pill ${peak > 1 ? 'par' : 'seq'}`}>
                    {label}
                  </span>
                </div>
                <div className="w-meta">
                  工作量 {stage.effort} 人天 · 成员 {nodes.length} 个 ·{' '}
                  {stage.start != null
                    ? `第 ${fmt(stage.start)}–${fmt(stage.finish)} 天`
                    : '待排期'}
                  {stage.waiting ? ` · ${stage.waiting} 个等待` : ''}
                </div>
                {tasks}
              </div>
            )
          })}
        </div>
      </div>
    </section>
  )
}
