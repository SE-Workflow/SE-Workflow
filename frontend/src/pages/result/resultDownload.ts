export function downloadPlanJson(
  plan: Record<string, any>,
  planId: string,
) {
  const text = JSON.stringify(plan, null, 2)
  const blob = new Blob([text], {
    type: 'application/json;charset=utf-8',
  })
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `se-workflow-plan-${planId}.json`
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  URL.revokeObjectURL(url)
}
