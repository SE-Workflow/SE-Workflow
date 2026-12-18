/**
 * Lightweight deterministic force layout for the React Flow graph.
 * It starts from the hierarchical layout, keeps pinned nodes fixed, and uses
 * the same edge set as the rest of the graph model instead of a second
 * layout engine's internal state.
 */
export function forceLayoutNodes(computed: any): void {
  const nodes: any[] = computed.nodes || []
  if (!nodes.length) return
  const nodeMap = new Map<string, any>(
    nodes.map((node: any) => [node.id, node]),
  )
  const pinned = new Set<string>(
    nodes.filter((node) => node.pinned).map((node) => node.id),
  )
  const movable = nodes.filter((node) => !node.pinned)
  if (!movable.length) return

  const centerX =
    nodes.reduce((sum, node) => sum + (Number(node.x) || 0), 0) / nodes.length
  const centerY =
    nodes.reduce((sum, node) => sum + (Number(node.y) || 0), 0) / nodes.length
  const velocities = new Map<string, { x: number; y: number }>(
    movable.map((node: any) => [node.id, { x: 0, y: 0 }]),
  )

  for (let iteration = 0; iteration < 180; iteration += 1) {
    const forces = new Map<string, { x: number; y: number }>(
      movable.map((node: any) => [node.id, { x: 0, y: 0 }]),
    )

    for (let index = 0; index < nodes.length; index += 1) {
      const first = nodes[index]
      for (let other = index + 1; other < nodes.length; other += 1) {
        const second = nodes[other]
        let dx = (Number(first.x) || 0) - (Number(second.x) || 0)
        let dy = (Number(first.y) || 0) - (Number(second.y) || 0)
        let distance = Math.hypot(dx, dy)
        if (distance < 1) {
          dx = (index + 1) * 0.01
          dy = (other + 1) * 0.01
          distance = Math.hypot(dx, dy)
        }
        const strength = 12000 / Math.max(distance * distance, 1)
        const fx = (dx / distance) * strength
        const fy = (dy / distance) * strength
        if (!pinned.has(first.id)) {
          forces.get(first.id)!.x += fx
          forces.get(first.id)!.y += fy
        }
        if (!pinned.has(second.id)) {
          forces.get(second.id)!.x -= fx
          forces.get(second.id)!.y -= fy
        }
      }
    }

    for (const edge of computed.edges || []) {
      const source = nodeMap.get(edge.from)
      const target = nodeMap.get(edge.to)
      if (!source || !target) continue
      const dx = (Number(target.x) || 0) - (Number(source.x) || 0)
      const dy = (Number(target.y) || 0) - (Number(source.y) || 0)
      const distance = Math.max(Math.hypot(dx, dy), 1)
      const desired = 250
      const strength = 0.026 * (distance - desired)
      const fx = (dx / distance) * strength
      const fy = (dy / distance) * strength
      if (!pinned.has(source.id)) {
        forces.get(source.id)!.x += fx
        forces.get(source.id)!.y += fy
      }
      if (!pinned.has(target.id)) {
        forces.get(target.id)!.x -= fx
        forces.get(target.id)!.y -= fy
      }
    }

    let moved = 0
    for (const node of movable) {
      const force = forces.get(node.id)!
      const velocity = velocities.get(node.id)!
      force.x += (centerX - (Number(node.x) || 0)) * 0.0018
      force.y += (centerY - (Number(node.y) || 0)) * 0.0018
      velocity.x = (velocity.x + force.x) * 0.82
      velocity.y = (velocity.y + force.y) * 0.82
      const speed = Math.hypot(velocity.x, velocity.y)
      if (speed > 24) {
        velocity.x = (velocity.x / speed) * 24
        velocity.y = (velocity.y / speed) * 24
      }
      node.x = Math.round(((Number(node.x) || 0) + velocity.x) * 10) / 10
      node.y = Math.round(((Number(node.y) || 0) + velocity.y) * 10) / 10
      moved = Math.max(moved, Math.abs(velocity.x) + Math.abs(velocity.y))
    }
    if (moved < 0.05) break
  }
}
