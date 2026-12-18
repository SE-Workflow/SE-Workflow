import { useSyncExternalStore } from 'react'
import type { WorkflowGraphController } from './WorkflowGraphController'

export function useWorkflowGraphController(
  controller: WorkflowGraphController,
): WorkflowGraphController {
  useSyncExternalStore(
    controller.subscribe,
    controller.getVersion,
    controller.getVersion,
  )
  return controller
}
