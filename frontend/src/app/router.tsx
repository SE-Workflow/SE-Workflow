import { createBrowserRouter, type RouteObject } from 'react-router-dom'
import { AppShell } from './AppShell'
import { PlaceholderPage } from '../pages/PlaceholderPage'
import { SettingsPage } from '../pages/SettingsPage'

export const appRoutes: RouteObject[] = [
  {
    element: <AppShell />,
    children: [
      { index: true, element: <PlaceholderPage /> },
      { path: 'requirements', element: <PlaceholderPage /> },
      { path: 'tools/planner', element: <PlaceholderPage /> },
      { path: 'tools/decomposition', element: <PlaceholderPage /> },
      { path: 'result/:planId', element: <PlaceholderPage /> },
      { path: 'demo/:caseId', element: <PlaceholderPage /> },
      { path: 'settings', element: <SettingsPage /> },
      { path: 'testing', element: <PlaceholderPage /> },
      { path: '*', element: <PlaceholderPage /> },
    ],
  },
]

export const router = createBrowserRouter(appRoutes)
