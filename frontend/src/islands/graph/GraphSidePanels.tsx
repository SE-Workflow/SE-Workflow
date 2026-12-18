import type { ReactNode } from 'react'
import {
  Box,
  Button,
  Chip,
  LinearProgress,
  Paper,
  Stack,
  Typography,
} from '@mui/material'
import { EXECUTION_META } from '../executionMeta'
import type { WorkflowGraphController } from './WorkflowGraphController'
import { useWorkflowGraphController } from './useWorkflowGraphController'

function SideCard({
  title,
  count,
  children,
}: {
  title: string
  count: number
  children: ReactNode
}) {
  return (
    <Paper
      variant="outlined"
      elevation={0}
      sx={{ p: 2, borderRadius: 3, bgcolor: '#fff' }}
    >
      <Stack
        direction="row"
        sx={{
          mb: 1,
          justifyContent: 'space-between',
          alignItems: 'center',
        }}
      >
        <Typography variant="subtitle2" sx={{ fontWeight: 700 }}>
          {title}
        </Typography>
        <Chip size="small" label={count} />
      </Stack>
      {children}
    </Paper>
  )
}

export function GraphSidePanels({
  controller,
  onFocusNodes,
}: {
  controller: WorkflowGraphController
  onFocusNodes: (ids: string[]) => void
}) {
  useWorkflowGraphController(controller)
  const computed = controller.computed
  const maxEffort = Math.max(
    1,
    ...computed.agents.map((agent: any) => agent.effort),
  )
  return (
    <Stack spacing={1.5}>
      <SideCard title="执行阶段" count={computed.stages.length}>
        <Stack spacing={1}>
          {computed.stages.map((stage: any) => (
            <Stack
              key={stage.level}
              direction="row"
              spacing={1}
              sx={{ alignItems: 'center' }}
            >
              <Chip
                size="small"
                color="primary"
                variant="outlined"
                label={stage.level + 1}
              />
              <Box sx={{ flex: 1, minWidth: 0 }}>
                <Typography
                  variant="body2"
                  noWrap
                  title={stage.name}
                  sx={{ fontWeight: 600 }}
                >
                  {stage.name}
                </Typography>
                <Typography variant="caption" color="text.secondary">
                  {stage.node_ids.length} 个任务 ·{' '}
                  {stage.start !== null
                    ? `第 ${stage.start}–${stage.finish} 天`
                    : '待排期'}{' '}
                  ·{' '}
                  {stage.peak > 1 ? `同层并发 ${stage.peak}` : '实际无重叠'}{' '}
                  · {stage.effort} 人天
                  {stage.waiting ? ` · ${stage.waiting} 个等待` : ''}
                </Typography>
              </Box>
              <Button
                size="small"
                variant="text"
                onClick={() => onFocusNodes(stage.node_ids)}
              >
                定位
              </Button>
            </Stack>
          ))}
        </Stack>
      </SideCard>

      <SideCard title="Agent 负载" count={computed.agents.length}>
        <Stack spacing={1}>
          {computed.agents.map((agent: any) => (
            <Box
              key={agent.id}
              sx={{ cursor: 'pointer' }}
              onClick={() => controller.setFilters({ agent: agent.id })}
              title={agent.role}
            >
              <Stack
                direction="row"
                sx={{ justifyContent: 'space-between' }}
              >
                <Typography variant="body2">
                  <Box
                    component="span"
                    sx={{
                      display: 'inline-block',
                      width: 8,
                      height: 8,
                      borderRadius: '50%',
                      bgcolor: agent.color,
                      mr: 0.75,
                    }}
                  />
                  {agent.icon} {agent.name}
                </Typography>
                <Typography variant="caption" color="text.secondary">
                  {agent.node_count} 个 · {agent.effort} 人天
                </Typography>
              </Stack>
              <LinearProgress
                variant="determinate"
                value={Math.max(4, Math.round((agent.effort / maxEffort) * 100))}
                sx={{
                  mt: 0.5,
                  height: 6,
                  borderRadius: 3,
                  bgcolor: '#eef2f7',
                  '& .MuiLinearProgress-bar': { bgcolor: agent.color },
                }}
              />
            </Box>
          ))}
        </Stack>
      </SideCard>

      <SideCard title="可并行任务" count={computed.parallelGroups.length}>
        {computed.parallelGroups.length ? (
          <Stack spacing={1}>
            {computed.parallelGroups.map((group: any) => (
              <Box key={group.name}>
                <Typography variant="body2" sx={{ fontWeight: 600 }}>
                  {group.name}
                  {group.source === 'auto' ? ' · 自动识别' : ''}
                </Typography>
                <Stack
                  direction="row"
                  spacing={0.5}
                  useFlexGap
                  sx={{ mt: 0.5, flexWrap: 'wrap' }}
                >
                  {group.node_ids.map((id: string) => (
                    <Chip
                      key={id}
                      size="small"
                      label={id}
                      onClick={() => controller.selectNode(id)}
                    />
                  ))}
                </Stack>
              </Box>
            ))}
          </Stack>
        ) : (
          <Typography variant="body2" color="text.secondary">
            当前没有可并行任务组。串行链路越短，并行度越高。
          </Typography>
        )}
      </SideCard>
    </Stack>
  )
}

export function GraphLegend({
  controller,
}: {
  controller: WorkflowGraphController
}) {
  useWorkflowGraphController(controller)
  const computed = controller.computed
  const usedKinds = new Set(
    (controller.plan.edges || []).map((edge: any) => edge.kind),
  )
  const executionEntries = controller.execution
    ? Object.entries(EXECUTION_META)
    : []
  return (
    <Paper
      variant="outlined"
      elevation={0}
      sx={{ p: 1.25, borderRadius: 2, bgcolor: '#fff' }}
    >
      <Stack direction="row" spacing={2} useFlexGap sx={{ flexWrap: 'wrap' }}>
        <Stack direction="row" spacing={0.75} useFlexGap sx={{ flexWrap: 'wrap' }}>
          <Typography
            variant="caption"
            color="text.secondary"
            sx={{ fontWeight: 700 }}
          >
            Agent
          </Typography>
          {computed.agents.map((agent: any) => (
            <Button
              key={agent.id}
              size="small"
              variant="text"
              title={agent.role}
              sx={{ minWidth: 0, px: 0.5, py: 0, color: 'text.primary' }}
              onClick={() => controller.setFilters({ agent: agent.id })}
            >
              <Box
                component="span"
                sx={{
                  display: 'inline-block',
                  width: 8,
                  height: 8,
                  borderRadius: '50%',
                  bgcolor: agent.color,
                  mr: 0.5,
                }}
              />
              {agent.icon} {agent.name}
            </Button>
          ))}
        </Stack>
        <Stack direction="row" spacing={0.75} useFlexGap sx={{ flexWrap: 'wrap' }}>
          <Typography
            variant="caption"
            color="text.secondary"
            sx={{ fontWeight: 700 }}
          >
            连线
          </Typography>
          <Typography variant="caption">交付依赖</Typography>
          {['flow', 'review']
            .filter((kind) => usedKinds.has(kind))
            .map((kind) => (
              <Typography key={kind} variant="caption">
                {kind === 'flow' ? '流转 / 交接' : '评审 / 验收'}
              </Typography>
            ))}
        </Stack>
        <Stack direction="row" spacing={0.75} useFlexGap sx={{ flexWrap: 'wrap' }}>
          <Typography
            variant="caption"
            color="text.secondary"
            sx={{ fontWeight: 700 }}
          >
            标记
          </Typography>
          <Typography variant="caption">关键链（红框 / 红线）</Typography>
          <Typography variant="caption">方框底色 / 标签 = 承接 Agent</Typography>
        </Stack>
        {executionEntries.length ? (
          <Stack direction="row" spacing={0.75} useFlexGap sx={{ flexWrap: 'wrap' }}>
            <Typography
              variant="caption"
              color="text.secondary"
              sx={{ fontWeight: 700 }}
            >
              执行
            </Typography>
            {executionEntries
              .filter(([status]) => status !== 'pending')
              .map(([status, meta]) => (
                <Typography key={status} variant="caption">
                  {meta.icon} {meta.label}
                </Typography>
              ))}
          </Stack>
        ) : null}
        <Stack direction="row" spacing={0.75} useFlexGap sx={{ flexWrap: 'wrap' }}>
          <Typography
            variant="caption"
            color="text.secondary"
            sx={{ fontWeight: 700 }}
          >
            排版
          </Typography>
          <Typography variant="caption">上下 = 依赖先后</Typography>
          <Typography variant="caption">同层 = 无硬依赖（并发以排期为准）</Typography>
        </Stack>
      </Stack>
    </Paper>
  )
}
