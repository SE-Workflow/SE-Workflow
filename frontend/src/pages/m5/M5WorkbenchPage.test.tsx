import { screen, waitFor } from '@testing-library/react'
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
    design: { stage_id: 'design', stage_name: 'SDD 规格验证', status: 'passed', validation_result: { valid: true } },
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

    expect(await screen.findByRole('heading', { level: 1, name: '1220-01', hidden: true })).toBeInTheDocument()
    expect(screen.getByText('45.5 天')).toBeInTheDocument()
    expect(screen.getByLabelText('任务依赖 DAG')).toBeInTheDocument()

    // 非通过状态自动弹窗：待审批；可关闭并可从页面按钮重新打开
    expect(await screen.findByText('发布审批待处理')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '关闭弹窗' }))
    await waitFor(() => {
      expect(screen.queryByText('发布审批待处理')).not.toBeInTheDocument()
    })
    await user.click(screen.getByRole('button', { name: '查看待办提示' }))
    expect(await screen.findByText('发布审批待处理')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '关闭' }))
    await waitFor(() => {
      expect(screen.queryByText('发布审批待处理')).not.toBeInTheDocument()
    })

    await user.click(screen.getByRole('button', { name: '全生命周期阶段图（15 阶段）' }))
    expect(await screen.findByLabelText('研发阶段依赖图')).toBeInTheDocument()
    expect(screen.getByText(/15 个标准研发阶段/)).toBeInTheDocument()

    await user.click(screen.getByRole('tab', { name: 'Agent 排期' }))
    expect(await screen.findByText(/45\.5 工作日/)).toBeInTheDocument()
  })

  it('supports model repair questions, rejection feedback and human confirmation', async () => {
    const blockedWorkflow = {
      ...sampleWorkflow,
      sequence: 12,
      status: 'blocked',
      problem: {
        stage_id: 'review',
        stage_name: '独立模型审查',
        type: 'review_blocked',
        severity: 'blocking',
        detail: '职责重叠需明确边界',
        cause: '独立模型审查发现阻塞项',
        affected: ['T1'],
        impact: '后续排期与发布已锁定，历史版本保持不变。',
        suggestion: '请处理阻塞项',
        rollback_stage: 'generate',
        validation_result: { passed: false, detail: '职责重叠需明确边界' },
      },
      review: {
        passed: false,
        summary: '审查未通过',
        blockers: ['职责重叠需明确边界'],
        items: [
          {
            item_id: 'R1',
            severity: 'blocker',
            type: 'responsibility_overlap',
            nodes: ['T1'],
            message: '职责重叠需明确边界',
          },
        ],
      },
    }
    const repairBase = {
      id: 'r0123456789abcdef',
      status: 'needs_human',
      stage_id: 'review',
      stage_name: '独立模型审查',
      target: 'graph',
      summary: '需要确认 T1 边界',
      questions: ['请说明 T1 的职责边界？'],
      attempts: 1,
      answers: [],
      rejections: [],
    }
    const askedWorkflow = {
      ...blockedWorkflow,
      sequence: 13,
      status: 'awaiting_repair_input',
      problem: undefined,
      repair: repairBase,
    }
    const proposedWorkflow = {
      ...askedWorkflow,
      sequence: 14,
      status: 'awaiting_repair_confirmation',
      repair: {
        ...repairBase,
        status: 'proposal',
        summary: '第一版修复：明确 T1 职责',
        questions: [],
        content: sampleWorkflow.graph,
        answers: [
          { questions: repairBase.questions, answers: ['只负责工程骨架'], actor: 'tester', at: '2026-12-24' },
        ],
      },
    }
    const revisedWorkflow = {
      ...proposedWorkflow,
      sequence: 15,
      repair: {
        ...proposedWorkflow.repair,
        summary: '第二版修复：保留验收并明确 T1 职责',
        rejections: [{ feedback: '请保留全部验收', actor: 'tester', at: '2026-12-24' }],
      },
    }
    const acceptedWorkflow = {
      ...sampleWorkflow,
      sequence: 16,
      status: 'waiting_confirmation',
      repair: undefined,
      review: { passed: true, summary: '通过', blockers: [], items: [] },
    }
    const queue = [askedWorkflow, proposedWorkflow, revisedWorkflow, acceptedWorkflow]
    const actionBodies: Array<Record<string, unknown>> = []

    fetchMock.mockImplementation(async (input: string, init?: RequestInit) => {
      if (input.endsWith('/contract')) {
        return jsonResponse({
          ok: true,
          data: {
            stages: { review: '独立模型审查' },
            order: ['generate', 'review'],
            actions: { repair: '请求模型修复' },
          },
        })
      }
      if (
        (input === `/api/v1/task-plans/workflows/${SAMPLE_ID}` ||
          input === `/api/v1/task-plans/workflows/${SAMPLE_ID}?async=1`) &&
        init?.method === 'POST'
      ) {
        actionBodies.push(JSON.parse(String(init.body)))
        return jsonResponse({ ok: true, data: queue.shift() })
      }
      if (input.endsWith(`/workflows/${SAMPLE_ID}`)) {
        return jsonResponse({ ok: true, data: blockedWorkflow })
      }
      if (input === '/api/planner/context') {
        return jsonResponse({
          plans: [
            { plan_id: SAMPLE_ID, title: '1220-01', demo: false, kind: 'm5_v2', status: 'blocked' },
          ],
        })
      }
      return new Response('not found', { status: 404 })
    })

    const user = userEvent.setup()
    renderApp(`/result/${SAMPLE_ID}`)

    await screen.findByRole('heading', { level: 1, name: '1220-01', hidden: true })
    // blocked 状态首次进入/刷新页面自动弹出阻塞详情
    expect(await screen.findByText('需要人工处理 · 独立模型审查')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '让模型修复（需人工确认）' }))

    expect(await screen.findByText(/模型需要补充信息/)).toBeInTheDocument()
    expect(actionBodies.at(-1)).toMatchObject({ action: 'repair', sequence: 12 })

    await user.type(screen.getByLabelText(/操作人/), 'tester')
    await user.type(screen.getByLabelText(/回答 1/), '只负责工程骨架')
    await user.click(screen.getByRole('button', { name: '提交回答并继续' }))

    expect(await screen.findByText(/模型修复提案 · 待人工确认/)).toBeInTheDocument()
    expect(screen.getByText(/第一版修复：明确 T1 职责/)).toBeInTheDocument()
    expect(actionBodies.at(-1)).toMatchObject({
      action: 'repair_answer',
      sequence: 13,
      answers: ['只负责工程骨架'],
      repair_id: repairBase.id,
    })

    await user.type(screen.getByLabelText(/打回修改要求/), '请保留全部验收')
    await user.click(screen.getByRole('button', { name: '打回重新修改' }))
    expect(await screen.findByText(/第二版修复：保留验收并明确 T1 职责/)).toBeInTheDocument()
    expect(actionBodies.at(-1)).toMatchObject({
      action: 'repair_reject',
      feedback: '请保留全部验收',
      repair_id: repairBase.id,
    })

    await user.click(screen.getByRole('button', { name: '确认修复并继续' }))
    await waitFor(() => {
      expect(actionBodies.at(-1)).toMatchObject({
        action: 'repair_confirm',
        confirmed: true,
        repair_id: repairBase.id,
      })
    })
    await waitFor(() => {
      expect(screen.queryByText(/模型修复提案 · 待人工确认/)).not.toBeInTheDocument()
    })
  })

  it('auto-opens waiting confirmation and warning dialogs, closes them in order and allows reopening from page buttons', async () => {
    const warningWorkflow = {
      ...sampleWorkflow,
      sequence: 21,
      status: 'waiting_confirmation',
      plan: undefined,
      stages: {
        ...sampleWorkflow.stages,
        semantics: {
          stage_id: 'semantics',
          stage_name: '语义审查',
          status: 'warning',
          warnings: ['AC-001 语义提醒需核对'],
        },
      },
      warnings: ['AC-001 语义提醒需核对'],
    }
    fetchMock.mockImplementation(async (input: string) => {
      if (input.endsWith('/contract')) {
        return jsonResponse({ ok: true, data: { stages: { semantics: '语义审查' }, order: ['semantics'], actions: {} } })
      }
      if (input.endsWith(`/workflows/${SAMPLE_ID}`)) {
        return jsonResponse({ ok: true, data: warningWorkflow })
      }
      if (input === '/api/planner/context') {
        return jsonResponse({
          plans: [{ plan_id: SAMPLE_ID, title: '1220-01', demo: false, kind: 'm5_v2', status: 'waiting_confirmation' }],
        })
      }
      return new Response('not found', { status: 404 })
    })

    const user = userEvent.setup()
    renderApp(`/result/${SAMPLE_ID}`)

    expect(await screen.findByRole('heading', { level: 1, name: '1220-01', hidden: true })).toBeInTheDocument()
    expect(await screen.findByText('任务图待人工确认')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '关闭' }))

    // 关闭待确认提示后，队列自动弹出运行提醒
    expect(await screen.findByText('运行提醒 · 非通过状态')).toBeInTheDocument()
    expect(screen.getByText(/AC-001 语义提醒需核对/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '关闭弹窗' }))
    await waitFor(() => {
      expect(screen.queryByText('运行提醒 · 非通过状态')).not.toBeInTheDocument()
    })

    // 关闭后可从页面按钮重新打开
    await user.click(screen.getByRole('button', { name: '查看待办提示' }))
    expect(await screen.findByText('任务图待人工确认')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '关闭弹窗' }))
    await waitFor(() => {
      expect(screen.queryByText('任务图待人工确认')).not.toBeInTheDocument()
    })
    await user.click(screen.getByRole('button', { name: '查看运行提醒（1）' }))
    expect(await screen.findByText('运行提醒 · 非通过状态')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '关闭' }))
    await waitFor(() => {
      expect(screen.queryByText('运行提醒 · 非通过状态')).not.toBeInTheDocument()
    })
  })

  it('keeps repair dialog closable while an action is running', async () => {
    const repairWorkflow = {
      ...sampleWorkflow,
      sequence: 22,
      status: 'awaiting_repair_confirmation',
      plan: undefined,
      repair: {
        id: 'r0223456789abcdef',
        status: 'proposal',
        stage_id: 'review',
        stage_name: '独立模型审查',
        target: 'graph',
        summary: '修复提案待确认',
        questions: [],
        attempts: 1,
        content: sampleWorkflow.graph,
        answers: [],
        rejections: [],
      },
    }
    fetchMock.mockImplementation(async (input: string, init?: RequestInit) => {
      if (input.endsWith('/contract')) {
        return jsonResponse({ ok: true, data: { stages: { review: '独立模型审查' }, order: ['review'], actions: {} } })
      }
      if (input === `/api/v1/task-plans/workflows/${SAMPLE_ID}` && init?.method === 'POST') {
        return new Promise<Response>(() => {})
      }
      if (input.endsWith(`/workflows/${SAMPLE_ID}`)) {
        return jsonResponse({ ok: true, data: repairWorkflow })
      }
      if (input === '/api/planner/context') {
        return jsonResponse({
          plans: [{ plan_id: SAMPLE_ID, title: '1220-01', demo: false, kind: 'm5_v2', status: 'awaiting_repair_confirmation' }],
        })
      }
      return new Response('not found', { status: 404 })
    })

    const user = userEvent.setup()
    renderApp(`/result/${SAMPLE_ID}`)

    expect(await screen.findByRole('heading', { level: 1, name: '1220-01', hidden: true })).toBeInTheDocument()
    expect(await screen.findByText(/模型修复提案 · 待人工确认/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '关闭弹窗' })).toBeEnabled()
    await user.click(screen.getByRole('button', { name: '取消本次修复' }))
    expect(await screen.findByText(/正在执行/)).toBeInTheDocument()
    const laterButton = screen.getByRole('button', { name: '稍后处理' })
    expect(laterButton).toBeEnabled()
    await user.click(laterButton)
    await waitFor(() => {
      expect(screen.queryByText(/模型修复提案 · 待人工确认/)).not.toBeInTheDocument()
    })
  })

  it('polls running workflow automatically, displays stage progress and supports cancel intent', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      const runningWorkflow = {
        ...sampleWorkflow,
        sequence: 10,
        status: 'running',
        plan: undefined,
        stages: {
          ...sampleWorkflow.stages,
          generate: {
            stage_id: 'generate',
            stage_name: '模型任务图生成',
            status: 'running',
            validation_result: {},
          },
        },
        calls: [
          {
            purpose: 'spec_semantic_review',
            model: 'loopback-model',
            status: 'passed',
            latency_ms: 120,
          },
        ],
      }
      const cancellingWorkflow = {
        ...runningWorkflow,
        cancel_requested: {
          actor: 'tester',
          reason: '需要修改规格',
          at: '2026-12-25T10:30:00Z',
        },
      }
      const cancelledWorkflow = {
        ...runningWorkflow,
        status: 'cancelled',
        cancel_requested: undefined,
        stages: {
          ...runningWorkflow.stages,
          generate: {
            stage_id: 'generate',
            stage_name: '模型任务图生成',
            status: 'rolled_back',
            validation_result: {},
          },
        },
      }
      let currentSnapshot: Record<string, unknown> = runningWorkflow
      let cancelRequested = false

      fetchMock.mockImplementation(async (input: string, init?: RequestInit) => {
        if (input.endsWith('/contract')) {
          return jsonResponse({
            ok: true,
            data: {
              stages: { generate: '模型任务图生成' },
              order: ['generate'],
              actions: {},
              local_actions: ['confirm', 'approve', 'adjudicate', 'cancel', 'repair_cancel'],
              async_supported: true,
            },
          })
        }
        if (input === `/api/v1/task-plans/workflows/${SAMPLE_ID}` && init?.method === 'POST') {
          const body = JSON.parse(String(init.body)) as Record<string, unknown>
          expect(body.action).toBe('cancel')
          cancelRequested = true
          currentSnapshot = cancellingWorkflow
          return jsonResponse({ ok: true, data: cancellingWorkflow }, 202)
        }
        if (input.endsWith(`/workflows/${SAMPLE_ID}`)) {
          if (cancelRequested) {
            currentSnapshot = cancelledWorkflow
          }
          return jsonResponse({ ok: true, data: currentSnapshot })
        }
        if (input === '/api/planner/context') {
          return jsonResponse({ plans: [] })
        }
        return new Response('not found', { status: 404 })
      })

      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
      renderApp(`/result/${SAMPLE_ID}`)

      expect(
        await screen.findByText(/当前阶段：模型任务图生成 · 已发起 1 次模型调用/),
      ).toBeInTheDocument()
      expect(screen.getByRole('button', { name: '重新调用模型' })).toBeDisabled()
      const cancelBtn = screen.getByRole('button', { name: '取消任务' })
      expect(cancelBtn).toBeEnabled()

      await user.click(cancelBtn)
      await user.type(screen.getByLabelText(/操作人/), 'tester')
      await user.type(screen.getByLabelText(/理由或模型修订要求/), '需要修改规格')
      await user.click(screen.getByRole('button', { name: '确认并执行' }))

      expect(await screen.findByText(/已登记取消意图/)).toBeInTheDocument()
      expect(screen.getByRole('button', { name: '取消中…' })).toBeDisabled()

      await vi.advanceTimersByTimeAsync(2100)
      expect(await screen.findByText(/v5 · 已取消/)).toBeInTheDocument()
    } finally {
      vi.useRealTimers()
    }
  })

  it('renders interrupted recovery banner instead of blocked dialog and allows resuming generate', async () => {
    const interruptedWorkflow = {
      ...sampleWorkflow,
      sequence: 2,
      revision: 1,
      status: 'interrupted',
      generated: false,
      graph: null,
      plan: null,
      problem: null,
      interrupted: {
        at: '2026-12-25T10:30:00Z',
        reason: '服务重启导致上次执行中断，请重新发起操作或回退',
        stage_id: 'generate',
        stage_name: '模型任务图生成',
      },
      stages: {
        input: { stage_id: 'input', stage_name: '设计规格输入', status: 'passed', validation_result: {} },
        design: { stage_id: 'design', stage_name: 'SDD 规格验证', status: 'passed', validation_result: {} },
        semantics: { stage_id: 'semantics', stage_name: '需求与设计语义审查', status: 'passed', validation_result: {} },
        generate: { stage_id: 'generate', stage_name: '模型任务图生成', status: 'interrupted', errors: ['服务重启导致上次执行中断'], validation_result: {} },
      },
    }
    let resumedUrl = ''
    fetchMock.mockImplementation(async (input: string, init?: RequestInit) => {
      if (input.endsWith('/contract')) {
        return jsonResponse({
          ok: true,
          data: {
            stages: { generate: '模型任务图生成' },
            order: ['input', 'design', 'semantics', 'generate'],
            actions: {},
            local_actions: ['confirm', 'approve', 'adjudicate', 'cancel', 'repair_cancel'],
            async_supported: true,
          },
        })
      }
      if (input.startsWith(`/api/v1/task-plans/workflows/${SAMPLE_ID}`) && init?.method === 'POST') {
        resumedUrl = input
        return jsonResponse({ ...interruptedWorkflow, sequence: 3, status: 'running', interrupted: null }, 202)
      }
      if (input.endsWith(`/workflows/${SAMPLE_ID}`)) {
        return jsonResponse({ ok: true, data: interruptedWorkflow })
      }
      if (input === '/api/planner/context') {
        return jsonResponse({ plans: [] })
      }
      return new Response('not found', { status: 404 })
    })

    const user = userEvent.setup()
    renderApp(`/result/${SAMPLE_ID}`)

    expect(await screen.findByText(/上次执行已中断（阶段：模型任务图生成）/)).toBeInTheDocument()
    expect(screen.queryByText(/需要人工处理/)).not.toBeInTheDocument()
    const resumeBtn = screen.getByRole('button', { name: '生成任务图' })
    expect(resumeBtn).toBeEnabled()
    await user.click(resumeBtn)
    await waitFor(() => {
      expect(resumedUrl).toBe(`/api/v1/task-plans/workflows/${SAMPLE_ID}?async=1`)
    })
  })
})
