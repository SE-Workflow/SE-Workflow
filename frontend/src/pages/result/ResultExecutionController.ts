import { ApiError } from '../../api/client'
import {
  decideExecutionHuman,
  getExecution,
  resumeExecutionRun,
  startExecution,
  stepExecution,
  stopExecution,
  type ExecutionState,
} from '../../api/execution'

type NoticeKind = 'success' | 'error'

export interface ResultExecutionControllerOptions {
  planId: string
  readOnly: boolean
  savePlan: () => Promise<boolean>
  onNotice: (message: string, kind?: NoticeKind) => void
  onExecutionChange?: (execution: ExecutionState | null) => void
}

function isAgentExecution(execution: ExecutionState | null): boolean {
  return (
    execution?.execution_mode === 'agent' ||
    execution?.execution_backend === 'agent'
  )
}

export class ResultExecutionController {
  execution: ExecutionState | null = null
  private stepTimer: number | null = null
  private pollTimer: number | null = null
  private disposed = false
  private readonly options: ResultExecutionControllerOptions

  constructor(options: ResultExecutionControllerOptions) {
    this.options = options
  }

  private get planId() {
    return this.options.planId
  }

  dispose() {
    this.disposed = true
    this.clearTimers()
  }

  resetLocal() {
    this.clearTimers()
    this.setExecution(null)
  }

  private clearTimers() {
    if (this.stepTimer !== null) {
      window.clearTimeout(this.stepTimer)
      this.stepTimer = null
    }
    if (this.pollTimer !== null) {
      window.clearTimeout(this.pollTimer)
      this.pollTimer = null
    }
  }

  private setExecution(execution: ExecutionState | null) {
    this.execution = execution
    this.options.onExecutionChange?.(execution)
    if (typeof window !== 'undefined') {
      window.dispatchEvent(
        new CustomEvent('se:result-execution', {
          detail: { planId: this.planId, execution },
        }),
      )
    }
  }

  private scheduleStep(delay = 700) {
    if (this.disposed) return
    if (this.stepTimer !== null) window.clearTimeout(this.stepTimer)
    this.stepTimer = window.setTimeout(() => {
      this.stepTimer = null
      void this.executionStep()
    }, delay)
  }

  private schedulePoll(delay = 1000) {
    if (this.disposed) return
    if (this.pollTimer !== null) window.clearTimeout(this.pollTimer)
    this.pollTimer = window.setTimeout(() => {
      this.pollTimer = null
      void this.pollExecution()
    }, delay)
  }

  private notifyAgentExecutionEnd(
    previous: ExecutionState | null,
    payload: ExecutionState | null,
  ) {
    if (!payload || payload.status === previous?.status) return
    if (payload.status === 'completed') {
      this.options.onNotice('Agent 真实执行完成，并通过最终交付验收', 'success')
    } else if (payload.status === 'completed_with_issues') {
      this.options.onNotice(
        '执行结束，但存在跳过或阻塞任务，请查看执行结果',
        'error',
      )
    } else if (payload.status === 'failed') {
      this.options.onNotice('执行未通过最终交付验收，请查看验收证据', 'error')
    } else if (payload.status === 'waiting_human') {
      this.options.onNotice('需要人工处理，请查看当前任务的验收反馈', 'error')
    }
  }

  async restore() {
    this.disposed = false
    try {
      const payload = await getExecution(this.planId)
      this.setExecution(payload)
      if (payload.status === 'running') {
        if (isAgentExecution(payload)) this.schedulePoll(500)
        else this.scheduleStep(500)
      } else if (payload.deliverable?.status === 'publishing') {
        this.schedulePoll(600)
      }
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        this.execution = null
        return
      }
      this.options.onNotice(
        `执行状态读取失败：${error instanceof Error ? error.message : '网络错误'}`,
        'error',
      )
    }
  }

  async start(injectConflict = false) {
    this.disposed = false
    if (this.options.readOnly) {
      this.options.onNotice('演示案例为只读回放，不能重新启动执行。', 'error')
      return
    }
    if (
      this.execution &&
      ['running', 'waiting_human'].includes(this.execution.status)
    ) {
      if (!window.confirm('当前已有执行会话，确定重新开始吗？')) return
      if (
        isAgentExecution(this.execution) &&
        this.execution.status === 'running'
      ) {
        this.options.onNotice(
          '真实 Agent 正在执行，请先点击停止再开始新的执行',
          'error',
        )
        return
      }
    }
    const saved = await this.options.savePlan()
    if (!saved) return
    this.clearTimers()
    try {
      const payload = await startExecution(this.planId, injectConflict)
      this.setExecution(payload)
      if (isAgentExecution(payload)) {
        this.options.onNotice(
          'Agent 真实执行开始；每个任务完成后会显示独立验收结果',
          'success',
        )
        this.schedulePoll(300)
      } else {
        this.options.onNotice('任务执行开始；节点会按依赖顺序高亮', 'success')
        this.scheduleStep(300)
      }
    } catch (error) {
      this.options.onNotice(
        `无法开始执行：${error instanceof Error ? error.message : '网络错误'}`,
        'error',
      )
    }
  }

  async resume(runId?: string) {
    if (this.options.readOnly) {
      this.options.onNotice('演示案例为只读回放，不能续跑执行。', 'error')
      return
    }
    const targetRunId = runId || this.execution?.run_id
    if (!targetRunId) {
      this.options.onNotice('找不到可续跑的执行记录，请先开始执行。', 'error')
      return
    }
    if (
      this.execution &&
      ['running', 'waiting_human'].includes(this.execution.status)
    ) {
      this.options.onNotice('当前执行会话尚未结束，请先停止后再续跑。', 'error')
      return
    }
    this.clearTimers()
    try {
      const payload = await resumeExecutionRun(targetRunId)
      this.setExecution(payload)
      this.options.onNotice(
        '已续跑未完成任务，已完成的任务和验收证据会保留',
        'success',
      )
      if (payload.status === 'running') this.schedulePoll(300)
    } catch (error) {
      this.options.onNotice(
        `续跑失败：${error instanceof Error ? error.message : '网络错误'}`,
        'error',
      )
    }
  }

  async executionStep() {
    if (!this.execution || this.execution.status !== 'running') return
    if (isAgentExecution(this.execution)) {
      this.schedulePoll(300)
      return
    }
    try {
      const payload = await stepExecution(this.planId)
      this.setExecution(payload)
      if (payload.status === 'running') {
        this.scheduleStep(700)
      } else if (payload.status === 'completed') {
        this.options.onNotice(
          '任务执行完成；点击节点可展开执行结果',
          'success',
        )
      } else if (payload.status === 'completed_with_issues') {
        this.options.onNotice(
          '执行结束，但存在阻塞任务，请查看执行结果',
          'error',
        )
      } else if (payload.status === 'failed') {
        this.options.onNotice('执行失败，请查看节点结果或人工干预', 'error')
      }
    } catch (error) {
      this.clearTimers()
      this.setExecution(null)
      this.options.onNotice(
        `执行中断：${error instanceof Error ? error.message : '网络错误'}`,
        'error',
      )
    }
  }

  async pollExecution() {
    if (
      !this.execution ||
      (this.execution.status !== 'running' &&
        this.execution.deliverable?.status !== 'publishing')
    ) {
      return
    }
    const previous = this.execution
    try {
      const payload = await getExecution(this.planId)
      this.setExecution(payload)
      if (payload.status === 'running') {
        this.schedulePoll(1000)
      } else {
        this.notifyAgentExecutionEnd(previous, payload)
        if (payload.deliverable?.status === 'publishing') {
          this.schedulePoll(600)
        }
      }
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        this.clearTimers()
        this.setExecution(null)
        return
      }
      if (
        this.execution &&
        (this.execution.status === 'running' ||
          this.execution.deliverable?.status === 'publishing')
      ) {
        this.schedulePoll(2000)
      }
      this.options.onNotice(
        `执行状态刷新失败：${error instanceof Error ? error.message : '网络错误'}`,
        'error',
      )
    }
  }

  async stop() {
    if (this.options.readOnly) {
      this.options.onNotice('演示案例为只读回放，不能停止执行。', 'error')
      return
    }
    if (!this.execution) return
    if (!window.confirm('确定停止本次执行吗？已完成的任务结果会保留。')) {
      return
    }
    this.clearTimers()
    try {
      const payload = await stopExecution(this.planId)
      this.setExecution(payload)
      this.options.onNotice('执行已停止', 'success')
    } catch (error) {
      this.options.onNotice(
        `停止失败：${error instanceof Error ? error.message : '网络错误'}`,
        'error',
      )
    }
  }

  async decideHuman(option: string, note = '') {
    if (this.options.readOnly) {
      this.options.onNotice('演示案例为只读回放，不能修改执行。', 'error')
      return
    }
    try {
      const payload = await decideExecutionHuman(this.planId, option, note)
      this.setExecution(payload)
      if (payload.status === 'running') {
        this.options.onNotice('已记录人工决定，继续执行', 'success')
        if (isAgentExecution(payload)) this.schedulePoll(400)
        else this.scheduleStep(400)
      } else {
        this.options.onNotice('已记录人工决定', 'success')
      }
    } catch (error) {
      this.options.onNotice(
        `人工决定提交失败：${error instanceof Error ? error.message : '网络错误'}`,
        'error',
      )
    }
  }
}
