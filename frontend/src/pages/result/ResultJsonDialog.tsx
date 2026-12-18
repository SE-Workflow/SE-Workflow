import {
  Box,
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  Stack,
  Typography,
} from '@mui/material'
import { downloadPlanJson } from './resultDownload'

export function ResultJsonDialog({
  open,
  plan,
  planId,
  onClose,
  onNotice,
}: {
  open: boolean
  plan: Record<string, any>
  planId: string
  onClose: () => void
  onNotice: (message: string, kind?: 'success' | 'error') => void
}) {
  const json = JSON.stringify(plan, null, 2)
  const stats = plan.stats || {}

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(json)
      onNotice('JSON 已复制到剪贴板', 'success')
    } catch {
      onNotice('复制失败，请手动选择文本', 'error')
    }
  }

  return (
    <Dialog open={open} onClose={onClose} maxWidth="lg" fullWidth>
      <DialogTitle>方案 JSON</DialogTitle>
      <DialogContent dividers>
        <Typography variant="body2" color="text.secondary">
          {stats.nodes} 个任务 · {stats.edges} 条依赖 · {stats.agents} 个 Agent
        </Typography>
        <Box
          component="pre"
          sx={{
            m: 0,
            mt: 1.5,
            p: 2,
            maxHeight: '55vh',
            overflow: 'auto',
            border: 1,
            borderColor: 'divider',
            borderRadius: 2,
            bgcolor: '#f8fafc',
            fontSize: 12,
            fontFamily:
              'Consolas, "SFMono-Regular", Menlo, Monaco, monospace',
          }}
        >
          {json}
        </Box>
      </DialogContent>
      <DialogActions>
        <Stack direction="row" spacing={1} sx={{ flex: 1 }}>
          <Button variant="outlined" onClick={() => void copy()}>
            复制 JSON
          </Button>
          <Button
            variant="contained"
            onClick={() => {
              downloadPlanJson(plan, planId)
              onNotice('已导出方案 JSON', 'success')
            }}
          >
            下载 plan.json
          </Button>
        </Stack>
        <Button onClick={onClose}>关闭</Button>
      </DialogActions>
    </Dialog>
  )
}
