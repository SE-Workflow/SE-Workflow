import {
  Box,
  Button,
  Chip,
  Divider,
  Stack,
  Typography,
} from '@mui/material'
import type { M5WorkflowState } from '../../api/m5Workflow'
import { relatedTasks } from './m5Utils'

interface M5TaskInspectorProps {
  state: M5WorkflowState
  taskId: string | null
  mode: 'graph' | 'decompose'
  onPickTask: (id: string) => void
  onNavigateTab: (tab: string, anchorTaskId?: string) => void
  onEditTask: (id: string) => void
}

export function M5TaskInspector({
  state,
  taskId,
  mode,
  onPickTask,
  onNavigateTab,
  onEditTask,
}: M5TaskInspectorProps) {
  const graph = state.graph
  const task = graph?.tasks.find((t) => t.task_id === taskId)
  if (!graph || !task) {
    return (
      <Typography variant="body2" color="text.secondary">
        点击任意任务节点查看详细属性、依赖交接、验收标准与原文依据。
      </Typography>
    )
  }

  const isDemo = state.status === 'demo'
  const slot = state.plan?.schedule.assignments.find(
    (a) => a.task_id === task.task_id,
  )
  const agentId = slot?.agent_id || task.suggested_agent
  const agentName = state.agents?.[agentId]?.name || task.owner_role
  const preds = relatedTasks(graph, task.task_id, true)
  const succs = relatedTasks(graph, task.task_id, false)
  const edges = graph.dependencies.filter(
    (e) => e.source_task_id === task.task_id || e.target_task_id === task.task_id,
  )
  const granularityNotes =
    state.granularity_report?.findings
      ?.filter((x) => x.task_id === task.task_id)
      .map((x) => x.message) ?? []

  return (
    <Box sx={{ fontSize: 13 }}>
      <Stack direction="row" spacing={1} sx={{ alignItems: 'center', flexWrap: 'wrap', mb: 1 }}>
        <Chip
          label={task.task_id}
          size="small"
          sx={{
            fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
            fontWeight: 700,
            bgcolor: '#f1efff',
            color: '#5145c5',
          }}
        />
        <Chip label={task.priority} size="small" variant="outlined" />
        <Typography variant="caption" color="text.secondary">
          {task.estimated_effort_person_days} 人日
        </Typography>
      </Stack>

      <Typography variant="h6" sx={{ fontSize: 17, fontWeight: 700, mb: 0.75 }}>
        {task.task_name}
      </Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5, lineHeight: 1.65 }}>
        {task.task_description}
      </Typography>

      {granularityNotes.length > 0 && (
        <Box sx={{ mb: 1.5, p: 1, borderRadius: 1.5, bgcolor: '#fff7ed', border: '1px solid #fed7aa' }}>
          <Typography variant="caption" sx={{ fontWeight: 700, color: '#9a3412', display: 'block' }}>
            粒度提醒
          </Typography>
          {granularityNotes.map((msg, idx) => (
            <Typography key={idx} variant="caption" sx={{ display: 'block', color: '#9a3412' }}>
              • {msg}
            </Typography>
          ))}
        </Box>
      )}

      <Box
        sx={{
          display: 'grid',
          gridTemplateColumns: '64px 1fr',
          rowGap: 0.75,
          columnGap: 1,
          my: 1.5,
        }}
      >
        <Typography variant="caption" color="text.secondary">负责人</Typography>
        <Typography variant="caption">{agentName} · {agentId}</Typography>

        <Typography variant="caption" color="text.secondary">阶段</Typography>
        <Typography variant="caption">{task.task_phase || '—'}</Typography>

        {slot && (
          <>
            <Typography variant="caption" color="text.secondary">排期</Typography>
            <Typography variant="caption">
              {slot.start_date
                ? `${slot.start_date} 至 ${slot.finish_date}`
                : `第 ${slot.start} 至 ${slot.finish} 工作日`}
            </Typography>
          </>
        )}

        <Typography variant="caption" color="text.secondary">前置</Typography>
        <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
          {preds.length ? (
            preds.map((id) => (
              <Button
                key={id}
                size="small"
                onClick={() => onPickTask(id)}
                sx={{
                  minWidth: 0,
                  px: 0.75,
                  py: 0.15,
                  fontSize: 11,
                  fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
                  bgcolor: '#f1efff',
                  color: '#5145c5',
                }}
              >
                {id}
              </Button>
            ))
          ) : (
            <Typography variant="caption" color="text.secondary">无</Typography>
          )}
        </Box>

        <Typography variant="caption" color="text.secondary">后续</Typography>
        <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
          {succs.length ? (
            succs.map((id) => (
              <Button
                key={id}
                size="small"
                onClick={() => onPickTask(id)}
                sx={{
                  minWidth: 0,
                  px: 0.75,
                  py: 0.15,
                  fontSize: 11,
                  fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
                  bgcolor: '#f1efff',
                  color: '#5145c5',
                }}
              >
                {id}
              </Button>
            ))
          ) : (
            <Typography variant="caption" color="text.secondary">无</Typography>
          )}
        </Box>
      </Box>

      <Stack direction="row" spacing={1} sx={{ flexWrap: 'wrap', gap: 1, mb: 1.5 }}>
        <Button
          size="small"
          variant="outlined"
          onClick={() => onNavigateTab(mode === 'graph' ? 'decompose' : 'graph')}
        >
          {mode === 'graph' ? '定位任务树' : '定位流程图'}
        </Button>
        <Button
          size="small"
          variant="outlined"
          onClick={() => onNavigateTab('documents', task.task_id)}
        >
          任务文档
        </Button>
        {!isDemo && (
          <Button
            size="small"
            variant="contained"
            onClick={() => onEditTask(task.task_id)}
          >
            修订任务
          </Button>
        )}
      </Stack>

      <Divider sx={{ my: 1.5 }} />

      {task.deliverables?.length > 0 && (
        <Box sx={{ mb: 1.5 }}>
          <Typography variant="subtitle2" sx={{ fontWeight: 700, mb: 0.5 }}>
            交付物
          </Typography>
          {task.deliverables.map((d, i) => (
            <Typography key={i} variant="body2" sx={{ fontSize: 12.5, mb: 0.25 }}>
              • {d}
            </Typography>
          ))}
        </Box>
      )}

      <Box component="details" open sx={{ mb: 1 }}>
        <Box component="summary" sx={{ cursor: 'pointer', fontWeight: 650, py: 0.5 }}>
          验收标准与验证方法（{task.acceptance_criteria.length}）
        </Box>
        <Box sx={{ pl: 1, pt: 0.5 }}>
          {task.acceptance_criteria.map((c, i) => (
            <Typography key={i} variant="body2" sx={{ fontSize: 12.5, mb: 0.4 }}>
              • {c}
            </Typography>
          ))}
          {task.verification_method && (
            <Typography variant="body2" color="text.secondary" sx={{ fontSize: 12.5, mt: 0.75 }}>
              <strong>验证方法：</strong>
              {task.verification_method}
            </Typography>
          )}
        </Box>
      </Box>

      <Box component="details" sx={{ mb: 1 }}>
        <Box component="summary" sx={{ cursor: 'pointer', fontWeight: 650, py: 0.5 }}>
          输入、输出与交接（{edges.length}）
        </Box>
        <Box sx={{ pl: 1, pt: 0.5 }}>
          {task.task_inputs.length > 0 && (
            <>
              <Typography variant="caption" sx={{ fontWeight: 700 }}>输入</Typography>
              {task.task_inputs.map((x, i) => (
                <Typography key={i} variant="body2" sx={{ fontSize: 12 }}>• {x}</Typography>
              ))}
            </>
          )}
          {task.task_outputs.length > 0 && (
            <>
              <Typography variant="caption" sx={{ fontWeight: 700, mt: 0.75, display: 'block' }}>输出</Typography>
              {task.task_outputs.map((x, i) => (
                <Typography key={i} variant="body2" sx={{ fontSize: 12 }}>• {x}</Typography>
              ))}
            </>
          )}
          {edges.length > 0 && (
            <>
              <Typography variant="caption" sx={{ fontWeight: 700, mt: 0.75, display: 'block' }}>交接边</Typography>
              {edges.map((e, i) => (
                <Typography key={i} variant="body2" sx={{ fontSize: 12, mb: 0.35 }}>
                  • {e.source_task_id} → {e.target_task_id}：
                  {e.predecessor_deliverable
                    ? `${e.predecessor_deliverable} → ${e.successor_input}`
                    : e.dependency_reason}
                </Typography>
              ))}
            </>
          )}
        </Box>
      </Box>

      <Box component="details" sx={{ mb: 1 }}>
        <Box component="summary" sx={{ cursor: 'pointer', fontWeight: 650, py: 0.5 }}>
          需求与设计追溯（{task.requirement_ids.length} 需求 / {task.acceptance_ids.length} 场景）
        </Box>
        <Box sx={{ pl: 1, pt: 0.5 }}>
          {task.requirement_ids.map((x, i) => (
            <Typography key={`r-${i}`} variant="body2" sx={{ fontSize: 12 }}>• [需求] {x}</Typography>
          ))}
          {task.design_ids.map((x, i) => (
            <Typography key={`d-${i}`} variant="body2" sx={{ fontSize: 12 }}>• [设计] {x}</Typography>
          ))}
          {task.acceptance_ids.map((x, i) => (
            <Typography key={`a-${i}`} variant="body2" sx={{ fontSize: 12 }}>• [场景] {x}</Typography>
          ))}
          {task.source_refs.map((r, i) => (
            <Typography key={`ref-${i}`} variant="body2" color="text.secondary" sx={{ fontSize: 12, mt: 0.35 }}>
              • {r.source_file} L{r.line}「{r.quote}」
            </Typography>
          ))}
        </Box>
      </Box>

      <Box component="details" sx={{ mb: 1 }}>
        <Box component="summary" sx={{ cursor: 'pointer', fontWeight: 650, py: 0.5 }}>
          估算、技能与风险
        </Box>
        <Box sx={{ pl: 1, pt: 0.5 }}>
          {task.estimate_basis && (
            <Typography variant="body2" sx={{ fontSize: 12, mb: 0.5 }}>
              估算依据：{task.estimate_basis}
              {task.optimistic_effort != null && task.pessimistic_effort != null
                ? `（${task.optimistic_effort} / ${task.most_likely_effort ?? task.estimated_effort_person_days} / ${task.pessimistic_effort} 人日）`
                : ''}
            </Typography>
          )}
          {task.required_skills?.length ? (
            <Typography variant="body2" sx={{ fontSize: 12 }}>
              技能：{task.required_skills.join('、')}
            </Typography>
          ) : null}
          {task.resource_requirements?.length ? (
            <Typography variant="body2" sx={{ fontSize: 12 }}>
              资源：{task.resource_requirements.join('、')}
            </Typography>
          ) : null}
          {task.risks?.map((x, i) => (
            <Typography key={`rk-${i}`} variant="body2" sx={{ fontSize: 12 }}>• [风险] {x}</Typography>
          ))}
          {task.assumptions?.map((x, i) => (
            <Typography key={`as-${i}`} variant="body2" sx={{ fontSize: 12 }}>• [假设] {x}</Typography>
          ))}
        </Box>
      </Box>

      {!isDemo && (
        <Box component="details">
          <Box component="summary" sx={{ cursor: 'pointer', fontWeight: 650, py: 0.5 }}>
            任务 JSON
          </Box>
          <Box
            component="pre"
            sx={{
              p: 1,
              borderRadius: 1.5,
              bgcolor: '#f8fafc',
              fontSize: 11,
              overflow: 'auto',
              maxHeight: 240,
            }}
          >
            {JSON.stringify(task, null, 2)}
          </Box>
        </Box>
      )}
    </Box>
  )
}
