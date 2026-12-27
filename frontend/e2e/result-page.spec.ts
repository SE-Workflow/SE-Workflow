import { expect, test } from '@playwright/test'

const M5_ID = 'p70f8739f2c224cb4adfe83dd09605cec'

test.describe('React result page shell', () => {
  test('shows the offline notice for a legacy 32-char V1 plan id', async ({
    page,
  }) => {
    await page.goto('/result/fd30a41e79c4db9bf05c9b7e34f2cc41')

    await expect(
      page.getByRole('heading', { level: 1, name: '旧版任务计划已下线' }),
    ).toBeVisible()
    await expect(page.getByRole('alert')).toContainText(
      '旧版 V1 任务计划（计划号 fd30a41e79c4db9bf05c9b7e34f2cc41）已停止访问',
    )
    await expect(
      page.getByRole('link', { name: '前往任务分解与编排' }),
    ).toHaveAttribute('href', '/tools/planner')
  })

  test('renders the M5 V2 workbench for p-prefixed workflow ids', async ({
    page,
  }) => {
    const workflowState = {
      id: M5_ID,
      sequence: 2,
      revision: 1,
      status: 'awaiting_approval',
      source: { project_name: '示例项目', requirements: {}, files: {} },
      agents: {},
      graph: { modules: [], work_packages: [], tasks: [], dependencies: [] },
      stages: {},
      plan: {
        schedule: {
          order: [],
          parallel: [],
          phases: {},
          assignments: [],
          makespan: 0,
          total_person_days: 0,
          critical_length: 0,
        },
        critical_path: [],
        resource_plan: {
          agents: {},
          bottlenecks: [],
          conflicts: [],
          utilization: {},
        },
        documents: { tasks_md: '', orchestration_md: '' },
        lifecycle: { state: 'awaiting_approval', frozen: false },
      },
      history: [],
      calls: [],
      warnings: [],
    }
    await page.route('**/api/v1/task-plans/workflows/contract', (route) =>
      route.fulfill({
        json: { ok: true, data: { stages: {}, order: [], actions: {} } },
      }),
    )
    await page.route(`**/api/v1/task-plans/workflows/${M5_ID}`, (route) =>
      route.fulfill({ json: { ok: true, data: workflowState } }),
    )
    await page.route('**/api/planner/context', (route) =>
      route.fulfill({ json: { plans: [] } }),
    )

    await page.goto(`/result/${M5_ID}`)

    await expect(page.getByText('发布审批待处理')).toBeVisible()
    await page.getByRole('button', { name: '关闭弹窗' }).click()

    await expect(
      page.getByRole('heading', { level: 1, name: '示例项目' }),
    ).toBeVisible()
    await expect(page.getByText('M5 V2 · 正式任务图工作台')).toBeVisible()
  })
})
