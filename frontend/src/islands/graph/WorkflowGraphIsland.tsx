import { useEffect, useState } from 'react'
import { Alert, Box, Button, CircularProgress, Typography } from '@mui/material'
import {
  getGraphContext,
  type GraphContextPayload,
} from '../../api/graphContext'
import { WorkflowGraphController } from './WorkflowGraphController'
import { WorkflowGraphWorkspace } from './WorkflowGraphWorkspace'

export function WorkflowGraphIsland({
  planId,
  onOpenExecution,
  onLocateSchedule,
  onOpenExecutionForNode,
}: {
  planId: string
  onOpenExecution?: () => void
  onLocateSchedule?: (nodeId: string) => void
  onOpenExecutionForNode?: (nodeId: string) => void
}) {
  const [context, setContext] = useState<GraphContextPayload | null>(null)
  const [controller, setController] =
    useState<WorkflowGraphController | null>(null)
  const [error, setError] = useState('')
  const [reloadKey, setReloadKey] = useState(0)

  useEffect(() => {
    let active = true
    getGraphContext(planId)
      .then((payload) => {
        if (!active) return
        setContext(payload)
        setController(
          new WorkflowGraphController(
            payload.plan,
            payload.agents_catalog,
            { planId, readOnly: payload.read_only },
          ),
        )
      })
      .catch((reason: unknown) => {
        if (!active) return
        setError(
          reason instanceof Error ? reason.message : '工作流程图加载失败',
        )
      })
    return () => {
      active = false
    }
  }, [planId, reloadKey])

  if (error) {
    return (
      <Alert
        severity="error"
        action={
          <Button
            size="small"
            onClick={() => {
              setError('')
              setController(null)
              setContext(null)
              setReloadKey((value) => value + 1)
            }}
          >
            重试
          </Button>
        }
      >
        {error}
      </Alert>
    )
  }

  if (!controller || !context) {
    return (
      <Box sx={{ display: 'grid', placeItems: 'center', py: 6 }}>
        <CircularProgress size={28} />
        <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
          正在加载工作流程图…
        </Typography>
      </Box>
    )
  }

  return (
    <WorkflowGraphWorkspace
      controller={controller}
      onOpenExecution={onOpenExecution}
      onLocateSchedule={onLocateSchedule}
      onOpenExecutionForNode={onOpenExecutionForNode}
    />
  )
}
