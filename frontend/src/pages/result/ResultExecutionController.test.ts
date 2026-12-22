import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ExecutionState } from '../../api/execution'
import { ResultExecutionController } from './ResultExecutionController'

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function createController(overrides?: {
  readOnly?: boolean
  savePlan?: () => Promise<boolean>
}) {
  const onNotice = vi.fn()
  const onExecutionChange = vi.fn()
  const savePlan = overrides?.savePlan ?? vi.fn().mockResolvedValue(true)
  const controller = new ResultExecutionController({
    planId: 'plan-1',
    readOnly: Boolean(overrides?.readOnly),
    savePlan,
    onNotice,
    onExecutionChange,
  })
  return { controller, onNotice, onExecutionChange, savePlan }
}

const runningState: ExecutionState = {
  plan_id: 'plan-1',
  run_id: 'run-1',
  status: 'running',
  execution_mode: 'simulated',
  tasks: {},
}

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('ResultExecutionController', () => {
  it('silently restores an empty execution session', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(jsonResponse({ error: '尚未开始执行' }, 404)),
    )
    const { controller, onNotice } = createController()
    await controller.restore()
    expect(controller.execution).toBeNull()
    expect(onNotice).not.toHaveBeenCalled()
  })

  it('saves a dirty plan and starts simulated execution', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(jsonResponse(runningState))
    vi.stubGlobal('fetch', fetchMock)
    const { controller, onNotice, onExecutionChange, savePlan } =
      createController()
    const events: unknown[] = []
    const onEvent = (event: Event) =>
      events.push((event as CustomEvent).detail)
    window.addEventListener('se:result-execution', onEvent)

    await controller.start(true)
    controller.dispose()
    window.removeEventListener('se:result-execution', onEvent)

    expect(savePlan).toHaveBeenCalledTimes(1)
    expect(fetchMock).toHaveBeenCalledTimes(1)
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('/api/plan/plan-1/execution/start')
    expect(init.method).toBe('POST')
    expect(JSON.parse(init.body)).toEqual({ inject_conflict: true })
    expect(controller.execution?.status).toBe('running')
    expect(onExecutionChange).toHaveBeenCalledWith(
      expect.objectContaining({ status: 'running' }),
    )
    expect(onNotice).toHaveBeenCalledWith(
      '任务执行开始；节点会按依赖顺序高亮',
      'success',
    )
    expect(events).toHaveLength(1)
  })

  it('does not start when the plan save fails', async () => {
    const fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)
    const { controller, onNotice } = createController({
      savePlan: vi.fn().mockResolvedValue(false),
    })
    await controller.start()
    expect(fetchMock).not.toHaveBeenCalled()
    expect(controller.execution).toBeNull()
    expect(onNotice).not.toHaveBeenCalled()
  })

  it('stops execution and reports the confirmation result', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        jsonResponse({ ...runningState, status: 'cancelled' }),
      ),
    )
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    const { controller, onNotice } = createController()
    controller.execution = runningState

    await controller.stop()
    expect(controller.execution?.status).toBe('cancelled')
    expect(onNotice).toHaveBeenCalledWith('执行已停止', 'success')
  })

  it('submits a human decision with its note', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(jsonResponse(runningState))
    vi.stubGlobal('fetch', fetchMock)
    const { controller, onNotice } = createController()
    controller.execution = { ...runningState, status: 'waiting_human' }

    await controller.decideHuman('retry', '补充验收证据')
    controller.dispose()
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('/api/plan/plan-1/execution/decision')
    expect(JSON.parse(init.body)).toEqual({
      option: 'retry',
      note: '补充验收证据',
    })
    expect(onNotice).toHaveBeenCalledWith(
      '已记录人工决定，继续执行',
      'success',
    )
  })

  it('resumes an existing agent run without discarding completed tasks', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({ ...runningState, execution_mode: 'agent', status: 'running' }),
    )
    vi.stubGlobal('fetch', fetchMock)
    const { controller, onNotice } = createController()
    controller.execution = {
      ...runningState,
      execution_mode: 'agent',
      status: 'cancelled',
    }

    await controller.resume()
    controller.dispose()

    expect(fetchMock).toHaveBeenCalledTimes(1)
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('/api/execution/runs/run-1/resume')
    expect(init.method).toBe('POST')
    expect(controller.execution?.status).toBe('running')
    expect(onNotice).toHaveBeenCalledWith(
      '已续跑未完成任务，已完成的任务和验收证据会保留',
      'success',
    )
  })

  it('advances simulated execution one step at a time', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        jsonResponse({ ...runningState, status: 'completed' }),
      ),
    )
    const { controller, onNotice } = createController()
    controller.execution = runningState

    await controller.executionStep()
    expect(controller.execution?.status).toBe('completed')
    expect(onNotice).toHaveBeenCalledWith(
      '任务执行完成；点击节点可展开执行结果',
      'success',
    )
  })
})
