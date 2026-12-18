import { useEffect, useState } from 'react'
import {
  Accordion,
  AccordionDetails,
  AccordionSummary,
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  Chip,
  Stack,
  Typography,
} from '@mui/material'
import {
  getTaskDecomposition,
  type TaskDecompositionPayload,
  type TaskPlan,
} from '../api/taskDecomposition'
import { TaskDependencyGraph } from './TaskDependencyGraph'
import './taskDecomposition.css'

interface Props {
  planId: string
  onShowTask?: (nodeId: string) => void
}

type View = 'wbs' | 'graph' | 'document'

const STATUS_LABELS: Record<string, string> = {
  draft: '草稿',
  reviewed: '已审核',
  changes_requested: '待修改',
  published: '已发布',
}

function valueText(value: unknown): string {
  if (typeof value === 'string') return value
  if (value && typeof value === 'object') {
    const item = value as Record<string, unknown>
    if (typeof item.description === 'string') {
      return item.severity
        ? `${item.description}（${String(item.severity)}）`
        : item.description
    }
    return JSON.stringify(value, null, 2)
  }
  return String(value ?? '')
}

function DocumentList({
  label,
  items,
  ordered = false,
}: {
  label: string
  items: unknown
  ordered?: boolean
}) {
  if (!Array.isArray(items) || items.length === 0) return null
  const Tag = ordered ? 'ol' : 'ul'
  return (
    <Box sx={{ mt: 1.5 }}>
      <Typography variant="subtitle2" sx={{ fontWeight: 700 }}>
        {label}
      </Typography>
      <Box component={Tag} sx={{ m: 0, mt: 0.5, pl: 2.5 }}>
        {items.map((item, index) => (
          <li key={index}>{valueText(item)}</li>
        ))}
      </Box>
    </Box>
  )
}

function statusLabel(taskPlan: TaskPlan, isDemo: boolean) {
  if (isDemo) return 'Mock 演示结果'
  return STATUS_LABELS[taskPlan.status] || taskPlan.status || '草稿'
}

export function TaskDecompositionIsland({ planId, onShowTask }: Props) {
  const [data, setData] = useState<TaskDecompositionPayload | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [activeView, setActiveView] = useState<View>('wbs')
  const [openTasks, setOpenTasks] = useState<Set<string>>(new Set())

  useEffect(() => {
    let cancelled = false
    getTaskDecomposition(planId)
      .then((payload) => {
        if (cancelled) return
        setData(payload)
        setError('')
        const first = payload.task_plan?.tasks?.[0]?.task_id
        if (first) setOpenTasks(new Set([first]))
      })
      .catch((reason: unknown) => {
        if (!cancelled) {
          setError(
            reason instanceof Error ? reason.message : '读取任务分解失败',
          )
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [planId])

  useEffect(() => {
    function applyLocation() {
      let id = window.location.hash.slice(1)
      try {
        id = decodeURIComponent(id)
      } catch (reason) {
        if (!(reason instanceof URIError)) throw reason
      }
      if (id === 'decomposition-wbs') setActiveView('wbs')
      else if (id === 'decomposition-graph') setActiveView('graph')
      else if (id === 'decomposition-document') setActiveView('document')
      else if (id.startsWith('decomposition-task-')) {
        const taskId = id.slice('decomposition-task-'.length)
        setActiveView('document')
        setOpenTasks((previous) => {
          if (previous.has(taskId)) return previous
          const next = new Set(previous)
          next.add(taskId)
          return next
        })
        window.setTimeout(() => {
          document
            .getElementById(id)
            ?.scrollIntoView({ block: 'start', behavior: 'smooth' })
        }, 0)
      }
    }
    applyLocation()
    window.addEventListener('hashchange', applyLocation)
    return () => window.removeEventListener('hashchange', applyLocation)
  }, [data])

  function selectView(view: View) {
    setActiveView(view)
    window.history.replaceState(
      window.history.state,
      '',
      `#decomposition-${view}`,
    )
  }

  function openTask(taskId: string) {
    setActiveView('document')
    setOpenTasks((previous) => {
      if (previous.has(taskId)) return previous
      const next = new Set(previous)
      next.add(taskId)
      return next
    })
    window.history.replaceState(
      window.history.state,
      '',
      `#decomposition-task-${encodeURIComponent(taskId)}`,
    )
    window.setTimeout(() => {
      document
        .getElementById(`decomposition-task-${taskId}`)
        ?.scrollIntoView({ block: 'start', behavior: 'smooth' })
    }, 0)
  }

  if (loading) {
    return (
      <Card component="section" id="task-decomposition">
        <CardContent>
          <Typography color="text.secondary">正在读取任务分解…</Typography>
        </CardContent>
      </Card>
    )
  }

  if (!data) {
    return (
      <Card component="section" id="task-decomposition">
        <CardContent>
          <Alert severity="error">{error || '读取任务分解失败'}</Alert>
        </CardContent>
      </Card>
    )
  }

  const taskPlan = data.task_plan
  const tasks: any[] = taskPlan?.tasks || []
  const modules: any[] = taskPlan?.modules || []
  const packages: any[] = taskPlan?.work_packages || []
  const validation = taskPlan?.validation_result || {}
  const design = data.design
  const designTraceability = taskPlan?.design_traceability || {}

  return (
    <Card
      component="section"
      id="task-decomposition"
      aria-labelledby="task-decomposition-title"
      sx={{ boxShadow: '0 10px 30px rgba(15, 23, 42, .08)' }}
      className="task-decomposition-panel"
    >
      <CardContent sx={{ p: { xs: 2.5, md: 3.5 } }}>
        <Stack
          direction={{ xs: 'column', sm: 'row' }}
          spacing={1}
          sx={{
            alignItems: { xs: 'flex-start', sm: 'center' },
            justifyContent: 'space-between',
            mb: 2.5,
          }}
        >
          <Typography variant="h5" component="h2" id="task-decomposition-title" sx={{ fontWeight: 650 }}>
            任务分解
          </Typography>
          {!data.demo_locked && (
            <Button component="a" href={data.import_url} variant="outlined">
              导入新规格
            </Button>
          )}
        </Stack>

        {(data.error || error) && (
          <Alert severity="error" sx={{ mb: 2 }}>
            {data.error || error}
          </Alert>
        )}

        {!taskPlan ? (
          <Box>
            <Typography color="text.secondary" sx={{ lineHeight: 1.8 }}>
              真实需求规格审批冻结后，即可在这里生成正式任务计划。{' '}
              <Button component="a" href="/requirements" size="small">
                查看需求与规格 →
              </Button>
            </Typography>
            {data.demo_available && (
              <Button
                component="a"
                href={data.demo_plan_url}
                variant="outlined"
                sx={{ mt: 1.5 }}
              >
                查看 V1 演示任务计划
              </Button>
            )}
          </Box>
        ) : (
          <>
            {design && (
              <>
                <Typography variant="body2" color="text.secondary">
                  来源设计 {design.design_artifact_id} · 需求{' '}
                  {design.requirements_artifact_id ||
                    `V${design.requirements_version}`}
                  {design.run_mode === 'mock' ? ' · Mock 离线预览' : ''}
                </Typography>
                {data.design_notice && (
                  <Alert severity="warning" sx={{ mt: 1.5 }}>
                    {data.design_notice}
                  </Alert>
                )}
                <Box component="details" sx={{ mt: 1.5 }}>
                  <summary>任务与设计追踪</summary>
                  <Box component="ul" sx={{ m: 0, mt: 1, pl: 2.5 }}>
                    {tasks.map((task) => (
                      <li key={task.task_id}>
                        {task.task_id} ·{' '}
                        {(task.requirement_ids || []).join('、') || '—'}
                        {designTraceability[task.task_id]
                          ? ` → ${designTraceability[task.task_id].join('、')}`
                          : ''}
                      </li>
                    ))}
                  </Box>
                </Box>
              </>
            )}

            <Box id="decomposition-result" sx={{ mt: 2.5 }}>
              <Stack
                direction="row"
                spacing={1.5}
                sx={{ alignItems: 'center', flexWrap: 'wrap' }}
              >
                <Typography variant="h5" component="h3" id="decomposition-result-title" sx={{ fontWeight: 650 }}>
                  {data.is_demo
                    ? '智能课程管理系统'
                    : taskPlan.source?.project_name || '任务计划'}
                  {' '}· V{taskPlan.source_requirement_version}
                </Typography>
                <Chip
                  label={statusLabel(taskPlan, data.is_demo)}
                  size="small"
                  color="primary"
                  variant="outlined"
                />
              </Stack>
              <Typography
                color="text.secondary"
                sx={{ mt: 1, lineHeight: 1.8 }}
              >
                {data.is_demo
                  ? '对应 V1 的 11 项演示需求，已通过 Spec2Plan 完整度与追溯校验。'
                  : taskPlan.summary}
              </Typography>

              {data.is_demo && (
                <Alert severity="info" sx={{ mt: 1.5 }}>
                  这是预置的课程管理任务计划，用于体验后续步骤，不是根据本次需求规格实时生成的结果。继续编排不调用大模型。
                </Alert>
              )}

              <Box
                sx={{
                  display: 'grid',
                  gridTemplateColumns: {
                    xs: '1fr',
                    sm: 'repeat(2, minmax(0, 1fr))',
                    md: 'repeat(4, minmax(0, 1fr))',
                  },
                  gap: 1.5,
                  my: 2.5,
                }}
              >
                {[
                  [modules.length, '交付模块'],
                  [packages.length, '工作包'],
                  [tasks.length, '可执行任务'],
                  [
                    `${Number(validation.requirement_coverage || 0).toFixed(1)}%`,
                    '需求覆盖率',
                  ],
                ].map(([value, label]) => (
                  <Box
                    key={String(label)}
                    sx={{
                      p: 1.5,
                      border: 1,
                      borderColor: 'divider',
                      borderRadius: 2,
                      bgcolor: 'action.hover',
                    }}
                  >
                    <Typography variant="h5" sx={{ fontWeight: 700 }}>
                      {value}
                    </Typography>
                    <Typography variant="body2" color="text.secondary">
                      {label}
                    </Typography>
                  </Box>
                ))}
              </Box>

              {taskPlan.dependencies?.critical_path?.length > 0 && (
                <Typography variant="body2" sx={{ mb: 1.5 }}>
                  关键路径{' '}
                  {taskPlan.dependencies.critical_path.join(' → ')} ·{' '}
                  {Number(
                    taskPlan.dependencies.critical_hours || 0,
                  ).toFixed(1)}{' '}
                  人时
                </Typography>
              )}

              {!validation.passed && (
                <Alert severity="warning" sx={{ mb: 2 }}>
                  <strong>结构校验待处理</strong>
                  <Box component="ul" sx={{ m: 0, mt: 0.5, pl: 2.5 }}>
                    {(validation.issues || []).map(
                      (issue: unknown, index: number) => (
                        <li key={index}>{valueText(issue)}</li>
                      ),
                    )}
                  </Box>
                </Alert>
              )}
              {validation.passed && !validation.execution_ready && (
                <Alert severity="warning" sx={{ mb: 2 }}>
                  <strong>未达到执行/发布基线</strong>
                  <Typography variant="body2" sx={{ mt: 0.5 }}>
                    {validation.guidance}
                  </Typography>
                  <Typography variant="body2">
                    审计 {validation.audit_status || '未执行'}
                    {validation.audit_score !== undefined &&
                    validation.audit_score !== null
                      ? `（${validation.audit_score}）`
                      : ''}{' '}
                    · 发布 {validation.release_status || '未执行'} · 规格就绪{' '}
                    {validation.readiness_status || '未执行'}
                  </Typography>
                </Alert>
              )}

              <Stack
                direction="row"
                spacing={1}
                sx={{ flexWrap: 'wrap', mb: 2 }}
                aria-label="任务计划视图"
              >
                <Button
                  variant={activeView === 'wbs' ? 'contained' : 'outlined'}
                  onClick={() => selectView('wbs')}
                >
                  WBS 任务树
                </Button>
                <Button
                  variant={activeView === 'graph' ? 'contained' : 'outlined'}
                  onClick={() => selectView('graph')}
                >
                  任务依赖图
                </Button>
                <Button
                  variant={activeView === 'document' ? 'contained' : 'outlined'}
                  onClick={() => selectView('document')}
                >
                  任务文档
                </Button>
              </Stack>

              {activeView === 'wbs' && (
                <Box id="decomposition-wbs" className="decomposition-view">
                  {modules.map((module, moduleIndex) => {
                    const modulePackages = packages.filter(
                      (pkg) => pkg.module_id === module.module_id,
                    )
                    return (
                      <Accordion
                        key={module.module_id}
                        defaultExpanded={moduleIndex === 0}
                      >
                        <AccordionSummary
                          expandIcon={
                            <span aria-hidden="true" className="decomposition-chevron">
                              ▾
                            </span>
                          }
                        >
                          <Typography sx={{ fontWeight: 650 }}>
                            {module.title}{' '}
                            <Typography
                              component="span"
                              variant="caption"
                              color="text.secondary"
                            >
                              {module.module_id}
                            </Typography>
                          </Typography>
                        </AccordionSummary>
                        <AccordionDetails>
                          {module.objective && (
                            <Typography
                              variant="body2"
                              color="text.secondary"
                              sx={{ mb: 1.5, lineHeight: 1.8 }}
                            >
                              {module.objective}
                            </Typography>
                          )}
                          {modulePackages.map((pkg) => {
                            const moduleTasks = tasks.filter(
                              (task) =>
                                task.module_id === module.module_id &&
                                task.work_package_id === pkg.work_package_id,
                            )
                            return (
                              <Accordion key={pkg.work_package_id} defaultExpanded>
                                <AccordionSummary
                                  expandIcon={
                                    <span
                                      aria-hidden="true"
                                      className="decomposition-chevron"
                                    >
                                      ▾
                                    </span>
                                  }
                                >
                                  <Typography sx={{ fontWeight: 650 }}>
                                    {pkg.title}{' '}
                                    <Typography
                                      component="span"
                                      variant="caption"
                                      color="text.secondary"
                                    >
                                      {pkg.work_package_id}
                                    </Typography>
                                  </Typography>
                                </AccordionSummary>
                                <AccordionDetails>
                                  <Box component="ul" sx={{ m: 0, pl: 2.5 }}>
                                    {moduleTasks.map((task) => (
                                      <li key={task.task_id}>
                                        <Button
                                          size="small"
                                          sx={{
                                            px: 0,
                                            textTransform: 'none',
                                            textAlign: 'left',
                                          }}
                                          onClick={() => openTask(task.task_id)}
                                        >
                                          <b>{task.task_id}</b>&nbsp;{task.title}
                                        </Button>
                                        <Typography
                                          component="span"
                                          variant="caption"
                                          color="text.secondary"
                                          sx={{ display: 'block', ml: 0.5 }}
                                        >
                                          {task.owner_role} ·{' '}
                                          {task.estimated_effort} 人时 ·{' '}
                                          {task.priority}
                                        </Typography>
                                      </li>
                                    ))}
                                  </Box>
                                </AccordionDetails>
                              </Accordion>
                            )
                          })}
                        </AccordionDetails>
                      </Accordion>
                    )
                  })}
                </Box>
              )}

              {activeView === 'graph' && (
                <Box id="decomposition-graph" className="decomposition-view">
                  <TaskDependencyGraph
                    taskPlan={taskPlan}
                    onOpenTask={openTask}
                  />
                </Box>
              )}

              {activeView === 'document' && (
                <Box id="decomposition-document" className="decomposition-view">
                  <Stack
                    direction={{ xs: 'column', md: 'row' }}
                    spacing={1.5}
                    sx={{ justifyContent: 'space-between', alignItems: 'flex-start', mb: 2 }}
                  >
                    <Box>
                      <Typography variant="h6" component="h4" id="task-document-title" sx={{ fontWeight: 650 }}>
                        详细任务分解文档
                      </Typography>
                      <Typography variant="body2" color="text.secondary">
                        需求 V{taskPlan.source_requirement_version} · 计划 V
                        {taskPlan.plan_version} / R{taskPlan.revision}
                      </Typography>
                    </Box>
                    {data.downloads && (
                      <Stack direction="row" spacing={1} sx={{ flexWrap: 'wrap' }}>
                        <Button
                          component="a"
                          href={data.downloads.tasks_md}
                          variant="contained"
                          size="small"
                        >
                          下载任务分解文档
                        </Button>
                        <Button
                          component="a"
                          href={data.downloads.orchestration_md}
                          variant="outlined"
                          size="small"
                        >
                          下载任务编排文档
                        </Button>
                        <Button
                          component="a"
                          href={data.downloads.json}
                          variant="outlined"
                          size="small"
                        >
                          下载 JSON
                        </Button>
                      </Stack>
                    )}
                  </Stack>
                  <Typography color="text.secondary" sx={{ lineHeight: 1.8 }}>
                    {taskPlan.summary}
                  </Typography>

                  <Typography variant="h6" component="h4" sx={{ mt: 2, fontWeight: 650 }}>
                    可执行任务
                  </Typography>
                  <Box>
                    {tasks.map((task) => (
                      <Box
                        component="details"
                        key={task.task_id}
                        id={`decomposition-task-${task.task_id}`}
                        open={openTasks.has(task.task_id)}
                        onToggle={(event) => {
                          const open = (
                            event.currentTarget as HTMLDetailsElement
                          ).open
                          setOpenTasks((previous) => {
                            const has = previous.has(task.task_id)
                            if (has === open) return previous
                            const next = new Set(previous)
                            if (open) next.add(task.task_id)
                            else next.delete(task.task_id)
                            return next
                          })
                        }}
                        sx={{
                          mt: 1,
                          border: 1,
                          borderColor: 'divider',
                          borderRadius: 2,
                          p: 1.5,
                        }}
                      >
                        <summary style={{ cursor: 'pointer' }}>
                          <b>{task.task_id}</b> {task.title}{' '}
                          <Typography
                            component="span"
                            variant="caption"
                            color="text.secondary"
                          >
                            {task.priority} · {task.owner_role} ·{' '}
                            {task.estimated_effort} 人时
                          </Typography>
                        </summary>
                        <Box sx={{ pt: 1.5 }}>
                          <Typography variant="body2" sx={{ lineHeight: 1.7 }}>
                            {task.description}
                          </Typography>
                          {task.objective && (
                            <Typography variant="body2" sx={{ mt: 1 }}>
                              <strong>任务目标</strong> {task.objective}
                            </Typography>
                          )}
                          {task.dependencies?.length > 0 && (
                            <Typography variant="body2" sx={{ mt: 1 }}>
                              <strong>前置任务</strong>{' '}
                              {task.dependencies.map(
                                (dependency: string, dependencyIndex: number) => (
                                  <span key={dependency}>
                                    {dependencyIndex > 0 ? '、' : ''}
                                    <Button
                                      size="small"
                                      sx={{ px: 0.25, textTransform: 'none' }}
                                      onClick={() => openTask(dependency)}
                                    >
                                      {dependency}
                                    </Button>
                                  </span>
                                ),
                              )}
                            </Typography>
                          )}
                          {task.requirement_ids?.length > 0 && (
                            <Typography variant="body2" sx={{ mt: 1 }}>
                              <strong>来源需求</strong>{' '}
                              {task.requirement_ids.join('、')}
                            </Typography>
                          )}
                          {task.acceptance_ids?.length > 0 && (
                            <Typography variant="body2" sx={{ mt: 1 }}>
                              <strong>来源验收</strong>{' '}
                              {task.acceptance_ids.join('、')}
                            </Typography>
                          )}
                          {String(data.origin) === 'result' && (
                            <Button
                              size="small"
                              variant="outlined"
                              sx={{ mt: 1 }}
                              data-trace-view="graph"
                              data-trace-task={task.task_id}
                              onClick={() => onShowTask?.(task.task_id)}
                            >
                              在工作流程图查看任务
                            </Button>
                          )}
                          <DocumentList label="实施步骤" items={task.steps} ordered />
                          <DocumentList label="输入" items={task.inputs} />
                          <DocumentList label="输出" items={task.outputs} />
                          <DocumentList label="交付物" items={task.deliverables} />
                          <DocumentList
                            label="完成标准"
                            items={task.completion_criteria}
                          />
                          <DocumentList
                            label="验收条件"
                            items={task.acceptance_criteria}
                          />
                          <DocumentList label="任务风险" items={task.risks} />
                        </Box>
                      </Box>
                    ))}
                  </Box>

                  {taskPlan.traceability_matrix?.length > 0 && (
                    <Box component="details" sx={{ mt: 2 }}>
                      <summary>需求追溯与验收</summary>
                      <Box sx={{ overflowX: 'auto', mt: 1.5 }}>
                        <Box
                          component="table"
                          sx={{
                            width: '100%',
                            borderCollapse: 'collapse',
                            '& th, & td': {
                              border: 1,
                              borderColor: 'divider',
                              p: 1,
                              textAlign: 'left',
                              verticalAlign: 'top',
                              fontSize: 13,
                            },
                            '& th': { bgcolor: 'action.hover' },
                          }}
                        >
                          <thead>
                            <tr>
                              <th>来源需求</th>
                              <th>对应任务</th>
                              <th>来源验收</th>
                            </tr>
                          </thead>
                          <tbody>
                            {taskPlan.traceability_matrix.map((item: any) => (
                              <tr key={item.requirement_id}>
                                <th scope="row">
                                  {item.requirement_id} · {item.title}
                                </th>
                                <td>
                                  {(item.tasks || []).length
                                    ? item.tasks.map(
                                        (task: any, index: number) => (
                                          <span key={task.task_id}>
                                            {index > 0 ? '、' : ''}
                                            <Button
                                              size="small"
                                              sx={{
                                                px: 0.25,
                                                textTransform: 'none',
                                              }}
                                              onClick={() =>
                                                openTask(task.task_id)
                                              }
                                            >
                                              {task.task_id}
                                            </Button>
                                          </span>
                                        ),
                                      )
                                    : '未覆盖'}
                                </td>
                                <td>
                                  <Box component="ul" sx={{ m: 0, pl: 2.5 }}>
                                    {(item.acceptance || []).map(
                                      (criterion: any) => (
                                        <li key={criterion.id}>
                                          <b>{criterion.id}</b> ·{' '}
                                          {criterion.text}
                                          {!criterion.covered && (
                                            <strong> 未覆盖</strong>
                                          )}
                                        </li>
                                      ),
                                    )}
                                  </Box>
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </Box>
                      </Box>
                    </Box>
                  )}

                  {(taskPlan.risks?.length > 0 ||
                    taskPlan.assumptions?.length > 0) && (
                    <Box component="details" sx={{ mt: 2 }}>
                      <summary>计划风险与假设</summary>
                      <DocumentList label="风险" items={taskPlan.risks} />
                      <DocumentList label="假设" items={taskPlan.assumptions} />
                    </Box>
                  )}
                </Box>
              )}
            </Box>
          </>
        )}
      </CardContent>
    </Card>
  )
}
