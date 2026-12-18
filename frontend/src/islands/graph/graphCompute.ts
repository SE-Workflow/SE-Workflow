// @ts-nocheck
/* Graph computation ported from frontend/static/js/app/result.js during the
 * React Flow migration. Keep it behavior-compatible with the legacy page until
 * the legacy script is removed. The function intentionally mutates `plan`,
 * matching the legacy computePlan contract.
 */

export interface ComputePlanOptions {
  dirty?: boolean
  agents?: Record<string, any>
}

const PRIORITY_META = {
  P0: { label: "P0 · 必须", color: "#ef4444" },
  P1: { label: "P1 · 重要", color: "#f59e0b" },
  P2: { label: "P2 · 增强", color: "#64748b" },
};
const EDGE_KINDS = {
  dependency: { label: "交付依赖", dashed: false },
  flow: { label: "流转 / 交接", dashed: true },
  review: { label: "评审 / 验收", dashed: true, dotted: true },
};
const PHASE_LABELS = {
  0: "规划与需求",
  1: "设计与架构",
  2: "基础研发",
  3: "业务研发",
  4: "集成与质量",
  5: "发布与运维",
};
const CRITICAL_COLOR = "#ef4444";
const AGENT_COLORS_FALLBACK = "#64748b";

function clamp(value: number, minimum: number, maximum: number): number {
  return Math.min(maximum, Math.max(minimum, value))
}

function round(value: number, digits = 1): number {
  const factor = 10 ** digits
  return Math.round(Number(value || 0) * factor) / factor
}

function reachable(start: string, target: string, successors: Map<string, string[]>): boolean {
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

function peakConcurrency(intervals: Array<[number, number]>): number {
  const events: Array<[number, number]> = []
  intervals.forEach(([start, finish]) => {
    if (!(finish > start)) return
    events.push([start, 1], [finish, -1])
  })
  events.sort((a, b) => a[0] - b[0] || a[1] - b[1])
  let peak = 0
  let current = 0
  events.forEach(([, delta]) => {
    current += delta
    peak = Math.max(peak, current)
  })
  return peak
}

function numOrNull(value: unknown): number | null {
  if (value === null || value === undefined || value === "") return null
  const number = Number(value)
  return Number.isFinite(number) ? number : null
}

export function computePlan(plan: any, options: ComputePlanOptions = {}): any {
  const state = { dirty: Boolean(options.dirty) };
  const AGENTS: Record<string, any> = options.agents || {};
  const agentMeta = (id: string) =>
    AGENTS[id] || {
      id,
      name: id || "未指派",
      color: AGENT_COLORS_FALLBACK,
      icon: "•",
      role: "",
    };
    const rawNodes = Array.isArray(plan.nodes) ? plan.nodes : [];
    if (!rawNodes.length) throw new Error("方案中没有任务节点");

    const nodes = [];
    const nodeMap = new Map();
    rawNodes.forEach((raw, index) => {
      if (!raw || typeof raw !== "object") return;
      let id = String(raw.id || `T${String(index + 1).padStart(2, "0")}`).trim();
      if (!id) id = `T${String(index + 1).padStart(2, "0")}`;
      while (nodeMap.has(id)) id = `${id}-2`;
      const agentId = AGENTS[raw.agent] ? raw.agent : Object.keys(AGENTS)[0] || "backend";
      const meta = agentMeta(agentId);
      const node = raw;
      node.id = id;
      node.name = String(node.name || `任务 ${index + 1}`).trim() || `任务 ${index + 1}`;
      node.description = String(node.description || "").trim();
      node.module = String(node.module || "通用").trim() || "通用";
      node.priority = PRIORITY_META[node.priority] ? node.priority : "P1";
      node.effort = round(clamp(Number(node.effort) || 1, 0.5, 15), 1);
      node.agent = agentId;
      node.agent_name = meta.name;
      node.agent_color = meta.color;
      node.agent_icon = meta.icon;
      node.agent_role = meta.role || "";
      node.role = String(node.role || meta.role || "").trim() || meta.role || "";
      node.order = Number.isFinite(Number(node.order)) ? Number(node.order) : index;
      node.is_new = Boolean(node.is_new);
      node.x = node.x === null || node.x === undefined || node.x === "" ? null : Number(node.x);
      node.y = node.y === null || node.y === undefined || node.y === "" ? null : Number(node.y);
      if (!Number.isFinite(node.x)) node.x = null;
      if (!Number.isFinite(node.y)) node.y = null;
      node.pinned = Boolean(node.pinned);
      node.resources = node.resources && typeof node.resources === "object" ? node.resources : {};
      node.deadline = numOrNull(node.deadline);
      node.release_time = numOrNull(node.release_time) ?? 0;
      node.scheduled_start = numOrNull(node.scheduled_start);
      node.scheduled_finish = numOrNull(node.scheduled_finish);
      node.scheduled_duration = numOrNull(node.scheduled_duration);
      node.data_ready = numOrNull(node.data_ready);
      node.wait_reason = String(node.wait_reason || "");
      node.wait_kind = String(node.wait_kind || "");
      nodes.push(node);
      nodeMap.set(id, node);
    });
    if (!nodes.length) throw new Error("方案中没有有效的任务节点");

    // ---- 连线：去掉悬空、自环、重复边与成环边
    const edges = [];
    const seenPairs = new Set();
    (Array.isArray(plan.edges) ? plan.edges : []).forEach((raw) => {
      if (!raw || typeof raw !== "object") return;
      const from = String(raw.from || "");
      const to = String(raw.to || "");
      if (!nodeMap.has(from) || !nodeMap.has(to) || from === to) return;
      const pair = `${from}\u0000${to}`;
      if (seenPairs.has(pair)) return;
      seenPairs.add(pair);
      const kind = EDGE_KINDS[raw.kind] ? raw.kind : "dependency";
      edges.push({
        id: String(raw.id || ""),
        from,
        to,
        kind,
        label: String(raw.label || "").trim(),
        critical: false,
      });
    });

    const successors = new Map(nodes.map((node) => [node.id, []]));
    const keptEdges = [];
    edges.forEach((edge) => {
      if (reachable(edge.to, edge.from, successors)) return; // 会形成环
      keptEdges.push(edge);
      successors.get(edge.from).push(edge.to);
    });

    const predecessors = new Map(nodes.map((node) => [node.id, []]));
    successors.forEach((list, id) => {
      list.sort();
      list.forEach((target) => predecessors.get(target).push(id));
    });
    predecessors.forEach((list) => list.sort());

    // ---- 拓扑排序
    const orderIndex = new Map(nodes.map((node) => [node.id, node.order]));
    const indegree = new Map(nodes.map((node) => [node.id, predecessors.get(node.id).length]));
    const queue = nodes
      .filter((node) => indegree.get(node.id) === 0)
      .sort((a, b) => orderIndex.get(a.id) - orderIndex.get(b.id) || a.id.localeCompare(b.id))
      .map((node) => node.id);
    const topo = [];
    while (queue.length) {
      const current = queue.shift();
      topo.push(current);
      for (const next of successors.get(current) || []) {
        indegree.set(next, indegree.get(next) - 1);
        if (indegree.get(next) === 0) {
          queue.push(next);
          queue.sort((a, b) => orderIndex.get(a) - orderIndex.get(b) || a.localeCompare(b));
        }
      }
    }

    // ---- 分层：最长路径 + 原阶段 / 层级提示，最后压缩为连续层
    const levels = new Map(nodes.map((node) => [node.id, 0]));
    topo.forEach((id) => {
      const parents = predecessors.get(id);
      if (parents.length) {
        levels.set(id, Math.max(...parents.map((parent) => levels.get(parent))) + 1);
      }
    });
    const oldStagesForLevels = Array.isArray(plan.stages) ? plan.stages : [];
    oldStagesForLevels.forEach((stage) => {
      const hint = Number(stage.level);
      if (!Number.isFinite(hint)) return;
      (stage.node_ids || []).forEach((id) => {
        if (nodeMap.has(id)) levels.set(id, Math.max(levels.get(id), Math.max(0, hint)));
      });
    });
    nodes.forEach((node) => {
      const hint = Number(node.level);
      if (Number.isFinite(hint)) levels.set(node.id, Math.max(levels.get(node.id), Math.max(0, hint)));
    });
    topo.forEach((id) => {
      for (const next of successors.get(id) || []) {
        levels.set(next, Math.max(levels.get(next), levels.get(id) + 1));
      }
    });
    const uniqueLevels = [...new Set(levels.values())].sort((a, b) => a - b);
    const levelRemap = new Map(uniqueLevels.map((value, index) => [value, index]));
    levels.forEach((value, id) => levels.set(id, levelRemap.get(value)));

    // ---- CPM：最早 / 最晚 / 时差 / 关键路径
    const effort = new Map(nodes.map((node) => [node.id, node.effort]));
    const earliestStart = new Map();
    const earliestFinish = new Map();
    topo.forEach((id) => {
      const parents = predecessors.get(id);
      const start = parents.length ? Math.max(...parents.map((parent) => earliestFinish.get(parent))) : 0;
      earliestStart.set(id, round(start, 2));
      earliestFinish.set(id, round(start + effort.get(id), 2));
    });
    const makespan = Math.max(0, ...earliestFinish.values());
    const latestStart = new Map();
    const latestFinish = new Map();
    const slack = new Map();
    const critical = new Map();
    [...topo].reverse().forEach((id) => {
      const children = successors.get(id);
      const finish = children.length ? Math.min(...children.map((child) => latestStart.get(child))) : makespan;
      latestFinish.set(id, finish);
      const start = round(finish - effort.get(id), 2);
      latestStart.set(id, start);
      const slackValue = round(start - earliestStart.get(id), 2);
      slack.set(id, slackValue);
      critical.set(id, slackValue <= 1e-6);
    });

    let criticalPath = [];
    const finals = nodes.filter((node) => critical.get(node.id));
    if (finals.length) {
      let current = finals.sort(
        (a, b) =>
          earliestFinish.get(b.id) - earliestFinish.get(a.id) ||
          effort.get(b.id) - effort.get(a.id) ||
          a.id.localeCompare(b.id)
      )[0].id;
      criticalPath = [current];
      for (let guard = 0; guard < nodes.length + 1; guard += 1) {
        const candidates = predecessors
          .get(current)
          .filter(
            (parent) =>
              critical.get(parent) &&
              Math.abs(earliestFinish.get(parent) - earliestStart.get(current)) < 1e-6
          )
          .sort((a, b) => earliestFinish.get(b) - earliestFinish.get(a) || effort.get(b) - effort.get(a));
        if (!candidates.length) break;
        current = candidates[0];
        criticalPath.push(current);
      }
      criticalPath.reverse();
    }

    const snapshotCandidate = (!state.dirty && plan.orchestration && !plan.orchestration.stale)
      ? plan.orchestration
      : null;
    const snapshot = (
      snapshotCandidate
      && Array.isArray(snapshotCandidate.assignments)
      && snapshotCandidate.assignments.length
      && Array.isArray(snapshotCandidate.critical_path)
      && snapshotCandidate.critical_path.length
    ) ? snapshotCandidate : null;
    const snapshotStale = Boolean(
      !snapshot || (plan.orchestration && plan.orchestration.stale) || state.dirty
    );
    if (snapshotStale) {
      nodes.forEach((node) => {
        node.scheduled_start = null;
        node.scheduled_finish = null;
        node.scheduled_duration = null;
        node.assignment_source = "";
        node.assignment_score = null;
        node.assignment_overridden = false;
        node.assignment_reason = "";
        node.data_ready = null;
        node.wait_reason = "";
        node.wait_kind = "";
      });
    }
    const snapshotAssignments = new Map(
      ((snapshot && snapshot.assignments) || []).map((item) => [item.task_id, item])
    );
    const snapshotCritical = new Set((snapshot && snapshot.critical_path) || []);
    const snapshotLinks = new Set(
      ((snapshot && snapshot.critical_links) || []).map((link) => `${link.from}\u0000${link.to}`)
    );
    const snapshotFresh = Boolean(snapshot && snapshotCritical.size && snapshotAssignments.size);

    // ---- 阶段名称：优先沿用原阶段名，再按节点投票兜底
    const oldStages = Array.isArray(plan.stages) ? plan.stages : [];
    const oldNamesByLevel = new Map();
    const stageVotes = new Map();
    oldStages.forEach((stage) => {
      const name = String(stage.name || "").trim();
      const oldLevel = Number(stage.level);
      if (name && Number.isFinite(oldLevel) && !oldNamesByLevel.has(oldLevel)) {
        oldNamesByLevel.set(oldLevel, name);
      }
      if (!name) return;
      (stage.node_ids || []).forEach((id) => {
        if (!nodeMap.has(id)) return;
        const level = levels.get(id);
        if (!stageVotes.has(level)) stageVotes.set(level, new Map());
        const votes = stageVotes.get(level);
        votes.set(name, (votes.get(name) || 0) + 1);
      });
    });
    const stageName = (level) => {
      const votes = stageVotes.get(level);
      if (votes && votes.size) {
        return [...votes.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))[0][0];
      }
      if (oldNamesByLevel.has(level)) return oldNamesByLevel.get(level);
      return PHASE_LABELS[level] || `阶段 ${level + 1}`;
    };

    const stageBuckets = new Map();
    nodes.forEach((node) => {
      const level = levels.get(node.id);
      if (!stageBuckets.has(level)) stageBuckets.set(level, []);
      stageBuckets.get(level).push(node.id);
    });
    // 阶段起止必须优先用快照里的 HEFT 区间；节点上的 scheduled_* 只在
    // 快照缺失时兜底，避免旧数据/部分回填时把 CPM 当成实际排期。
    const stageSchedule = (node) => {
      const assignment = snapshotAssignments.get(node.id);
      if (assignment) {
        const start = numOrNull(assignment.start);
        const finish = numOrNull(assignment.finish);
        if (start !== null && finish !== null) {
          return {
            start,
            finish,
            data_ready: numOrNull(assignment.data_ready),
            wait_kind: String(assignment.wait_kind || ""),
          };
        }
      }
      if (node.scheduled_start !== null && node.scheduled_finish !== null) {
        return {
          start: node.scheduled_start,
          finish: node.scheduled_finish,
          data_ready: node.data_ready,
          wait_kind: node.wait_kind,
        };
      }
      return null;
    };
    const stages = [...stageBuckets.keys()]
      .sort((a, b) => a - b)
      .map((level) => {
        const ids = stageBuckets
          .get(level)
          .sort((a, b) => orderIndex.get(a) - orderIndex.get(b) || a.localeCompare(b));
        const members = ids.map((id) => nodeMap.get(id)).filter(Boolean);
        const scheduled = members
          .map((node) => ({ node, slot: stageSchedule(node) }))
          .filter((item) => item.slot);
        const start = scheduled.length
          ? Math.min(...scheduled.map((item) => item.slot.start))
          : null;
        const finish = scheduled.length
          ? Math.max(...scheduled.map((item) => item.slot.finish))
          : null;
        const peak = scheduled.length
          ? peakConcurrency(scheduled.map((item) => [item.slot.start, item.slot.finish]))
          : 0;
        return {
          level,
          name: stageName(level),
          parallel: scheduled.length ? peak > 1 : false,
          node_ids: ids,
          effort: round(ids.reduce((sum, id) => sum + effort.get(id), 0), 1),
          start: start === null ? null : round(start, 2),
          finish: finish === null ? null : round(finish, 2),
          peak,
          waiting: scheduled.filter(
            (item) =>
              item.slot.wait_kind &&
              item.slot.data_ready !== null &&
              item.slot.start > item.slot.data_ready + 1e-6
          ).length,
        };
      });

    // ---- 回写节点
    nodes.forEach((node) => {
      const id = node.id;
      const scheduled = snapshotAssignments.get(id);
      if (scheduled) {
        node.scheduled_start = numOrNull(scheduled.start);
        node.scheduled_finish = numOrNull(scheduled.finish);
        node.scheduled_duration = numOrNull(scheduled.duration);
        node.data_ready = numOrNull(scheduled.data_ready);
        node.wait_reason = String(scheduled.wait_reason || "");
        node.wait_kind = String(scheduled.wait_kind || "");
        node.assignment_source = String(scheduled.source || "");
        node.assignment_score = scheduled.score
          ? numOrNull(scheduled.score.total_score)
          : numOrNull(scheduled.assignment_score);
        node.assignment_overridden = Boolean(scheduled.overridden);
        node.assignment_reason = String(scheduled.override_reason || "");
      }
      node.level = levels.get(id);
      const stage = stages.find((item) => item.level === node.level);
      node.stage = stage ? stage.name : stageName(node.level);
      node.cpm_critical = Boolean(critical.get(id));
      node.schedule_critical = snapshotFresh
        ? snapshotCritical.has(id)
        : Boolean(critical.get(id));
      node.critical = node.schedule_critical;
      node.cpm_earliest_start = earliestStart.get(id);
      node.cpm_earliest_finish = earliestFinish.get(id);
      node.earliest_start = snapshotFresh && node.scheduled_start !== null
        ? node.scheduled_start
        : earliestStart.get(id);
      node.earliest_finish = snapshotFresh && node.scheduled_finish !== null
        ? node.scheduled_finish
        : earliestFinish.get(id);
      node.latest_start = latestStart.get(id);
      node.slack = slack.get(id);
      node.depends_on = [...predecessors.get(id)];
      node.successors = [...successors.get(id)];
    });

    // ---- 回写边
    keptEdges.forEach((edge, index) => {
      edge.id = `E${String(index + 1).padStart(3, "0")}`;
      const from = nodeMap.get(edge.from);
      const to = nodeMap.get(edge.to);
      edge.critical = snapshotFresh
        ? Boolean(
            snapshotLinks.has(`${edge.from}\u0000${edge.to}`) ||
              (from &&
                to &&
                from.schedule_critical &&
                to.schedule_critical &&
                from.scheduled_finish !== null &&
                to.scheduled_start !== null &&
                Math.abs(from.scheduled_finish - to.scheduled_start) < 1e-6)
          )
        : Boolean(
            critical.get(edge.from) &&
              critical.get(edge.to) &&
              Math.abs(earliestFinish.get(edge.from) - earliestStart.get(edge.to)) < 1e-6
          );
    });

    // ---- 必需依赖：优先使用后端 finalize_plan 的统一标记；
    // 旧 plan 没有 edge.essential 时才在前端按同一规则兜底。
    const hasCanonicalEssential = keptEdges.every((edge) => typeof edge.essential === "boolean");
    if (!hasCanonicalEssential) {
      keptEdges.forEach((edge) => {
        edge.essential = Boolean(edge.critical);
      });
      const finishOfTask = (id) => {
        const node = nodeMap.get(id);
        if (!node) return 0;
        return (
          numOrNull(node.scheduled_finish) ??
          numOrNull(node.earliest_finish) ??
          numOrNull(node.cpm_earliest_finish) ??
          0
        );
      };
      const incomingEdges = new Map();
      keptEdges.forEach((edge) => {
        if (!incomingEdges.has(edge.to)) incomingEdges.set(edge.to, []);
        incomingEdges.get(edge.to).push(edge);
      });
      incomingEdges.forEach((edges) => {
        const primary = edges.slice().sort((a, b) =>
          finishOfTask(b.from) - finishOfTask(a.from) ||
          (b.critical ? 1 : 0) - (a.critical ? 1 : 0)
        )[0];
        if (primary) primary.essential = true;
      });
    }

    // ---- 并行分组：保留 LLM 显式标注，再自动补同层分组
    const namedGroups = (Array.isArray(plan.parallel_groups) ? plan.parallel_groups : [])
      .filter((group) => group && group.source === "llm")
      .map((group) => ({
        name: String(group.name || "可并行任务"),
        level: levels.get((group.node_ids || [])[0]),
        node_ids: (group.node_ids || []).filter((id) => nodeMap.has(id)),
        source: "llm",
      }))
      .filter((group) => group.node_ids.length >= 2);
    const parallelGroups = [...namedGroups];
    stages.forEach((stage) => {
      if (stage.node_ids.length > 1 && stage.parallel) {
        parallelGroups.push({
          name: `${stage.name} · 同层并发 ${stage.peak || 0}`,
          level: stage.level,
          node_ids: [...stage.node_ids],
          source: "auto",
        });
      }
    });

    // ---- Agent 负载
    const agentAggregate = new Map();
    nodes.forEach((node) => {
      const meta = agentMeta(node.agent);
      if (!agentAggregate.has(node.agent)) {
        agentAggregate.set(node.agent, {
          id: node.agent,
          name: meta.name,
          role: meta.role || "",
          color: meta.color,
          icon: meta.icon,
          node_ids: [],
          effort: 0,
          p0_count: 0,
        });
      }
      const record = agentAggregate.get(node.agent);
      record.node_ids.push(node.id);
      record.effort += node.effort;
      record.p0_count += node.priority === "P0" ? 1 : 0;
    });
    const totalEffort = round(
      nodes.reduce((sum, node) => sum + node.effort, 0),
      1
    );
    const agents = [...agentAggregate.values()]
      .map((record) => ({
        ...record,
        effort: round(record.effort, 1),
        node_count: record.node_ids.length,
        share: totalEffort ? round(record.effort / totalEffort, 3) : 0,
        node_ids: [...record.node_ids].sort(),
      }))
      .sort((a, b) => b.effort - a.effort || a.name.localeCompare(b.name));

    const modules = new Set(nodes.map((node) => node.module));
    const criticalNodeIds = nodes.filter((node) => node.critical).map((node) => node.id);
    const cpmCriticalIds = nodes.filter((node) => node.cpm_critical).map((node) => node.id);
    const parallelIds = new Set(
      stages.filter((stage) => stage.parallel).flatMap((stage) => stage.node_ids)
    );
    const scheduledFinishes = nodes
      .map((node) => node.scheduled_finish)
      .filter((value) => Number.isFinite(value));
    const scheduleMakespan = scheduledFinishes.length
      ? Math.max(...scheduledFinishes)
      : null;
    const snapshotMetrics = (snapshot && snapshot.metrics) || {};
    const stats = {
      nodes: nodes.length,
      edges: keptEdges.length,
      agents: agents.length,
      modules: modules.size,
      stages: stages.length,
      total_effort: totalEffort,
      critical_days: round(makespan, 2),
      cpm_makespan: round(makespan, 2),
      cpm_critical_nodes: cpmCriticalIds.length,
      schedule_makespan: scheduleMakespan === null ? null : round(scheduleMakespan, 2),
      schedule_critical_nodes: criticalNodeIds.length,
      heft_assigned: scheduledFinishes.length,
      waiting_nodes: nodes.filter(
        (node) =>
          Boolean(node.wait_kind) &&
          node.scheduled_start !== null &&
          node.data_ready !== null &&
          node.scheduled_start > node.data_ready + 1e-6
      ).length,
      critical_nodes: cpmCriticalIds.length,
      parallel_nodes: parallelIds.size,
      parallel_ratio: nodes.length ? round(parallelIds.size / nodes.length, 2) : 0,
      avg_parallelism:
        (snapshotMetrics.parallelism && snapshotMetrics.parallelism.avg_concurrency) ??
        (makespan ? round(totalEffort / makespan, 2) : 0),
      p0_nodes: nodes.filter((node) => node.priority === "P0").length,
    };

    const legend = {
      agents: agents.map((agent) => ({
        id: agent.id,
        label: agent.name,
        color: agent.color,
        icon: agent.icon,
      })),
      priorities: Object.entries(PRIORITY_META).map(([value, meta]) => ({
        value,
        label: meta.label,
        color: meta.color,
      })),
      edge_kinds: Object.entries(EDGE_KINDS)
        .filter(([kind]) => kind === "dependency" || keptEdges.some((edge) => edge.kind === kind))
        .map(([kind, meta]) => ({ kind, ...meta })),
      critical: {
        label: snapshotFresh ? "关键链" : "关键路径（CPM 估算）",
        color: CRITICAL_COLOR,
      },
      stages: stages.map((stage) => ({ level: stage.level, name: stage.name })),
      agents_used: agents.map((agent) => agent.id),
    };

    const effectiveCriticalPath = snapshotFresh
      ? [...snapshotCritical].filter((id) => nodeMap.has(id))
      : criticalPath;
    plan.nodes = nodes;
    plan.edges = keptEdges;
    plan.stages = stages;
    plan.critical_path = effectiveCriticalPath;
    plan.cpm_critical_path = criticalPath;
    plan.parallel_groups = parallelGroups;
    plan.agents = agents;
    plan.stats = stats;
    plan.legend = legend;

    return {
      nodes,
      edges: keptEdges,
      nodeMap,
      edgeMap: new Map(keptEdges.map((edge) => [edge.id, edge])),
      predecessors,
      successors,
      stages,
      agents,
      stats,
      levels,
      criticalPath: effectiveCriticalPath,
      cpmCriticalPath: criticalPath,
      critical,
      schedule: { earliestStart, earliestFinish, latestStart, slack, makespan },
      parallelGroups,
    };
  }

export function orderedStageNodes(computed) {
  const stages = computed.stages.map((stage) => ({ ...stage, node_ids: [...stage.node_ids] }));
  const byLevel = new Map(stages.map((stage) => [stage.level, stage]));
  const maxLevel = stages.length ? Math.max(...stages.map((stage) => stage.level)) : 0;
  const orderOf = (id) => computed.nodeMap.get(id)?.order ?? 0;

  const indexMap = () => {
    const map = new Map();
    stages.forEach((stage) => stage.node_ids.forEach((id, index) => map.set(id, index)));
    return map;
  };

  // 重心法：多轮上下扫描，让子节点尽量靠近其前驱，减少连线交叉。
  let indices = indexMap();
  for (let iteration = 0; iteration < 4; iteration += 1) {
    for (let level = 1; level <= maxLevel; level += 1) {
      const stage = byLevel.get(level);
      if (!stage) continue;
      const scores = new Map();
      stage.node_ids.forEach((id) => {
        const parents = (computed.predecessors.get(id) || []).filter((parent) => indices.has(parent));
        scores.set(
          id,
          parents.length
            ? parents.reduce((sum, parent) => sum + indices.get(parent), 0) / parents.length
            : indices.get(id)
        );
      });
      stage.node_ids.sort(
        (a, b) =>
          scores.get(a) - scores.get(b) ||
          orderOf(a) - orderOf(b) ||
          a.localeCompare(b)
      );
      indices = indexMap();
    }
    for (let level = maxLevel - 1; level >= 0; level -= 1) {
      const stage = byLevel.get(level);
      if (!stage) continue;
      const scores = new Map();
      stage.node_ids.forEach((id) => {
        const children = (computed.successors.get(id) || []).filter((child) => indices.has(child));
        scores.set(
          id,
          children.length
            ? children.reduce((sum, child) => sum + indices.get(child), 0) / children.length
            : indices.get(id)
        );
      });
      stage.node_ids.sort(
        (a, b) =>
          scores.get(a) - scores.get(b) ||
          orderOf(a) - orderOf(b) ||
          a.localeCompare(b)
      );
      indices = indexMap();
    }
  }
  return stages;
}

export function layoutNodes(computed) {
  const ordered = orderedStageNodes(computed);
  const spacingX = 224;
  const spacingY = 118;
  const positions = new Map();

  ordered.forEach((stage) => {
    const count = stage.node_ids.length;
    stage.node_ids.forEach((id, index) => {
      positions.set(id, {
        x: Math.round((index - (count - 1) / 2) * spacingX * 10) / 10,
        y: stage.level * spacingY,
      });
    });
  });

  // 保留重心法排好的同层顺序（影响连线走向与阶段列表展示）
  computed.stages.forEach((stage) => {
    const orderedStage = ordered.find((item) => item.level === stage.level);
    if (orderedStage) stage.node_ids = orderedStage.node_ids;
  });

  computed.nodes.forEach((node) => {
    const fallback = positions.get(node.id) || { x: 0, y: 0 };
    // 用户手动拖拽过的节点保留坐标；其余节点每次结构变化后自动重排。
    if (!node.pinned || !Number.isFinite(node.x) || !Number.isFinite(node.y)) {
      node.x = fallback.x;
      node.y = fallback.y;
    }
  });
}
