import { computePlan, layoutNodes } from './graphCompute'
import type { GraphAgentMeta } from '../../api/graphContext'

export type GraphLayout = 'hierarchical' | 'force'

export interface GraphFilters {
  q: string
  agent: string
  priority: string
}

export interface WorkflowGraphOptions {
  readOnly?: boolean
}

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value))
}

export class WorkflowGraphController {
  readonly agentsCatalog: GraphAgentMeta[]
  readonly agents: Record<string, GraphAgentMeta>
  readonly readOnly: boolean
  initialPlan: any
  plan: any
  computed: any = null
  dirty = false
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
