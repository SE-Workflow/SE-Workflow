import { useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  Typography,
} from '@mui/material'
import {
  getGraphContext,
  type GraphContextPayload,
} from '../../api/graphContext'
import { ResultView } from './ResultView'

interface LoadState {
  planId: string
  context?: GraphContextPayload
  error?: string
}

export function ResultPage() {
  const { planId = '' } = useParams()
  const [state, setState] = useState<LoadState | null>(null)
  const [reloadKey, setReloadKey] = useState(0)

  useEffect(() => {
    let active = true
    getGraphContext(planId)
      .then((context) => {
        if (!active) return
        setState({ planId, context })
      })
      .catch((reason: unknown) => {
        if (!active) return
        setState({
          planId,
          error:
            reason instanceof Error
              ? reason.message
              : '结果页加载失败，请稍后重试。',
        })
      })
    return () => {
      active = false
    }
  }, [planId, reloadKey])

  const current = state?.planId === planId ? state : null

  if (!current) {
    return (
      <Box sx={{ display: 'grid', placeItems: 'center', py: 8 }}>
        <CircularProgress size={28} />
        <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
          正在加载任务计划…
        </Typography>
      </Box>
    )
  }

  if (current.error) {
    return (
      <Alert
        severity="error"
        action={
          <Button
            size="small"
            onClick={() => {
              setState(null)
              setReloadKey((value) => value + 1)
            }}
          >
            重试
          </Button>
        }
      >
        {current.error}
      </Alert>
    )
  }

  if (!current.context) {
    return null
  }

  return (
    <ResultView
      key={planId}
      planId={planId}
      context={current.context}
    />
  )
}
