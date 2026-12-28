import { createBrowserRouter, type RouteObject } from 'react-router-dom'
import { AppShell } from './AppShell'
import { ReportRoute } from './ReportRoute'
import { CasePage } from '../pages/CasePage'
import { DecompositionPage } from '../pages/DecompositionPage'
import { HomePage } from '../pages/HomePage'
import { NotFoundPage } from '../pages/NotFoundPage'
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
      { path: 'tools/decomposition', element: <DecompositionPage /> },
      { path: 'result/:planId', element: <ResultPage /> },
      { path: 'settings', element: <SettingsPage /> },
      { path: 'testing', element: <TestingPage /> },
      { path: 'case', element: <CasePage /> },
      { path: '*', element: <NotFoundPage /> },
    ],
  },
  {
    path: 'result/:planId/orchestration-report',
    element: <ReportRoute />,
  },
]

export const router = createBrowserRouter(appRoutes)
