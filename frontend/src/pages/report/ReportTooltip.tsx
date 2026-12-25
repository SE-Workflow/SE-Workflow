import {
  useCallback,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import type {
  OrchestrationReportData,
  ReportAssignment,
} from '../../api/orchestrationReport'
import { TaskTooltipContent } from './TaskTooltipContent'

export interface TooltipEvent {
  clientX?: number
  clientY?: number
}

export interface ReportTooltipApi {
  showTask: (id: string, event?: TooltipEvent) => void
  showWait: (text: string, event?: TooltipEvent) => void
  move: (event?: TooltipEvent) => void
  hide: () => void
}

type TooltipState =
  | { kind: 'task'; id: string }
  | { kind: 'wait'; text: string }
  | null

export function useReportTooltip(
  data: OrchestrationReportData,
  assignments: Record<string, ReportAssignment>,
): { api: ReportTooltipApi; element: ReactNode } {
  const [state, setState] = useState<TooltipState>(null)
  const tooltipRef = useRef<HTMLDivElement>(null)

  const place = useCallback((event?: TooltipEvent) => {
    const element = tooltipRef.current
    if (!element) return
    const clientX = event?.clientX
    const clientY = event?.clientY
    let left = clientX != null ? clientX + 16 : 24
    let top = clientY != null ? clientY + 16 : 96
    if (clientX != null && left + 320 > window.innerWidth) left = clientX - 330
    if (clientY != null && top + 200 > window.innerHeight) {
      top = window.innerHeight - 210
    }
    element.style.left = `${left}px`
    element.style.top = `${top}px`
  }, [])

  const api = useMemo<ReportTooltipApi>(
    () => ({
      showTask: (id, event) => {
        setState({ kind: 'task', id })
        place(event)
      },
      showWait: (text, event) => {
        setState({ kind: 'wait', text })
        place(event)
      },
      move: (event) => {
        place(event)
      },
      hide: () => setState(null),
    }),
    [place],
  )

  const element = (
    <div
      id="tooltip"
      ref={tooltipRef}
      style={{ display: state ? 'block' : 'none' }}
    >
      {state?.kind === 'task' ? (
        <TaskTooltipContent
          data={data}
          id={state.id}
          assignment={assignments[state.id]}
        />
      ) : null}
      {state?.kind === 'wait' ? (
        <>
          <div className="tt-title">等待原因</div>
          <div className="tt-row">
            <span className="tt-v">{state.text}</span>
          </div>
        </>
      ) : null}
    </div>
  )

  return { api, element }
}
