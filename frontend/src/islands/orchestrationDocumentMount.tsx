import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { ThemeProvider } from '@mui/material'
import { theme } from '../theme'
import { OrchestrationDocumentIsland } from './OrchestrationDocumentIsland'

export function mountOrchestrationDocumentIsland(root: HTMLElement): void {
  createRoot(root).render(
    <StrictMode>
      <ThemeProvider theme={theme}>
        <OrchestrationDocumentIsland planId={root.dataset.planId || ''} />
      </ThemeProvider>
    </StrictMode>,
  )
}
