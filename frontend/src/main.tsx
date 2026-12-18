import { StrictMode } from 'react'
import { CssBaseline, ThemeProvider } from '@mui/material'
import { createRoot } from 'react-dom/client'
import { RouterProvider } from 'react-router-dom'
import './index.css'
import { theme } from './theme.ts'

const islandRoot = document.getElementById('task-decomposition-island')

if (islandRoot) {
  void import('./islands/taskDecompositionMount').then(
    ({ mountTaskDecompositionIsland }) => {
      mountTaskDecompositionIsland(islandRoot)
    },
  )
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
