import { computePlan, layoutNodes } from './graphCompute'
import { forceLayoutNodes } from './graphForceLayout'
import {
  saveGraphPlan,
  type GraphAgentMeta,
} from '../../api/graphContext'

export type GraphLayout = 'hierarchical' | 'force'

export interface GraphFilters {
  q: string
  agent: string
  priority: string
}

export interface WorkflowGraphOptions {
  readOnly?: boolean
  planId?: string
}

export interface GraphNotice {
  id: number
  message: string
  kind: 'success' | 'error'
}

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value))
}

function round(value: number, digits = 1): number {
  const factor = 10 ** digits
  return Math.round(Number(value || 0) * factor) / factor
}

function clamp(value: number, minimum: number, maximum: number): number {
  return Math.min(maximum, Math.max(minimum, value))
}

function reachable(
  start: string,
  target: string,
  successors: Map<string, string[]>,
): boolean {
  if (start === target) return true
  const stack = [start]
  const seen = new Set([start])
  while (stack.length) {
    const current = stack.pop() as string
    for (const next of successors.get(current) || []) {
      if (next === target) return true
      if (!seen.has(next)) {
        seen.add(next)
        stack.push(next)
      }
    }
  }
  return false
}

export class WorkflowGraphController {
  readonly agentsCatalog: GraphAgentMeta[]
  readonly agents: Record<string, GraphAgentMeta>
  readonly readOnly: boolean
  readonly planId: string | null
  initialPlan: any
  plan: any
  computed: any = null
  dirty = false
  saving = false
  saveError: string | null = null
  lastSavedAt = ''
  notice: GraphNotice | null = null
  focusTarget: string | null = null
  focusRequest = 0
  selectedNodeId: string | null = null
  selectedEdgeId: string | null = null
  linkMode = false
  linkSource: string | null = null
  layout: GraphLayout = 'hierarchical'
  showCritical = true
  essentialOnly = true
  filters: GraphFilters = { q: '', agent: '', priority: '' }
  visibleMap = new Map<string, boolean>()
  execution: any = null
  version = 0
  private readonly listeners = new Set<() => void>()
  private noticeCounter = 0

  constructor(
    plan: any,
    agentsCatalog: GraphAgentMeta[],
    options: WorkflowGraphOptions = {},
  ) {
    this.initialPlan = clone(plan)
    this.plan = clone(plan)
    this.agentsCatalog = agentsCatalog
    this.agents = Object.fromEntries(
      agentsCatalog.map((agent) => [agent.id, agent]),
    )
    this.readOnly = Boolean(options.readOnly)
    this.planId = options.planId || null
    this.refresh()
  }

  subscribe = (listener: () => void) => {
    this.listeners.add(listener)
    return () => {
      this.listeners.delete(listener)
    }
  }

  getVersion = () => this.version

  private notify() {
    this.version += 1
    this.listeners.forEach((listener) => listener())
  }

  refresh() {
    this.computed = computePlan(this.plan, {
      dirty: this.dirty,
      agents: this.agents,
    })
    layoutNodes(this.computed)
    if (this.layout === 'force') {
      forceLayoutNodes(this.computed)
    }
    if (
      this.selectedNodeId &&
      !this.computed.nodeMap.has(this.selectedNodeId)
    ) {
      this.selectedNodeId = null
    }
    if (
      this.selectedEdgeId &&
      !this.computed.edgeMap.has(this.selectedEdgeId)
    ) {
      this.selectedEdgeId = null
    }
    if (this.linkSource && !this.computed.nodeMap.has(this.linkSource)) {
      this.linkSource = null
    }
    this.applyFilters()
    this.notify()
  }

  applyFilters() {
    if (!this.computed) return
    const query = this.filters.q.trim().toLowerCase()
    const visible = new Map<string, boolean>()
    this.computed.nodes.forEach((node: any) => {
      let match = true
      if (query) {
        const haystack = [
          node.id,
          node.name,
          node.module,
          node.description,
          node.acceptance,
          node.agent_name,
          node.stage,
        ]
          .join(' ')
          .toLowerCase()
        match = haystack.includes(query)
      }
      if (match && this.filters.agent) match = node.agent === this.filters.agent
      if (match && this.filters.priority) {
        match = node.priority === this.filters.priority
      }
      visible.set(node.id, match)
    })
    this.visibleMap = visible
  }

  setFilters(patch: Partial<GraphFilters>) {
    Object.assign(this.filters, patch)
    this.applyFilters()
    this.notify()
  }

  setEssentialOnly(value: boolean) {
    this.essentialOnly = value
    this.notify()
  }

  setShowCritical(value: boolean) {
    this.showCritical = value
    this.notify()
  }

  setLayout(layout: GraphLayout) {
    this.layout = layout
    this.refresh()
  }

  setExecution(execution: any) {
    this.execution = execution
    this.notify()
  }

  selectNode(nodeId: string) {
    if (!this.computed?.nodeMap.has(nodeId)) return
    this.selectedNodeId = nodeId
    this.selectedEdgeId = null
    this.notify()
  }

  selectEdge(edgeId: string) {
    if (!this.computed?.edgeMap.has(edgeId)) return
    this.selectedEdgeId = edgeId
    this.selectedNodeId = null
    this.notify()
  }

  clearSelection() {
    if (!this.selectedNodeId && !this.selectedEdgeId) return
    this.selectedNodeId = null
    this.selectedEdgeId = null
    this.notify()
  }

  clearFilters() {
    this.filters = { q: '', agent: '', priority: '' }
    this.applyFilters()
    this.notify()
  }

  requestFocus(nodeId: string): boolean {
    if (!this.computed?.nodeMap.has(nodeId)) return false
    this.selectedNodeId = nodeId
    this.selectedEdgeId = null
    this.focusTarget = nodeId
    this.focusRequest += 1
    this.notify()
    return true
  }

  clearNotice() {
    if (!this.notice) return
    this.notice = null
    this.notify()
  }

  getSaveState(): { text: string; tone: 'saved' | 'dirty' | 'error' } {
    if (this.saving) return { text: '正在保存…', tone: 'dirty' }
    if (this.readOnly) {
      return { text: '演示案例 · 只读回放', tone: 'saved' }
    }
    if (this.saveError) {
      return { text: '保存失败，修改仍在页面中', tone: 'error' }
    }
    if (this.dirty) return { text: '有未保存修改', tone: 'dirty' }
    if (this.lastSavedAt) {
      return { text: `已保存 ${this.lastSavedAt}`, tone: 'saved' }
    }
    if (this.plan?.meta?.edited) {
      return { text: '已保存的方案', tone: 'saved' }
    }
    return { text: '已生成，可编辑', tone: 'saved' }
  }

  private setNotice(message: string, kind: 'success' | 'error' = 'success') {
    this.notice = {
      id: (this.noticeCounter += 1),
      message,
      kind,
    }
  }

  private agentMeta(id: string): GraphAgentMeta {
    return (
      this.agents[id] || {
        id,
        name: id || '未指派',
        color: '#64748b',
        icon: '•',
        role: '',
      }
    )
  }

  private invalidateScheduleSnapshot() {
    const plan = this.plan
    if (!plan) return
    plan.meta = plan.meta || {}
    plan.meta.schedule_stale = true
    if (plan.orchestration && typeof plan.orchestration === 'object') {
      plan.orchestration.stale = true
      plan.orchestration.stale_reason = '方案已编辑，旧 HEFT 排期失效。'
    }
    const scheduleFields = [
      'scheduled_start',
      'scheduled_finish',
      'scheduled_duration',
      'assignment_source',
      'assignment_score',
      'assignment_overridden',
      'assignment_reason',
      'assignment_score_note',
      'data_ready',
      'wait_reason',
      'wait_kind',
    ]
    ;(plan.nodes || []).forEach((node: any) => {
      scheduleFields.forEach((key) => {
        node[key] = null
      })
      node.schedule_critical = false
      node.critical = Boolean(node.cpm_critical)
    })
    ;(plan.edges || []).forEach((edge: any) => {
      delete edge.essential
      edge.critical = false
    })
    plan.critical_path = Array.isArray(plan.cpm_critical_path)
      ? plan.cpm_critical_path.slice()
      : []
    ;(plan.stages || []).forEach((stage: any) => {
      stage.start = null
      stage.finish = null
      stage.peak = 0
      stage.parallel = false
      stage.waiting = 0
    })
    if (plan.stats) {
      plan.stats.schedule_makespan = null
      plan.stats.schedule_critical_nodes = 0
      plan.stats.heft_assigned = 0
      plan.stats.waiting_nodes = 0
      plan.stats.orchestrator_health = null
      plan.stats.orchestrator_makespan = null
      plan.stats.avg_parallelism = 0
    }
    if (plan.legend?.critical) {
      plan.legend.critical.label = '关键路径（CPM 估算）'
    }
  }

  private markDirty() {
    this.dirty = true
    this.plan.meta = this.plan.meta || {}
    this.plan.meta.edited = true
    this.plan.meta.edited_at = new Date().toLocaleString('zh-CN', {
      hour12: false,
    })
    this.invalidateScheduleSnapshot()
  }

  private nextNodeId(): string {
    const sourceTasks = this.plan.task_decomposition?.tasks
    const ids = [
      ...this.computed.nodeMap.keys(),
      ...this.initialPlan.nodes.map((node: any) => node.id),
      ...(Array.isArray(sourceTasks)
        ? sourceTasks.map((task: any) => task.task_id)
        : []),
    ]
    const numbers = ids
      .map((id: any) => /^T(\d+)$/.exec(id))
      .filter(Boolean)
      .map((match: any) => Number(match[1]))
    let number = (numbers.length ? Math.max(...numbers) : 0) + 1
    let id = `T${String(number).padStart(2, '0')}`
    while (this.computed.nodeMap.has(id)) {
      number += 1
      id = `T${String(number).padStart(2, '0')}`
    }
    return id
  }

  setNodePosition(nodeId: string, x: number, y: number) {
    if (this.readOnly) return
    const node = this.computed?.nodeMap.get(nodeId)
    if (!node || !Number.isFinite(x) || !Number.isFinite(y)) return
    node.x = round(x, 1)
    node.y = round(y, 1)
    node.pinned = true
    const planNode = (this.plan.nodes || []).find(
      (item: any) => item.id === nodeId,
    )
    if (planNode) {
      planNode.x = node.x
      planNode.y = node.y
      planNode.pinned = true
    }
    this.markDirty()
    this.refresh()
  }

  relayout() {
    if (this.readOnly) return false
    const nodes = this.computed?.nodes || []
    const hadPinned = nodes.some((node: any) => node.pinned)
    nodes.forEach((node: any) => {
      node.pinned = false
      node.x = null
      node.y = null
    })
    if (hadPinned) this.markDirty()
    this.setNotice('已恢复自动分层排版；拖拽方框可自由移动', 'success')
    this.refresh()
    return true
  }

  reset() {
    if (this.readOnly) return false
    this.plan = clone(this.initialPlan)
    this.selectedNodeId = null
    this.selectedEdgeId = null
    this.linkSource = null
    this.linkMode = false
    this.dirty = false
    this.saveError = null
    this.setNotice('已恢复为上次生成 / 保存的方案', 'success')
    this.refresh()
    return true
  }

  setLinkMode(enabled: boolean) {
    if (enabled && this.readOnly) {
      this.setNotice('演示案例为只读回放，不能修改内容。', 'error')
      this.notify()
      return
    }
    this.linkMode = enabled
    this.linkSource = null
    this.notify()
  }

  handleLinkClick(nodeId: string): boolean {
    if (!this.linkMode) return false
    if (!this.linkSource) {
      this.linkSource = nodeId
      this.selectedNodeId = nodeId
      this.selectedEdgeId = null
      this.notify()
      return true
    }
    if (this.linkSource === nodeId) {
      this.setNotice('起点与终点不能是同一个任务', 'error')
      this.notify()
      return false
    }
    const added = this.addEdge(this.linkSource, nodeId)
    if (added) {
      this.linkSource = null
      this.linkMode = false
      this.notify()
    }
    return added
  }

  addEdge(from: string, to: string): boolean {
    if (this.readOnly) {
      this.setNotice('演示案例为只读回放，不能修改内容。', 'error')
      this.notify()
      return false
    }
    if (from === to) {
      this.setNotice('不能连接到任务自身', 'error')
      this.notify()
      return false
    }
    if (
      !this.computed?.nodeMap.has(from) ||
      !this.computed.nodeMap.has(to)
    ) {
      this.setNotice('连线端点不存在', 'error')
      this.notify()
      return false
    }
    if (
      this.computed.edges.some(
        (edge: any) => edge.from === from && edge.to === to,
      )
    ) {
      this.setNotice('这条依赖已经存在', 'error')
      this.notify()
      return false
    }
    if (reachable(to, from, this.computed.successors)) {
      this.setNotice('该连线会形成环，已阻止', 'error')
      this.notify()
      return false
    }
    this.plan.edges = this.plan.edges || []
    this.plan.edges.push({ from, to, kind: 'dependency', label: '' })
    this.markDirty()
    this.setNotice(`已添加依赖 ${from} → ${to}`, 'success')
    this.refresh()
    return true
  }

  removeEdge(from: string, to: string, message?: string): boolean {
    if (this.readOnly) {
      this.setNotice('演示案例为只读回放，不能修改内容。', 'error')
      this.notify()
      return false
    }
    const before = (this.plan.edges || []).length
    this.plan.edges = (this.plan.edges || []).filter(
      (edge: any) => !(edge.from === from && edge.to === to),
    )
    if ((this.plan.edges || []).length === before) {
      this.setNotice('未找到这条连线', 'error')
      this.notify()
      return false
    }
    this.markDirty()
    this.setNotice(
      message || `已移除依赖 ${from} → ${to}`,
      'success',
    )
    this.refresh()
    return true
  }

  addNode(): string | null {
    if (this.readOnly) {
      this.setNotice('演示案例为只读回放，不能修改内容。', 'error')
      this.notify()
      return null
    }
    const id = this.nextNodeId()
    const selected = this.selectedNodeId
      ? this.computed.nodeMap.get(this.selectedNodeId)
      : null
    const agentId = Object.keys(this.agents)[0] || 'backend'
    const meta = this.agentMeta(agentId)
    const order =
      Math.max(
        0,
        ...this.computed.nodes.map((node: any) => node.order || 0),
      ) + 1
    this.plan.nodes.push({
      id,
      name: '新任务',
      description: '待补充：说明任务目标、关键产出与范围。',
      module: selected ? selected.module : '通用',
      priority: 'P1',
      effort: 1,
      agent: agentId,
      agent_name: meta.name,
      agent_color: meta.color,
      agent_icon: meta.icon,
      agent_role: meta.role || '',
      role: meta.role || '',
      acceptance: '待补充：写出可验证的验收标准。',
      order,
      is_new: true,
    })
    this.plan.edges = this.plan.edges || []
    if (selected) {
      this.plan.edges.push({
        from: selected.id,
        to: id,
        kind: 'dependency',
        label: '',
      })
    }
    this.selectedNodeId = id
    this.selectedEdgeId = null
    this.linkSource = null
    this.markDirty()
    this.setNotice(
      selected
        ? `已新增 ${id}，并从 ${selected.id} 连接`
        : `已新增任务 ${id}，请在右侧补充内容`,
      'success',
    )
    this.refresh()
    return id
  }

  updateNode(
    nodeId: string,
    patch: {
      name?: string
      module?: string
      priority?: string
      effort?: number
      agent?: string
      role?: string
      description?: string
      acceptance?: string
    },
  ): boolean {
    if (this.readOnly) {
      this.setNotice('演示案例为只读回放，不能修改内容。', 'error')
      this.notify()
      return false
    }
    const node = this.computed?.nodeMap.get(nodeId)
    if (!node) return false
    const name = String(patch.name || '').trim()
    if (!name) {
      this.setNotice('任务名称不能为空', 'error')
      this.notify()
      return false
    }
    const effort = clamp(Number(patch.effort) || 0.5, 0.5, 15)
    const agentId = this.agents[String(patch.agent || '')]
      ? String(patch.agent)
      : node.agent
    const oldAgent = node.agent
    const meta = this.agentMeta(agentId)
    const priority = ['P0', 'P1', 'P2'].includes(String(patch.priority))
      ? String(patch.priority)
      : 'P1'
    node.name = name
    node.module = String(patch.module || '').trim() || '通用'
    node.priority = priority
    node.effort = round(effort, 1)
    node.agent = agentId
    node.agent_name = meta.name
    node.agent_color = meta.color
    node.agent_icon = meta.icon
    node.agent_role = meta.role || ''
    node.role =
      String(patch.role || '').trim() ||
      (oldAgent !== agentId ? meta.role : node.role) ||
      meta.role ||
      ''
    node.description = String(patch.description || '').trim()
    node.acceptance = String(patch.acceptance || '').trim()
    this.selectedNodeId = nodeId
    this.selectedEdgeId = null
    this.markDirty()
    this.setNotice('任务已更新；保存后会按最新依赖重算 HEFT 排期', 'success')
    this.refresh()
    return true
  }

  deleteNode(nodeId: string): boolean {
    if (this.readOnly) {
      this.setNotice('演示案例为只读回放，不能修改内容。', 'error')
      this.notify()
      return false
    }
    if ((this.plan.nodes || []).length <= 1) {
      this.setNotice('至少保留一个任务节点', 'error')
      this.notify()
      return false
    }
    const node = this.computed?.nodeMap.get(nodeId)
    if (!node) return false
    this.plan.nodes = this.plan.nodes.filter(
      (item: any) => item.id !== nodeId,
    )
    this.plan.edges = (this.plan.edges || []).filter(
      (edge: any) => edge.from !== nodeId && edge.to !== nodeId,
    )
    this.selectedNodeId = null
    this.selectedEdgeId = null
    if (this.linkSource === nodeId) this.linkSource = null
    this.markDirty()
    this.setNotice(`已删除任务 ${nodeId}`, 'success')
    this.refresh()
    return true
  }

  async save(): Promise<boolean> {
    if (this.readOnly) {
      this.setNotice('演示案例为只读回放，不能修改内容。', 'error')
      this.notify()
      return false
    }
    if (this.saving) return false
    if (!this.planId) {
      this.setNotice('缺少方案 ID，无法保存', 'error')
      this.notify()
      return false
    }
    this.saving = true
    this.saveError = null
    this.notify()
    try {
      const payload = await saveGraphPlan(this.planId, this.plan)
      this.plan = payload.plan
      this.initialPlan = clone(payload.plan)
      this.dirty = false
      this.saving = false
      this.lastSavedAt = new Date().toLocaleTimeString('zh-CN', {
        hour12: false,
      })
      this.execution = null
      this.setNotice('方案已保存到服务端', 'success')
      this.refresh()
      if (typeof window !== 'undefined') {
        window.dispatchEvent(
          new CustomEvent('se:result-plan-saved', {
            detail: { planId: this.planId },
          }),
        )
      }
      return true
    } catch (error) {
      this.saving = false
      this.saveError =
        error instanceof Error ? error.message : '保存失败：网络错误'
      this.setNotice(this.saveError, 'error')
      this.notify()
      return false
    }
  }

  collectRelated(nodeId: string): Set<string> {
    const related = new Set([nodeId])
    if (!this.computed) return related
    const upstream = [nodeId]
    while (upstream.length) {
      const current = upstream.pop() as string
      for (const parent of this.computed.predecessors.get(current) || []) {
        if (!related.has(parent)) {
          related.add(parent)
          upstream.push(parent)
        }
      }
    }
    const downstream = [nodeId]
    while (downstream.length) {
      const current = downstream.pop() as string
      for (const child of this.computed.successors.get(current) || []) {
        if (!related.has(child)) {
          related.add(child)
          downstream.push(child)
        }
      }
    }
    return related
  }
}
