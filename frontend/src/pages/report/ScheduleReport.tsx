import { useMemo, useState } from 'react'
import type { OrchestrationReportData } from '../../api/orchestrationReport'
import { ScheduleReportDag } from './ScheduleReportDag'
import { ScheduleReportFloat } from './ScheduleReportFloat'
import { ScheduleReportGantt } from './ScheduleReportGantt'
import { ScheduleReportHelp } from './ScheduleReportHelp'
import { ScheduleReportMetrics } from './ScheduleReportMetrics'
import { ScheduleReportWaves } from './ScheduleReportWaves'
import { useReportTooltip } from './ReportTooltip'
import {
  buildAssignmentMap,
  healthLevel,
  type ReportTabId,
} from './reportModel'

interface Props {
  data: OrchestrationReportData
  traceTaskId: string | null
}

const TABS: Array<{ id: ReportTabId; label: string }> = [
  { id: 'dag', label: '编排流程图' },
  { id: 'gantt', label: '执行甘特图' },
  { id: 'waves', label: '阶段波次' },
  { id: 'float', label: '浮动分析' },
  { id: 'metrics', label: '质量指标' },
]

export function ScheduleReport({ data, traceTaskId }: Props) {
  const plan = data.plan
  const [activeTab, setActiveTab] = useState<ReportTabId>(
    traceTaskId ? 'gantt' : 'dag',
  )
  const [onboardingOpen, setOnboardingOpen] = useState(() => {
    try {
      return window.localStorage.getItem('orch_guide_closed') !== '1'
    } catch {
      return true
    }
  })
  const [helpOpen, setHelpOpen] = useState(false)
  const assignments = useMemo(
    () => buildAssignmentMap(plan),
    [plan],
  )
  const { api: tooltipApi, element: tooltipElement } = useReportTooltip(
    data,
    assignments,
  )

  const metrics = plan.metrics || {}
  const parallelism = metrics.parallelism || {}
  const utilization = metrics.utilization || {}
  const warnings = plan.warnings || []
  const meta = plan.meta || {}
  const agentCount =
    utilization.agents_total || Object.keys(data.agents).length
  const engaged =
    utilization.agents_engaged != null
      ? utilization.agents_engaged
      : agentCount
  const idle =
    utilization.agents_idle != null
      ? utilization.agents_idle
      : Math.max(0, agentCount - engaged)
  const averageConcurrency =
    parallelism.avg_concurrency != null
      ? parallelism.avg_concurrency
      : parallelism.avg_parallelism
  const floatValues = Object.values(plan.float_analysis || {})
  const cpmMakespan =
    plan.stats?.cpm_makespan != null
      ? plan.stats.cpm_makespan
      : Math.max(
          ...floatValues.map((entry) => Number(entry.ef) || 0),
          0,
        )
  const lateTasks = floatValues.filter((entry) => entry.is_late)
  const waitTasks = (plan.assignments || []).filter((assignment) =>
    ['capacity', 'resource', 'availability', 'release'].includes(
      assignment.wait_kind || '',
    ),
  )
  const verdictIssues: string[] = []
  if (warnings.length) {
    verdictIssues.push(`有 ${warnings.length} 条编排告警需要核对`)
  }
  if (lateTasks.length) {
    verdictIssues.push(`${lateTasks.length} 个任务已超过截止期`)
  }
  if (waitTasks.length) {
    verdictIssues.push(
      `${waitTasks.length} 个任务在等并发槽、资源、可用性或到达时间`,
    )
  }
  if (idle > 0) {
    verdictIssues.push(`${idle} 个角色未分到任务，不等于“全员空闲”`)
  }
  const overviewItems = [
    {
      caption: 'HEFT 排期工期',
      big: metrics.makespan,
      unit: '个工作日',
      note:
        cpmMakespan != null
          ? `无资源约束的 CPM 估算为 ${Number(cpmMakespan).toFixed(1)} 天，差异来自效率、交接与资源等待`
          : '已计入效率、交接与资源等待',
    },
    {
      caption: '任务 / 角色',
      big: `${(plan.assignments || []).length} / ${agentCount}`,
      unit: '',
      note: `实际承接任务的角色 ${engaged} 个，闲置 ${idle} 个`,
    },
    {
      caption: '关键链任务',
      big: parallelism.critical_tasks,
      unit: '个',
      note: '按实际排期反推，任一处卡住都会推迟总工期',
    },
    {
      caption: '平均同时进行',
      big: averageConcurrency,
      unit: '个任务',
      note: `时间加权平均；峰值 ${parallelism.peak_concurrency || 0} 个`,
    },
  ]
  const health = healthLevel(metrics.health_score)
  const meanEngaged =
    utilization.mean_engaged != null
      ? utilization.mean_engaged
      : utilization.mean
  const kpiDefs = [
    {
      label: 'HEFT 总工期',
      value: metrics.makespan,
      unit: '工作日',
      hint: '含效率、交接与资源等待',
    },
    {
      label: '关键链任务',
      value: parallelism.critical_tasks,
      unit: '个',
      hint: '实际排期反推，不是 CPM 零浮动数',
    },
    {
      label: '平均同时任务',
      value: averageConcurrency,
      unit: '个',
      hint: '时间加权并发，不是总工作量/工期',
    },
    {
      label: '在岗利用率',
      value: ((Number(meanEngaged) || 0) * 100).toFixed(0),
      unit: '%',
      hint: `仅统计承接任务的 ${engaged}/${agentCount} 个角色`,
    },
    {
      label: '等待 / 逾期',
      value: `${waitTasks.length} / ${lateTasks.length}`,
      unit: '个',
      hint: '等并发槽/资源/可用性/到达 / 超过截止期',
    },
    {
      label: '整体评级',
      value: health[0],
      unit: '',
      hint: `0.35 在岗利用率 + 0.35 在岗均衡 + 0.30 并发利用；综合 ${metrics.health_score}`,
      accent: true,
    },
  ]
  const badgeDefs: Array<[string, unknown]> = [
    ['运行模式', meta.mode],
    ['调度策略', plan.policy],
    ['任务数', (plan.assignments || []).length],
    ['Agent 数', Object.keys(data.agents).length],
    ['LLM 尝试', meta.llm_attempts],
    [
      '耗时',
      meta.duration_ms != null ? `${meta.duration_ms} ms` : null,
    ],
  ]

  const selectTab = (tab: ReportTabId) => {
    setActiveTab(tab)
    tooltipApi.hide()
  }
  const closeOnboarding = () => {
    setOnboardingOpen(false)
    try {
      window.localStorage.setItem('orch_guide_closed', '1')
    } catch {
      // Storage may be unavailable.
    }
  }

  return (
    <>
      <div className="wrap">
        <header className="top">
          <h1>Agent 编排可视化报告</h1>
          <p className="req" id="req">
            {plan.requirement || '（无需求描述）'}
          </p>
        </header>

        {onboardingOpen ? (
          <div className="onboarding" id="onboarding">
            <button
              type="button"
              className="ob-close"
              id="obClose"
              title="关闭引导"
              onClick={closeOnboarding}
            >
              ×
            </button>
            <div className="ob-title">
              👋 第一次使用？先花 30 秒看懂这份项目计划
            </div>
            <div className="ob-steps">
              <div className="ob-step">
                <span className="ob-num">1</span>
                <span>
                  先看下方「项目概览」，快速了解工期、参与人数和整体结论
                </span>
              </div>
              <div className="ob-step">
                <span className="ob-num">2</span>
                <span>「编排流程图」用圆点和上下位置，展示任务的先后顺序</span>
              </div>
              <div className="ob-step">
                <span className="ob-num">3</span>
                <span>切换上方标签，可查看甘特图、阶段、浮动等不同细节</span>
              </div>
              <div className="ob-step">
                <span className="ob-num">4</span>
                <span>
                  遇到不懂的词，点右下角「使用帮助」查看通俗解释
                </span>
              </div>
            </div>
          </div>
        ) : null}

        <div className="overview" id="overview">
          <div className="ov-title">📋 项目概览</div>
          <div className="ov-grid" id="ovGrid">
            {overviewItems.map((item) => (
              <div className="ov-item" key={item.caption}>
                <div className="ov-cap">{item.caption}</div>
                <div className="ov-big">
                  {item.big}
                  <small> {item.unit}</small>
                </div>
                <div className="ov-note">{item.note}</div>
              </div>
            ))}
          </div>
          <div
            className={`ov-verdict ${
              verdictIssues.length ? 'mid' : 'good'
            }`}
            id="ovVerdict"
          >
            <span>
              <b>排期口径：</b>
              HEFT 在真实 Agent 容量、效率、交接与多维资源约束下排出{' '}
              <b>{metrics.makespan}</b> 个工作日；关键链{' '}
              <b>{parallelism.critical_tasks}</b> 个任务，在岗{' '}
              <b>
                {engaged}/{agentCount}
              </b>{' '}
              个角色，平均同时做 <b>{averageConcurrency}</b> 个任务。
              <br />
              {verdictIssues.length
                ? `⚠️ ${verdictIssues.join('；')}。`
                : '✅ 当前没有逾期、等待或未分配告警；仍建议按关键链逐项核对。'}
            </span>
          </div>
        </div>

        <details className="tech">
          <summary>⚙️ 技术参数（运行模式、算法等，普通用户可忽略）</summary>
          <div className="tech-body" id="badges">
            {badgeDefs
              .filter(
                ([, value]) => value !== null && value !== undefined,
              )
              .map(([label, value]) => (
                <span className="badge" key={label}>
                  {label} <b>{String(value)}</b>
                </span>
              ))}
          </div>
        </details>

        <div className="kpis" id="kpis">
          {kpiDefs.map((item) => (
            <div
              className={`kpi${'accent' in item && item.accent ? ' accent' : ''}`}
              key={item.label}
            >
              <div className="k-label">{item.label}</div>
              <div
                className="k-value"
                style={
                  'accent' in item && item.accent
                    ? { color: health[1] }
                    : undefined
                }
              >
                {item.value}
                <span className="k-unit">{item.unit}</span>
              </div>
              <div className="k-hint">{item.hint}</div>
            </div>
          ))}
        </div>

        <div
          className="tabs"
          id="tabs"
          role="tablist"
          aria-label="排期报告视图"
        >
          {TABS.map((tab) => (
            <button
              type="button"
              key={tab.id}
              className={`tab${activeTab === tab.id ? ' active' : ''}`}
              data-tab={tab.id}
              id={`tab-${tab.id}`}
              role="tab"
              aria-selected={activeTab === tab.id}
              aria-controls={`panel-${tab.id}`}
              onClick={() => selectTab(tab.id)}
            >
              {tab.label}
            </button>
          ))}
        </div>

        <ScheduleReportDag
          data={data}
          assignments={assignments}
          tooltip={tooltipApi}
          active={activeTab === 'dag'}
        />
        <ScheduleReportGantt
          data={data}
          assignments={assignments}
          tooltip={tooltipApi}
          active={activeTab === 'gantt'}
          traceTaskId={traceTaskId}
        />
        <ScheduleReportWaves data={data} active={activeTab === 'waves'} />
        <ScheduleReportMetrics
          data={data}
          active={activeTab === 'metrics'}
        />
        <ScheduleReportFloat
          data={data}
          active={activeTab === 'float'}
        />

        {warnings.length ? (
          <div className="warnings" id="warningsWrap">
            <div className="warning-box">
              <h3>⚠ 编排告警</h3>
              <ul id="warningList">
                {warnings.map((warning, index) => (
                  <li key={`${warning}-${index}`}>{warning}</li>
                ))}
              </ul>
            </div>
          </div>
        ) : null}
      </div>

      {tooltipElement}

      <button
        type="button"
        className="help-fab"
        id="helpFab"
        onClick={() => setHelpOpen(true)}
      >
        ❓ 使用帮助
      </button>
      <ScheduleReportHelp
        open={helpOpen}
        onClose={() => setHelpOpen(false)}
      />
    </>
  )
}
