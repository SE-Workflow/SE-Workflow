import { useEffect, useRef, useState } from 'react'
import {
  Box,
  Button,
  Card,
  Stack,
  Typography,
} from '@mui/material'

interface Props {
  planId: string
}

interface WorkflowNode {
  id?: string
  name?: string
}

type WorkflowNodeMap =
  | Map<string, WorkflowNode>
  | Record<string, WorkflowNode>

interface WorkflowState {
  selectedNodeId?: string | null
  computed?: {
    nodeMap?: WorkflowNodeMap
  }
  plan?: {
    stats?: {
      schedule_makespan?: number | null
    }
    orchestration?: { stale?: boolean } | null | false
    meta?: {
      orchestrator?: {
        name?: string
      }
    }
  }
  dirty?: boolean
}

interface WorkflowWindow extends Window {
  __SE_WORKFLOW__?: {
    state?: WorkflowState
  }
}

interface ScheduleSnapshot {
  hasSchedule: boolean
  orchestratorName: string
  selectedNodeId: string
  selectedNodeName: string
  dirty: boolean
}

const EMPTY_SNAPSHOT: ScheduleSnapshot = {
  hasSchedule: false,
  orchestratorName: '排期',
  selectedNodeId: '',
  selectedNodeName: '',
  dirty: false,
}

function readWorkflowNode(
  nodeMap: WorkflowNodeMap | undefined,
  nodeId: string,
): WorkflowNode | null {
  if (!nodeMap || !nodeId) return null
  if (nodeMap instanceof Map) return nodeMap.get(nodeId) || null
  return nodeMap[nodeId] || null
}

function readScheduleSnapshot(): ScheduleSnapshot {
  const state = (window as WorkflowWindow).__SE_WORKFLOW__?.state
  if (!state) return EMPTY_SNAPSHOT
  const selectedNodeId = state.selectedNodeId || ''
  const selectedNode = readWorkflowNode(
    state.computed?.nodeMap,
    selectedNodeId,
  )
  const plan = state.plan || {}
  const stats = plan.stats || {}
  const orchestration = plan.orchestration
  const hasSchedule =
    stats.schedule_makespan !== null &&
    stats.schedule_makespan !== undefined &&
    Boolean(orchestration) &&
    !(
      typeof orchestration === 'object' &&
      orchestration !== null &&
      orchestration.stale
    )
  return {
    hasSchedule,
    orchestratorName: plan.meta?.orchestrator?.name || '排期',
    selectedNodeId,
    selectedNodeName: selectedNode?.name || '',
    dirty: Boolean(state.dirty),
  }
}

function buildScheduleReportUrl(
  planId: string,
  selectedNodeId: string,
  stamp?: number,
) {
  const path = `/result/${encodeURIComponent(planId)}/orchestration-report`
  const params = new URLSearchParams()
  if (selectedNodeId) params.set('task', selectedNodeId)
  if (stamp) params.set('_ts', String(stamp))
  const query = params.toString()
  return query ? `${path}?${query}` : path
}

export function AgentScheduleIsland({
  planId,
  onShowTask,
}: Props & { onShowTask?: (nodeId: string) => void }) {
  const [snapshot, setSnapshot] = useState<ScheduleSnapshot>(EMPTY_SNAPSHOT)
  const [active, setActive] = useState(false)
  const [frameSrc, setFrameSrc] = useState('')
  const rootRef = useRef<HTMLElement | null>(null)
  const contextRef = useRef<HTMLElement | null>(null)

  useEffect(() => {
    const pane = rootRef.current?.closest<HTMLElement>('#pane-schedule')

    function sync() {
      const visible = pane ? !pane.hidden : true
      setActive(visible)
      if (!visible) return
      const next = readScheduleSnapshot()
      setSnapshot(next)
      setFrameSrc(
        buildScheduleReportUrl(planId, next.selectedNodeId, Date.now()),
      )
    }

    // oxlint-disable-next-line react/set-state-in-effect
    sync()
    if (!pane) return undefined
    const observer = new MutationObserver(sync)
    observer.observe(pane, { attributes: true, attributeFilter: ['hidden'] })
    return () => observer.disconnect()
  }, [planId])

  useEffect(() => {
    function onPlanSaved(event: Event) {
      const detail = (event as CustomEvent<{ planId?: string }>).detail
      if (detail?.planId && detail.planId !== planId) return
      const pane = rootRef.current?.closest<HTMLElement>('#pane-schedule')
      if (pane?.hidden) return
      const next = readScheduleSnapshot()
      setSnapshot(next)
      setFrameSrc(
        buildScheduleReportUrl(planId, next.selectedNodeId, Date.now()),
      )
    }
    window.addEventListener('se:result-plan-saved', onPlanSaved)
    return () => window.removeEventListener('se:result-plan-saved', onPlanSaved)
  }, [planId])

  useEffect(() => {
    if (!active || !snapshot.selectedNodeId) return
    const context = contextRef.current
    if (context && document.activeElement !== context) {
      context.focus({ preventScroll: true })
    }
  }, [active, snapshot.selectedNodeId])

  const openHref = buildScheduleReportUrl(planId, snapshot.selectedNodeId)

  return (
    <Card
      component="section"
      id="agent-schedule"
      ref={rootRef}
      aria-labelledby="agent-schedule-title"
      sx={{
        overflow: 'hidden',
        boxShadow: '0 10px 30px rgba(15, 23, 42, .08)',
      }}
    >
      <Box
        sx={{
          p: { xs: 2.5, md: 3 },
          borderBottom: 1,
          borderColor: 'divider',
          background:
            'linear-gradient(160deg, #ffffff 0%, #f7fbff 100%)',
        }}
      >
        <Stack
          direction={{ xs: 'column', md: 'row' }}
          spacing={2}
          sx={{ justifyContent: 'space-between', alignItems: 'flex-start' }}
        >
          <Box>
            <Typography
              variant="overline"
              color="primary"
              sx={{ fontWeight: 700, letterSpacing: 1.2 }}
            >
              {snapshot.hasSchedule
                ? 'SCHEDULE SNAPSHOT'
                : 'CPM ESTIMATE · 尚无编排快照'}
            </Typography>
            <Typography
              variant="h5"
              component="h2"
              id="agent-schedule-title"
              sx={{ fontWeight: 650 }}
            >
              Agent 排期甘特
            </Typography>
            <Typography
              variant="body2"
              color="text.secondary"
              sx={{ mt: 0.75, maxWidth: 820, lineHeight: 1.75 }}
            >
              {snapshot.hasSchedule
                ? '数据来自任务编排快照：同一份 plan、同一组工期，不再由前端重算 CPM。含并发子车道、等待段、截止期与关键链。'
                : '当前方案没有可用的编排快照，先显示 CPM 估算；保存或重新生成后会按最新依赖重排期。'}
            </Typography>
          </Box>
          <Button
            id="schedule-open"
            component="a"
            href={openHref}
            target="_blank"
            rel="noopener"
            variant="outlined"
          >
            新窗口打开 ↗
          </Button>
        </Stack>
      </Box>

      <Box
        id="schedule-task-context"
        ref={contextRef}
        tabIndex={-1}
        aria-hidden={!snapshot.selectedNodeId}
        sx={{
          display: snapshot.selectedNodeId ? 'flex' : 'none',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: 2,
          px: { xs: 2.5, md: 3 },
          py: 1.5,
          bgcolor: '#eff6ff',
          borderBottom: 1,
          borderColor: 'divider',
          outline: 'none',
        }}
      >
        <Box>
          <Typography variant="body2" sx={{ fontWeight: 700 }}>
            {snapshot.selectedNodeId} · {snapshot.selectedNodeName}
          </Typography>
          {snapshot.dirty && (
            <Typography
              variant="caption"
              color="text.secondary"
              sx={{ display: 'block', mt: 0.5 }}
            >
              排期以最近保存的计划为准。
            </Typography>
          )}
        </Box>
        <Button
          size="small"
          variant="outlined"
          data-trace-view="graph"
          onClick={() => {
            if (snapshot.selectedNodeId) onShowTask?.(snapshot.selectedNodeId)
          }}
        >
          返回任务详情
        </Button>
      </Box>

      {active && frameSrc ? (
        <Box
          component="iframe"
          id="schedule-report-frame"
          title="Agent 编排排期甘特图"
          src={frameSrc}
          sx={{
            display: 'block',
            width: '100%',
            height: 'min(78vh, 980px)',
            minHeight: 620,
            border: 0,
            bgcolor: '#f1f5f9',
          }}
        />
      ) : (
        <Box sx={{ py: 8, textAlign: 'center' }}>
          <Typography color="text.secondary">
            {active ? '正在准备排期视图…' : '正在载入排期…'}
          </Typography>
        </Box>
      )}
    </Card>
  )
}
