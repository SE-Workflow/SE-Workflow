import { useEffect, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { Button, Stack } from '@mui/material'
import type { WorkflowGraphController } from '../../islands/graph/WorkflowGraphController'
import { useWorkflowGraphController } from '../../islands/graph/useWorkflowGraphController'

function HeaderActionsPortal({ children }: { children: ReactNode }) {
  const [slot, setSlot] = useState<HTMLElement | null>(null)

  useEffect(() => {
    const target = document.getElementById('page-actions-slot')
    if (target) {
      // oxlint-disable-next-line react/set-state-in-effect
      setSlot(target)
    }
  }, [])

  if (!slot) return null
  return createPortal(children, slot)
}

export function ResultHeaderActions({
  controller,
  onOpenJson,
  onExport,
  onSave,
}: {
  controller: WorkflowGraphController
  onOpenJson: () => void
  onExport: () => void
  onSave: () => void
}) {
  useWorkflowGraphController(controller)
  return (
    <HeaderActionsPortal>
      <Stack direction="row" spacing={1} sx={{ alignItems: 'center' }}>
        <Button
          size="small"
          variant="outlined"
          title="查看底层 JSON"
          onClick={onOpenJson}
        >
          JSON
        </Button>
        <Button
          size="small"
          variant="outlined"
          title="导出方案 JSON"
          onClick={onExport}
        >
          导出
        </Button>
        <Button
          size="small"
          variant="contained"
          title="保存到服务端"
          disabled={controller.readOnly || controller.saving}
          onClick={onSave}
        >
          {controller.saving ? '保存中…' : '保存'}
        </Button>
      </Stack>
    </HeaderActionsPortal>
  )
}
