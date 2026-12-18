import { useSyncExternalStore } from 'react'
import { Background, Controls, ReactFlow } from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { Box } from '@mui/material'
import { buildGraphElements } from './graphPresentation'
import type { WorkflowGraphController } from './WorkflowGraphController'

export function WorkflowGraphCanvas({
  controller,
  height = 640,
}: {
  controller: WorkflowGraphController
  height?: number | string
}) {
  useSyncExternalStore(
    controller.subscribe,
    controller.getVersion,
    controller.getVersion,
  )
  const { nodes, edges } = buildGraphElements(controller)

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
        edges={edges}
        fitView
        fitViewOptions={{ padding: 0.18 }}
        minZoom={0.15}
        maxZoom={2}
        nodesDraggable={false}
        nodesConnectable={false}
        elementsSelectable={false}
        onNodeClick={(_, node) => controller.selectNode(node.id)}
        onEdgeClick={(_, edge) => controller.selectEdge(edge.id)}
        onPaneClick={() => controller.clearSelection()}
      >
        <Background gap={18} size={1} color="#dbe4ef" />
        <Controls showInteractive={false} />
      </ReactFlow>
    </Box>
  )
}
