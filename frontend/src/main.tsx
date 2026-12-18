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

if (taskDocumentRoot || orchestrationDocumentRoot) {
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
