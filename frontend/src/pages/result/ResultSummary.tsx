import { useState, type FormEvent } from 'react'
import {
  Alert,
  Box,
  Button,
  Chip,
  Paper,
  Stack,
  TextField,
  Typography,
} from '@mui/material'
import type { GraphContextPayload } from '../../api/graphContext'
import type { WorkflowGraphController } from '../../islands/graph/WorkflowGraphController'
import { useWorkflowGraphController } from '../../islands/graph/useWorkflowGraphController'

function fmt(value: unknown): string {
  const number = Number(value)
  if (!Number.isFinite(number)) return '-'
  return String(Math.round(number * 10) / 10).replace(/\.0$/, '')
}

export function ResultSummary({
  controller,
  planId,
  context,
}: {
  controller: WorkflowGraphController
  planId: string
  context: GraphContextPayload
}) {
  useWorkflowGraphController(controller)
  const plan = controller.plan
  const stats = controller.computed.stats
  const requirement = plan.requirement || {}
  const meta = plan.meta || {}
  const demoCase = context.demo_case
  const hasSchedule = Boolean(
    stats.schedule_makespan != null &&
      plan.orchestration &&
      !plan.orchestration.stale,
  )
  const scheduleStale = Boolean(plan.orchestration?.stale)
  const orchestrator = meta.orchestrator
  const warnings: string[] = plan.warnings || []
  const [projectId, setProjectId] = useState(planId)
  const [warningsClosed, setWarningsClosed] = useState(false)

  const switchProject = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!projectId) return
    window.location.assign(
      `/tools/planner?plan_id=${encodeURIComponent(projectId)}`,
    )
  }

  const metaChips = [
    requirement.domain
      ? { label: requirement.domain, color: 'primary' as const }
      : null,
    requirement.scale ? { label: requirement.scale } : null,
    ...((requirement.platforms || []) as string[]).map((platform) => ({
      label: platform,
    })),
    meta.engine_label ? { label: meta.engine_label, color: 'secondary' as const } : null,
    meta.model ? { label: meta.model } : null,
    meta.generated_at ? { label: `生成于 ${meta.generated_at}` } : null,
    meta.edited ? { label: '已编辑', color: 'warning' as const } : null,
    scheduleStale ? { label: '排期待重算', color: 'warning' as const } : null,
  ].filter(Boolean) as Array<{
    label: string
    color?: 'primary' | 'secondary' | 'warning'
  }>

  return (
    <Box>
      <Paper
        variant="outlined"
        elevation={0}
        sx={{ p: 1.5, mb: 2, borderRadius: 3, bgcolor: '#fff' }}
      >
        <Box
          component="form"
          onSubmit={switchProject}
          sx={{
            display: 'flex',
            flexWrap: 'wrap',
            gap: 1.25,
            alignItems: 'center',
          }}
        >
          <TextField
            select
            size="small"
            label="当前项目"
            value={projectId}
            onChange={(event) => setProjectId(event.target.value)}
            sx={{ minWidth: 300, flex: 1, maxWidth: 650 }}
            slotProps={{ select: { native: true } }}
          >
            {context.task_projects.map((project) => (
              <option key={project.id} value={project.id}>
                {project.title}
                {project.demo ? ' · Mock' : ''} · {project.id.slice(0, 6)}
              </option>
            ))}
          </TextField>
          <Button type="submit" size="small" variant="contained">
            切换项目
          </Button>
          <Button
            size="small"
            variant="outlined"
            component="a"
            href="/tools/planner"
          >
            导入新规格
          </Button>
          <Button
            size="small"
            variant="outlined"
            component="a"
            href="/requirements"
          >
            新建或继续需求
          </Button>
        </Box>
      </Paper>

      {context.demo_locked ? (
        <Alert severity="info" sx={{ mb: 2 }}>
          <strong>
            演示案例
            {demoCase?.title ? ` · ${demoCase.title}` : ''} · 只读回放
          </strong>
          {' '}
          — 当前展示的是已完成的真实运行结果，不能修改任务、文档、审批或重新启动执行。
          {demoCase?.scope === 'mvp' ? (
            <Typography variant="body2" sx={{ mt: 0.5 }}>
              执行计划聚焦首版 MVP：任务增删改、完成标记、页面打开时的一次性提醒与
              SQLite 持久化。
            </Typography>
          ) : null}
          {demoCase?.requirement_run_id ? (
            <Typography variant="body2" sx={{ mt: 0.5 }}>
              <a
                href={`/requirements?demo=${encodeURIComponent(
                  demoCase.id,
                )}&stage=discussion#${demoCase.requirement_run_id}`}
              >
                回看需求讨论
              </a>
            </Typography>
          ) : null}
        </Alert>
      ) : null}

      {meta.mock_demo ? (
        <Alert severity="info" sx={{ mb: 2 }}>
          <strong>课程任务编排演示</strong>：当前使用预置任务计划，不是本次需求实时分解的结果。可查看编排图、Agent
          排期和文档，并在“执行任务”体验模拟运行。
        </Alert>
      ) : null}

      <Box
        sx={{
          display: 'grid',
          gridTemplateColumns: {
            xs: '1fr',
            lg: 'minmax(0, 1fr) minmax(340px, auto)',
          },
          gap: 2,
          alignItems: 'start',
          mb: 2,
        }}
      >
        <Box>
          <Typography variant="overline" color="primary">
            WORKFLOW GRAPH · 任务分解 + Agent 编排
          </Typography>
          <Typography
            component="h1"
            variant="h4"
            sx={{
              mt: 0.5,
              fontWeight: 750,
              lineHeight: 1.3,
              overflowWrap: 'anywhere',
            }}
          >
            {requirement.raw || '未命名任务'}
          </Typography>
          {requirement.summary ? (
            <Typography
              variant="body1"
              color="text.secondary"
              sx={{ mt: 0.75, lineHeight: 1.8 }}
            >
              {requirement.summary}
            </Typography>
          ) : null}
          <Stack
            direction="row"
            spacing={1}
            useFlexGap
            sx={{ mt: 1.5, flexWrap: 'wrap' }}
          >
            {metaChips.map((chip) => (
              <Chip
                key={chip.label}
                size="small"
                label={chip.label}
                color={chip.color || 'default'}
                variant="outlined"
              />
            ))}
          </Stack>
        </Box>
        <Box
          sx={{
            display: 'grid',
            gridTemplateColumns: 'repeat(3, minmax(92px, 1fr))',
            gap: 1,
          }}
        >
          {[
            { value: stats.nodes, label: '任务方框' },
            { value: stats.edges, label: '依赖连线' },
            { value: stats.agents, label: '承接 Agent' },
            { value: stats.stages, label: '执行阶段' },
            {
              value: fmt(stats.schedule_makespan ?? stats.critical_days),
              unit: '天',
              label: hasSchedule ? '编排工期' : 'CPM 工期（未排期）',
            },
            {
              value: fmt(stats.total_effort),
              unit: '人天',
              label: '总工作量',
            },
          ].map((item) => (
            <Box
              key={item.label}
              sx={{
                p: 1,
                border: 1,
                borderColor: 'divider',
                borderRadius: 2,
                bgcolor: '#fff',
              }}
            >
              <Typography
                variant="h6"
                sx={{ fontWeight: 700, lineHeight: 1.2 }}
              >
                {item.value}
                {item.unit ? (
                  <Box
                    component="span"
                    sx={{ ml: 0.25, fontSize: 11, fontWeight: 500 }}
                  >
                    {item.unit}
                  </Box>
                ) : null}
              </Typography>
              <Typography variant="caption" color="text.secondary">
                {item.label}
              </Typography>
            </Box>
          ))}
        </Box>
      </Box>

      {warnings.length && !warningsClosed ? (
        <Alert
          severity={meta.degraded ? 'error' : 'warning'}
          onClose={() => setWarningsClosed(true)}
          sx={{ mb: 2 }}
        >
          <strong>{meta.degraded ? '已降级生成' : '生成提示'}</strong>
          <Box component="ul" sx={{ m: 0, mt: 0.5, pl: 2.5 }}>
            {warnings.map((warning) => (
              <li key={warning}>{warning}</li>
            ))}
          </Box>
        </Alert>
      ) : null}

      <Paper
        variant="outlined"
        elevation={0}
        sx={{
          p: 2,
          mb: 2,
          borderRadius: 3,
          bgcolor: scheduleStale ? '#fff8e1' : '#f8fbff',
        }}
      >
        <Stack direction="row" spacing={1.5} sx={{ alignItems: 'flex-start' }}>
          <Box
            sx={{
              display: 'grid',
              placeItems: 'center',
              width: 34,
              height: 34,
              flexShrink: 0,
              borderRadius: 2,
              bgcolor: 'primary.main',
              color: '#fff',
              fontSize: 18,
            }}
          >
            ⇄
          </Box>
          <Box>
            <Typography variant="subtitle1" sx={{ fontWeight: 700 }}>
              模块承接链路：任务分解 → Agent 编排
            </Typography>
            <Typography variant="body2" color="text.secondary">
              是同一批任务：任务分解负责把需求“拆”成任务，编排负责把这些任务“派给
              Agent、排出先后与时间”。
            </Typography>
          </Box>
        </Stack>
        {orchestrator ? (
          <>
            <Box
              sx={{
                display: 'grid',
                gridTemplateColumns: {
                  xs: '1fr',
                  md: 'minmax(0, 1fr) auto minmax(0, 1fr)',
                },
                gap: 1.5,
                alignItems: 'center',
                mt: 1.5,
              }}
            >
              <Paper
                variant="outlined"
                elevation={0}
                sx={{ p: 1.5, borderRadius: 2, bgcolor: '#fff' }}
              >
                <Chip size="small" label="分解" variant="outlined" />
                <Typography variant="body2" sx={{ mt: 0.75, fontWeight: 700 }}>
                  任务分解
                </Typography>
                <Typography variant="caption" color="text.secondary">
                  {stats.nodes} 个可执行任务
                </Typography>
              </Paper>
              <Typography variant="h5" color="text.secondary">
                →
              </Typography>
              <Paper
                variant="outlined"
                elevation={0}
                sx={{ p: 1.5, borderRadius: 2, bgcolor: '#fff' }}
              >
                <Chip
                  size="small"
                  label="编排"
                  color="primary"
                  variant="outlined"
                />
                <Typography variant="body2" sx={{ mt: 0.75, fontWeight: 700 }}>
                  Agent 编排 · {orchestrator.name}
                </Typography>
                <Typography variant="caption" color="text.secondary">
                  policy={orchestrator.policy} ·{' '}
                  {hasSchedule
                    ? `${orchestrator.name} 工期 ${fmt(
                        orchestrator.metrics?.makespan ??
                          stats.schedule_makespan,
                      )} · 指派 ${stats.heft_assigned}/${stats.nodes}`
                    : '排期待重算（当前显示 CPM 估算）'}
                </Typography>
              </Paper>
            </Box>
            <Typography variant="body2" color="text.secondary" sx={{ mt: 1.25 }}>
              {hasSchedule
                ? '下方「工作流程图」的方框就是分解出的任务；每个方框的承接 Agent、排期与等待原因都已回填到节点。完整甘特图、资源子车道与关键链可在「Agent 排期」Tab 查看。'
                : '当前方案没有可用的编排快照：下方显示 CPM 估算，保存或重新生成后会重新排期。'}
            </Typography>
            <Typography variant="body2" sx={{ mt: 0.75 }}>
              <a
                href={`/result/${encodeURIComponent(
                  planId,
                )}/orchestration-report`}
                target="_blank"
                rel="noopener"
              >
                打开完整编排报告 ↗
              </a>
            </Typography>
          </>
        ) : (
          <Typography variant="body2" color="text.secondary" sx={{ mt: 1.25 }}>
            编排快照暂不可用，当前保留任务分解给出的 Agent 指派；重新生成或保存后会按最新任务图重排。
          </Typography>
        )}
      </Paper>
    </Box>
  )
}
