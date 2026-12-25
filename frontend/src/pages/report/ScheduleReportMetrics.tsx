import type { OrchestrationReportData } from '../../api/orchestrationReport'
import { agentColor, agentName, fmt } from './reportModel'

interface Props {
  data: OrchestrationReportData
  active: boolean
}

export function ScheduleReportMetrics({ data, active }: Props) {
  const plan = data.plan
  const metrics = plan.metrics || {}
  const parallelism = metrics.parallelism || {}
  const utilization = metrics.utilization || {}
  const loadBalance = metrics.load_balance || {}
  const floatEntries = Object.values(plan.float_analysis || {})
  const ovCpm =
    plan.stats?.cpm_makespan != null
      ? plan.stats.cpm_makespan
      : Math.max(
          ...floatEntries.map((entry) => Number(entry.ef) || 0),
          0,
        )
  const leftRows: Array<[string, string]> = [
    ['HEFT 总工期', `${metrics.makespan} 工作日`],
    [
      'CPM 估算（无资源）',
      `${ovCpm != null ? fmt(ovCpm) : '—'} 工作日`,
    ],
    [
      '关键链任务',
      `${parallelism.critical_tasks || 0} 个（约束链接 ${
        parallelism.critical_links || 0
      } 条）`,
    ],
    ['总工作量', `${metrics.total_effort} 人天`],
    [
      '平均同时任务',
      `${
        parallelism.avg_concurrency != null
          ? parallelism.avg_concurrency
          : parallelism.avg_parallelism
      } 个`,
    ],
    [
      '并发时间占比',
      `${((parallelism.parallel_time_ratio || 0) * 100).toFixed(0)}%`,
    ],
    [
      '在岗 / 总角色',
      `${utilization.agents_engaged || 0} / ${
        utilization.agents_total || 0
      }`,
    ],
  ]
  const stats = metrics.agent_stats || {}
  return (
    <section
      className={`panel${active ? ' active' : ''}`}
      id="panel-metrics"
      role="tabpanel"
      aria-labelledby="tab-metrics"
    >
      <div className="view-guide">
        <b>怎么看：</b>这里是对这份计划的「量化体检」。利用率越高说明角色越忙、
        人力越不浪费；负载均衡看各角色分到的活儿是否平均。
      </div>
      <div className="metric-grid">
        <div className="card metric-box">
          <h3>工期与并行度</h3>
          <div id="mLeft">
            {leftRows.map(([label, value]) => (
              <div className="m-row" key={label}>
                <span className="m-k">{label}</span>
                <span className="m-v">{value}</span>
              </div>
            ))}
          </div>
        </div>
        <div className="card metric-box">
          <h3>角色利用率与负载</h3>
          <div id="mRight">
            <p className="m-note">
              「忙碌占比」＝有任务在跑的时间 / 总工期；「容量利用」＝已分配任务时长
              /（总工期 × 并发容量）。CV
              只在承接了任务的角色之间比较，闲置角色单列，避免把“没人可分”误判成“分配不均”。
            </p>
            <div className="m-row">
              <span className="m-k">在岗角色 CV</span>
              <span className="m-v">{loadBalance.cv}</span>
            </div>
            <div className="m-row">
              <span className="m-k">全员 CV（含闲置，审计用）</span>
              <span className="m-v">{loadBalance.cv_all}</span>
            </div>
            <div className="m-row">
              <span className="m-k">基尼系数</span>
              <span className="m-v">{loadBalance.gini}</span>
            </div>
            <div style={{ marginTop: 10 }}>
              <table className="util">
                <tbody>
                  <tr>
                    <th>角色</th>
                    <th>任务</th>
                    <th>忙碌占比</th>
                    <th>容量利用</th>
                  </tr>
                  {Object.keys(stats).map((agentId) => {
                    const item = stats[agentId] || {}
                    const busy = item.utilization || 0
                    const capacity = item.slot_utilization || 0
                    const idle = !item.tasks
                    return (
                      <tr
                        key={agentId}
                        style={idle ? { color: '#94a3b8' } : undefined}
                      >
                        <td>
                          {agentName(data, agentId)}
                          {idle ? '（闲置）' : ''}
                        </td>
                        <td>{item.tasks || 0}</td>
                        <td>
                          <span className="bar-track">
                            <span
                              className="bar-fill"
                              style={{
                                width: `${Math.min(
                                  busy * 100,
                                  100,
                                )}%`,
                                background: agentColor(data, agentId),
                              }}
                            />
                          </span>
                          {(busy * 100).toFixed(0)}%
                        </td>
                        <td>
                          <span className="bar-track">
                            <span
                              className="bar-fill"
                              style={{
                                width: `${Math.min(
                                  capacity * 100,
                                  100,
                                )}%`,
                                background: '#94a3b8',
                              }}
                            />
                          </span>
                          {(capacity * 100).toFixed(0)}%
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </div>
    </section>
  )
}
