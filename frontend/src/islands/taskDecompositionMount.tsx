import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { ThemeProvider } from '@mui/material'
import { theme } from '../theme'
import { TaskDecompositionIsland } from './TaskDecompositionIsland'

export function mountTaskDecompositionIsland(root: HTMLElement): void {
  createRoot(root).render(
    <StrictMode>
      <ThemeProvider theme={theme}>
        <TaskDecompositionIsland planId={root.dataset.planId || ''} />
      </ThemeProvider>
    </StrictMode>,
  )
}
