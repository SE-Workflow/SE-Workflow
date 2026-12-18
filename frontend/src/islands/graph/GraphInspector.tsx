import { useState, type FormEvent, type ReactNode } from 'react'
import {
  Alert,
  Box,
  Button,
  Chip,
  Divider,
  Paper,
  Stack,
  TextField,
  Typography,
} from '@mui/material'
import { executionStatusMeta } from '../executionMeta'
import type { WorkflowGraphController } from './WorkflowGraphController'
import { useWorkflowGraphController } from './useWorkflowGraphController'

const EDGE_KIND_LABEL: Record<string, string> = {
  dependency: '交付依赖',
  flow: '流转 / 交接',
  review: '评审 / 验收',
}

function fmt(value: unknown): string {
  const number = Number(value)
  if (!Number.isFinite(number)) return '-'
  return String(Math.round(number * 10) / 10).replace(/\.0$/, '')
}

function InspectorShell({ children }: { children: ReactNode }) {
  return (
    <Paper
      variant="outlined"
      elevation={0}
      sx={{ p: 2, borderRadius: 3, bgcolor: '#fff' }}
    >
      {children}
    </Paper>
  )
}

function MetaItem({ label, value }: { label: string; value: string }) {
  return (
    <Box
      sx={{
        p: 1,
        borderRadius: 1.5,
        bgcolor: '#f8fafc',
        border: 1,
        borderColor: 'divider',
      }}
    >
      <Typography variant="caption" color="text.secondary">
        {label}
      </Typography>
      <Typography variant="body2" sx={{ fontWeight: 600 }}>
        {value}
      </Typography>
    </Box>
  )
}

function OverviewInspector({
  controller,
  onAddNode,
  onFit,
}: {
  controller: WorkflowGraphController
  onAddNode: () => void
  onFit: () => void
}) {
  const computed = controller.computed
  const plan = controller.plan
  const critical = computed.criticalPath as string[]
  const hasSchedule = computed.stats.schedule_makespan != null
  return (
    <InspectorShell>
      <Typography variant="overline" color="text.secondary">
        方案概览
      </Typography>
      <Typography variant="h6" sx={{ fontWeight: 700 }}>
        {computed.nodes.length} 个任务 · {computed.stages.length} 个阶段
      </Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
        {plan.requirement?.summary ||
          plan.requirement?.raw ||
          '点击任意方框开始编辑。'}
      </Typography>
      <Divider sx={{ my: 1.5 }} />
      <Typography variant="subtitle2" sx={{ fontWeight: 700 }}>
        {hasSchedule
          ? `关键链 · HEFT ${fmt(computed.stats.schedule_makespan)} 天`
          : `关键路径 · CPM ${fmt(computed.stats.critical_days)} 天（尚未排期）`}
        {' · '}
        {critical.length} 个任务
      </Typography>
      <Stack
        direction="row"
        spacing={0.5}
        useFlexGap
        sx={{ mt: 1, flexWrap: 'wrap', alignItems: 'center' }}
      >
        {critical.length ? (
          critical.map((id, index) => (
            <Box
              key={id}
              sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}
            >
              <Button
                size="small"
                variant="outlined"
                onClick={() => controller.selectNode(id)}
                title={computed.nodeMap.get(id)?.name}
              >
                {id}
              </Button>
              {index < critical.length - 1 ? (
                <Typography variant="body2" color="text.secondary">
                  →
                </Typography>
              ) : null}
            </Box>
          ))
        ) : (
          <Typography variant="body2" color="text.secondary">
            暂无关键链
          </Typography>
        )}
      </Stack>
      <Divider sx={{ my: 1.5 }} />
      <Typography variant="subtitle2" sx={{ fontWeight: 700 }}>
        怎么编辑
      </Typography>
      <Box component="ul" sx={{ pl: 2.5, my: 0.5, color: 'text.secondary' }}>
        <li>点击方框，在右侧修改名称、描述、优先级、工作量、Agent 与验收标准。</li>
        <li>在编辑面板中增删前置 / 后继依赖，或开启「连线模式」点两个方框添加连线。</li>
        <li>保存后立即重算分层、CPM 关键路径与 HEFT 排期；点顶部「保存」写入服务端。</li>
      </Box>
      <Stack direction="row" spacing={1} sx={{ mt: 1.5 }}>
        <Button
          size="small"
          variant="contained"
          disabled={controller.readOnly}
          onClick={onAddNode}
        >
          ＋ 新增任务
        </Button>
        <Button size="small" variant="outlined" onClick={onFit}>
          适应窗口
        </Button>
      </Stack>
    </InspectorShell>
  )
}

function TaskTrace({
  node,
  plan,
  onLocateSchedule,
  onOpenExecution,
}: {
  node: any
  plan: any
  onLocateSchedule?: (nodeId: string) => void
  onOpenExecution?: (nodeId: string) => void
}) {
  const meta = plan.meta || {}
  const source = plan.task_decomposition || {}
  const version = String(
    meta.source_requirement_version ||
      source.source_requirement_version ||
      '',
  )
  const projectId = String(
    meta.source_project_id ||
      source.source_project_id ||
      source.source?.project_id ||
      '',
  )
  const download =
    !node.is_new &&
    !meta.mock_demo &&
    /^[0-9a-f]{32}$/.test(projectId) &&
    /^[1-9]\d*$/.test(version)
      ? `/api/requirements/runs/${projectId}/spec.md?version=${version}`
      : ''
  const handoff = source.source?.context?.design_handoff
  const designRun = String(handoff?.workflow_id || '')
  const designVersion = String(handoff?.design_version || '')
  const designUrl =
    /^[0-9a-f]{32}$/.test(designRun) && /^[1-9]\d*$/.test(designVersion)
      ? `/api/requirements/runs/${designRun}/artifacts/design/${designVersion}?format=md`
      : ''
  const versionLabel = node.is_new
    ? '手工新增 · 未关联规格'
    : version
      ? `${meta.mock_demo ? '课程演示 · ' : ''}规格 V${version}`
      : '未关联规格版本'
  const ids = (items: unknown) =>
    Array.isArray(items) && items.length ? items.join('、') : '未记录'
  return (
    <Box
      component="section"
      id="task-trace"
      aria-labelledby="task-trace-heading"
      tabIndex={-1}
      sx={{
        mt: 1.5,
        p: 1.5,
        borderRadius: 2,
        bgcolor: '#f8fafc',
        border: 1,
        borderColor: 'divider',
      }}
    >
      <Typography
        id="task-trace-heading"
        variant="subtitle2"
        sx={{ mb: 0.75, fontWeight: 700 }}
      >
        任务追溯
      </Typography>
      <Stack spacing={0.5}>
        <Typography variant="caption">
          <b>来源需求：</b>
          {versionLabel}{' '}
          {download ? (
            <a href={download}>下载需求规格</a>
          ) : null}
        </Typography>
        <Typography variant="caption">
          <b>来源设计：</b>
          {handoff?.design_artifact_id || (designVersion ? `设计 V${designVersion}` : '未关联设计')}{' '}
          {designUrl ? <a href={designUrl}>下载设计规格</a> : null}
        </Typography>
        <Typography variant="caption">
          <b>需求编号：</b>
          {ids(node.requirement_ids)}
        </Typography>
        <Typography variant="caption">
          <b>设计模块：</b>
          {ids(node.design_ids)}
        </Typography>
        <Typography variant="caption">
          <b>验收编号：</b>
          {ids(node.acceptance_ids)}
        </Typography>
      </Stack>
      {onLocateSchedule || onOpenExecution ? (
        <Stack direction="row" spacing={1} sx={{ mt: 1 }}>
          {onLocateSchedule ? (
            <Button size="small" variant="outlined" onClick={() => onLocateSchedule(node.id)}>
              定位到甘特图
            </Button>
          ) : null}
          {onOpenExecution ? (
            <Button size="small" variant="outlined" onClick={() => onOpenExecution(node.id)}>
              查看执行结果
            </Button>
          ) : null}
        </Stack>
      ) : null}
    </Box>
  )
}

function NodeInspector({
  controller,
  node,
  onLocateSchedule,
  onOpenExecution,
}: {
  controller: WorkflowGraphController
  node: any
  onLocateSchedule?: (nodeId: string) => void
  onOpenExecution?: (nodeId: string) => void
}) {
  const [form, setForm] = useState({
    name: node.name || '',
    priority: node.priority || 'P1',
    effort: String(node.effort ?? 1),
    module: node.module || '',
    agent: node.agent || '',
    role: node.role || node.agent_role || '',
    description: node.description || '',
    acceptance: node.acceptance || '',
  })
  const [addDependency, setAddDependency] = useState('')
  const dependencies: string[] = node.depends_on || []
  const successors: string[] = node.successors || []
  const computed = controller.computed
  const available = computed.nodes
    .filter(
      (candidate: any) =>
        candidate.id !== node.id && !dependencies.includes(candidate.id),
    )
    .sort(
      (a: any, b: any) =>
        a.order - b.order || String(a.id).localeCompare(String(b.id)),
    )
  const executionTask = controller.execution?.tasks?.[node.id]
  const executionMeta = executionTask
    ? executionStatusMeta(executionTask.status)
    : null
  const executionResult = executionTask?.result
  const executionChecks = Array.isArray(executionResult?.checks)
    ? executionResult?.checks
    : []
  const executionConflicts = Array.isArray(
    (executionTask as { conflicts?: unknown[] } | undefined)?.conflicts,
  )
    ? ((executionTask as { conflicts?: unknown[] }).conflicts || [])
    : []
  const update = (key: keyof typeof form, value: string) =>
    setForm((current) => ({ ...current, [key]: value }))

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    controller.updateNode(node.id, {
      ...form,
      effort: Number(form.effort),
    })
  }

  const remove = () => {
    if (
      window.confirm(
        `确定删除任务「${node.name}」及与其相连的所有依赖吗？`,
      )
    ) {
      controller.deleteNode(node.id)
    }
  }

  return (
    <InspectorShell>
      <Box
        component="form"
        id="node-form"
        autoComplete="off"
        onSubmit={submit}
      >
        <Stack
          direction="row"
          sx={{ justifyContent: 'space-between', alignItems: 'flex-start' }}
        >
          <Box>
            <Typography variant="overline" color="text.secondary">
              编辑任务 · {node.id}
            </Typography>
            <Typography variant="h6" sx={{ fontWeight: 700 }}>
              {node.name}
            </Typography>
          </Box>
          <Button
            size="small"
            variant="text"
            aria-label="关闭编辑"
            onClick={() => controller.clearSelection()}
          >
            ×
          </Button>
        </Stack>
        {controller.readOnly ? (
          <Alert severity="info" sx={{ mt: 1 }}>
            演示案例只读回放：以下内容仅用于查看。
          </Alert>
        ) : null}
        <TaskTrace
          node={node}
          plan={controller.plan}
          onLocateSchedule={onLocateSchedule}
          onOpenExecution={onOpenExecution}
        />
        <TextField
          label="任务名称"
          value={form.name}
          onChange={(event) => update('name', event.target.value)}
          disabled={controller.readOnly}
          required
          fullWidth
          size="small"
          margin="normal"
        />
        <Stack direction="row" spacing={1} sx={{ mt: 1 }}>
          <TextField
            select
            label="优先级"
            value={form.priority}
            onChange={(event) => update('priority', event.target.value)}
            disabled={controller.readOnly}
            size="small"
            sx={{ flex: 1 }}
            slotProps={{ select: { native: true } }}
          >
            <option value="P0">P0 · 必须</option>
            <option value="P1">P1 · 重要</option>
            <option value="P2">P2 · 增强</option>
          </TextField>
          <TextField
            label="工作量（人天）"
            type="number"
            value={form.effort}
            onChange={(event) => update('effort', event.target.value)}
            disabled={controller.readOnly}
            size="small"
            sx={{ width: 125 }}
            slotProps={{ htmlInput: { min: 0.5, max: 15, step: 0.5 } }}
          />
          <TextField
            label="所属模块"
            value={form.module}
            onChange={(event) => update('module', event.target.value)}
            disabled={controller.readOnly}
            size="small"
            sx={{ flex: 1 }}
          />
        </Stack>
        <TextField
          select
          label="承接 Agent"
          value={form.agent}
          onChange={(event) => update('agent', event.target.value)}
          disabled={controller.readOnly}
          fullWidth
          size="small"
          margin="normal"
          slotProps={{ select: { native: true } }}
        >
          {controller.agentsCatalog.map((agent) => (
            <option key={agent.id} value={agent.id}>
              {agent.icon} {agent.name}
            </option>
          ))}
        </TextField>
        <TextField
          label="职责 / 分工"
          value={form.role}
          onChange={(event) => update('role', event.target.value)}
          disabled={controller.readOnly}
          fullWidth
          size="small"
          margin="normal"
        />
        <TextField
          label="任务描述"
          value={form.description}
          onChange={(event) => update('description', event.target.value)}
          disabled={controller.readOnly}
          fullWidth
          multiline
          minRows={2}
          size="small"
          margin="normal"
        />
        <TextField
          label="验收标准"
          value={form.acceptance}
          onChange={(event) => update('acceptance', event.target.value)}
          disabled={controller.readOnly}
          fullWidth
          multiline
          minRows={2}
          size="small"
          margin="normal"
        />
        <Divider sx={{ my: 1.5 }} />
        <Typography variant="subtitle2" sx={{ fontWeight: 700 }}>
          前置依赖（{dependencies.length}）
        </Typography>
        <Stack
          direction="row"
          spacing={0.5}
          useFlexGap
          sx={{ mt: 1, flexWrap: 'wrap' }}
        >
          {dependencies.length ? (
            dependencies.map((id) => (
              <Chip
                key={id}
                size="small"
                label={`${id} ×`}
                onClick={() => controller.selectNode(id)}
                onDelete={
                  controller.readOnly
                    ? undefined
                    : () => controller.removeEdge(id, node.id)
                }
              />
            ))
          ) : (
            <Typography variant="body2" color="text.secondary">
              无前置任务
            </Typography>
          )}
        </Stack>
        {!controller.readOnly ? (
          <TextField
            select
            label="添加前置依赖"
            value={addDependency}
            onChange={(event) => {
              const source = event.target.value
              if (!source) return
              controller.addEdge(source, node.id)
              setAddDependency('')
            }}
            fullWidth
            size="small"
            margin="normal"
            slotProps={{ select: { native: true } }}
          >
            <option value="">＋ 添加…</option>
            {available.map((candidate: any) => (
              <option key={candidate.id} value={candidate.id}>
                {candidate.id} · {String(candidate.name).slice(0, 18)}
              </option>
            ))}
          </TextField>
        ) : null}
        <Typography variant="subtitle2" sx={{ mt: 1.5, fontWeight: 700 }}>
          后继任务（{successors.length}）
        </Typography>
        <Stack
          direction="row"
          spacing={0.5}
          useFlexGap
          sx={{ mt: 1, flexWrap: 'wrap' }}
        >
          {successors.length ? (
            successors.map((id) => (
              <Chip
                key={id}
                size="small"
                label={`${id} ×`}
                onClick={() => controller.selectNode(id)}
                onDelete={
                  controller.readOnly
                    ? undefined
                    : () => controller.removeEdge(node.id, id)
                }
              />
            ))
          ) : (
            <Typography variant="body2" color="text.secondary">
              无后继任务
            </Typography>
          )}
        </Stack>
        <Divider sx={{ my: 1.5 }} />
        <Box
          sx={{
            display: 'grid',
            gridTemplateColumns: 'repeat(2, minmax(0, 1fr))',
            gap: 1,
          }}
        >
          <MetaItem label="执行阶段" value={String(node.stage || '-')} />
          <MetaItem label="层级" value={`第 ${(node.level ?? 0) + 1} 层`} />
          <MetaItem
            label={node.scheduled_start != null ? 'HEFT 排期' : 'CPM 估算'}
            value={`第 ${fmt(node.scheduled_start ?? node.earliest_start)}–${fmt(
              node.scheduled_finish ?? node.earliest_finish,
            )} 天`}
          />
          <MetaItem
            label="CPM 时差"
            value={`${fmt(node.slack)} 天${node.cpm_critical ? ' · CPM 关键' : ''}`}
          />
          <MetaItem
            label={node.scheduled_start != null ? '关键链' : '关键路径'}
            value={node.schedule_critical ? '是' : '否'}
          />
          <MetaItem label="等待原因" value={node.wait_reason || '无'} />
        </Box>
        {!controller.readOnly ? (
          <Stack direction="row" spacing={1} sx={{ mt: 1.5 }}>
            <Button type="submit" size="small" variant="contained">
              保存修改
            </Button>
            <Button
              size="small"
              variant="outlined"
              onClick={() => controller.clearSelection()}
            >
              取消
            </Button>
            <Button size="small" color="error" variant="outlined" onClick={remove}>
              删除任务
            </Button>
          </Stack>
        ) : null}
        <Typography
          variant="caption"
          color="text.secondary"
          sx={{ mt: 1, display: 'block' }}
        >
          保存后立即更新流程图、分层与底层 JSON；顶部「保存」可写入服务端。
        </Typography>
        {executionTask && executionMeta ? (
          <Box
            component="details"
            sx={{
              mt: 1.5,
              p: 1.25,
              borderRadius: 2,
              border: 1,
              borderColor: 'divider',
              bgcolor: '#f8fafc',
            }}
          >
            <summary>
              执行结果 · {executionMeta.icon} {executionMeta.label}（默认隐藏，点击展开）
            </summary>
            <Typography variant="body2" sx={{ mt: 1 }}>
              {executionTask.result?.summary || '该任务暂无执行结果。'}
            </Typography>
            {executionResult?.output ? (
              <Typography
                variant="caption"
                color="text.secondary"
                sx={{ mt: 0.5, display: 'block', whiteSpace: 'pre-wrap' }}
              >
                {executionResult.output}
              </Typography>
            ) : null}
            {executionResult?.artifacts?.length ? (
              <Typography variant="caption" color="text.secondary" sx={{ mt: 0.5, display: 'block' }}>
                产物：{executionResult.artifacts.join('、')}
              </Typography>
            ) : null}
            {executionChecks.length ? (
              <Box component="ul" sx={{ pl: 2.5, mt: 0.5, mb: 0 }}>
                {executionChecks.map((check: any, index: number) => (
                  <li key={`${check.item || 'check'}-${index}`}>
                    <Typography
                      variant="caption"
                      color={check.passed ? 'success.main' : 'error.main'}
                    >
                      {check.passed ? '✓' : '×'} {check.item}
                    </Typography>
                  </li>
                ))}
              </Box>
            ) : null}
            {executionConflicts.length ? (
              <Box component="ul" sx={{ pl: 2.5, mt: 0.5, mb: 0 }}>
                {executionConflicts.map((conflict, index) => (
                  <li key={index}>
                    <Typography variant="caption" color="text.secondary">
                      第 {(conflict as any).attempt ?? index + 1} 次：
                      {(conflict as any).message || ''}
                    </Typography>
                  </li>
                ))}
              </Box>
            ) : null}
            {executionTask.result?.error ? (
              <Typography variant="body2" color="error">
                {executionTask.result.error}
              </Typography>
            ) : null}
          </Box>
        ) : null}
      </Box>
    </InspectorShell>
  )
}

function EdgeInspector({
  controller,
  edge,
}: {
  controller: WorkflowGraphController
  edge: any
}) {
  const from = controller.computed.nodeMap.get(edge.from)
  const to = controller.computed.nodeMap.get(edge.to)
  return (
    <InspectorShell>
      <Stack
        direction="row"
        sx={{ justifyContent: 'space-between', alignItems: 'flex-start' }}
      >
        <Box>
          <Typography variant="overline" color="text.secondary">
            编辑连线 · {edge.id}
          </Typography>
          <Typography variant="h6" sx={{ fontWeight: 700 }}>
            {edge.from} → {edge.to}
          </Typography>
        </Box>
        <Button
          size="small"
          variant="text"
          aria-label="关闭"
          onClick={() => controller.clearSelection()}
        >
          ×
        </Button>
      </Stack>
      <Stack
        direction="row"
        spacing={1}
        sx={{ mt: 1.5, alignItems: 'center' }}
      >
        <Button
          size="small"
          variant="outlined"
          onClick={() => controller.selectNode(edge.from)}
        >
          {from?.name || edge.from}
        </Button>
        <Typography>→</Typography>
        <Button
          size="small"
          variant="outlined"
          onClick={() => controller.selectNode(edge.to)}
        >
          {to?.name || edge.to}
        </Button>
      </Stack>
      <Box
        sx={{
          mt: 1.5,
          display: 'grid',
          gridTemplateColumns: 'repeat(2, minmax(0, 1fr))',
          gap: 1,
        }}
      >
        <MetaItem
          label="连线类型"
          value={EDGE_KIND_LABEL[edge.kind] || '交付依赖'}
        />
        <MetaItem label="关键链" value={edge.critical ? '是' : '否'} />
        <MetaItem label="起点 Agent" value={from?.agent_name || '-'} />
        <MetaItem label="终点 Agent" value={to?.agent_name || '-'} />
      </Box>
      {edge.label ? (
        <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
          说明：{edge.label}
        </Typography>
      ) : null}
      <Stack direction="row" spacing={1} sx={{ mt: 1.5 }}>
        {!controller.readOnly ? (
          <Button
            size="small"
            color="error"
            variant="outlined"
            onClick={() =>
              controller.removeEdge(
                edge.from,
                edge.to,
                `已删除连线 ${edge.from} → ${edge.to}`,
              )
            }
          >
            删除连线
          </Button>
        ) : null}
        <Button
          size="small"
          variant="outlined"
          onClick={() => controller.clearSelection()}
        >
          关闭
        </Button>
      </Stack>
      <Typography
        variant="caption"
        color="text.secondary"
        sx={{ mt: 1, display: 'block' }}
      >
        删除连线后，图层级与关键路径会自动重算。
      </Typography>
    </InspectorShell>
  )
}

export function GraphInspector({
  controller,
  onAddNode,
  onFit,
  onLocateSchedule,
  onOpenExecution,
}: {
  controller: WorkflowGraphController
  onAddNode: () => void
  onFit: () => void
  onLocateSchedule?: (nodeId: string) => void
  onOpenExecution?: (nodeId: string) => void
}) {
  useWorkflowGraphController(controller)
  if (controller.selectedEdgeId) {
    const edge = controller.computed.edgeMap.get(controller.selectedEdgeId)
    if (edge) return <EdgeInspector controller={controller} edge={edge} />
  }
  if (controller.selectedNodeId) {
    const node = controller.computed.nodeMap.get(controller.selectedNodeId)
    if (node) {
      return (
        <NodeInspector
          key={node.id}
          controller={controller}
          node={node}
          onLocateSchedule={onLocateSchedule}
          onOpenExecution={onOpenExecution}
        />
      )
    }
  }
  return <OverviewInspector controller={controller} onAddNode={onAddNode} onFit={onFit} />
}
