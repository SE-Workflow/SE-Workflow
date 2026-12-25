import type { OrchestrationReportData } from '../../api/orchestrationReport'
import { fmt, taskName } from './reportModel'

interface Props {
  data: OrchestrationReportData
  active: boolean
}

function statusTag(float: {
  is_late?: boolean
  wait_kind?: string
}): { label: string; className: string } {
  if (float.is_late) return { label: '已逾期', className: 'error' }
  if (float.wait_kind === 'resource') {
    return { label: '等资源', className: 'warning' }
  }
  if (float.wait_kind === 'capacity') {
    return { label: '等槽位', className: 'warning' }
  }
  if (float.wait_kind === 'availability') {
    return { label: '等可用', className: 'warning' }
  }
  if (float.wait_kind === 'release') {
    return { label: '等到达', className: 'warning' }
  }
  if (float.wait_kind === 'dependency') {
    return { label: '等前置', className: 'warning' }
  }
  return { label: '按计划', className: 'ok' }
}

export function ScheduleReportFloat({ data, active }: Props) {
  const plan = data.plan
  const floatAnalysis = plan.float_analysis || {}
  const ids = Object.keys(floatAnalysis)
  const criticalCount = ids.filter(
    (id) => floatAnalysis[id].is_critical,
  ).length
  const chainCount = ids.filter(
    (id) => floatAnalysis[id].schedule_critical,
  ).length
  const lateCount = ids.filter((id) => floatAnalysis[id].is_late).length
  const cpmDuration = Math.max(
    ...ids.map((id) => Number(floatAnalysis[id].ef) || 0),
    0,
  )
  const heftDuration = plan.metrics?.makespan || 0
  const summary =
    `CPM 理想工期 ${fmt(cpmDuration)} 天，HEFT 实际排期 ${fmt(
      heftDuration,
    )} 天；` +
    `CPM 零缓冲 ${criticalCount} 个，实际关键链 ${chainCount} 个，已逾期 ${lateCount} 个。` +
    'TF/FF 是不含资源与交接的 CPM 值，只能作为理想基准；真正能不能拖，要看「实际自由缓冲」和「截止余量」。'

  return (
    <section
      className={`panel${active ? ' active' : ''}`}
      id="panel-float"
      role="tabpanel"
      aria-labelledby="tab-float"
    >
      <div className="card">
        <h3 className="sec-title">
          任务缓冲分析：哪些任务能拖、哪些不能拖
        </h3>
        <div className="view-guide">
          <b>怎么看：</b>前 5 列是
          <b>不含资源/交接的 CPM 理想值</b>，只用来判断结构上的零缓冲；第 6
          列起才是 HEFT 真实排期。<b>TF＝0 不等于实际关键</b>
          ——资源等待会让一个 TF 很大的任务实际逾期。请重点看「实际自由缓冲」和「截止余量」，
          负值表示已经拖不动或已逾期。
        </div>
        <p className="sec-sub" id="floatSummary">
          {summary}
        </p>
        <div className="table-scroll">
          <table className="data-table" id="floatTable">
            <thead>
              <tr>
                <th>任务</th>
                <th>名称</th>
                <th>CPM ES</th>
                <th>CPM EF</th>
                <th>TF</th>
                <th>实际开始</th>
                <th>实际完成</th>
                <th>实际偏差</th>
                <th>实际自由缓冲</th>
                <th>截止余量</th>
                <th>CPM 关键</th>
                <th>关键链</th>
                <th>状态</th>
              </tr>
            </thead>
            <tbody>
              {ids.map((id) => {
                const float = floatAnalysis[id]
                const tag = statusTag(float)
                const slack =
                  float.deadline_slack == null
                    ? '—'
                    : fmt(float.deadline_slack)
                return (
                  <tr
                    key={id}
                    className={float.schedule_critical ? 'crit-row' : undefined}
                  >
                    <td>{id}</td>
                    <td>{taskName(data, id)}</td>
                    <td>{fmt(float.es)}</td>
                    <td>{fmt(float.ef)}</td>
                    <td>{fmt(float.tf)}</td>
                    <td>
                      {float.actual_start != null
                        ? fmt(float.actual_start)
                        : '—'}
                    </td>
                    <td>
                      {float.actual_finish != null
                        ? fmt(float.actual_finish)
                        : '—'}
                    </td>
                    <td>
                      {float.start_delta != null
                        ? fmt(float.start_delta)
                        : '—'}
                    </td>
                    <td>
                      {float.schedule_free_float != null
                        ? fmt(float.schedule_free_float)
                        : '—'}
                    </td>
                    <td>{slack}</td>
                    <td>
                      {float.is_critical ? (
                        <span className="tag warning">CPM 关键</span>
                      ) : (
                        '—'
                      )}
                    </td>
                    <td>
                      {float.schedule_critical ? (
                        <span className="tag error">关键链</span>
                      ) : (
                        '—'
                      )}
                    </td>
                    <td>
                      <span className={`tag ${tag.className}`}>
                        {tag.label}
                      </span>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  )
}
