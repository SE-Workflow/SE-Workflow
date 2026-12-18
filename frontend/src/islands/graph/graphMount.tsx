import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { ThemeProvider } from '@mui/material'
import { theme } from '../../theme'
import { WorkflowGraphIsland } from './WorkflowGraphIsland'

export function mountWorkflowGraphIsland(root: HTMLElement): void {
  createRoot(root).render(
    <StrictMode>
      <ThemeProvider theme={theme}>
        <WorkflowGraphIsland planId={root.dataset.planId || ''} />
      </ThemeProvider>
    </StrictMode>,
  )
}
