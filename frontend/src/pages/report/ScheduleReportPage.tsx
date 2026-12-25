import { useEffect, useState } from 'react'
import { useParams, useSearchParams } from 'react-router-dom'
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  Stack,
  Typography,
} from '@mui/material'
import {
  getOrchestrationReport,
  type OrchestrationReportData,
} from '../../api/orchestrationReport'
import { ScheduleReport } from './ScheduleReport'
import './scheduleReport.css'

export function ScheduleReportPage() {
  const { planId = '' } = useParams()
  const [searchParams] = useSearchParams()
  const traceTaskId = searchParams.get('task') || null
  const [state, setState] = useState<{
    key: string
    data?: OrchestrationReportData
    error?: string
  } | null>(null)
  const [reloadKey, setReloadKey] = useState(0)

  useEffect(() => {
    document.title = 'Agent 编排可视化报告'
  }, [])

  useEffect(() => {
    let active = true
    if (!planId) return undefined
    getOrchestrationReport(planId)
      .then((data) => {
        if (!active) return
        setState({ key: planId, data })
      })
      .catch((reason: unknown) => {
        if (!active) return
        setState({
          key: planId,
          error:
            reason instanceof Error
              ? reason.message
              : '排期报告加载失败。',
        })
      })
    return () => {
      active = false
    }
  }, [planId, reloadKey])

  const current = state?.key === planId ? state : null
  const retry = () => {
    setState(null)
    setReloadKey((value) => value + 1)
  }

  if (!planId) {
    return (
      <Box
        sx={{
          minHeight: '100vh',
          bgcolor: 'background.default',
          p: { xs: 2, md: 4 },
        }}
      >
        <Alert severity="error">缺少任务计划 ID。</Alert>
      </Box>
    )
  }

  if (!current) {
    return (
      <Box
        sx={{
          minHeight: '100vh',
          display: 'grid',
          placeItems: 'center',
          bgcolor: 'background.default',
        }}
      >
        <Stack spacing={1.5} sx={{ alignItems: 'center' }}>
          <CircularProgress size={28} />
          <Typography color="text.secondary">
            正在读取 Agent 排期报告…
          </Typography>
        </Stack>
      </Box>
    )
  }

  if (current.error) {
    return (
      <Box
        sx={{
          minHeight: '100vh',
          bgcolor: 'background.default',
          p: { xs: 2, md: 4 },
        }}
      >
        <Alert
          severity="error"
          action={
            <Button size="small" onClick={retry}>
              重试
            </Button>
          }
        >
          排期报告加载失败：{current.error}
        </Alert>
      </Box>
    )
  }

  if (!current.data) return null
  return (
    <ScheduleReport
      data={current.data}
      traceTaskId={traceTaskId}
    />
  )
}
