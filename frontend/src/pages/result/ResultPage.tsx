import { useParams } from 'react-router-dom'
import { Alert, Box, Button, Typography } from '@mui/material'
import { isM5WorkflowId } from '../../api/m5Workflow'
import { M5WorkbenchPage } from '../m5/M5WorkbenchPage'

export function ResultPage() {
  const { planId = '' } = useParams()
  if (isM5WorkflowId(planId)) {
    return <M5WorkbenchPage key={planId} workflowId={planId} />
  }

  return (
    <Box sx={{ maxWidth: 760, mx: 'auto', py: { xs: 4, md: 8 } }}>
      <Typography
        variant="overline"
        sx={{ color: 'primary.main', fontWeight: 700, letterSpacing: 1.6 }}
      >
        M5 V2 · 任务分解 + 编排
      </Typography>
      <Typography
        component="h1"
        variant="h4"
        sx={{ mt: 0.5, mb: 2, fontWeight: 650 }}
      >
        旧版任务计划已下线
      </Typography>
      <Alert severity="info">
        旧版 V1 任务计划（计划号 {planId}）已停止访问，历史结果页不再提供。
        请前往「任务分解与编排」使用模块 1 SDD 标准文档重新生成 M5 V2 正式任务计划。
      </Alert>
      <StackActions />
    </Box>
  )
}

function StackActions() {
  return (
    <Box sx={{ mt: 2.5, display: 'flex', gap: 1.5, flexWrap: 'wrap' }}>
      <Button component="a" href="/tools/planner" variant="contained">
        前往任务分解与编排
      </Button>
      <Button component="a" href="/requirements" variant="outlined">
        返回需求与规格
      </Button>
    </Box>
  )
}