import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp } from '../../test/render'

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

const SAMPLE_ID = 'p70f8739f2c224cb4adfe83dd09605cec'

const sampleWorkflow = {
  id: SAMPLE_ID,
  sequence: 9,
  revision: 5,
  status: 'awaiting_approval',
  origin: 'provider',
  generated: true,
  source: {
    project_name: '1220-01',
    source_version: 'd651cd5f03ba6864',
    requirements: {
      'req-1': { name: '规则1', statement: '说明', acceptance: { 'ac-1': '通过' } },
    },
    files: { 'design4.md': '# Design\n' },
  },
  agents: {
    'core-engineer': { id: 'core-engineer', name: 'Core Engineer', role: 'core-engineer', capacity: 1, efficiency: 1 },
  },
  graph: {
    modules: [{ module_id: 'M1', name: '核心模块' }],
    work_packages: [{ module_id: 'M1', work_package_id: 'WP1', name: '核心工作包' }],
    tasks: [
      {
        task_id: 'T1',
        task_name: '初始化工程骨架',
        task_description: '搭建静态 SPA 脚手架',
        module_id: 'M1',
        work_package_id: 'WP1',
        task_phase: '开发',
        priority: 'P0',
        task_inputs: ['设计文档'],
        task_outputs: ['工程骨架'],
        deliverables: ['工程骨架'],
        acceptance_criteria: ['构建通过'],
        verification_method: 'npm run build',
        estimated_effort_person_days: 1.5,
        owner_role: 'core-engineer',
        suggested_agent: 'core-engineer',
        requirement_ids: ['req-1'],
        design_ids: ['design.md#Decisions'],
        acceptance_ids: ['ac-1'],
        source_refs: [{ source_file: 'design4.md', line: 10, quote: '静态前端' }],
      },
    ],
    dependencies: [],
  },
  stages: {
    dag: { stage_id: 'dag', stage_name: '依赖校验', status: 'passed', validation_result: { order: ['T1'] } },
    trace: { stage_id: 'trace', stage_name: '追溯校验', status: 'passed', validation_result: { covered: 1, quotes: 1 } },
    openspec: { stage_id: 'openspec', stage_name: 'OpenSpec', status: 'passed', validation_result: { valid: true } },
  },
  stage_flow: {
    schema_version: '1.0.0',
    coverage_summary: { total_stages: 15, covered_stages: 1, mapped_tasks: 1, total_effort_person_days: 1.5 },
    nodes: [{ node_type: 'task', task_id: 'T1', stage_key: 's4', mapping_reason: '工程初始化' }],
    stages: Array.from({ length: 15 }, (_, idx) => ({
      stage_key: `s${idx + 1}`,
      order: idx + 1,
      label: idx === 3 ? '环境与基础设施' : `阶段 ${idx + 1}`,
      status: idx === 3 ? 'covered' : 'template_only',
      summary: '阶段概述',
      summary_note: '阶段说明',
      depends_on: idx > 0 ? [`s${idx}`] : [],
      task_ids: idx === 3 ? ['T1'] : [],
      task_count: idx === 3 ? 1 : 0,
      total_effort_person_days: idx === 3 ? 1.5 : 0,
      is_critical: idx === 3,
    })),
  },
  plan: {
    schedule: {
      order: ['T1'],
      parallel: [],
      phases: { 阶段1: ['T1'] },
      assignments: [{ task_id: 'T1', agent_id: 'core-engineer', start: 0, finish: 1.5, start_date: '2026-12-21', finish_date: '2026-12-22' }],
      makespan: 45.5,
      total_person_days: 77.5,
      critical_length: 26,
      completion_date: '2027-02-22',
      calendar_days: 64,
      scheduler_strategy: 'earliest_first',
    },
    critical_path: ['T1'],
    resource_plan: {
      agents: { 'core-engineer': { id: 'core-engineer', name: 'Core Engineer', role: 'core-engineer', capacity: 1, efficiency: 1 } },
      bottlenecks: ['core-engineer'],
      conflicts: [],
      utilization: { 'core-engineer': 0.5 },
    },
    documents: {
      tasks_md: '# Tasks\n## 1. 总览\n- T1 初始化工程骨架\n',
      orchestration_md: '# Task Orchestration\n## 1. 排期\n- 45.5 工作日\n',
    },
    lifecycle: { state: 'awaiting_approval', frozen: false },
  },
  history: [{ sequence: 9, revision: 5, action: 'confirm', actor: 'tester', at: '2026-12-20', reason: '确认排期' }],
  calls: [],
  warnings: [],
}

describe('M5WorkbenchPage', () => {
  const fetchMock = vi.fn()

  beforeEach(() => {
    fetchMock.mockReset()
    vi.stubGlobal('fetch', fetchMock)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('renders M5 V2 workflow DAG and toggles to 15-stage lifecycle view', async () => {
    fetchMock.mockImplementation(async (input: string) => {
      if (input.endsWith('/contract')) {
        return jsonResponse({ ok: true, data: { stages: { dag: '依赖校验' }, order: ['dag'], actions: {} } })
      }
      if (input.endsWith(`/workflows/${SAMPLE_ID}`)) {
        return jsonResponse({ ok: true, data: sampleWorkflow })
      }
      if (input === '/api/planner/context') {
        return jsonResponse({ plans: [{ plan_id: SAMPLE_ID, title: '1220-01', demo: false, kind: 'm5_v2', status: 'awaiting_approval' }] })
      }
      return new Response('not found', { status: 404 })
    })

    const user = userEvent.setup()
    renderApp(`/result/${SAMPLE_ID}`)

    expect(await screen.findByRole('heading', { level: 1, name: '1220-01' })).toBeInTheDocument()
    expect(screen.getByText('45.5 天')).toBeInTheDocument()
    expect(screen.getByLabelText('任务依赖 DAG')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '全生命周期阶段图（15 阶段）' }))
    expect(await screen.findByLabelText('研发阶段依赖图')).toBeInTheDocument()
    expect(screen.getByText(/15 个标准研发阶段/)).toBeInTheDocument()

    await user.click(screen.getByRole('tab', { name: 'Agent 排期' }))
    expect(await screen.findByText(/45\.5 工作日/)).toBeInTheDocument()
  })
})
