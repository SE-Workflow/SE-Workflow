import { useEffect, useMemo, useSyncExternalStore } from 'react'
import {
  Background,
  Controls,
  ReactFlow,
  useNodesState,
  type ReactFlowInstance,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { Box } from '@mui/material'
import { buildGraphElements } from './graphPresentation'
import type { WorkflowGraphController } from './WorkflowGraphController'

export function WorkflowGraphCanvas({
  controller,
  height = 'clamp(580px, 92vh, 1000px)',
  onInit,
}: {
  controller: WorkflowGraphController
  height?: number | string
  onInit?: (instance: ReactFlowInstance) => void
}) {
  const version = useSyncExternalStore(
    controller.subscribe,
    controller.getVersion,
    controller.getVersion,
  )
  const elements = useMemo(
    () => {
      void version
      return buildGraphElements(controller)
    },
    [controller, version],
  )
  const [nodes, setNodes, onNodesChange] = useNodesState(elements.nodes)

  useEffect(() => {
    setNodes(elements.nodes)
  }, [elements.nodes, setNodes])

  return (
    <Box
      id="workflow-graph"
      aria-label="工作流程图"
      sx={{
        width: '100%',
        height,
        border: 1,
        borderColor: 'divider',
        borderRadius: 2,
        overflow: 'hidden',
        bgcolor: '#f8fafc',
      }}
    >
      <ReactFlow
        nodes={nodes}
        edges={elements.edges}
        fitView
        fitViewOptions={{ padding: 0.18 }}
        minZoom={0.15}
        maxZoom={2}
        nodesDraggable={!controller.readOnly}
        nodesConnectable={false}
        elementsSelectable={false}
        deleteKeyCode={null}
        proOptions={{ hideAttribution: true }}
        onInit={onInit}
        onNodesChange={onNodesChange}
        onNodeClick={(_, node) => {
          if (controller.linkMode) {
            controller.handleLinkClick(node.id)
            return
          }
          controller.selectNode(node.id)
        }}
        onNodeDragStop={(_, node) =>
          controller.setNodePosition(node.id, node.position.x, node.position.y)
        }
        onEdgeClick={(_, edge) => {
          if (!controller.linkMode) controller.selectEdge(edge.id)
        }}
        onPaneClick={() => {
          if (!controller.linkMode) controller.clearSelection()
        }}
      >
        <Background gap={18} size={1} color="#dbe4ef" />
        <Controls showInteractive={false} />
      </ReactFlow>
    </Box>
  )
}
