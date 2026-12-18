import {
  Box,
  Card,
  CardContent,
  Chip,
  Stack,
  Typography,
} from '@mui/material'
import { useLocation } from 'react-router-dom'

type PageMeta = {
  title: string
  description: string
}

function resolvePageMeta(pathname: string): PageMeta {
  if (pathname === '/') {
    return {
      title: '工作台',
      description:
        '工作台页面将在后续阶段按现有流程迁移；当前旧前端仍在该 URL 提供服务。',
    }
  }
  if (pathname.startsWith('/requirements')) {
    return {
      title: '需求与规格',
      description: '需求讨论、设计规格和人工审批流程将在对应阶段迁移。',
    }
  }
  if (pathname.startsWith('/result/')) {
    return {
      title: '任务结果',
      description: '任务分解、React Flow 流程图、编排文档和执行区域将在结果页阶段迁移。',
    }
  }
  if (
    pathname.startsWith('/tools/planner') ||
    pathname.startsWith('/tools/decomposition')
  ) {
    return {
      title: '任务与编排',
      description: '任务生成和编排入口将在任务与编排页面阶段迁移。',
    }
  }
  if (pathname.startsWith('/demo/')) {
    return {
      title: '演示案例',
      description: '演示案例入口和只读限制将在对应阶段迁移。',
    }
  }
  if (pathname.startsWith('/settings')) {
    return {
      title: '设置',
      description: '模型配置、连接测试和 Prompt 查看将在设置页阶段迁移。',
    }
  }
  if (pathname.startsWith('/testing')) {
    return {
      title: '测试与质量',
      description: '质量门禁和测试页面将在测试与质量页面阶段迁移。',
    }
  }
  return {
    title: '页面正在迁移',
    description: '当前地址尚未接入新的 React 前端。',
  }
}

export function PlaceholderPage() {
  const location = useLocation()
  const meta = resolvePageMeta(location.pathname)

  return (
    <Box sx={{ maxWidth: 1100 }}>
      <Typography
        variant="overline"
        sx={{
          display: 'block',
          color: 'primary.main',
          fontWeight: 700,
          letterSpacing: 1.8,
        }}
      >
        FRONTEND REFACTOR · PHASE 1
      </Typography>
      <Typography variant="h3" component="h1" sx={{ mt: 1 }}>
        {meta.title}
      </Typography>
      <Typography
        sx={{
          mt: 2,
          maxWidth: 760,
          color: 'text.secondary',
          fontSize: 15,
          lineHeight: 1.8,
        }}
      >
        {meta.description}
      </Typography>

      <Card sx={{ mt: 4 }}>
        <CardContent sx={{ p: { xs: 3, md: 4 } }}>
          <Chip label="迁移占位页" color="primary" variant="outlined" />
          <Typography variant="h6" sx={{ mt: 2 }}>
            第一阶段：前端基础设施
          </Typography>
          <Typography
            sx={{
              mt: 1,
              maxWidth: 680,
              color: 'text.secondary',
              lineHeight: 1.7,
            }}
          >
            React、TypeScript、Vite、Material UI 和测试工具即将接入。当前页面只用于确认基础工程，
            不代表最终页面；现有页面仍由旧前端承接。
          </Typography>
          <Stack
            direction="row"
            spacing={1}
            useFlexGap
            sx={{ mt: 3, flexWrap: 'wrap' }}
          >
            <Chip label="React 19" size="small" />
            <Chip label="TypeScript" size="small" />
            <Chip label="Material UI" size="small" />
            <Chip label="Vite" size="small" />
          </Stack>
        </CardContent>
      </Card>
    </Box>
  )
}
