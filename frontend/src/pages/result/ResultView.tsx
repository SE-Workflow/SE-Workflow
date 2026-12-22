import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useState,
  type ReactNode,
} from 'react'
import { useLocation } from 'react-router-dom'
import {
  Alert,
  Box,
  Button,
  Snackbar,
  Stack,
  Typography,
} from '@mui/material'
import type { GraphContextPayload } from '../../api/graphContext'
import { computePlan } from '../../islands/graph/graphCompute'
import { WorkflowGraphController } from '../../islands/graph/WorkflowGraphController'
import { WorkflowGraphWorkspace } from '../../islands/graph/WorkflowGraphWorkspace'
import { useWorkflowGraphController } from '../../islands/graph/useWorkflowGraphController'
import { TaskDecompositionIsland } from '../../islands/TaskDecompositionIsland'
import { OrchestrationDocumentIsland } from '../../islands/OrchestrationDocumentIsland'
import { AgentScheduleIsland } from '../../islands/AgentScheduleIsland'
import { ExecutionIsland } from '../../islands/ExecutionIsland'
import { ResultHeaderActions } from './ResultHeaderActions'
import { ResultJsonDialog } from './ResultJsonDialog'
import { downloadPlanJson } from './resultDownload'
import { ResultSummary } from './ResultSummary'
import { ResultExecutionController } from './ResultExecutionController'

type ResultViewName =
  | 'decompose'
  | 'graph'
  | 'document'
  | 'schedule'
  | 'execution'

const VIEWS: Array<{
  id: ResultViewName
  label: string
  icon: string
}> = [
  { id: 'decompose', label: '任务分解', icon: '▦' },
  { id: 'graph', label: '工作流程图', icon: '⇄' },
  { id: 'document', label: '编排文档', icon: '▤' },
  { id: 'schedule', label: 'Agent 排期', icon: '▥' },
  { id: 'execution', label: '执行任务', icon: '▶' },
]

const VIEW_NAMES = new Set(VIEWS.map((view) => view.id))

function isResultViewName(value: string): value is ResultViewName {
  return VIEW_NAMES.has(value as ResultViewName)
}

function initialView(hash: string): ResultViewName {
  const name = hash.replace(/^#/, '')
  return isResultViewName(name) ? name : 'graph'
}

type NoticeKind = 'success' | 'error'

function PageNotice({
  notice,
  onClose,
}: {
  notice: { id: number; message: string; kind: NoticeKind } | null
  onClose: () => void
}) {
  return (
    <Snackbar
      open={Boolean(notice)}
      autoHideDuration={3600}
      onClose={onClose}
      anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }}
    >
      <Alert
        onClose={onClose}
        severity={notice?.kind === 'error' ? 'error' : 'success'}
        variant="filled"
      >
        {notice?.message}
      </Alert>
    </Snackbar>
  )
}

function ResultPane({
  id,
  active,
  children,
}: {
  id: ResultViewName
  active: boolean
  children: ReactNode
}) {
  return (
    <Box
      id={`pane-${id}`}
      role="tabpanel"
      aria-labelledby={`tab-${id}`}
      hidden={!active}
    >
      {children}
    </Box>
  )
}

export function ResultView({
  planId,
  context,
}: {
  planId: string
  context: GraphContextPayload
}) {
  const location = useLocation()
  const [controller] = useState(
    () =>
      new WorkflowGraphController(context.plan, context.agents_catalog, {
        planId,
        readOnly: context.read_only,
      }),
  )
  useWorkflowGraphController(controller)
  const [activeView, setActiveView] = useState<ResultViewName>(() =>
    initialView(location.hash),
  )
  const [jsonOpen, setJsonOpen] = useState(false)
  const [notice, setNotice] = useState<{
    id: number
    message: string
    kind: NoticeKind
  } | null>(null)
  const notify = useCallback(
    (message: string, kind: NoticeKind = 'success') => {
      setNotice({
        id: Date.now(),
        message,
        kind,
      })
    },
    [],
  )
  const [executionController] = useState(
    () =>
      new ResultExecutionController({
        planId,
        readOnly: context.read_only,
        savePlan: async () => {
          if (!controller.dirty) return true
          return controller.save()
        },
        onNotice: notify,
        onExecutionChange: (execution) =>
          controller.setExecution(execution),
      }),
  )

  useEffect(() => {
    const onPlanSaved = (event: Event) => {
      const detail = (
        event as CustomEvent<{ planId?: string }>
      ).detail
      if (detail?.planId && detail.planId !== planId) return
      executionController.resetLocal()
    }
    window.addEventListener('se:result-plan-saved', onPlanSaved)
    return () =>
      window.removeEventListener('se:result-plan-saved', onPlanSaved)
  }, [executionController, planId])

  useEffect(() => {
    void executionController.restore()
    return () => executionController.dispose()
  }, [executionController])

  useEffect(() => {
    const onBeforeUnload = (event: BeforeUnloadEvent) => {
      if (!controller.dirty) return
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', onBeforeUnload)
    return () =>
      window.removeEventListener('beforeunload', onBeforeUnload)
  }, [controller])

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (
        !(event.ctrlKey || event.metaKey) ||
        event.key.toLowerCase() !== 's'
      ) {
        return
      }
      if (activeView === 'document') return
      event.preventDefault()
      void controller.save()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [activeView, controller])

  const plan = controller.plan
  const stats = controller.computed.stats
  const hasSchedule = Boolean(
    stats.schedule_makespan != null &&
      plan.orchestration &&
      !plan.orchestration.stale,
  )
  const requirement = plan.requirement || {}
  const meta = plan.meta || {}

  useEffect(() => {
    const raw = String(requirement.raw || '工作流程图')
    document.title = `工作流程图 · ${raw.slice(0, 32)}`
  }, [requirement.raw])

  useLayoutEffect(() => {
    const rawWindow = window as Window & {
      __SE_WORKFLOW__?: Record<string, unknown>
    }
    const bridge: Record<string, unknown> = {
      state: {
        get planId() {
          return planId
        },
        get execution() {
          return executionController.execution
        },
        get selectedNodeId() {
          return controller.selectedNodeId
        },
        get selectedEdgeId() {
          return controller.selectedEdgeId
        },
        get computed() {
          return controller.computed
        },
        get plan() {
          return controller.plan
        },
        get dirty() {
          return controller.dirty
        },
        get activeView() {
          return activeView
        },
        get linkMode() {
          return controller.linkMode
        },
      },
      get computed() {
        return controller.computed
      },
      selectNode: (nodeId: string) => controller.selectNode(nodeId),
      selectEdge: (edgeId: string) => controller.selectEdge(edgeId),
      clearSelection: () => controller.clearSelection(),
      renderGraph: () => controller.refresh(),
      computePlan,
      addEdge: (from: string, to: string) => controller.addEdge(from, to),
      removeEdge: (from: string, to: string, message?: string) =>
        controller.removeEdge(from, to, message),
      addNode: () => controller.addNode(),
      savePlan: () => controller.save(),
      startExecution: (injectConflict?: boolean) =>
        executionController.start(injectConflict),
      executionStep: () => executionController.executionStep(),
      stopExecution: () => executionController.stop(),
      decideHuman: (option: string, note?: string) =>
        executionController.decideHuman(option, note),
      resumeExecution: (runId?: string) => executionController.resume(runId),
      loadDocument: () => undefined,
      showToast: (message: string, kind?: string) =>
        notify(message, kind === 'error' ? 'error' : 'success'),
      switchView: (view: string) => {
        if (isResultViewName(view)) setActiveView(view)
      },
    }
    rawWindow.__SE_WORKFLOW__ = bridge
    return () => {
      if (rawWindow.__SE_WORKFLOW__ === bridge) {
        delete rawWindow.__SE_WORKFLOW__
      }
    }
  }, [activeView, controller, executionController, notify, planId])

  const showGraphTask = (nodeId: string) => {
    if (!controller.requestFocus(nodeId)) {
      notify('该任务已不在当前工作流程图中。', 'error')
      return
    }
    setActiveView('graph')
  }

  const showSchedule = (nodeId: string) => {
    if (!controller.computed.nodeMap.has(nodeId)) {
      notify('该任务已不在当前工作流程图中。', 'error')
      return
    }
    controller.selectNode(nodeId)
    setActiveView('schedule')
  }

  const showExecution = (nodeId: string) => {
    if (!controller.computed.nodeMap.has(nodeId)) {
      notify('该任务已不在当前工作流程图中。', 'error')
      return
    }
    controller.selectNode(nodeId)
    setActiveView('execution')
  }

  const exportJson = () => {
    downloadPlanJson(controller.plan, planId)
    notify('已导出方案 JSON', 'success')
  }

  const scheduleTabCount = hasSchedule
    ? meta.orchestrator?.name || '排期'
    : 'CPM'
  const tabCounts: Record<ResultViewName, string | number | null> = {
    decompose: stats.nodes,
    graph: stats.edges,
    document: 'DOC',
    schedule: scheduleTabCount,
    execution: null,
  }
  const graphNotice =
    controller.notice
      ? {
          id: controller.notice.id,
          message: controller.notice.message,
          kind: controller.notice.kind,
        }
      : null
  const shownNotice = notice ?? graphNotice
  const closeNotice = () => {
    if (notice) {
      setNotice(null)
      return
    }
    if (graphNotice) controller.clearNotice()
  }

  return (
    <>
      <ResultHeaderActions
        controller={controller}
        onOpenJson={() => setJsonOpen(true)}
        onExport={exportJson}
        onSave={() => void controller.save()}
      />
      <ResultSummary
        controller={controller}
        planId={planId}
        context={context}
      />
      <Stack
        role="tablist"
        aria-label="结果视图切换"
        direction="row"
        spacing={1}
        useFlexGap
        sx={{ mb: 2, flexWrap: 'wrap' }}
      >
        {VIEWS.map((view) => {
          const active = activeView === view.id
          const count = tabCounts[view.id]
          return (
            <Button
              key={view.id}
              id={`tab-${view.id}`}
              role="tab"
              type="button"
              aria-selected={active}
              aria-controls={`pane-${view.id}`}
              data-view={view.id}
              size="small"
              variant={active ? 'contained' : 'outlined'}
              onClick={() => setActiveView(view.id)}
              sx={{ minWidth: 0 }}
            >
              <Box
                component="span"
                sx={{ display: 'inline-flex', alignItems: 'center', gap: 0.75 }}
              >
                <span>{view.icon}</span>
                <span>{view.label}</span>
                {count !== null ? (
                  <Box
                    component="span"
                    sx={{
                      px: 0.6,
                      py: 0.1,
                      borderRadius: 1,
                      fontSize: 10,
                      bgcolor: active
                        ? 'rgba(255,255,255,.18)'
                        : 'rgba(21,101,192,.08)',
                      color: active ? '#fff' : 'primary.main',
                    }}
                  >
                    {count}
                  </Box>
                ) : null}
              </Box>
            </Button>
          )
        })}
      </Stack>

      <ResultPane id="graph" active={activeView === 'graph'}>
        <WorkflowGraphWorkspace
          controller={controller}
          active={activeView === 'graph'}
          showNotice={false}
          onOpenExecution={() => setActiveView('execution')}
          onLocateSchedule={showSchedule}
          onOpenExecutionForNode={showExecution}
        />
      </ResultPane>
      <ResultPane id="decompose" active={activeView === 'decompose'}>
        <TaskDecompositionIsland planId={planId} onShowTask={showGraphTask} />
      </ResultPane>
      <ResultPane id="document" active={activeView === 'document'}>
        <OrchestrationDocumentIsland planId={planId} />
      </ResultPane>
      <ResultPane id="schedule" active={activeView === 'schedule'}>
        <AgentScheduleIsland planId={planId} onShowTask={showGraphTask} />
      </ResultPane>
      <ResultPane id="execution" active={activeView === 'execution'}>
        <ExecutionIsland planId={planId} onShowTask={showGraphTask} />
      </ResultPane>

      <Typography
        component="footer"
        variant="caption"
        color="text.secondary"
        sx={{ display: 'block', mt: 3, pb: 1 }}
      >
        {stats.nodes} 个任务 · {stats.edges} 条依赖 · {stats.agents} 个 Agent
      </Typography>

      <ResultJsonDialog
        open={jsonOpen}
        plan={controller.plan}
        planId={planId}
        onClose={() => setJsonOpen(false)}
        onNotice={notify}
      />
      <PageNotice notice={shownNotice} onClose={closeNotice} />
    </>
  )
}
