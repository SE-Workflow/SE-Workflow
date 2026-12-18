import { useEffect, useRef } from 'react'
import {
  Alert,
  Box,
  Button,
  Snackbar,
  Stack,
  Typography,
} from '@mui/material'
import type { ReactFlowInstance } from '@xyflow/react'
import { GraphToolbar } from './GraphToolbar'
import { GraphInspector } from './GraphInspector'
import { GraphLegend, GraphSidePanels } from './GraphSidePanels'
import { WorkflowGraphCanvas } from './WorkflowGraphCanvas'
import type { WorkflowGraphController } from './WorkflowGraphController'
import { useWorkflowGraphController } from './useWorkflowGraphController'

export function WorkflowGraphWorkspace({
  controller,
  onOpenExecution,
  onLocateSchedule,
  onOpenExecutionForNode,
}: {
  controller: WorkflowGraphController
  onOpenExecution?: () => void
  onLocateSchedule?: (nodeId: string) => void
  onOpenExecutionForNode?: (nodeId: string) => void
}) {
  useWorkflowGraphController(controller)
  const flowRef = useRef<ReactFlowInstance | null>(null)
  const lastLayout = useRef(controller.layout)

  const fitSoon = (options: Record<string, any> = {}, delay = 80) => {
    window.setTimeout(() => {
      const instance = flowRef.current
      if (!instance) return
      void instance.fitView({
        padding: 0.18,
        duration: 200,
        ...options,
      })
    }, delay)
  }

  const focusNodes = (ids: string[]) => {
    if (!ids.length) return
    fitSoon(
      {
        nodes: ids.map((id) => ({ id })),
        padding: 0.3,
        maxZoom: 1.15,
      },
      80,
    )
  }

  const focusNode = (id: string) => {
    fitSoon(
      {
        nodes: [{ id }],
        padding: 0.45,
        maxZoom: 1.15,
      },
      100,
    )
  }

  const addNode = () => {
    const id = controller.addNode()
    if (id) focusNode(id)
  }

  const relayout = () => {
    if (!controller.relayout()) return
    fitSoon()
  }

  const reset = () => {
    if (
      window.confirm('确定放弃当前编辑，恢复为上次生成 / 保存的方案吗？')
    ) {
      if (controller.reset()) fitSoon()
    }
  }

  useEffect(() => {
    if (lastLayout.current !== controller.layout) {
      lastLayout.current = controller.layout
      fitSoon()
    }
  }, [controller.layout, controller.version])

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && controller.linkMode) {
        controller.setLinkMode(false)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [controller])

  const visibleCount = controller.computed.nodes.filter(
    (node: any) => controller.visibleMap.get(node.id) !== false,
  ).length

  return (
    <Box>
      <Stack spacing={1.5}>
        <GraphToolbar
          controller={controller}
          onAddNode={addNode}
          onRelayout={relayout}
          onReset={reset}
          onFit={() => fitSoon({}, 0)}
          onZoomIn={() => void flowRef.current?.zoomIn({ duration: 120 })}
          onZoomOut={() => void flowRef.current?.zoomOut({ duration: 120 })}
          onOpenExecution={onOpenExecution}
        />
        {controller.linkMode ? (
          <Alert severity="info" onClose={() => controller.setLinkMode(false)}>
            {controller.linkSource ? (
              <>
                已选择起点 <b>{controller.linkSource}</b>，请点击终点任务；按 Esc
                退出。
              </>
            ) : (
              <>连线模式：先点击起点任务，再点击终点任务；按 Esc 退出。</>
            )}
          </Alert>
        ) : null}
        {visibleCount === 0 ? (
          <Alert
            severity="info"
            action={
              <Button size="small" onClick={() => controller.clearFilters()}>
                清除筛选
              </Button>
            }
          >
            当前筛选条件下没有任务。
          </Alert>
        ) : null}
        <Box
          sx={{
            display: 'grid',
            gridTemplateColumns: {
              xs: 'minmax(0, 1fr)',
              md: 'minmax(0, 1fr) 380px',
            },
            gap: 2,
            alignItems: 'start',
          }}
        >
          <Box>
            <WorkflowGraphCanvas
              controller={controller}
              onInit={(instance) => {
                flowRef.current = instance
              }}
            />
            <Typography
              variant="caption"
              color="text.secondary"
              sx={{ mt: 0.75, px: 0.5, display: 'block' }}
            >
              点击方框编辑 · 拖拽方框自由移动 · 点「重排」恢复自动布局 · 滚轮缩放
            </Typography>
            <Box sx={{ mt: 1 }}>
              <GraphLegend controller={controller} />
            </Box>
          </Box>
          <Stack spacing={1.5}>
            <GraphInspector
              controller={controller}
              onAddNode={addNode}
              onFit={() => fitSoon({}, 0)}
              onLocateSchedule={onLocateSchedule}
              onOpenExecution={onOpenExecutionForNode}
            />
            <GraphSidePanels
              controller={controller}
              onFocusNodes={focusNodes}
            />
          </Stack>
        </Box>
      </Stack>
      <Snackbar
        open={Boolean(controller.notice)}
        autoHideDuration={3600}
        onClose={() => controller.clearNotice()}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }}
      >
        <Alert
          onClose={() => controller.clearNotice()}
          severity={controller.notice?.kind === 'error' ? 'error' : 'success'}
          variant="filled"
        >
          {controller.notice?.message}
        </Alert>
      </Snackbar>
    </Box>
  )
}
