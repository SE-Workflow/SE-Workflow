import { lazy, Suspense } from 'react'
import { Box, CircularProgress } from '@mui/material'

const ScheduleReportPage = lazy(() =>
  import('../pages/report/ScheduleReportPage').then((module) => ({
    default: module.ScheduleReportPage,
  })),
)

function ReportLoading() {
  return (
    <Box
      sx={{
        minHeight: '100vh',
        display: 'grid',
        placeItems: 'center',
        bgcolor: 'background.default',
      }}
    >
      <CircularProgress size={28} />
    </Box>
  )
}

export function ReportRoute() {
  return (
    <Suspense fallback={<ReportLoading />}>
      <ScheduleReportPage />
    </Suspense>
  )
}
