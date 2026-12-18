import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { ThemeProvider } from '@mui/material'
import { theme } from '../theme'
import { AgentScheduleIsland } from './AgentScheduleIsland'

export function mountAgentScheduleIsland(root: HTMLElement): void {
  createRoot(root).render(
    <StrictMode>
      <ThemeProvider theme={theme}>
        <AgentScheduleIsland planId={root.dataset.planId || ''} />
      </ThemeProvider>
    </StrictMode>,
  )
}
