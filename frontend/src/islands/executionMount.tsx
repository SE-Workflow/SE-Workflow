import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { ThemeProvider } from '@mui/material'
import { theme } from '../theme'
import { ExecutionIsland } from './ExecutionIsland'

export function mountExecutionIsland(root: HTMLElement): void {
  createRoot(root).render(
    <StrictMode>
      <ThemeProvider theme={theme}>
        <ExecutionIsland planId={root.dataset.planId || ''} />
      </ThemeProvider>
    </StrictMode>,
  )
}
