import { ThemeProvider } from '@mui/material'
import { render } from '@testing-library/react'
import { RouterProvider, createMemoryRouter } from 'react-router-dom'
import { appRoutes } from '../app/router'
import { theme } from '../theme'

export function renderApp(initialPath = '/') {
  const router = createMemoryRouter(appRoutes, {
    initialEntries: [initialPath],
  })

  return {
    router,
    ...render(
      <ThemeProvider theme={theme}>
        <RouterProvider router={router} />
      </ThemeProvider>,
    ),
  }
}
