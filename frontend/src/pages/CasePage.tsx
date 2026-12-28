import { useEffect } from 'react'
import {
  Alert,
  Box,
  Button,
  Chip,
  Paper,
  Stack,
  Typography,
} from '@mui/material'
import { Link as RouterLink } from 'react-router-dom'

const M5_PLAN_ID = 'pe4cbe1b5104e4aa4b5d7f2961e72c74e'
const M1_RUN_ID = 'f89a2cc104aa5845bd1483f930527036'

function targetBase(): string {
  const configured = import.meta.env.VITE_LAB_PLATFORM_URL
  const base =
    typeof configured === 'string' && configured.trim()
      ? configured.trim()
      : 'http://127.0.0.1:5001'
  return base.replace(/\/+$/, '')
}

const LAB_PLATFORM_BASE = targetBase()
const LAB_CASE_URL = `${LAB_PLATFORM_BASE}/case`

const FACTS = [
  'M1 · SRS-009：58 条需求（44 FR / 14 NFR）',
  'M1 · SDD-001：17 个设计模块',
  'M5 · 38 个任务 / 55 条依赖',
  '人工裁决 R1–R9',
  'T-AUTH-01 内置 Agent 失败',
  '人工接管 → 可运行平台',
]

export function CasePage() {
  useEffect(() => {
    const previousTitle = document.title
    document.title = '案例过程 · SE Workflow Studio'
    return () => {
      document.title = previousTitle
    }
  }, [])

  return (
    <Box sx={{ maxWidth: 1500, mx: 'auto' }}>
      <Box sx={{ mb: 3 }}>
        <Typography
          variant="overline"
          sx={{ color: 'primary.main', fontWeight: 700, letterSpacing: 1.8 }}
        >
          CASE STUDY
        </Typography>
        <Typography variant="h3" component="h1" sx={{ mt: 1 }}>
          案例过程
        </Typography>
        <Typography
          variant="h5"
          component="h2"
          sx={{ mt: 1.25, fontWeight: 650 }}
        >
          校园实验室设备预约与安全管理平台
        </Typography>
        <Typography
          sx={{
            mt: 1.5,
            maxWidth: 1050,
            color: 'text.secondary',
            fontSize: 15,
            lineHeight: 1.8,
          }}
        >
          本案例把 SE-Workflow 的真实过程嵌到 Studio 里：M1 需求与设计、M5
          任务规划与人工裁决、内置 Agent 失败、人工接管和最终可运行平台。下方嵌入的是目标平台自带的案例页，可继续点击查看平台证据和 M5 计划。
        </Typography>
      </Box>

      <Stack direction="row" spacing={1} useFlexGap sx={{ flexWrap: 'wrap', mb: 2 }}>
        {FACTS.map((fact) => (
          <Chip key={fact} label={fact} size="small" variant="outlined" />
        ))}
      </Stack>

      <Stack
        direction={{ xs: 'column', sm: 'row' }}
        spacing={1.25}
        useFlexGap
        sx={{ flexWrap: 'wrap', mb: 2.5 }}
      >
        <Button
          component="a"
          href={`${LAB_PLATFORM_BASE}/`}
          target="_blank"
          rel="noreferrer"
          variant="contained"
        >
          打开目标平台
        </Button>
        <Button
          component="a"
          href={LAB_CASE_URL}
          target="_blank"
          rel="noreferrer"
          variant="outlined"
        >
          在新窗口打开案例页
        </Button>
        <Button component={RouterLink} to={`/result/${M5_PLAN_ID}`} variant="outlined">
          查看 M5 任务计划
        </Button>
        <Button
          component={RouterLink}
          to={`/requirements#${M1_RUN_ID}`}
          variant="outlined"
        >
          查看 M1 需求与设计
        </Button>
      </Stack>

      <Alert severity="info" sx={{ mb: 2 }}>
        目标平台默认运行在 <strong>{LAB_PLATFORM_BASE}</strong>。如果内嵌页面没有显示，请先在
        <code> deliverables/campus-lab-platform </code>
        目录运行 <code>python app.py</code>（默认端口 5001），再刷新本页。
      </Alert>

      <Paper
        variant="outlined"
        sx={{
          overflow: 'hidden',
          borderRadius: 3,
          bgcolor: '#fff',
        }}
      >
        <Box
          sx={{
            px: 2,
            py: 1.25,
            borderBottom: 1,
            borderColor: 'divider',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 1,
            flexWrap: 'wrap',
          }}
        >
          <Typography sx={{ fontWeight: 700 }}>目标平台案例过程（只读嵌入）</Typography>
          <Typography variant="caption" color="text.secondary">
            M1/M5、人工裁决、Agent 失败与人工接管
          </Typography>
        </Box>
        <iframe
          title="校园实验室平台案例过程嵌入"
          src={LAB_CASE_URL}
          style={{
            display: 'block',
            width: '100%',
            height: 'calc(100vh - 250px)',
            minHeight: 860,
            border: 0,
            backgroundColor: '#fff',
          }}
        />
      </Paper>
    </Box>
  )
}
