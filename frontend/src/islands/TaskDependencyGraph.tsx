import {
  Background,
  MarkerType,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  type Edge,
  type Node,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import {
  Box,
  Button,
  Stack,
  Typography,
} from '@mui/material'
import type { TaskPlan } from '../api/taskDecomposition'

interface Props {
  taskPlan: TaskPlan
  onOpenTask: (taskId: string) => void
}

function GraphView({ taskPlan, onOpenTask }: Props) {
  const flow = useReactFlow()
  const tasks: any[] = taskPlan.tasks || []
  const dependencies = taskPlan.dependencies || {}
  const levels: Record<string, number> = dependencies.levels || {}
  const criticalPath: string[] = dependencies.critical_path || []
  const criticalNodes = new Set(criticalPath)
  const criticalParent = new Map(
    criticalPath.slice(1).map((id, index) => [id, criticalPath[index]]),
  )
  const taskById = new Map(tasks.map((task) => [task.task_id, task]))
  const columns = new Map<number, string[]>()
  for (const task of tasks) {
    const level = Number(levels[task.task_id] ?? 0)
    if (!columns.has(level)) columns.set(level, [])
    columns.get(level)?.push(task.task_id)
  }

  const nodes: Node[] = tasks.map((task) => {
    const level = Number(levels[task.task_id] ?? 0)
    const column = columns.get(level) || []
    const index = column.indexOf(task.task_id)
    return {
      id: task.task_id,
      position: {
        x: level * 235,
        y: (index - (column.length - 1) / 2) * 105,
      },
      data: {
        label: (
          <Box sx={{ textAlign: 'left', maxWidth: 188 }}>
            <Typography
              component="span"
              sx={{
                display: 'block',
                fontSize: 12,
                fontWeight: 800,
                color: criticalNodes.has(task.task_id) ? '#0f766e' : '#1565c0',
              }}
            >
              {task.task_id}
            </Typography>
            <Typography
              component="span"
              sx={{
                display: 'block',
                mt: 0.25,
                color: '#26344d',
                fontSize: 12,
                lineHeight: 1.45,
              }}
            >
              {task.title}
            </Typography>
          </Box>
        ),
      },
      style: {
        width: 210,
        padding: 8,
        borderRadius: 12,
        border: `1px solid ${criticalNodes.has(task.task_id) ? '#0f766e' : '#cbd5e1'}`,
        background: criticalNodes.has(task.task_id) ? '#f0fdfa' : '#ffffff',
        boxShadow: '0 4px 12px rgba(15, 23, 42, .06)',
      },
      draggable: false,
    }
  })

  const edges: Edge[] = (dependencies.edges || [])
    .filter(
      (edge: any) =>
        taskById.has(edge.source) && taskById.has(edge.target),
    )
    .map((edge: any) => {
      const critical = criticalParent.get(edge.target) === edge.source
      return {
        id: `${edge.source}-${edge.target}`,
        source: edge.source,
        target: edge.target,
        markerEnd: {
          type: MarkerType.ArrowClosed,
          color: critical ? '#0f766e' : '#94a3b8',
        },
        style: {
          stroke: critical ? '#0f766e' : '#94a3b8',
          strokeWidth: critical ? 2.2 : 1.2,
        },
      }
    })

  return (
    <>
      <Box
        sx={{
          display: 'flex',
          flexWrap: 'wrap',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: 1,
          mb: 1.5,
        }}
      >
        <Typography variant="body2" color="text.secondary">
          <Box
            component="span"
            sx={{
              display: 'inline-block',
              width: 28,
              height: 0,
              mr: 1,
              verticalAlign: 'middle',
              borderTop: '2px solid #0f766e',
            }}
          />
          关键路径 · 点击节点打开任务详情
        </Typography>
        <Stack direction="row" spacing={1}>
          <Button
            size="small"
            variant="outlined"
            onClick={() => void flow.zoomIn({ duration: 120 })}
          >
            放大
          </Button>
          <Button
            size="small"
            variant="outlined"
            onClick={() => void flow.zoomOut({ duration: 120 })}
          >
            缩小
          </Button>
          <Button
            size="small"
            variant="outlined"
            onClick={() => void flow.fitView({ duration: 120 })}
          >
            查看全图
          </Button>
        </Stack>
      </Box>
      <Box
        id="decomposition-graph-canvas"
        sx={{
          height: 390,
          border: 1,
          borderColor: 'divider',
          borderRadius: 2,
          overflow: 'hidden',
          bgcolor: '#f8fafc',
        }}
      >
        <ReactFlow
          nodes={nodes}
          edges={edges}
          minZoom={0.2}
          maxZoom={1.8}
          fitView
          fitViewOptions={{ padding: 0.2 }}
          nodesDraggable={false}
          nodesConnectable={false}
          edgesFocusable={false}
          onNodeClick={(_, node) => onOpenTask(node.id)}
        >
          <Background gap={18} size={1} color="#dbe4ef" />
        </ReactFlow>
      </Box>
      <Box component="details" sx={{ mt: 1.5 }}>
        <summary>查看任务依赖关系表</summary>
        <Box component="ul" sx={{ m: 0, mt: 1, pl: 2.5 }}>
          {tasks.map((task) => (
            <li key={task.task_id}>
              <Button
                size="small"
                sx={{ px: 0, textTransform: 'none' }}
                onClick={() => onOpenTask(task.task_id)}
              >
                {task.task_id} · {task.title}
              </Button>
              <Typography
                component="span"
                variant="caption"
                color="text.secondary"
                sx={{ ml: 1 }}
              >
                前置任务{' '}
                {task.dependencies?.length
                  ? task.dependencies.join('、')
                  : '无'}
              </Typography>
            </li>
          ))}
        </Box>
      </Box>
    </>
  )
}

export function TaskDependencyGraph(props: Props) {
  return (
    <ReactFlowProvider>
      <GraphView {...props} />
    </ReactFlowProvider>
  )
}
