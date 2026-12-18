import { MarkerType, type Edge, type Node } from '@xyflow/react'
import { executionStatusMeta } from '../executionMeta'
import type { WorkflowGraphController } from './WorkflowGraphController'

const CRITICAL_COLOR = '#ef4444'
const AGENT_COLORS_FALLBACK = '#64748b'

const EDGE_STYLE: Record<
  string,
  { dashed: boolean; dotted: boolean }
> = {
  dependency: { dashed: false, dotted: false },
  flow: { dashed: true, dotted: false },
  review: { dashed: true, dotted: true },
}

function tint(hex: string | undefined, alpha: number): string {
  const match = /^#?([a-f\d]{6})$/i.exec(String(hex || ''))
  if (!match) return `rgba(100, 116, 139, ${alpha})`
  const value = parseInt(match[1], 16)
  return `rgba(${(value >> 16) & 255}, ${(value >> 8) & 255}, ${value & 255}, ${alpha})`
}

function truncate(text: unknown, length: number): string {
  const chars = Array.from(String(text || ''))
  return chars.length > length
    ? `${chars.slice(0, length - 1).join('')}…`
    : chars.join('')
}

function nodeTitle(node: any): string {
  return [
    `${node.id} · ${node.name}`,
    `${node.agent_icon || '•'} ${node.agent_name} · ${node.priority} · ${node.effort} 人日`,
    node.module ? `模块：${node.module}` : '',
  ]
    .filter(Boolean)
    .join('\n')
}

export function buildGraphElements(controller: WorkflowGraphController): {
  nodes: Node[]
  edges: Edge[]
} {
  const computed = controller.computed
  if (!computed) return { nodes: [], edges: [] }

  const selectingNode = controller.selectedNodeId
  const selectingEdge = controller.selectedEdgeId
  const hasSelection = Boolean(selectingNode || selectingEdge)
  const related = selectingNode
    ? controller.collectRelated(selectingNode)
    : new Set<string>()

  const nodes: Node[] = []
  computed.nodes.forEach((node: any) => {
    if (controller.visibleMap.get(node.id) === false) return
    const executionTask = controller.execution?.tasks?.[node.id]
    const execMeta = executionTask
      ? executionStatusMeta(executionTask.status)
      : null
    const showExec = Boolean(
      executionTask && executionTask.status !== 'pending' && execMeta,
    )
    const isCritical = Boolean(controller.showCritical && node.critical)
    const agentColor = node.agent_color || AGENT_COLORS_FALLBACK
    const selected = node.id === selectingNode
    const faded = hasSelection && !related.has(node.id)
    const background = faded
      ? '#f8fafc'
      : showExec
        ? execMeta?.background
        : tint(agentColor, 0.1)
    const border = faded
      ? '#e2e8f0'
      : showExec
        ? execMeta?.border
        : isCritical
          ? CRITICAL_COLOR
          : agentColor
    const borderWidth = selected
      ? 4
      : executionTask?.status === 'running'
        ? 3.5
        : isCritical
          ? 3
          : 1.8
    const statusPrefix =
      execMeta && executionTask?.status !== 'pending'
        ? `${execMeta.icon} `
        : ''
    const labelColor = faded ? '#94a3b8' : '#1e293b'
    nodes.push({
      id: node.id,
      position: {
        x: Number.isFinite(node.x) ? node.x : 0,
        y: Number.isFinite(node.y) ? node.y : 0,
      },
      data: {
        label: (
          <div
            title={nodeTitle(node)}
            style={{
              width: '100%',
              textAlign: 'center',
              color: labelColor,
              fontSize: 12.5,
              lineHeight: 1.45,
            }}
          >
            <div style={{ fontWeight: 700 }}>
              {statusPrefix}
              {node.id} · {truncate(node.name, 14)}
            </div>
            <div
              style={{
                marginTop: 2,
                color: faded ? '#cbd5e1' : '#64748b',
                fontSize: 11,
              }}
            >
              {node.agent_icon || '•'} {node.agent_name}
            </div>
          </div>
        ),
      },
      style: {
        width: 210,
        padding: '9px 12px',
        borderRadius: 10,
        border: `${borderWidth}px solid ${border}`,
        background,
        boxShadow: '0 4px 12px rgba(15, 23, 42, .09)',
        cursor: controller.linkMode
          ? 'crosshair'
          : controller.readOnly
            ? 'default'
            : 'grab',
      },
      draggable: !controller.readOnly,
    })
  })

  const edges: Edge[] = []
  computed.edges.forEach((edge: any) => {
    if (
      controller.visibleMap.get(edge.from) === false ||
      controller.visibleMap.get(edge.to) === false
    ) {
      return
    }
    const active = selectingEdge
      ? edge.id === selectingEdge
      : Boolean(
          selectingNode &&
            related.has(edge.from) &&
            related.has(edge.to),
        )
    if (
      !hasSelection &&
      controller.essentialOnly &&
      !edge.essential
    ) {
      return
    }
    if (
      hasSelection &&
      !active &&
      controller.essentialOnly &&
      !edge.essential
    ) {
      return
    }
    const faded = hasSelection && !active
    const critical = Boolean(controller.showCritical && edge.critical)
    const kind = EDGE_STYLE[edge.kind] || EDGE_STYLE.dependency
    const stroke = faded
      ? '#e2e8f0'
      : critical
        ? CRITICAL_COLOR
        : '#b9c5d8'
    edges.push({
      id: edge.id,
      source: edge.from,
      target: edge.to,
      type: 'default',
      style: {
        stroke,
        strokeWidth: faded ? 1 : critical ? 2.4 : 1.25,
        strokeDasharray: kind.dotted
          ? '2 4'
          : kind.dashed
            ? '6 4'
            : undefined,
      },
      markerEnd: {
        type: MarkerType.ArrowClosed,
        color: stroke,
        width: 16,
        height: 16,
      },
    })
  })

  return { nodes, edges }
}
