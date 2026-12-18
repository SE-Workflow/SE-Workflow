import { StrictMode } from 'react'
import { CssBaseline, ThemeProvider } from '@mui/material'
import { createRoot } from 'react-dom/client'
import { RouterProvider } from 'react-router-dom'
import './index.css'
import { theme } from './theme.ts'

const taskDocumentRoot = document.getElementById('task-decomposition-island')
const orchestrationDocumentRoot = document.getElementById(
  'orchestration-document-island',
)
const scheduleRoot = document.getElementById('schedule-island')
const executionRoot = document.getElementById('execution-island')
const workflowGraphRoot = document.getElementById('graph-island')

if (
  taskDocumentRoot ||
  orchestrationDocumentRoot ||
  scheduleRoot ||
  executionRoot ||
  workflowGraphRoot
) {
  if (taskDocumentRoot) {
    const root = taskDocumentRoot
    void import('./islands/taskDecompositionMount').then(
      ({ mountTaskDecompositionIsland }) => {
        mountTaskDecompositionIsland(root)
      },
    )
  }
  if (orchestrationDocumentRoot) {
    const root = orchestrationDocumentRoot
    void import('./islands/orchestrationDocumentMount').then(
      ({ mountOrchestrationDocumentIsland }) => {
        mountOrchestrationDocumentIsland(root)
      },
    )
  }
  if (scheduleRoot) {
    const root = scheduleRoot
    void import('./islands/agentScheduleMount').then(
      ({ mountAgentScheduleIsland }) => {
        mountAgentScheduleIsland(root)
      },
    )
  }
  if (executionRoot) {
    const root = executionRoot
    void import('./islands/executionMount').then(
      ({ mountExecutionIsland }) => {
        mountExecutionIsland(root)
      },
    )
  }
  if (workflowGraphRoot) {
    const root = workflowGraphRoot
    void import('./islands/graph/graphMount').then(
      ({ mountWorkflowGraphIsland }) => {
        mountWorkflowGraphIsland(root)
      },
    )
  }
} else {
  const root = createRoot(document.getElementById('root')!)
  void import('./app/router.tsx').then(({ router }) => {
    root.render(
      <StrictMode>
        <ThemeProvider theme={theme}>
          <CssBaseline />
          <RouterProvider router={router} />
        </ThemeProvider>
      </StrictMode>,
    )
  })
}
