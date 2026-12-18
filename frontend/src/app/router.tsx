import { createBrowserRouter, type RouteObject } from 'react-router-dom'
import { AppShell } from './AppShell'
import { HomePage } from '../pages/HomePage'
import { PlaceholderPage } from '../pages/PlaceholderPage'
import { PlannerPage } from '../pages/PlannerPage'
import { RequirementsPage } from '../pages/RequirementsPage'
import { ResultPage } from '../pages/result/ResultPage'
import { SettingsPage } from '../pages/SettingsPage'
import { TestingPage } from '../pages/TestingPage'

export const appRoutes: RouteObject[] = [
  {
    element: <AppShell />,
    children: [
      { index: true, element: <HomePage /> },
      { path: 'requirements', element: <RequirementsPage /> },
      { path: 'tools/planner', element: <PlannerPage /> },
      { path: 'tools/decomposition', element: <PlaceholderPage /> },
      { path: 'result/:planId', element: <ResultPage /> },
      { path: 'demo/:caseId', element: <PlaceholderPage /> },
      { path: 'settings', element: <SettingsPage /> },
      { path: 'testing', element: <TestingPage /> },
      { path: '*', element: <PlaceholderPage /> },
    ],
  },
]

export const router = createBrowserRouter(appRoutes)
