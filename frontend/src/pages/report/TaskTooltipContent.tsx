import type {
  OrchestrationReportData,
  ReportAssignment,
} from '../../api/orchestrationReport'
import { taskName, taskTooltipRows } from './reportModel'

export function TaskTooltipContent({
  data,
  id,
  assignment,
}: {
  data: OrchestrationReportData
  id: string
  assignment?: ReportAssignment
}) {
  const rows = taskTooltipRows(data, id, assignment)
  return (
    <>
      <div className="tt-title">
        {id} · {taskName(data, id)}
      </div>
      {rows.map(([label, value]) => (
        <div className="tt-row" key={label}>
          <span className="tt-k">{label}</span>
          <span className="tt-v">{value}</span>
        </div>
      ))}
    </>
  )
}
