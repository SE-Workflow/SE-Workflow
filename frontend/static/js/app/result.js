/* =====================================================================
   SE Workflow Studio · V5 唯一结果页
   - 一幅工作流程图：方框 = 任务，连线 / 分层 = Agent 编排
   - 点击方框编辑任务、增删节点与依赖、导出 / 保存 JSON
   ===================================================================== */
(() => {
  "use strict";

  const bootstrapEl = document.getElementById("bootstrap-data");
  if (!bootstrapEl) return;
  let boot;
  try {
    boot = JSON.parse(bootstrapEl.textContent);
  } catch (error) {
    console.error("无法解析方案数据", error);
    return;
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
  const EXECUTION_META = {
    pending: { label: "待执行", icon: "○", background: "#ffffff", border: "#cbd5e1" },
    running: { label: "执行中", icon: "▶", background: "#dbeafe", border: "#2563eb" },
    completed: { label: "已完成", icon: "✓", background: "#dcfce7", border: "#16a34a" },
    failed: { label: "失败", icon: "!", background: "#fee2e2", border: "#dc2626" },
    blocked: { label: "阻塞", icon: "⊘", background: "#fef3c7", border: "#d97706" },
    skipped: { label: "已跳过", icon: "⤼", background: "#f1f5f9", border: "#94a3b8" },
    waiting_human: { label: "待人工", icon: "?", background: "#ffedd5", border: "#ea580c" },
    cancelled: { label: "已停止", icon: "×", background: "#f1f5f9", border: "#94a3b8" },
  };

  const state = {
    plan: boot.plan,
    initialPlan: deepClone(boot.plan),
    planId: boot.plan_id,
    demoLocked: Boolean(boot.plan && boot.plan.meta && boot.plan.meta.demo_case),
    settings: boot.settings || {},
    agentsCatalog: boot.agents_catalog || [],
    activeView: "graph",
    documentMarkdown: "",
    documentDirty: false,
    documentLoaded: false,
    execution: null,
    execTimer: null,
    execPollTimer: null,
    executionFiles: [],
    executionFilesFor: null,
    executionFilesAt: 0,
    execBusy: false,
    selectedNodeId: null,
    selectedEdgeId: null,
    dirty: false,
    linkMode: false,
    linkSource: null,
    layout: "hierarchical",
    showCritical: true,
    essentialOnly: true,
    filters: { q: "", agent: "", priority: "" },
    computed: null,
    visibleMap: new Map(),
    nodesDS: null,
    edgesDS: null,
    network: null,
    toastTimer: null,
    saveTimer: null,
    saving: false,
    lastSavedAt: "",
  };

  const AGENTS = Object.fromEntries(state.agentsCatalog.map((agent) => [agent.id, agent]));

  const $ = (id) => document.getElementById(id);

  // ------------------------------------------------------------------
  // 基础工具
  // ------------------------------------------------------------------
  function deepClone(value) {
    return JSON.parse(JSON.stringify(value));
  }

  const ESC_MAP = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, (char) => ESC_MAP[char]);
  }

  function truncate(text, length) {
    const chars = Array.from(String(text || ""));
    return chars.length > length ? `${chars.slice(0, length - 1).join("")}…` : chars.join("");
  }

  function clamp(value, minimum, maximum) {
    return Math.min(maximum, Math.max(minimum, value));
  }

  function round(value, digits = 1) {
    const factor = 10 ** digits;
    return Math.round(Number(value || 0) * factor) / factor;
  }

  function fmt(value) {
    return String(round(value, 1)).replace(/\.0$/, "");
  }

  function nowText() {
    return new Date().toLocaleTimeString("zh-CN", { hour12: false });
  }

  function agentMeta(id) {
    return (
      AGENTS[id] || {
        id,
        name: id || "未指派",
        color: AGENT_COLORS_FALLBACK,
        icon: "•",
        role: "",
      }
    );
  }

  function tint(hex, alpha) {
    const match = /^#?([a-f\d]{6})$/i.exec(String(hex || ""));
    if (!match) return `rgba(100, 116, 139, ${alpha})`;
    const value = parseInt(match[1], 16);
    return `rgba(${(value >> 16) & 255}, ${(value >> 8) & 255}, ${value & 255}, ${alpha})`;
  }

  function edgeKindMeta(kind) {
    return EDGE_KINDS[kind] || EDGE_KINDS.dependency;
  }

  function guardDemoReadOnly() {
    if (!state.demoLocked) return false;
    showToast("演示案例为只读回放，不能修改内容。", "error");
    return true;
  }

  // ------------------------------------------------------------------
  // 图算法：分层、CPM、关键路径、并行分组
  // ------------------------------------------------------------------
  function reachable(start, target, successors) {
    if (start === target) return true;
    const stack = [start];
    const seen = new Set([start]);
    while (stack.length) {
      const current = stack.pop();
      for (const next of successors.get(current) || []) {
        if (next === target) return true;
        if (!seen.has(next)) {
          seen.add(next);
          stack.push(next);
        }
      }
    }
    return false;
  }

  function peakConcurrency(intervals) {
    const events = [];
    intervals.forEach(([start, finish]) => {
      if (!(finish > start)) return;
      events.push([start, 1], [finish, -1]);
    });
    events.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    let peak = 0;
    let current = 0;
    events.forEach(([, delta]) => {
      current += delta;
      peak = Math.max(peak, current);
    });
    return peak;
  }

  function numOrNull(value) {
    if (value === null || value === undefined || value === "") return null;
    const number = Number(value);
    return Number.isFinite(number) ? number : null;
  }

  function computePlan(plan) {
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

  // ------------------------------------------------------------------
  // 自定义分层排版
  // ------------------------------------------------------------------
  function orderedStageNodes(computed) {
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

  function layoutNodes(computed) {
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

  function relayoutGraph() {
    if (!state.computed) return;
    const hadPinned = state.computed.nodes.some((node) => node.pinned);
    state.computed.nodes.forEach((node) => {
      node.pinned = false;
      node.x = null;
      node.y = null;
    });
    if (hadPinned) markDirty();
    renderGraph({ fit: true, preserveView: false });
    showToast("已恢复自动分层排版；拖拽方框可自由移动", "success");
  }

  // ------------------------------------------------------------------
  // 节点 / 边视图
  // ------------------------------------------------------------------
  function executionTask(nodeId) {
    return (state.execution && state.execution.tasks && state.execution.tasks[nodeId]) || null;
  }

  function nodeCoreColor(node) {
    const agentColor = node.agent_color || AGENT_COLORS_FALLBACK;
    const isCritical = state.showCritical && node.critical;
    const exec = executionTask(node.id);
    if (exec && exec.status !== "pending" && EXECUTION_META[exec.status]) {
      const meta = EXECUTION_META[exec.status];
      return {
        background: meta.background,
        border: meta.border,
        highlight: { background: meta.background, border: meta.border },
        hover: { background: meta.background, border: meta.border },
      };
    }
    return {
      background: tint(agentColor, 0.1),
      border: isCritical ? CRITICAL_COLOR : agentColor,
      highlight: { background: tint(agentColor, 0.2), border: agentColor },
      hover: { background: tint(agentColor, 0.16), border: agentColor },
    };
  }

  function nodeView(node) {
    const isCritical = state.showCritical && node.critical;
    const exec = executionTask(node.id);
    const execMeta = exec ? EXECUTION_META[exec.status] : null;
    const statusPrefix = execMeta && exec.status !== "pending" ? `${execMeta.icon} ` : "";
    const view = {
      id: node.id,
      label: `${statusPrefix}${node.id} · ${truncate(node.name, 14)}\n${node.agent_icon || "•"} ${node.agent_name}`,
      title: nodeTooltip(node),
      shape: "box",
      margin: { top: 9, bottom: 9, left: 12, right: 12 },
      widthConstraint: { minimum: 156, maximum: 200 },
      color: nodeCoreColor(node),
      borderWidth: exec && exec.status === "running" ? 3.5 : isCritical ? 3 : 1.8,
      font: {
        color: "#1e293b",
        size: 12.5,
        face: "Segoe UI, PingFang SC, Microsoft YaHei, Noto Sans SC, sans-serif",
        multi: false,
      },
      shadow: { enabled: true, color: "rgba(15, 23, 42, 0.09)", size: 8, x: 0, y: 4 },
    };
    if (Number.isFinite(node.x) && Number.isFinite(node.y)) {
      view.x = node.x;
      view.y = node.y;
    }
    if (state.layout === "force" && node.pinned) {
      view.fixed = true;
    }
    return view;
  }

  function edgeView(edge) {
    const critical = Boolean(state.showCritical && edge.critical);
    const kind = edgeKindMeta(edge.kind);
    return {
      id: edge.id,
      from: edge.from,
      to: edge.to,
      // 连线说明只在悬停提示里展示，画布上不渲染文字，避免长依赖图被标签淹没。
      label: "",
      title: edgeTooltip(edge),
      // 默认只显示关键链和每个任务的主依赖；选中任务或取消勾选后再展开其余依赖。
      hidden: Boolean(state.essentialOnly && !edge.essential),
      arrows: { to: { enabled: true, scaleFactor: 0.55 } },
      color: {
        color: critical ? CRITICAL_COLOR : "#b9c5d8",
        highlight: critical ? CRITICAL_COLOR : "#6366f1",
        hover: critical ? CRITICAL_COLOR : "#64748b",
        opacity: 1,
      },
      width: critical ? 2.4 : 1.25,
      dashes: kind.dotted ? [2, 4] : kind.dashed ? [6, 4] : false,
      smooth: {
        enabled: true,
        type: "cubicBezier",
        roundness: 0.3,
      },
    };
  }

  function nodeTooltip(node) {
    const dependencies = (node.depends_on || [])
      .map((id) => {
        const found = state.computed && state.computed.nodeMap.get(id);
        return found ? `${id} ${found.name}` : id;
      })
      .join("、");
    const successors = (node.successors || [])
      .map((id) => {
        const found = state.computed && state.computed.nodeMap.get(id);
        return found ? `${id} ${found.name}` : id;
      })
      .join("、");
    const exec = executionTask(node.id);
    const execMeta = exec ? EXECUTION_META[exec.status] : null;
    const hasHeft = node.scheduled_start != null && state.computed && state.computed.snapshotFresh;
    return [
      `<div class="tt-title">${esc(node.id)} · ${esc(node.name)}</div>`,
      node.critical ? `<span class="tt-badge">${hasHeft ? "关键链任务" : "关键路径任务"}</span>` : "",
      execMeta
        ? `<span class="tt-badge exec-badge">${esc(execMeta.icon)} 执行状态：${esc(execMeta.label)}</span>`
        : "",
      exec && exec.result && exec.result.summary
        ? `<div class="tt-exec">${esc(exec.result.summary)}</div>`
        : "",
      node.description ? `<div style="margin-bottom:6px">${esc(node.description)}</div>` : "",
      `<div class="tt-row"><span class="tt-key">模块</span><span class="tt-val">${esc(node.module)}</span></div>`,
      `<div class="tt-row"><span class="tt-key">优先级</span><span class="tt-val">${esc(
        PRIORITY_META[node.priority].label
      )}</span></div>`,
      `<div class="tt-row"><span class="tt-key">工作量</span><span class="tt-val">${fmt(
        node.effort
      )} 人天</span></div>`,
      `<div class="tt-row"><span class="tt-key">Agent</span><span class="tt-val">${esc(
        node.agent_name
      )} · ${esc(node.role || node.agent_role)}</span></div>`,
      `<div class="tt-row"><span class="tt-key">阶段</span><span class="tt-val">${esc(
        node.stage
      )} · 第 ${node.level + 1} 层</span></div>`,
      `<div class="tt-row"><span class="tt-key">${hasHeft ? "HEFT" : "CPM"}</span><span class="tt-val">第 ${fmt(
        node.scheduled_start ?? node.earliest_start
      )}–${fmt(node.scheduled_finish ?? node.earliest_finish)} 天${
        hasHeft ? ` · 时长 ${fmt(node.scheduled_duration)} 天` : "（估算）"
      }</span></div>`,
      `<div class="tt-row"><span class="tt-key">CPM</span><span class="tt-val">ES ${fmt(
        node.cpm_earliest_start ?? node.earliest_start
      )} · 时差 ${fmt(node.slack)} 天</span></div>`,
      node.wait_reason
        ? `<div class="tt-row"><span class="tt-key">等待</span><span class="tt-val">${esc(node.wait_reason)}</span></div>`
        : "",
      `<div class="tt-row"><span class="tt-key">前置</span><span class="tt-val">${esc(
        dependencies || "无"
      )}</span></div>`,
      `<div class="tt-row"><span class="tt-key">后继</span><span class="tt-val">${esc(
        successors || "无"
      )}</span></div>`,
      `<div class="tt-row"><span class="tt-key">验收</span><span class="tt-val">${esc(
        node.acceptance
      )}</span></div>`,
    ]
      .filter(Boolean)
      .join("");
  }

  function edgeTooltip(edge) {
    const from = state.computed.nodeMap.get(edge.from);
    const to = state.computed.nodeMap.get(edge.to);
    return [
      `<div class="tt-title">${esc(edge.from)} → ${esc(edge.to)}</div>`,
      `<div class="tt-row"><span class="tt-key">类型</span><span class="tt-val">${esc(
        edgeKindMeta(edge.kind).label
      )}</span></div>`,
      `<div class="tt-row"><span class="tt-key">起点</span><span class="tt-val">${esc(
        from ? from.name : edge.from
      )}</span></div>`,
      `<div class="tt-row"><span class="tt-key">终点</span><span class="tt-val">${esc(
        to ? to.name : edge.to
      )}</span></div>`,
      edge.critical ? '<span class="tt-badge">关键链连线</span>' : "",
      edge.label ? `<div class="tt-row"><span class="tt-key">说明</span><span class="tt-val">${esc(edge.label)}</span></div>` : "",
    ]
      .filter(Boolean)
      .join("");
  }

  // ------------------------------------------------------------------
  // 网络配置与渲染
  // ------------------------------------------------------------------
  function networkOptions() {
    const force = state.layout === "force";
    return {
      autoResize: true,
      // 分层坐标由 layoutNodes() 计算，关闭 vis 自带的 hierarchical，
      // 这样节点拖拽后不会被布局引擎吸回去。
      layout: { hierarchical: { enabled: false } },
      physics: force
        ? {
            enabled: true,
            stabilization: { enabled: true, iterations: 220, updateInterval: 25, fit: true },
            barnesHut: {
              gravitationalConstant: -9000,
              centralGravity: 0.25,
              springLength: 160,
              springConstant: 0.035,
              damping: 0.2,
              avoidOverlap: 0.2,
            },
          }
        : { enabled: false },
      interaction: {
        hover: true,
        tooltipDelay: 130,
        navigationButtons: false,
        keyboard: false,
        multiselect: false,
        selectConnectedEdges: false,
        dragNodes: !state.demoLocked,
      },
      nodes: {
        shape: "box",
        borderWidth: 2,
        chosen: false,
      },
      edges: {
        selectionWidth: 0,
        hoverWidth: 0.4,
      },
      configure: false,
    };
  }

  function renderGraph({ fit = false, preserveView = true } = {}) {
    if (!window.vis || !window.vis.Network) {
      $("graph").innerHTML =
        '<div class="graph-empty"><p>vis-network 未能加载，请刷新页面或检查 static/vendor 目录。</p></div>';
      return;
    }
    const previousView =
      state.network && preserveView
        ? { position: state.network.getViewPosition(), scale: state.network.getScale() }
        : null;

    const computed = computePlan(state.plan);
    state.computed = computed;
    layoutNodes(computed);

    if (state.selectedNodeId && !computed.nodeMap.has(state.selectedNodeId)) {
      state.selectedNodeId = null;
    }
    if (state.selectedEdgeId && !computed.edgeMap.has(state.selectedEdgeId)) {
      state.selectedEdgeId = null;
    }
    if (state.linkSource && !computed.nodeMap.has(state.linkSource)) {
      state.linkSource = null;
    }

    const nodeViews = computed.nodes.map(nodeView);
    const edgeViews = computed.edges.map(edgeView);

    if (!state.network) {
      state.nodesDS = new vis.DataSet(nodeViews);
      state.edgesDS = new vis.DataSet(edgeViews);
      state.network = new vis.Network(
        $("graph"),
        { nodes: state.nodesDS, edges: state.edgesDS },
        networkOptions()
      );
      bindNetworkEvents();
    } else {
      state.nodesDS.clear();
      state.edgesDS.clear();
      state.nodesDS.add(nodeViews);
      state.edgesDS.add(edgeViews);
      if (previousView) {
        state.network.moveTo({ position: previousView.position, scale: previousView.scale, animation: false });
      }
    }

    renderAllPanels();
    applyFilters();
    if (fit) fitGraph();
    updateSaveState();
  }

  function fitGraph({ minScale = "auto" } = {}) {
    if (!state.network) return;
    const visibleIds = state.computed.nodes
      .filter((node) => state.visibleMap.get(node.id) !== false)
      .map((node) => node.id);
    window.requestAnimationFrame(() => {
      state.network.fit({
        nodes: visibleIds.length ? visibleIds : undefined,
        animation: false,
      });
      const scale = state.network.getScale();
      if (minScale === 0 || !visibleIds.length) return;

      // 大图自动适配后文字会小到不可读。默认按“宽度舒适缩放”显示，
      // 保证横向不裁切；竖向看不完可以拖拽平移。点「适应窗口」查看全图。
      const points = state.network.getPositions(visibleIds);
      const xs = Object.values(points).map((point) => point.x);
      const ys = Object.values(points).map((point) => point.y);
      const graphWidth = Math.max(...xs) - Math.min(...xs) + 200;
      const canvasWidth = $("graph").clientWidth || 900;
      const canvasHeight = $("graph").clientHeight || 640;
      const widthFit = (canvasWidth - 48) / Math.max(1, graphWidth);
      const comfort = Math.min(0.82, Math.max(0.6, widthFit));
      if (scale < comfort) {
        const position = {
          x: (Math.min(...xs) + Math.max(...xs)) / 2,
          y: Math.min(...ys) + (canvasHeight / 2 - 70) / comfort,
        };
        state.network.moveTo({ position, scale: comfort, animation: false });
      }
    });
  }

  function applyFilters() {
    if (!state.computed || !state.nodesDS) return;
    const query = state.filters.q.trim().toLowerCase();
    const visible = new Map();
    state.computed.nodes.forEach((node) => {
      let match = true;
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
          .join(" ")
          .toLowerCase();
        match = haystack.includes(query);
      }
      if (match && state.filters.agent) match = node.agent === state.filters.agent;
      if (match && state.filters.priority) match = node.priority === state.filters.priority;
      visible.set(node.id, match);
    });
    state.visibleMap = visible;

    const visibleCount = [...visible.values()].filter(Boolean).length;
    const empty = $("graph-empty");
    if (empty) empty.hidden = visibleCount > 0;

    applyHighlight();
  }

  function collectRelated(nodeId) {
    const related = new Set([nodeId]);
    const upstream = [nodeId];
    while (upstream.length) {
      const current = upstream.pop();
      for (const parent of state.computed.predecessors.get(current) || []) {
        if (!related.has(parent)) {
          related.add(parent);
          upstream.push(parent);
        }
      }
    }
    const downstream = [nodeId];
    while (downstream.length) {
      const current = downstream.pop();
      for (const child of state.computed.successors.get(current) || []) {
        if (!related.has(child)) {
          related.add(child);
          downstream.push(child);
        }
      }
    }
    return related;
  }

  function applyHighlight() {
    if (!state.computed || !state.nodesDS) return;
    const computed = state.computed;
    const selectingNode = state.selectedNodeId;
    const selectingEdge = state.selectedEdgeId;
    const hasSelection = Boolean(selectingNode || selectingEdge);
    const related = selectingNode ? collectRelated(selectingNode) : new Set();

    const nodeUpdates = computed.nodes.map((node) => {
      const base = nodeView(node);
      if (state.visibleMap.get(node.id) === false) return { ...base, hidden: true };
      if (!hasSelection || related.has(node.id)) {
        return {
          ...base,
          hidden: false,
          borderWidth: node.id === selectingNode ? 4 : base.borderWidth,
        };
      }
      return {
        ...base,
        hidden: false,
        color: {
          background: "#f8fafc",
          border: "#e2e8f0",
          highlight: { background: "#f8fafc", border: "#e2e8f0" },
          hover: { background: "#f8fafc", border: "#e2e8f0" },
        },
        borderWidth: 1.2,
        font: { ...base.font, color: "#94a3b8" },
      };
    });
    state.nodesDS.update(nodeUpdates);

    const edgeUpdates = computed.edges.map((edge) => {
      const base = edgeView(edge);
      const endpointsVisible =
        state.visibleMap.get(edge.from) !== false && state.visibleMap.get(edge.to) !== false;
      if (!endpointsVisible) return { ...base, hidden: true };
      if (!hasSelection) {
        // 无选中时：默认保留关键链和主依赖；取消“必要依赖”后恢复全部。
        return { ...base, hidden: Boolean(state.essentialOnly && !edge.essential) };
      }
      let active = false;
      if (selectingEdge) active = edge.id === selectingEdge;
      else if (selectingNode) active = related.has(edge.from) && related.has(edge.to);
      if (active) return { ...base, hidden: false };
      if (state.essentialOnly && !edge.essential) return { ...base, hidden: true };
      return {
        ...base,
        hidden: false,
        color: { color: "#e2e8f0", highlight: "#e2e8f0", hover: "#e2e8f0", opacity: 1 },
        width: 1,
        font: { ...base.font, color: "#cbd5e1" },
      };
    });
    state.edgesDS.update(edgeUpdates);
  }

  function bindNetworkEvents() {
    state.network.on("click", (params) => {
      if (state.linkMode) {
        if (params.nodes.length) handleLinkClick(params.nodes[0]);
        return;
      }
      if (params.nodes.length) {
        selectNode(params.nodes[0]);
      } else if (params.edges.length) {
        selectEdge(params.edges[0]);
      } else {
        clearSelection();
      }
    });

    state.network.on("doubleClick", (params) => {
      if (params.nodes.length && state.network) {
        state.network.focus(params.nodes[0], {
          scale: 1.15,
          animation: { duration: 400, easingFunction: "easeInOutQuad" },
        });
      }
    });

    // 拖拽后记录坐标并固定该节点，后续编辑 / 重排不会把它吸回原位。
    state.network.on("dragEnd", (params) => {
      if (!params.nodes.length) return;
      const positions = state.network.getPositions(params.nodes);
      let changed = false;
      params.nodes.forEach((id) => {
        const node = state.computed.nodeMap.get(id);
        const position = positions[id];
        if (!node || !position) return;
        node.x = round(position.x, 1);
        node.y = round(position.y, 1);
        node.pinned = true;
        changed = true;
      });
      if (changed) {
        markDirty();
      }
    });
  }

  // ------------------------------------------------------------------
  // 选择与侧栏
  // ------------------------------------------------------------------
  function selectNode(nodeId) {
    if (!state.computed || !state.computed.nodeMap.has(nodeId)) return;
    state.selectedNodeId = nodeId;
    state.selectedEdgeId = null;
    renderInspector();
    applyHighlight();
  }

  function selectEdge(edgeId) {
    if (!state.computed || !state.computed.edgeMap.has(edgeId)) return;
    state.selectedEdgeId = edgeId;
    state.selectedNodeId = null;
    renderInspector();
    applyHighlight();
  }

  function clearSelection() {
    state.selectedNodeId = null;
    state.selectedEdgeId = null;
    renderInspector();
    applyHighlight();
  }

  function renderAllPanels() {
    renderStats();
    renderLegend();
    renderStages();
    renderAgents();
    renderParallel();
    renderExecutionCard();
    renderInspector();
    renderMetaChips();
    updateFooter();
  }

  function renderStats() {
    const stats = state.computed.stats;
    const cards = [
      [stats.nodes, "任务方框"],
      [stats.edges, "依赖连线"],
      [stats.agents, "承接 Agent"],
      [stats.stages, "执行阶段"],
      [
        `${fmt(stats.schedule_makespan ?? stats.critical_days)}<small>天</small>`,
        stats.schedule_makespan != null ? "HEFT 工期" : "CPM 工期（未排期）",
        stats.schedule_makespan != null
          ? `CPM 估算 ${fmt(stats.cpm_makespan ?? stats.critical_days)} 天`
          : "尚无 HEFT 快照；保存或重新生成后会显示真实排期",
      ],
      [`${fmt(stats.total_effort)}<small>人天</small>`, "总工作量"],
    ];
    $("stat-strip").innerHTML = cards
      .map(
        ([value, label, title]) =>
          `<div class="stat-card"${title ? ` title="${esc(title)}"` : ""}><span class="stat-value">${value}</span><span class="stat-label">${esc(label)}</span></div>`
      )
      .join("");
  }

  function renderLegend() {
    const plan = state.plan;
    const agents = plan.agents || [];
    const usedKinds = new Set((plan.edges || []).map((edge) => edge.kind));
    const edgeItems = Object.entries(EDGE_KINDS)
      .filter(([kind]) => kind === "dependency" || usedKinds.has(kind))
      .map(([kind, meta]) => {
        const cls = meta.dotted ? "dotted" : meta.dashed ? "dashed" : "";
        return `<span class="legend-item"><i class="legend-line ${cls}"></i>${esc(meta.label)}</span>`;
      })
      .join("");
    const execLegend = state.execution
      ? `<div class="legend-group"><span class="lg-label">执行</span>${Object.entries(EXECUTION_META)
          .filter(([status]) => status !== "pending")
          .map(
            ([status, meta]) =>
              `<span class="legend-item"><i class="legend-status" style="--c:${meta.border}"></i>${meta.icon} ${meta.label}</span>`
          )
          .join("")}</div>`
      : "";

    $("legend").innerHTML = `
      <div class="legend-group">
        <span class="lg-label">Agent</span>
        ${agents
          .map(
            (agent) =>
              `<span class="legend-item" data-agent-filter="${esc(agent.id)}" style="cursor:pointer" title="${
                esc(agent.role)
              }"><i class="legend-dot" style="--c:${esc(agent.color)}"></i>${esc(agent.icon)} ${esc(
                agent.name
              )}</span>`
          )
          .join("")}
      </div>
      <div class="legend-group"><span class="lg-label">连线</span>${edgeItems}</div>
      <div class="legend-group">
        <span class="lg-label">标记</span>
        <span class="legend-item"><i class="legend-line critical"></i>关键链（红框 / 红线）</span>
        <span class="legend-item">方框底色 / 标签 = 承接 Agent</span>
      </div>
      ${execLegend}
      <div class="legend-group">
        <span class="lg-label">排版</span>
        <span class="legend-item">上下 = 依赖先后</span>
        <span class="legend-item">同层 = 无硬依赖（并发以排期为准）</span>
      </div>
    `;
  }

  function renderStages() {
    const stages = state.computed.stages;
    $("stage-card").innerHTML = `
      <div class="card-head"><h2>执行阶段</h2><span class="count-badge">${stages.length}</span></div>
      <ol class="stage-list">
        ${stages
          .map(
            (stage) => `
          <li class="stage-item">
            <span class="stage-index">${stage.level + 1}</span>
            <div class="stage-info">
              <div class="stage-name" title="${esc(stage.name)}">${esc(stage.name)}</div>
              <div class="stage-meta">${stage.node_ids.length} 个任务 · ${
                stage.start !== null
                  ? `第 ${fmt(stage.start)}–${fmt(stage.finish)} 天`
                  : "待排期"
              } · ${
                stage.peak > 1 ? `同层并发 ${stage.peak}` : "实际无重叠"
              } · ${fmt(stage.effort)} 人天${
                stage.waiting ? ` · ${stage.waiting} 个等待` : ""
              }</div>
            </div>
            <button class="stage-jump" type="button" data-level="${stage.level}">定位</button>
          </li>`
          )
          .join("")}
      </ol>
    `;
  }

  function renderAgents() {
    const agents = state.computed.agents;
    const maxEffort = Math.max(1, ...agents.map((agent) => agent.effort));
    $("agent-card").innerHTML = `
      <div class="card-head"><h2>Agent 负载</h2><span class="count-badge">${agents.length}</span></div>
      <ul class="agent-load-list">
        ${agents
          .map(
            (agent) => `
          <li data-agent-filter="${esc(agent.id)}" style="cursor:pointer" title="${esc(agent.role)}">
            <i class="agent-dot" style="--c:${esc(agent.color)}"></i>
            <span class="agent-load-name">${esc(agent.icon)} ${esc(agent.name)}</span>
            <span class="agent-load-bar"><i style="--c:${esc(agent.color)};width:${Math.max(
              4,
              Math.round((agent.effort / maxEffort) * 100)
            )}%"></i></span>
            <span class="agent-load-val">${agent.node_count} 个 · ${fmt(agent.effort)} 人天</span>
          </li>`
          )
          .join("")}
      </ul>
    `;
  }

  function renderParallel() {
    const groups = state.computed.parallelGroups;
    const body = groups.length
      ? groups
          .map(
            (group) => `
          <div class="parallel-group">
            <b>${esc(group.name)} ${group.source === "auto" ? '<span class="muted">· 自动识别</span>' : ""}</b>
            <div class="dep-list">
              ${group.node_ids
                .map(
                  (id) =>
                    `<button type="button" class="dep-chip" data-node="${esc(id)}">${esc(id)}</button>`
                )
                .join("")}
            </div>
          </div>`
          )
          .join("")
      : '<p class="inspector-text">当前没有可并行任务组。串行链路越短，并行度越高。</p>';
    $("parallel-card").innerHTML = `
      <div class="card-head"><h2>可并行任务</h2><span class="count-badge">${groups.length}</span></div>
      <div class="parallel-list">${body}</div>
    `;
  }

  const EXEC_ROLE_LABELS = { executor: "执行 Agent", verifier: "验收 Agent", delivery: "交付验收" };
  const TOOL_LABELS = {
    list_files: "查看文件",
    read_file: "读取文件",
    write_file: "写入文件",
    edit_file: "修改文件",
    search_files: "搜索",
    run_command: "执行命令",
    submit_task: "提交任务",
    submit_verification: "提交验收",
  };

  function isAgentExecution(execution) {
    return Boolean(execution && (execution.execution_mode || execution.execution_backend) === "agent");
  }

  function eventResultText(value) {
    if (value === null || value === undefined) return "";
    if (typeof value === "string") return value;
    if (typeof value !== "object") return String(value);
    if (value.error) return `错误：${value.error}`;
    if (typeof value.output === "string" && value.output) return value.output;
    if (typeof value.content === "string" && value.content) return value.content;
    if (Array.isArray(value.entries)) return value.entries.join("\n");
    if (Array.isArray(value.matches)) {
      return value.matches.map((item) => `${item.path}:${item.line} ${item.text}`).join("\n");
    }
    return JSON.stringify(value, null, 2);
  }

  function renderAgentEvent(event) {
    const role = EXEC_ROLE_LABELS[event.role] || event.role || "Agent";
    const tool = TOOL_LABELS[event.tool] || event.tool || "步骤";
    const args = event.args && typeof event.args === "object" ? event.args : {};
    const time = String(event.at || "").slice(11, 19);
    const failed = event.ok === false;
    return `<details class="exec-run-step${failed ? " is-fail" : ""}">
      <summary><span class="exec-run-time">${esc(time)}</span><span class="exec-run-tool"><b>${esc(role)}</b> · ${esc(tool)}</span><span class="exec-run-state">${failed ? "×" : "✓"}</span></summary>
      <div class="exec-run-body">
        ${event.detail ? `<p>${esc(event.detail)}</p>` : ""}
        ${args.path ? `<p class="exec-run-arg"><code>${esc(args.path)}</code>${args.chars ? ` · ${args.chars} 字符` : ""}</p>` : ""}
        ${event.result ? `<pre>${esc(truncate(eventResultText(event.result), 3000))}</pre>` : ""}
      </div>
    </details>`;
  }

  function renderAgentEvents(events) {
    if (!events.length) return '<p class="muted">还没有工具调用记录。</p>';
    return `<div class="exec-run-log">${events.slice(-220).map(renderAgentEvent).join("")}</div>`;
  }

  function renderTaskHistory(task) {
    const history = Array.isArray(task.history) ? task.history : [];
    if (history.length <= 1) return "";
    return `<details class="exec-history">
      <summary>尝试与返工记录（${history.length}）</summary>
      <ol>${history.map((entry) => {
        const verification = entry.verification || {};
        const passed = entry.passed;
        return `<li class="${passed ? "pass" : "fail"}">
          <b>第 ${entry.attempt} 次 · ${passed ? "验收通过" : "验收未通过"}</b>
          ${entry.agent_summary ? `<p>执行摘要：${esc(truncate(entry.agent_summary, 700))}</p>` : ""}
          ${entry.error ? `<p class="exec-error">${esc(truncate(entry.error, 700))}</p>` : ""}
          ${verification.summary ? `<p>验收结论：${esc(truncate(verification.summary, 700))}</p>` : ""}
        </li>`;
      }).join("")}</ol>
    </details>`;
  }

  function renderChecks(checks, emptyLabel) {
    if (!checks.length) return `<p class="muted">${esc(emptyLabel || "暂未回传验收项。")}</p>`;
    return `<ul class="exec-checks">${checks.map((check) => `<li class="${check.passed ? "pass" : "fail"}">
      ${check.passed ? "✓" : "×"} ${esc(check.item)}${check.error ? `<p>${esc(check.error)}</p>` : ""}
      ${check.evidence ? `<p class="exec-evidence-text">证据：${esc(truncate(check.evidence, 600))}</p>` : ""}
    </li>`).join("")}</ul>`;
  }

  function renderTaskResult(result, backend, task, events) {
    if (!result) {
      if (task && isAgentExecution(state.execution) && task.status === "running") {
        return `<p class="muted">执行 Agent 正在工作；展开「执行过程」可查看实时工具调用。</p>
          <details class="exec-run" ${events.length ? "open" : ""}>
            <summary>执行过程（${events.length} 步）</summary>${renderAgentEvents(events)}
          </details>`;
      }
      return '<p class="muted">暂无执行结果。</p>';
    }
    const checks = result.checks || [];
    const artifacts = result.artifacts || [];
    const agent = backend === "agent";
    const verdict = backend === "simulated" ? "模拟检查"
      : checks.some(check => !check.passed) ? "验收未通过"
      : checks.length ? "验收项均通过" : "待验收 · 暂未回传检查";
    const artifactList = artifacts.map(artifact => {
      const value = esc(artifact);
      if (/^https?:\/\/[^\s]+$/i.test(artifact)) {
        return `<li><a href="${value}" target="_blank" rel="noopener noreferrer">${value}</a></li>`;
      }
      if (agent) {
        const href = `/api/plan/${encodeURIComponent(state.planId)}/execution/file?path=${encodeURIComponent(artifact)}`;
        return `<li><a href="${href}" target="_blank" rel="noopener noreferrer"><code>${value}</code></a>
          <a class="exec-file-download" href="${href}&download=1" title="下载文件">↓</a></li>`;
      }
      return `<li><code>${value}</code></li>`;
    }).join("");
    return `
      <p>${esc(result.summary || "")}</p>
      ${result.verified === false ? '<p class="muted">未验证：不构成验收证据。</p>' : ""}
      ${result.output ? `<p class="exec-output">${esc(result.output)}</p>` : ""}
      ${agent && task && task.attempts > 1 ? `<p class="exec-attempts">共尝试 ${task.attempts} 次，自动返工 ${task.retries || 0} 次。</p>` : ""}
      ${renderTaskHistory(task || {})}
      <div class="exec-evidence">
        <section><h3>交付物${agent ? ` · ${artifacts.length}` : ""}</h3>${artifactList ? `<ul>${artifactList}</ul>`
          : `<p class="muted">${backend === "simulated" ? "模拟执行没有生成文件。" : (agent ? "本次任务没有新增或修改文件。" : "执行服务尚未回传产物。")}</p>`}</section>
        <section><h3>${verdict}</h3>${checks.length ? renderChecks(checks) : ""}</section>
      </div>
      ${agent ? `<details class="exec-run" ${task && task.status === "running" ? "open" : ""}>
        <summary>执行过程（${events.length} 步工具调用）</summary>${renderAgentEvents(events)}
      </details>` : ""}
      ${result.error ? `<p class="exec-error">${esc(result.error)}</p>` : ""}
    `;
  }

  function renderDelivery(execution) {
    const delivery = execution.delivery;
    if (!delivery) return "";
    const passed = Boolean(delivery.passed);
    return `<section class="exec-delivery ${passed ? "is-pass" : "is-fail"}">
      <h3>最终交付验收 · ${passed ? "通过" : "未通过"}</h3>
      ${delivery.summary ? `<p>${esc(delivery.summary)}</p>` : ""}
      ${renderChecks(delivery.checks || [], "还没有交付验收记录。")}
    </section>`;
  }

  function renderDeliverable(execution) {
    const item = execution && execution.deliverable;
    if (!item || !item.status) return "";
    if (item.status === "published") {
      return `<p class="exec-deliverable">正常交付物已自动保存到 <code>${esc(item.path || "")}</code></p>`;
    }
    if (item.status === "publishing") {
      return '<p class="exec-deliverable muted">正在自动保存正常交付物到 deliverables/ …</p>';
    }
    if (item.status === "failed") {
      return `<p class="exec-deliverable exec-deliverable-fail">交付物自动保存失败：${esc(item.error || "")}</p>`;
    }
    return "";
  }

  function renderWorkspaceFiles() {
    if (state.executionFilesFor !== state.execution?.run_id) {
      return '<p class="muted">正在读取工作区文件…</p>';
    }
    if (!state.executionFiles.length) return '<p class="muted">工作区目前为空。</p>';
    return `<ul class="exec-workspace-files">${state.executionFiles.slice(0, 300).map((file) => {
      const href = `/api/plan/${encodeURIComponent(state.planId)}/execution/file?path=${encodeURIComponent(file.path)}`;
      return `<li><a href="${href}" target="_blank" rel="noopener noreferrer"><code>${esc(file.path)}</code></a>
        <span class="muted">${Number(file.size || 0).toLocaleString()} B</span>
        <a class="exec-file-download" href="${href}&download=1" title="下载文件">↓</a></li>`;
    }).join("")}</ul>`;
  }

  function refreshExecutionFiles(runId, force = false) {
    if (!runId) return;
    const now = Date.now();
    if (!force && state.executionFilesFor === runId && now - state.executionFilesAt < 1500) return;
    state.executionFilesAt = now;
    fetch(`/api/plan/${encodeURIComponent(state.planId)}/execution/workspace`)
      .then((response) => response.json().then((payload) => ({ ok: response.ok, payload })))
      .then(({ ok, payload }) => {
        if (!ok) throw new Error(payload.error || "读取工作区失败");
        if (state.execution?.run_id !== runId) return;
        state.executionFiles = Array.isArray(payload.files) ? payload.files : [];
        state.executionFilesFor = runId;
        const container = $("exec-workspace-list");
        if (container) container.innerHTML = renderWorkspaceFiles();
      })
      .catch(() => {
        if (state.execution?.run_id === runId) state.executionFilesFor = runId;
      });
  }

  function renderExecutionCard() {
    const card = $("execution-card");
    if (!card) return;
    renderTaskContext("execution");
    if (!state.execution) {
      card.hidden = true;
      card.innerHTML = "";
      return;
    }
    const execution = state.execution;
    const backend = execution.execution_mode || execution.execution_backend;
    const agent = isAgentExecution(execution);
    const listPosition = card.querySelector(".exec-list")?.scrollTop || 0;
    const openRows = new Map(Array.from(card.querySelectorAll("[data-execution-task-id]"),
      (row) => [row.dataset.executionTaskId, row.open]));
    const selectedId = state.activeView === "execution" ? state.selectedNodeId : null;
    const tasks = Object.values(execution.tasks || {});
    const completed = tasks.filter((task) => task.status === "completed").length;
    const failed = tasks.filter((task) => ["failed", "blocked"].includes(task.status)).length;
    const waiting = tasks.filter((task) => task.status === "waiting_human").length;
    const percent = tasks.length ? Math.round((completed / tasks.length) * 100) : 0;
    const statusMeta =
      EXECUTION_META[execution.status] ||
      {
        completed_with_issues: { label: "完成但有阻塞", icon: "!", border: "#d97706" },
      }[execution.status] || {
        label: execution.status,
        icon: "•",
        border: "#64748b",
      };
    const events = Array.isArray(execution.events) ? execution.events : [];
    const rows = (state.computed?.nodes || [])
      .map((node) => {
        const task = execution.tasks?.[node.id];
        if (!task) return "";
        const meta = EXECUTION_META[task.status] || EXECUTION_META.pending;
        const isTraced = node.id === selectedId;
        const isOpen = openRows.get(node.id) ?? isTraced;
        const taskEvents = events.filter((event) => event.task_id === node.id && event.kind === "tool");
        return `<details class="exec-task${isTraced ? " is-traced" : ""}" data-execution-task-id="${esc(node.id)}"${isOpen ? " open" : ""}>
          <summary><span class="exec-task-id">${esc(node.id)}</span><span class="exec-task-name">${esc(node.name)}</span><span class="exec-task-status" style="--c:${meta.border}">${meta.icon} ${meta.label}</span></summary>
          <div class="exec-task-body">
            ${renderTaskResult(task.result, backend, task, taskEvents)}
          </div>
        </details>`;
      })
      .join("");
    const usage = execution.usage || {};
    const tokenText = usage.total_tokens
      ? ` · Token ${Number(usage.total_tokens).toLocaleString()}`
      : "";
    const modelText = agent && execution.model ? ` · 模型 ${execution.model}` : "";
    card.hidden = false;
    card.innerHTML = `
      <div class="card-head">
        <h2>${backend === "simulated" ? "模拟执行记录" : (agent ? "内置 Agent 执行记录" : "HTTP 执行记录")}</h2>
        <span class="exec-badge" style="--c:${statusMeta.border}">${statusMeta.icon} ${esc(statusMeta.label)}</span>
      </div>
      <div class="exec-progress"><i style="width:${percent}%"></i></div>
      <p class="exec-summary">${completed}/${tasks.length} 完成${failed ? ` · ${failed} 异常` : ""}${waiting ? ` · ${waiting} 待人工` : ""}${execution.summary && execution.summary.unverified ? ` · ${execution.summary.unverified} 未验证` : ""}${tokenText}${modelText}</p>
      ${backend === "simulated"
        ? `<p class="muted">模拟执行：仅验证结构与依赖推进，自检项不是真实验收证据${(execution.acceptance_gaps || []).length ? `；${execution.acceptance_gaps.length} 个任务缺验收契约` : ""}。</p>`
        : (agent
          ? `<p class="muted">真实执行：每个任务由独立子 Agent 在工作区内读写文件、执行命令；完成后由独立验收 Agent 核验。执行记录：${esc(execution.workspace || "")}</p>`
          : `<p class="muted">真实执行：${esc(execution.executor_endpoint || "外部执行服务")} 返回自检与证据。</p>`)}
      ${agent ? `<div class="exec-workspace">
        <div class="exec-workspace-head">
          <b>工作区文件</b>
          <span class="muted">${esc(execution.workspace || "")}</span>
          <a class="button btn-mini" href="/api/plan/${encodeURIComponent(state.planId)}/execution/workspace.zip" download>下载工作区 ZIP</a>
        </div>
        <div id="exec-workspace-list">${renderWorkspaceFiles()}</div>
      </div>` : ""}
      ${renderDelivery(execution)}
      ${renderDeliverable(execution)}
      ${execution.status === "waiting_human" ? '<button class="btn-primary small exec-human-btn" type="button" data-exec-human>处理人工干预</button>' : ""}
      <p class="exec-current">${execution.current_task ? `当前：${esc(execution.current_task)}` : "当前无运行任务"}${execution.phase === "delivery_verification" ? " · 正在执行最终交付验收" : ""}</p>
      <div class="exec-list">${rows}</div>
    `;
    card.querySelector(".exec-list").scrollTop = listPosition;
    const humanButton = card.querySelector("[data-exec-human]");
    if (humanButton) humanButton.addEventListener("click", openHumanModal);
    if (agent) refreshExecutionFiles(execution.run_id);
  }

  // ------------------------------------------------------------------
  const VIEWS = ["decompose", "graph", "document", "schedule", "execution"];

  function renderTaskContext(view) {
    const context = $(`${view}-task-context`);
    const node = state.computed?.nodeMap.get(state.selectedNodeId);
    context.hidden = !node;
    if (!node) return;
    context.querySelector("[data-task-name]").textContent = `${node.id} · ${node.name}`;
    const result = context.querySelector("[data-task-status]");
    if (view === "schedule") {
      result.textContent = state.dirty ? "排期以最近保存的计划为准。" : "";
    } else {
      const task = state.execution?.tasks?.[node.id];
      result.textContent = task ? `执行状态：${(EXECUTION_META[task.status] || EXECUTION_META.pending).label}`
        : "暂无此任务的执行记录。";
    }
    result.hidden = !result.textContent;
  }

  function reloadScheduleFrame() {
    const frame = $("schedule-frame");
    if (!frame?.dataset.src) return;
    const url = new URL(frame.dataset.src, window.location.href);
    if (state.selectedNodeId) url.searchParams.set("task", state.selectedNodeId);
    $("schedule-open").href = url.href;
    url.searchParams.set("_ts", String(Date.now()));
    frame.src = url.href;
    renderTaskContext("schedule");
  }

  function focusExecutionTask() {
    if (document.getElementById("execution-island")) return;
    const row = $("execution-card").querySelector(".exec-task.is-traced");
    if (row) {
      row.open = true;
      row.querySelector("summary").focus({ preventScroll: true });
      row.scrollIntoView({ block: "nearest" });
    } else {
      $("execution-task-context").focus({ preventScroll: true });
    }
  }

  function switchView(view) {
    if (!VIEWS.includes(view)) return;
    if (state.activeView === view) return;
    state.activeView = view;

    VIEWS.forEach((name) => {
      $(`tab-${name}`).classList.toggle("is-active", view === name);
      $(`tab-${name}`).setAttribute("aria-selected", String(view === name));
      $(`pane-${name}`).hidden = view !== name;
    });

    if (view === "graph" && state.network) {
      // 容器从隐藏恢复后，vis-network 需要按容器尺寸重绘，并恢复原视角
      const saved = {
        position: state.network.getViewPosition(),
        scale: state.network.getScale(),
      };
      requestAnimationFrame(() =>
        requestAnimationFrame(() => {
          state.network.redraw();
          state.network.moveTo({
            position: saved.position,
            scale: saved.scale,
            animation: false,
          });
        })
      );
    }
    if (view === "document" && !document.getElementById("orchestration-document-island")) {
      loadDocument();
    }
    if (view === "schedule") {
      // 每次进入都按当前方案重新加载，避免保存/补算后还看旧 iframe。
      reloadScheduleFrame();
    }
    if (view === "execution") {
      renderExecutionCard();
      if (state.selectedNodeId) focusExecutionTask();
    }
  }

  function jumpToTask(action) {
    const sourceTaskId = action.dataset.traceTask;
    const taskId = sourceTaskId || state.selectedNodeId;
    const node = state.computed?.nodeMap.get(taskId);
    if (!node || (sourceTaskId && node.is_new)) {
      showToast("该任务已不在当前工作流程图中。", "error");
      return;
    }
    const view = action.dataset.traceView;
    selectNode(taskId);
    switchView(view);
    if (view === "schedule") $("schedule-task-context")?.focus({ preventScroll: true });
    if (view !== "graph") return;
    // 等图从隐藏中恢复并完成重绘，再移动画布。
    requestAnimationFrame(() => requestAnimationFrame(() => {
      if (state.activeView !== "graph" || state.selectedNodeId !== taskId) return;
      if (state.visibleMap.get(taskId)) {
        state.network?.focus(taskId, { animation: { duration: 240 } });
      }
      const trace = $("task-trace");
      trace?.focus({ preventScroll: true });
      trace?.scrollIntoView({ block: "nearest" });
    }));
  }

  // ------------------------------------------------------------------
  // Agent 编排文档
  // ------------------------------------------------------------------
  function renderInline(text) {
    return esc(text)
      .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
      .replace(/`([^`]+)`/g, "<code>$1</code>");
  }

  function renderMarkdown(markdown) {
    const lines = String(markdown || "").split(/\r?\n/);
    const html = [];
    let inList = false;
    let inCode = false;
    let codeLines = [];
    const closeList = () => {
      if (inList) {
        html.push("</ul>");
        inList = false;
      }
    };
    lines.forEach((line) => {
      if (/^```/.test(line.trim())) {
        closeList();
        if (inCode) {
          html.push(`<pre><code>${esc(codeLines.join("\n"))}</code></pre>`);
          codeLines = [];
          inCode = false;
        } else {
          inCode = true;
        }
        return;
      }
      if (inCode) {
        codeLines.push(line);
        return;
      }
      const heading = /^(#{1,4})\s+(.*)$/.exec(line);
      if (heading) {
        closeList();
        const level = heading[1].length;
        html.push(`<h${level}>${renderInline(heading[2])}</h${level}>`);
        return;
      }
      if (/^\s*[-*]\s+/.test(line)) {
        if (!inList) {
          html.push("<ul>");
          inList = true;
        }
        html.push(`<li>${renderInline(line.replace(/^\s*[-*]\s+/, ""))}</li>`);
        return;
      }
      if (/^\s*\d+\.\s+/.test(line)) {
        closeList();
        html.push(`<p class="doc-numbered">${renderInline(line.trim())}</p>`);
        return;
      }
      if (!line.trim()) {
        closeList();
        return;
      }
      closeList();
      html.push(`<p>${renderInline(line)}</p>`);
    });
    if (inCode) html.push(`<pre><code>${esc(codeLines.join("\n"))}</code></pre>`);
    closeList();
    return html.join("");
  }

  function updateDocumentPreview() {
    const editor = $("doc-editor");
    if (!editor) return;
    $("doc-preview").innerHTML = renderMarkdown(editor.value);
    $("doc-count").textContent = `${editor.value.length} 字符`;
    if (state.documentDirty) {
      setDocumentState("有未保存修改", "is-dirty");
    }
  }

  function setDocumentState(text, className = "") {
    const stateEl = $("doc-state");
    if (!stateEl) return;
    stateEl.textContent = text;
    stateEl.className = `doc-state ${className}`.trim();
  }

  function applyDocument(document) {
    const markdown = (document && document.markdown) || "";
    state.documentMarkdown = markdown;
    state.documentDirty = false;
    state.documentLoaded = true;
    if (state.plan) state.plan.agent_document = document;
    const editor = $("doc-editor");
    if (editor) editor.value = markdown;
    updateDocumentPreview();
    const generated = document?.generated_at ? `生成于 ${document.generated_at}` : "";
    if (document?.stale) {
      setDocumentState(`${generated} · 任务图已修改，建议重新生成`, "is-stale");
    } else if (document?.edited) {
      setDocumentState(`${generated} · 已人工编辑 ${document.updated_at || ""}`.trim(), "is-saved");
    } else {
      setDocumentState(generated, "is-saved");
    }
  }

  async function loadDocument(force = false) {
    if (state.documentLoaded && !force) return;
    try {
      const response = await fetch(`/api/plan/${encodeURIComponent(state.planId)}/document`);
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(payload.error || `HTTP ${response.status}`);
      applyDocument(payload.document);
    } catch (error) {
      setDocumentState(`文档读取失败：${error.message || "网络错误"}`, "is-error");
      showToast(`文档读取失败：${error.message || "网络错误"}`, "error");
    }
  }

  async function saveDocument() {
    if (guardDemoReadOnly()) return;
    const editor = $("doc-editor");
    if (!editor) return;
    const markdown = editor.value;
    if (!markdown.trim()) {
      showToast("文档内容不能为空", "error");
      return;
    }
    try {
      const response = await fetch(`/api/plan/${encodeURIComponent(state.planId)}/document`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ markdown }),
      });
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(payload.error || `HTTP ${response.status}`);
      applyDocument(payload.document);
      showToast("编排文档已保存", "success");
    } catch (error) {
      showToast(`文档保存失败：${error.message || "网络错误"}`, "error");
    }
  }

  async function regenerateDocument() {
    if (guardDemoReadOnly()) return;
    if (!window.confirm("重新生成会覆盖当前文档内容，确定继续吗？")) return;
    try {
      const response = await fetch(
        `/api/plan/${encodeURIComponent(state.planId)}/document/regenerate`,
        { method: "POST" }
      );
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(payload.error || `HTTP ${response.status}`);
      applyDocument(payload.document);
      showToast("已按当前任务图重新生成文档", "success");
    } catch (error) {
      showToast(`重新生成失败：${error.message || "网络错误"}`, "error");
    }
  }

  function downloadDocument() {
    const editor = $("doc-editor");
    const text = editor ? editor.value : state.documentMarkdown;
    const blob = new Blob([text], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `agent-work-document-${state.planId}.md`;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
    showToast("已导出 Markdown 文档", "success");
  }

  function renderInspector() {
    const inspector = $("inspector");
    if (state.selectedEdgeId) {
      renderEdgeInspector(inspector);
      lockInspectorForDemo(inspector);
      return;
    }
    if (state.selectedNodeId) {
      const node = state.computed.nodeMap.get(state.selectedNodeId);
      if (node) {
        renderNodeInspector(inspector, node);
        lockInspectorForDemo(inspector);
        return;
      }
    }
    renderOverview(inspector);
    lockInspectorForDemo(inspector);
  }

  function lockInspectorForDemo(inspector) {
    if (!state.demoLocked) return;
    inspector.querySelectorAll("input, select, textarea").forEach((element) => {
      element.disabled = true;
    });
    inspector.querySelectorAll(
      '[data-action="delete"], [data-action="delete-edge"], [data-action="add-node"], [data-remove-in], [data-remove-out]'
    ).forEach((element) => {
      element.hidden = true;
    });
    inspector.querySelectorAll('.form-actions button[type="submit"]').forEach((element) => {
      element.hidden = true;
    });
    inspector.querySelectorAll(".form-hint").forEach((element) => {
      element.textContent = "演示案例为只读回放，不能修改任务或依赖。";
    });
    inspector.querySelectorAll(".inspector-section h3").forEach((heading) => {
      if (heading.textContent.includes("怎么编辑")) heading.closest(".inspector-section").hidden = true;
    });
    if (!inspector.querySelector(".demo-readonly-note")) {
      const note = document.createElement("p");
      note.className = "muted demo-readonly-note";
      note.textContent = "演示案例只读回放：以下内容仅用于查看。";
      inspector.prepend(note);
    }
  }

  function renderOverview(inspector) {
    const plan = state.plan;
    const computed = state.computed;
    const critical = computed.criticalPath
      .map((id) => {
        const node = computed.nodeMap.get(id);
        return node
          ? `<button type="button" class="chain-node" data-select-node="${esc(id)}" title="${esc(
              node.name
            )}">${esc(id)}</button>`
          : "";
      })
      .join('<span class="chain-arrow">→</span>');

    inspector.innerHTML = `
      <div class="inspector-head">
        <div>
          <span class="inspector-kicker">方案概览</span>
          <h2 class="inspector-title">${computed.nodes.length} 个任务 · ${computed.stages.length} 个阶段</h2>
        </div>
      </div>
      <p class="inspector-text">${esc(
        plan.requirement.summary || plan.requirement.raw || "点击任意方框开始编辑。"
      )}</p>
      <div class="inspector-section">
        <h3>${
          computed.stats.schedule_makespan != null
            ? `关键链 · HEFT ${fmt(computed.stats.schedule_makespan)} 天`
            : `关键路径 · CPM ${fmt(computed.stats.critical_days)} 天（尚未排期）`
        } · ${computed.criticalPath.length} 个任务</h3>
        <div class="critical-chain">${critical || '<span class="dep-empty">暂无关键链</span>'}</div>
      </div>
      <div class="inspector-section">
        <h3>怎么编辑</h3>
        <ul class="tip-list">
          <li>点击方框，在右侧修改名称、描述、优先级、工作量、Agent 与验收标准。</li>
          <li>在编辑面板中增删前置 / 后继依赖，或开启「连线模式」点两个方框添加连线。</li>
          <li>保存后立即重算分层、CPM 关键路径与 HEFT 排期；点顶部「保存」写入服务端，点「导出」下载 JSON。</li>
        </ul>
      </div>
      <div class="form-actions">
        <button class="btn-primary small" type="button" data-action="add-node">＋ 新增任务</button>
        <button class="btn-ghost" type="button" data-action="fit">适应窗口</button>
      </div>
    `;
    bindInspectorDelegates(inspector);
  }

  function sourceDesign() {
    const design = state.plan.task_decomposition?.source?.context?.design_handoff;
    if (!design) return null;
    const run = String(design.workflow_id || "");
    const version = String(design.design_version || "");
    const url = /^[0-9a-f]{32}$/.test(run) && /^[1-9]\d*$/.test(version)
      ? `/api/requirements/runs/${run}/artifacts/design/${version}?format=md` : "";
    return {label: String(design.design_artifact_id || (version ? `设计 V${version}` : "")), url};
  }

  function renderTaskTrace(node) {
    const meta = state.plan.meta || {};
    const source = state.plan.task_decomposition || {};
    const version = String(meta.source_requirement_version || source.source_requirement_version || "");
    const projectId = String(meta.source_project_id || source.source_project_id || source.source?.project_id || "");
    const versionLabel = node.is_new ? "手工新增 · 未关联规格"
      : version ? `${meta.mock_demo ? "课程演示 · " : ""}规格 V${esc(version)}` : "未关联规格版本";
    const download = !node.is_new && !meta.mock_demo && /^[0-9a-f]{32}$/.test(projectId) && /^[1-9]\d*$/.test(version)
      ? `<a class="inline-link" href="/api/requirements/runs/${projectId}/spec.md?version=${version}">下载需求规格</a>` : "";
    const design = node.is_new ? null : sourceDesign();
    const formatIds = (items) => Array.isArray(items) && items.length
      ? items.map((id) => `<code>${esc(id)}</code>`).join(" ") : "未记录";
    return `<section class="task-trace" id="task-trace" aria-labelledby="task-trace-heading" tabindex="-1">
      <h3 id="task-trace-heading">任务追溯</h3>
      <dl>
        <dt>来源需求</dt><dd>${versionLabel} ${download}</dd>
        <dt>来源设计</dt><dd>${design?.label ? esc(design.label) : "未关联设计"} ${design?.url ? `<a class="inline-link" href="${design.url}">下载设计规格</a>` : ""}</dd>
        <dt>需求编号</dt><dd>${formatIds(node.requirement_ids)}</dd>
        <dt>设计模块</dt><dd>${formatIds(node.design_ids)}</dd>
        <dt>验收编号</dt><dd>${formatIds(node.acceptance_ids)}</dd>
      </dl>
      <div class="task-trace-actions">
        <button class="btn-mini" type="button" data-trace-view="schedule">定位到甘特图</button>
        <button class="btn-mini" type="button" data-trace-view="execution">查看执行结果</button>
      </div>
    </section>`;
  }

  function renderNodeInspector(inspector, node) {
    const agentOptions = state.agentsCatalog
      .map(
        (agent) =>
          `<option value="${esc(agent.id)}" ${agent.id === node.agent ? "selected" : ""}>${esc(
            agent.icon
          )} ${esc(agent.name)}</option>`
      )
      .join("");
    const priorityOptions = Object.entries(PRIORITY_META)
      .map(
        ([value, meta]) =>
          `<option value="${value}" ${value === node.priority ? "selected" : ""}>${esc(meta.label)}</option>`
      )
      .join("");

    const dependencies = node.depends_on || [];
    const successors = node.successors || [];
    const available = state.computed.nodes
      .filter((candidate) => candidate.id !== node.id && !dependencies.includes(candidate.id))
      .sort((a, b) => a.order - b.order || a.id.localeCompare(b.id));

    const depChips = dependencies.length
      ? dependencies
          .map(
            (id) =>
              `<button type="button" class="dep-chip" data-remove-in="${esc(id)}" title="点击移除依赖">${esc(
                id
              )} ×</button>`
          )
          .join("")
      : '<span class="dep-empty">无前置任务</span>';
    const succChips = successors.length
      ? successors
          .map(
            (id) =>
              `<button type="button" class="dep-chip" data-remove-out="${esc(id)}" title="点击移除依赖">${esc(
                id
              )} ×</button>`
          )
          .join("")
      : '<span class="dep-empty">无后继任务</span>';

    inspector.innerHTML = `
      <form class="node-form" id="node-form" autocomplete="off">
        <div class="inspector-head">
          <div>
            <span class="inspector-kicker">编辑任务 · ${esc(node.id)}</span>
            <h2 class="inspector-title">${esc(node.name)}</h2>
          </div>
          <button type="button" class="icon-btn" data-action="cancel" aria-label="关闭编辑">×</button>
        </div>
        ${renderTaskTrace(node)}
        <label class="field"><span>任务名称</span>
          <input data-field="name" maxlength="60" value="${esc(node.name)}" required>
        </label>
        <div class="field-row three">
          <label class="field"><span>优先级</span><select data-field="priority">${priorityOptions}</select></label>
          <label class="field"><span>工作量（人天）</span>
            <input type="number" data-field="effort" min="0.5" max="15" step="0.5" value="${node.effort}">
          </label>
          <label class="field"><span>所属模块</span>
            <input data-field="module" maxlength="40" value="${esc(node.module)}">
          </label>
        </div>
        <label class="field"><span>承接 Agent</span>
          <select data-field="agent">${agentOptions}</select>
        </label>
        <label class="field"><span>职责 / 分工</span>
          <input data-field="role" maxlength="120" value="${esc(node.role || node.agent_role)}">
        </label>
        <label class="field"><span>任务描述</span>
          <textarea data-field="description" rows="3" maxlength="600">${esc(node.description)}</textarea>
        </label>
        <label class="field"><span>验收标准</span>
          <textarea data-field="acceptance" rows="2" maxlength="300">${esc(node.acceptance)}</textarea>
        </label>

        <div class="field">
          <span>前置依赖（${dependencies.length}）</span>
          <div class="dep-list">
            ${depChips}
            <select class="dep-add" id="dep-add" aria-label="添加前置依赖">
              <option value="">＋ 添加…</option>
              ${available
                .map(
                  (candidate) =>
                    `<option value="${esc(candidate.id)}">${esc(candidate.id)} · ${esc(
                      truncate(candidate.name, 18)
                    )}</option>`
                )
                .join("")}
            </select>
          </div>
        </div>
        <div class="field">
          <span>后继任务（${successors.length}）</span>
          <div class="dep-list">${succChips}</div>
        </div>

        <div class="node-meta-grid">
          <div><span>执行阶段</span><b>${esc(node.stage)}</b></div>
          <div><span>层级</span><b>第 ${node.level + 1} 层</b></div>
          <div><span>${node.scheduled_start != null ? "HEFT 排期" : "CPM 估算"}</span><b>第 ${fmt(node.scheduled_start ?? node.earliest_start)}–${fmt(node.scheduled_finish ?? node.earliest_finish)} 天</b></div>
          <div><span>CPM 时差</span><b>${fmt(node.slack)} 天 ${node.cpm_critical ? "· CPM 关键" : ""}</b></div>
          <div><span>${node.scheduled_start != null ? "关键链" : "关键路径"}</span><b>${node.schedule_critical ? "是" : "否"}</b></div>
          <div><span>等待原因</span><b>${esc(node.wait_reason || "无")}</b></div>
        </div>

        <div class="form-actions">
          <button class="btn-primary small" type="submit">保存修改</button>
          <button class="btn-ghost" type="button" data-action="cancel">取消</button>
          <button class="btn-danger" type="button" data-action="delete">删除任务</button>
        </div>
        <p class="form-hint">保存后立即更新流程图、分层与底层 JSON；顶部「保存」可写入服务端。</p>
        ${renderExecutionBlock(node)}
      </form>
    `;
    bindNodeForm(inspector, node);
  }

  function renderExecutionBlock(node) {
    const exec = executionTask(node.id);
    if (!exec) return "";
    const meta = EXECUTION_META[exec.status] || EXECUTION_META.pending;
    const result = exec.result;
    const checks = result && result.checks && result.checks.length
      ? `<ul class="exec-checks">${result.checks
          .map((check) => `<li class="${check.passed ? "pass" : "fail"}">${check.passed ? "✓" : "×"} ${esc(check.item)}</li>`)
          .join("")}</ul>`
      : "";
    return `
      <details class="exec-result-card">
        <summary>执行结果 · ${esc(meta.icon)} ${esc(meta.label)}（默认隐藏，点击展开）</summary>
        <div class="exec-result-body">
          ${
            result
              ? `<p><b>${esc(result.summary || "已完成")}</b></p>
                 ${result.output ? `<p class="muted">${esc(result.output)}</p>` : ""}
                 ${result.artifacts && result.artifacts.length ? `<p class="muted">产物：${result.artifacts.map(esc).join("、")}</p>` : ""}
                 ${checks || '<p class="muted">暂无验收检查项。</p>'}
                 ${result.error ? `<p class="exec-error">${esc(result.error)}</p>` : ""}`
              : `<p class="muted">该任务${esc(meta.label)}，暂无执行结果。</p>`
          }
          ${
            exec.conflicts && exec.conflicts.length
              ? `<p class="exec-attempts">自我调整 ${exec.adjustments || exec.conflicts.length} 次</p>
                 <ul class="exec-conflicts">${exec.conflicts
                   .map((item) => `<li>第 ${item.attempt} 次：${esc(item.message)}</li>`)
                   .join("")}</ul>`
              : ""
          }
        </div>
      </details>
    `;
  }

  function renderEdgeInspector(inspector) {
    const edge = state.computed.edgeMap.get(state.selectedEdgeId);
    if (!edge) {
      renderOverview(inspector);
      return;
    }
    const from = state.computed.nodeMap.get(edge.from);
    const to = state.computed.nodeMap.get(edge.to);
    inspector.innerHTML = `
      <div class="inspector-head">
        <div>
          <span class="inspector-kicker">编辑连线 · ${esc(edge.id)}</span>
          <h2 class="inspector-title">${esc(edge.from)} → ${esc(edge.to)}</h2>
        </div>
        <button type="button" class="icon-btn" data-action="cancel" aria-label="关闭">×</button>
      </div>
      <div class="edge-endpoints">
        <button type="button" class="edge-node" data-select-node="${esc(edge.from)}">
          ${esc(from ? from.name : edge.from)}<small>${esc(edge.from)}</small>
        </button>
        <span class="edge-arrow">→</span>
        <button type="button" class="edge-node" data-select-node="${esc(edge.to)}">
          ${esc(to ? to.name : edge.to)}<small>${esc(edge.to)}</small>
        </button>
      </div>
      <div class="node-meta-grid">
        <div><span>连线类型</span><b>${esc(edgeKindMeta(edge.kind).label)}</b></div>
        <div><span>关键链</span><b>${edge.critical ? "是" : "否"}</b></div>
        <div><span>起点 Agent</span><b>${esc(from ? from.agent_name : "-")}</b></div>
        <div><span>终点 Agent</span><b>${esc(to ? to.agent_name : "-")}</b></div>
      </div>
      ${edge.label ? `<p class="inspector-text">说明：${esc(edge.label)}</p>` : ""}
      <div class="form-actions">
        <button class="btn-danger" type="button" data-action="delete-edge">删除连线</button>
        <button class="btn-ghost" type="button" data-action="cancel">关闭</button>
      </div>
      <p class="form-hint">删除连线后，图层级与关键路径会自动重算。</p>
    `;
    bindInspectorDelegates(inspector);
  }

  function bindInspectorDelegates(container) {
    container.querySelectorAll("[data-select-node]").forEach((button) => {
      button.addEventListener("click", () => selectNode(button.dataset.selectNode));
    });
    container.querySelectorAll("[data-agent-filter]").forEach((element) => {
      element.addEventListener("click", () => {
        $("filter-agent").value = element.dataset.agentFilter;
        state.filters.agent = element.dataset.agentFilter;
        applyFilters();
      });
    });
    const cancel = container.querySelector('[data-action="cancel"]');
    if (cancel) cancel.addEventListener("click", clearSelection);
    const deleteEdge = container.querySelector('[data-action="delete-edge"]');
    if (deleteEdge) {
      deleteEdge.addEventListener("click", () => {
        if (guardDemoReadOnly()) return;
        if (!state.selectedEdgeId) return;
        const edge = state.computed.edgeMap.get(state.selectedEdgeId);
        if (!edge) return;
        removeEdge(edge.from, edge.to, `已删除连线 ${edge.from} → ${edge.to}`);
        state.selectedEdgeId = null;
        renderGraph({ preserveView: true });
      });
    }
    const addNode = container.querySelector('[data-action="add-node"]');
    if (addNode) addNode.addEventListener("click", addNodeAction);
    const fit = container.querySelector('[data-action="fit"]');
    if (fit) fit.addEventListener("click", () => fitGraph());
  }

  function bindNodeForm(container, node) {
    const form = container.querySelector("#node-form");
    if (!form) return;

    form.addEventListener("submit", (event) => {
      event.preventDefault();
      if (guardDemoReadOnly()) return;
      const read = (name) => form.querySelector(`[data-field="${name}"]`).value.trim();
      const name = read("name");
      if (!name) {
        showToast("任务名称不能为空", "error");
        form.querySelector('[data-field="name"]').focus();
        return;
      }
      const effort = clamp(Number(read("effort")) || 0.5, 0.5, 15);
      const agentId = AGENTS[read("agent")] ? read("agent") : node.agent;
      const oldAgent = node.agent;
      node.name = name;
      node.module = read("module") || "通用";
      node.priority = PRIORITY_META[read("priority")] ? read("priority") : "P1";
      node.effort = round(effort, 1);
      node.agent = agentId;
      const meta = agentMeta(agentId);
      node.agent_name = meta.name;
      node.agent_color = meta.color;
      node.agent_icon = meta.icon;
      node.agent_role = meta.role || "";
      node.role = read("role") || (oldAgent !== agentId ? meta.role : node.role) || meta.role || "";
      node.description = read("description");
      node.acceptance = read("acceptance");
      markDirty();
      state.selectedNodeId = node.id;
      state.selectedEdgeId = null;
      renderGraph({ preserveView: true });
      renderInspector();
      showToast("任务已更新；保存后会按最新依赖重算 HEFT 排期", "success");
    });

    const cancel = form.querySelector('[data-action="cancel"]');
    if (cancel) cancel.addEventListener("click", clearSelection);

    const remove = form.querySelector('[data-action="delete"]');
    if (remove) {
      remove.addEventListener("click", () => {
        if (guardDemoReadOnly()) return;
        if (state.plan.nodes.length <= 1) {
          showToast("至少保留一个任务节点", "error");
          return;
        }
        if (!window.confirm(`确定删除任务「${node.name}」及与其相连的所有依赖吗？`)) return;
        state.plan.nodes = state.plan.nodes.filter((item) => item.id !== node.id);
        state.plan.edges = state.plan.edges.filter(
          (edge) => edge.from !== node.id && edge.to !== node.id
        );
        state.selectedNodeId = null;
        state.selectedEdgeId = null;
        state.linkSource = null;
        markDirty();
        renderGraph({ fit: true });
        showToast(`已删除任务 ${node.id}`, "success");
      });
    }

    form.querySelectorAll("[data-remove-in]").forEach((chip) => {
      chip.addEventListener("click", () => {
        if (guardDemoReadOnly()) return;
        removeEdge(chip.dataset.removeIn, node.id, `已移除依赖 ${chip.dataset.removeIn} → ${node.id}`);
        state.selectedNodeId = node.id;
        renderGraph({ preserveView: true });
        renderInspector();
      });
    });
    form.querySelectorAll("[data-remove-out]").forEach((chip) => {
      chip.addEventListener("click", () => {
        if (guardDemoReadOnly()) return;
        removeEdge(node.id, chip.dataset.removeOut, `已移除依赖 ${node.id} → ${chip.dataset.removeOut}`);
        state.selectedNodeId = node.id;
        renderGraph({ preserveView: true });
        renderInspector();
      });
    });

    const addDependency = form.querySelector("#dep-add");
    if (addDependency) {
      addDependency.addEventListener("change", () => {
        const source = addDependency.value;
        if (!source) return;
        addEdge(source, node.id);
        state.selectedNodeId = node.id;
        renderGraph({ preserveView: true });
        renderInspector();
      });
    }
  }

  // ------------------------------------------------------------------
  // 编辑操作
  // ------------------------------------------------------------------
  // 编辑任何节点/边后，旧 HEFT 排期不再是当前方案的排期：先在前端
  // 失效快照并清掉节点上的排期字段，保存后由服务端补算。否则页面会在
  // 编辑后继续把旧 scheduled_* 画成“Agent 排期”，并可能误标关键链。
  function invalidateScheduleSnapshot(reason) {
    const plan = state.plan;
    if (!plan) return;
    plan.meta = plan.meta || {};
    plan.meta.schedule_stale = true;
    if (plan.orchestration && typeof plan.orchestration === "object") {
      plan.orchestration.stale = true;
      plan.orchestration.stale_reason = reason || "方案已编辑，旧 HEFT 排期失效。";
    }
    const scheduleFields = [
      "scheduled_start", "scheduled_finish", "scheduled_duration",
      "assignment_source", "assignment_score", "assignment_overridden",
      "assignment_reason", "assignment_score_note", "data_ready",
      "wait_reason", "wait_kind",
    ];
    (plan.nodes || []).forEach((node) => {
      scheduleFields.forEach((key) => { node[key] = null; });
      node.schedule_critical = false;
      node.critical = Boolean(node.cpm_critical);
    });
    (plan.edges || []).forEach((edge) => {
      // 旧 essential 是上一次 HEFT 边集的产物；图编辑后必须让
      // computePlan 按最新依赖重新选主依赖，不能继续沿用。
      delete edge.essential;
      edge.critical = false;
    });
    plan.critical_path = Array.isArray(plan.cpm_critical_path)
      ? plan.cpm_critical_path.slice()
      : [];
    (plan.stages || []).forEach((stage) => {
      stage.start = null;
      stage.finish = null;
      stage.peak = 0;
      stage.parallel = false;
      stage.waiting = 0;
    });
    if (plan.stats) {
      plan.stats.schedule_makespan = null;
      plan.stats.schedule_critical_nodes = 0;
      plan.stats.heft_assigned = 0;
      plan.stats.waiting_nodes = 0;
      plan.stats.orchestrator_health = null;
      plan.stats.orchestrator_makespan = null;
      plan.stats.avg_parallelism = 0;
    }
    if (plan.legend && plan.legend.critical) {
      plan.legend.critical.label = "关键路径（CPM 估算）";
    }
    const handoff = document.querySelector(".handoff-banner");
    if (handoff) {
      handoff.classList.add("is-stale");
      const note = handoff.querySelector(".handoff-note");
      if (note) note.textContent = "方案已编辑，HEFT 排期待保存后重算。";
    }
  }

  function markDirty() {
    state.dirty = true;
    state.plan.meta = state.plan.meta || {};
    state.plan.meta.edited = true;
    state.plan.meta.edited_at = new Date().toLocaleString("zh-CN", { hour12: false });
    invalidateScheduleSnapshot();
    updateSaveState();
    renderMetaChips();
  }

  function addEdge(from, to) {
    if (guardDemoReadOnly()) return false;
    if (from === to) {
      showToast("不能连接到任务自身", "error");
      return false;
    }
    if (!state.computed.nodeMap.has(from) || !state.computed.nodeMap.has(to)) {
      showToast("连线端点不存在", "error");
      return false;
    }
    if (state.computed.edges.some((edge) => edge.from === from && edge.to === to)) {
      showToast("这条依赖已经存在", "error");
      return false;
    }
    if (reachable(to, from, state.computed.successors)) {
      showToast("该连线会形成环，已阻止", "error");
      return false;
    }
    state.plan.edges = state.plan.edges || [];
    state.plan.edges.push({ from, to, kind: "dependency", label: "" });
    markDirty();
    showToast(`已添加依赖 ${from} → ${to}`, "success");
    return true;
  }

  function removeEdge(from, to, message) {
    if (guardDemoReadOnly()) return false;
    const before = (state.plan.edges || []).length;
    state.plan.edges = (state.plan.edges || []).filter(
      (edge) => !(edge.from === from && edge.to === to)
    );
    if ((state.plan.edges || []).length === before) {
      showToast("未找到这条连线", "error");
      return false;
    }
    markDirty();
    if (message) showToast(message, "success");
    return true;
  }

  function nextNodeId() {
    // 已保存的图和原始 TaskPlan 仍按任务编号指向结果，避免把旧编号发给新任务。
    const sourceTasks = state.plan.task_decomposition?.tasks;
    const ids = [
      ...state.computed.nodeMap.keys(),
      ...state.initialPlan.nodes.map((node) => node.id),
      ...(Array.isArray(sourceTasks) ? sourceTasks.map((task) => task.task_id) : []),
    ];
    const numbers = ids
      .map((id) => /^T(\d+)$/.exec(id))
      .filter(Boolean)
      .map((match) => Number(match[1]));
    let number = (numbers.length ? Math.max(...numbers) : 0) + 1;
    let id = `T${String(number).padStart(2, "0")}`;
    while (state.computed.nodeMap.has(id)) {
      number += 1;
      id = `T${String(number).padStart(2, "0")}`;
    }
    return id;
  }

  function addNodeAction() {
    if (guardDemoReadOnly()) return;
    const id = nextNodeId();
    const selected = state.selectedNodeId ? state.computed.nodeMap.get(state.selectedNodeId) : null;
    const agentId = Object.keys(AGENTS)[0] || "backend";
    const meta = agentMeta(agentId);
    const order = Math.max(0, ...state.computed.nodes.map((node) => node.order || 0)) + 1;
    state.plan.nodes.push({
      id,
      name: "新任务",
      description: "待补充：说明任务目标、关键产出与范围。",
      module: selected ? selected.module : "通用",
      priority: "P1",
      effort: 1,
      agent: agentId,
      agent_name: meta.name,
      agent_color: meta.color,
      agent_icon: meta.icon,
      agent_role: meta.role,
      role: meta.role,
      acceptance: "待补充：写出可验证的验收标准。",
      order,
      is_new: true,
    });
    state.plan.edges = state.plan.edges || [];
    if (selected) {
      state.plan.edges.push({ from: selected.id, to: id, kind: "dependency", label: "" });
    }
    state.selectedNodeId = id;
    state.selectedEdgeId = null;
    markDirty();
    renderGraph({ preserveView: false });
    window.requestAnimationFrame(() => {
      if (state.network) {
        state.network.focus(id, {
          scale: 1.1,
          animation: { duration: 380, easingFunction: "easeInOutQuad" },
        });
      }
    });
    showToast(
      selected ? `已新增 ${id}，并从 ${selected.id} 连接` : `已新增任务 ${id}，请在右侧补充内容`,
      "success"
    );
  }

  // ------------------------------------------------------------------
  // 连线模式
  // ------------------------------------------------------------------
  function setLinkMode(enabled) {
    if (enabled && guardDemoReadOnly()) return;
    state.linkMode = enabled;
    state.linkSource = null;
    $("btn-link-mode").classList.toggle("is-active", enabled);
    $("link-mode-hint").hidden = !enabled;
    if (enabled) {
      updateLinkHint("连线模式：先点击起点任务，再点击终点任务；按 Esc 退出。");
    }
  }

  function updateLinkHint(text) {
    const hint = $("link-mode-hint");
    hint.hidden = false;
    hint.innerHTML = text;
  }

  function handleLinkClick(nodeId) {
    if (!state.linkSource) {
      state.linkSource = nodeId;
      selectNode(nodeId);
      updateLinkHint(
        `已选择起点 <b>${esc(nodeId)}</b>，请点击终点任务；按 <kbd>Esc</kbd> 退出。`
      );
      return;
    }
    if (state.linkSource === nodeId) {
      showToast("起点与终点不能是同一个任务", "error");
      return;
    }
    const added = addEdge(state.linkSource, nodeId);
    if (added) {
      state.linkSource = null;
      setLinkMode(false);
      renderGraph({ preserveView: true });
    }
  }

  // ------------------------------------------------------------------
  // 保存 / 导出 / 模态
  // ------------------------------------------------------------------
  async function savePlan() {
    if (guardDemoReadOnly()) return false;
    if (state.saving) return false;
    state.saving = true;
    const button = $("btn-save");
    if (button) button.disabled = true;
    setSaveState("正在保存…", "");
    try {
      const response = await fetch(`/api/plan/${encodeURIComponent(state.planId)}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ plan: state.plan }),
      });
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) {
        const hint = payload.hint ? ` · ${payload.hint}` : "";
        throw new Error(`${payload.error || `HTTP ${response.status}`}${hint}`);
      }
      state.plan = payload.plan;
      state.initialPlan = deepClone(payload.plan);
      state.dirty = false;
      state.lastSavedAt = nowText();
      // 任务图变化后，旧执行会话失效；服务端保存时也会清理。
      state.execution = null;
      if (!state.documentDirty) state.documentLoaded = false;
      renderGraph({ preserveView: true });
      if (state.activeView === "schedule") reloadScheduleFrame();
      updateExecutionToolbar();
      if (
        state.activeView === "document" &&
        !state.documentDirty &&
        !document.getElementById("orchestration-document-island")
      ) {
        loadDocument(true);
      }
      window.dispatchEvent(
        new CustomEvent("se:result-plan-saved", {
          detail: { planId: state.planId },
        })
      );
      setSaveState(`已保存 ${state.lastSavedAt}`, "is-saved");
      showToast("方案已保存到服务端", "success");
      return true;
    } catch (error) {
      setSaveState("保存失败，修改仍在页面中", "is-dirty");
      showToast(`保存失败：${error.message || "网络错误"}`, "error");
      return false;
    } finally {
      state.saving = false;
      if (button) button.disabled = false;
    }
  }

  function updateSaveState() {
    if (state.saving) return;
    if (state.demoLocked) {
      setSaveState("演示案例 · 只读回放", "is-saved");
    } else if (state.dirty) {
      setSaveState("有未保存修改", "is-dirty");
    } else if (state.lastSavedAt) {
      setSaveState(`已保存 ${state.lastSavedAt}`, "is-saved");
    } else if (state.plan.meta && state.plan.meta.edited) {
      setSaveState("已保存的方案", "is-saved");
    } else {
      setSaveState("已生成，可编辑", "is-saved");
    }
  }

  function setSaveState(text, className) {
    const element = $("save-state");
    if (!element) return;
    element.textContent = text;
    element.className = `save-state ${className || ""}`.trim();
  }

  async function approvePlan() {
    if (guardDemoReadOnly()) return;
    const reviewer = ($("approval-reviewer")?.value || "").trim();
    const scope = ($("approval-scope")?.value || "").trim();
    const status = $("approval-status");
    if (!reviewer || !scope) {
      if (status) status.textContent = "请填写 reviewer 和 scope";
      return;
    }
    try {
      const response = await fetch(
        `/api/plan/${encodeURIComponent(state.planId)}/approval`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ reviewer, scope }),
        }
      );
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(payload.error || `HTTP ${response.status}`);
      if (status) status.textContent = "已放行，正在刷新…";
      showToast("已记录人工放行，计划可进入执行", "success");
      window.setTimeout(() => window.location.reload(), 400);
    } catch (error) {
      if (status) status.textContent = `放行失败：${error.message || "网络错误"}`;
      showToast(`人工放行失败：${error.message || "网络错误"}`, "error");
    }
  }

  // ------------------------------------------------------------------
  // 任务执行
  // ------------------------------------------------------------------
  function updateExecutionToolbar() {
    const start = $("btn-execute");
    const stop = $("btn-execute-stop");
    const indicator = $("exec-indicator");
    if (!start || !stop || !indicator) return;
    $("execution-empty").hidden = !!state.execution;
    $("execution-download").hidden = !state.execution;
    if (!state.execution) {
      start.hidden = state.demoLocked;
      start.textContent = "▶ 开始执行";
      stop.hidden = true;
      indicator.hidden = true;
      return;
    }
    const status = state.execution.status;
    const active = status === "running" || status === "waiting_human";
    start.hidden = state.demoLocked || active;
    start.textContent = "▶ 再次执行";
    stop.hidden = state.demoLocked || !active;
    const tasks = Object.values(state.execution.tasks || {});
    const completed = tasks.filter((task) => task.status === "completed").length;
    const labels = {
      running: `执行中 ${completed}/${tasks.length}`,
      waiting_human: "待人工处理",
      completed: "执行完成",
      completed_with_issues: "完成但有阻塞",
      failed: "执行失败",
      cancelled: "已停止",
    };
    indicator.hidden = false;
    indicator.textContent = labels[status] || status;
    indicator.className = `exec-indicator is-${status}`;
  }

  function applyExecution(execution, { refresh = true } = {}) {
    const previousRunId = state.execution?.run_id || null;
    state.execution = execution;
    if (!execution || execution.run_id !== previousRunId) {
      state.executionFiles = [];
      state.executionFilesFor = null;
      state.executionFilesAt = 0;
    }
    if (refresh) renderGraph({ preserveView: true });
    renderExecutionCard();
    renderInspector();
    updateExecutionToolbar();
    window.dispatchEvent(
      new CustomEvent("se:result-execution", {
        detail: { planId: state.planId, execution },
      })
    );
    if (
      execution &&
      execution.status === "waiting_human" &&
      execution.human &&
      !document.getElementById("execution-island")
    ) {
      openHumanModal();
    }
  }

  function clearExecutionTimers() {
    if (state.execTimer) clearTimeout(state.execTimer);
    if (state.execPollTimer) clearTimeout(state.execPollTimer);
    state.execTimer = null;
    state.execPollTimer = null;
  }

  function scheduleExecutionStep(delay = 700) {
    if (state.execTimer) clearTimeout(state.execTimer);
    state.execTimer = setTimeout(executionStep, delay);
  }

  function scheduleExecutionPoll(delay = 1000) {
    if (state.execPollTimer) clearTimeout(state.execPollTimer);
    state.execPollTimer = setTimeout(executionPoll, delay);
  }

  function notifyAgentExecutionEnd(previous, payload) {
    if (!payload || payload.status === previous?.status) return;
    if (payload.status === "completed") {
      showToast("Agent 真实执行完成，并通过最终交付验收", "success");
    } else if (payload.status === "completed_with_issues") {
      showToast("执行结束，但存在跳过或阻塞任务，请查看执行结果", "error");
    } else if (payload.status === "failed") {
      showToast("执行未通过最终交付验收，请查看验收证据", "error");
    } else if (payload.status === "waiting_human") {
      showToast("需要人工处理，请查看当前任务的验收反馈", "error");
    }
  }

  async function executionPoll() {
    if (!state.execution || (
      state.execution.status !== "running"
      && state.execution.deliverable?.status !== "publishing"
    )) {
      updateExecutionToolbar();
      return;
    }
    const previous = state.execution;
    try {
      const response = await fetch(`/api/plan/${encodeURIComponent(state.planId)}/execution`);
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) {
        if (response.status === 404) {
          state.execution = null;
          state.executionFiles = [];
          state.executionFilesFor = null;
          renderGraph({ preserveView: true });
          renderExecutionCard();
          renderInspector();
          updateExecutionToolbar();
        }
        throw new Error(payload.error || `HTTP ${response.status}`);
      }
      applyExecution(payload);
      if (payload.status === "running") {
        scheduleExecutionPoll(1000);
      } else {
        if (isAgentExecution(payload)) refreshExecutionFiles(payload.run_id, true);
        notifyAgentExecutionEnd(previous, payload);
        if (payload.deliverable?.status === "publishing") {
          scheduleExecutionPoll(600);
        }
      }
    } catch (error) {
      if (state.execution && (
        state.execution.status === "running"
        || state.execution.deliverable?.status === "publishing"
      )) {
        scheduleExecutionPoll(2000);
      }
      showToast(`执行状态刷新失败：${error.message || "网络错误"}`, "error");
    }
  }

  async function startExecution() {
    if (guardDemoReadOnly()) return;
    if (state.execution && ["running", "waiting_human"].includes(state.execution.status)) {
      if (!window.confirm("当前已有执行会话，确定重新开始吗？")) return;
      if (isAgentExecution(state.execution) && state.execution.status === "running") {
        showToast("真实 Agent 正在执行，请先点击停止再开始新的执行", "error");
        return;
      }
    }
    if (state.dirty) {
      const saved = await savePlan();
      if (!saved) return;
    }
    clearExecutionTimers();
    try {
      const response = await fetch(
        `/api/plan/${encodeURIComponent(state.planId)}/execution/start`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            inject_conflict: Boolean($("exec-inject-conflict")?.checked),
          }),
        }
      );
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(payload.error || `HTTP ${response.status}`);
      applyExecution(payload);
      if (isAgentExecution(payload)) {
        showToast("Agent 真实执行开始；每个任务完成后会显示独立验收结果", "success");
        scheduleExecutionPoll(300);
      } else {
        showToast("任务执行开始；节点会按依赖顺序高亮", "success");
        scheduleExecutionStep(300);
      }
    } catch (error) {
      showToast(`无法开始执行：${error.message || "网络错误"}`, "error");
    }
  }

  async function executionStep() {
    if (!state.execution || state.execution.status !== "running") {
      updateExecutionToolbar();
      return;
    }
    if (isAgentExecution(state.execution)) {
      scheduleExecutionPoll(300);
      return;
    }
    try {
      const response = await fetch(
        `/api/plan/${encodeURIComponent(state.planId)}/execution/step`,
        { method: "POST" }
      );
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(payload.error || `HTTP ${response.status}`);
      applyExecution(payload);
      if (payload.status === "running") {
        scheduleExecutionStep(700);
      } else if (payload.status === "completed") {
        showToast("任务执行完成；点击节点可展开执行结果", "success");
      } else if (payload.status === "completed_with_issues") {
        showToast("执行结束，但存在阻塞任务，请查看执行结果", "error");
      } else if (payload.status === "failed") {
        showToast("执行失败，请查看节点结果或人工干预", "error");
      }
    } catch (error) {
      state.execution = null;
      updateExecutionToolbar();
      showToast(`执行中断：${error.message || "网络错误"}`, "error");
    }
  }

  async function stopExecution() {
    if (guardDemoReadOnly()) return;
    if (!state.execution) return;
    if (!window.confirm("确定停止本次执行吗？已完成的任务结果会保留。")) return;
    clearExecutionTimers();
    try {
      const response = await fetch(
        `/api/plan/${encodeURIComponent(state.planId)}/execution/stop`,
        { method: "POST" }
      );
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(payload.error || `HTTP ${response.status}`);
      applyExecution(payload);
      if (isAgentExecution(payload)) {
        state.executionFilesFor = null;
        refreshExecutionFiles(payload.run_id, true);
      }
      showToast("执行已停止", "success");
    } catch (error) {
      showToast(`停止失败：${error.message || "网络错误"}`, "error");
    }
  }

  function openHumanModal() {
    if (document.getElementById("execution-island")) return;
    const execution = state.execution;
    if (!execution || !execution.human) return;
    const human = execution.human;
    $("human-task").textContent = `${human.task_id} · ${human.task_name}`;
    $("human-problem").textContent = human.problem || "执行遇到无法自动解决的冲突";
    $("human-detail").textContent = human.detail || "";
    $("human-attempts").textContent = isAgentExecution(execution)
      ? `当前任务已累计尝试 ${human.attempts || 1} 次，仍未通过独立验收。请选择下一步：`
      : `系统已连续自我调整 ${human.attempts || 3} 次，仍未解决。请选择下一步：`;
    $("human-note").value = "";
    $("human-options").innerHTML = (human.options || [])
      .map(
        (option) =>
          `<button class="human-option" type="button" data-option="${esc(option.id)}">
            <b>${esc(option.label)}</b>
            <span>${esc(option.description)}</span>
          </button>`
      )
      .join("");
    $("human-options").querySelectorAll("[data-option]").forEach((button) => {
      button.addEventListener("click", () => decideHuman(button.dataset.option));
    });
    $("exec-human-modal").hidden = false;
    document.body.style.overflow = "hidden";
  }

  function closeHumanModal() {
    const modal = $("exec-human-modal");
    if (!modal) return;
    modal.hidden = true;
    document.body.style.overflow = "";
  }

  async function decideHuman(option) {
    if (guardDemoReadOnly()) return;
    const note = $("human-note") ? $("human-note").value.trim() : "";
    try {
      const response = await fetch(
        `/api/plan/${encodeURIComponent(state.planId)}/execution/decision`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ option, note }),
        }
      );
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(payload.error || `HTTP ${response.status}`);
      closeHumanModal();
      applyExecution(payload);
      if (payload.status === "running") {
        showToast("已记录人工决定，继续执行", "success");
        if (isAgentExecution(payload)) scheduleExecutionPoll(400);
        else scheduleExecutionStep(400);
      } else {
        if (isAgentExecution(payload)) {
          state.executionFilesFor = null;
          refreshExecutionFiles(payload.run_id, true);
        }
        showToast("已记录人工决定", "success");
      }
    } catch (error) {
      showToast(`人工决定提交失败：${error.message || "网络错误"}`, "error");
    }
  }

  async function restoreExecution() {
    try {
      const response = await fetch(`/api/plan/${encodeURIComponent(state.planId)}/execution`);
      if (!response.ok) return;
      const payload = await response.json();
      applyExecution(payload);
      if (payload.status === "running") {
        if (isAgentExecution(payload)) scheduleExecutionPoll(500);
        else scheduleExecutionStep(500);
      } else if (payload.deliverable?.status === "publishing") {
        scheduleExecutionPoll(600);
      }
    } catch (error) {
      // 页面刚打开时没有执行会话是正常情况，不提示。
    }
  }

  function currentPlanJson() {
    return JSON.stringify(state.plan, null, 2);
  }

  function openJsonModal() {
    $("json-view").textContent = currentPlanJson();
    $("json-meta").textContent = `${state.computed.stats.nodes} 个任务 · ${state.computed.stats.edges} 条依赖 · ${state.computed.stats.agents} 个 Agent`;
    $("json-modal").hidden = false;
    document.body.style.overflow = "hidden";
  }

  function closeJsonModal() {
    $("json-modal").hidden = true;
    document.body.style.overflow = "";
  }

  function downloadJson() {
    const blob = new Blob([currentPlanJson()], { type: "application/json;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `se-workflow-plan-${state.planId}.json`;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
    showToast("已导出方案 JSON", "success");
  }

  async function copyJson() {
    const text = currentPlanJson();
    try {
      await navigator.clipboard.writeText(text);
      showToast("JSON 已复制到剪贴板", "success");
    } catch (error) {
      const textarea = document.createElement("textarea");
      textarea.value = text;
      textarea.style.position = "fixed";
      textarea.style.opacity = "0";
      document.body.appendChild(textarea);
      textarea.select();
      try {
        document.execCommand("copy");
        showToast("JSON 已复制到剪贴板", "success");
      } catch (copyError) {
        showToast("复制失败，请手动选择文本", "error");
      }
      textarea.remove();
    }
  }

  function resetPlan() {
    if (guardDemoReadOnly()) return;
    if (!window.confirm("确定放弃当前编辑，恢复为上次生成 / 保存的方案吗？")) return;
    state.plan = deepClone(state.initialPlan);
    state.selectedNodeId = null;
    state.selectedEdgeId = null;
    state.linkSource = null;
    state.dirty = false;
    setLinkMode(false);
    renderGraph({ fit: true });
    showToast("已恢复为上次生成 / 保存的方案", "success");
  }

  // ------------------------------------------------------------------
  // 提示 / 元信息
  // ------------------------------------------------------------------
  function showToast(message, kind = "") {
    const toast = $("toast");
    if (!toast) return;
    toast.hidden = false;
    toast.className = `toast ${kind === "error" ? "is-error" : kind === "success" ? "is-success" : ""}`.trim();
    toast.textContent = message;
    if (state.toastTimer) clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => {
      toast.hidden = true;
    }, 3600);
  }

  function renderMetaChips() {
    const container = $("meta-chips");
    if (!container) return;
    const plan = state.plan;
    const requirement = plan.requirement || {};
    const meta = plan.meta || {};
    const chips = [];
    if (requirement.domain) chips.push(`<span class="chip domain">${esc(requirement.domain)}</span>`);
    if (requirement.scale) chips.push(`<span class="chip scale">${esc(requirement.scale)}</span>`);
    (requirement.platforms || []).forEach((platform) => {
      chips.push(`<span class="chip">${esc(platform)}</span>`);
    });
    const isMock = meta.engine === "mock";
    chips.push(
      `<span class="chip mode ${isMock ? "is-mock" : "is-llm"}">${esc(
        meta.engine_label || (isMock ? "Mock 模式" : "LLM 编排")
      )}</span>`
    );
    if (meta.model) chips.push(`<span class="chip muted-chip">${esc(meta.model)}</span>`);
    if (meta.generated_at) chips.push(`<span class="chip muted-chip">生成于 ${esc(meta.generated_at)}</span>`);
    if (meta.edited) chips.push('<span class="chip edited-chip">已编辑</span>');
    if ((state.plan.orchestration && state.plan.orchestration.stale) || meta.schedule_stale) {
      chips.push('<span class="chip edited-chip">HEFT 待重算</span>');
    }
    container.innerHTML = chips.join("");
  }

  function updateFooter() {
    const stats = state.computed.stats;
    $("footer-meta").textContent = `${stats.nodes} 个任务 · ${stats.edges} 条依赖 · ${stats.agents} 个 Agent · ${
      stats.schedule_makespan != null ? "HEFT" : "CPM"
    } 工期 ${fmt(
      stats.schedule_makespan ?? stats.critical_days
    )} 天${stats.schedule_makespan != null ? `（CPM ${fmt(stats.cpm_makespan ?? stats.critical_days)} 天）` : ""}`;
  }

  // ------------------------------------------------------------------
  // 事件绑定
  // ------------------------------------------------------------------
  function bindEvents() {
    const search = $("search-input");
    let searchTimer = null;
    search.addEventListener("input", () => {
      if (searchTimer) clearTimeout(searchTimer);
      searchTimer = setTimeout(() => {
        state.filters.q = search.value.trim();
        applyFilters();
      }, 160);
    });

    $("filter-agent").addEventListener("change", (event) => {
      state.filters.agent = event.target.value;
      applyFilters();
    });
    $("filter-priority").addEventListener("change", (event) => {
      state.filters.priority = event.target.value;
      applyFilters();
    });
    $("layout-select").addEventListener("change", (event) => {
      state.layout = event.target.value;
      if (state.network) state.network.setOptions(networkOptions());
      renderGraph({ fit: true, preserveView: false });
    });
    $("toggle-critical").addEventListener("change", (event) => {
      state.essentialOnly = event.target.checked;
      renderGraph({ preserveView: true });
    });

    $("btn-link-mode").addEventListener("click", () => setLinkMode(!state.linkMode));
    $("btn-add-node").addEventListener("click", addNodeAction);
    const executeButton = $("btn-execute");
    if (executeButton) executeButton.addEventListener("click", startExecution);
    const executeStopButton = $("btn-execute-stop");
    if (executeStopButton) executeStopButton.addEventListener("click", stopExecution);
    if ($("btn-approve")) $("btn-approve").addEventListener("click", approvePlan);
    const humanClose = $("btn-human-close");
    if (humanClose) humanClose.addEventListener("click", closeHumanModal);
    const humanLater = $("btn-human-later");
    if (humanLater) humanLater.addEventListener("click", closeHumanModal);
    const humanModal = $("exec-human-modal");
    if (humanModal) {
      humanModal.addEventListener("click", (event) => {
        if (event.target === humanModal) closeHumanModal();
      });
    }
    $("btn-relayout").addEventListener("click", relayoutGraph);
    $("btn-reset").addEventListener("click", resetPlan);
    $("btn-zoom-in").addEventListener("click", () => {
      if (!state.network) return;
      state.network.moveTo({ scale: state.network.getScale() * 1.25, animation: true });
    });
    $("btn-zoom-out").addEventListener("click", () => {
      if (!state.network) return;
      state.network.moveTo({ scale: state.network.getScale() / 1.25, animation: true });
    });
    $("btn-fit").addEventListener("click", () => fitGraph({ minScale: 0 }));
    $("btn-clear-filters").addEventListener("click", () => {
      search.value = "";
      $("filter-agent").value = "";
      $("filter-priority").value = "";
      state.filters = { q: "", agent: "", priority: "" };
      applyFilters();
    });

    // 视图切换：工作流程图 / 任务分解 / 编排文档
    document.querySelectorAll(".view-tab").forEach((tab) => {
      tab.addEventListener("click", () => switchView(tab.dataset.view));
    });

    $("btn-open-execution").addEventListener("click", () => switchView("execution"));
    document.querySelector(".result-page").addEventListener("click", (event) => {
      const action = event.target.closest("button[data-trace-view]");
      if (action) jumpToTask(action);
    });
    const docEditor = $("doc-editor");
    if (docEditor) {
      docEditor.addEventListener("input", () => {
        state.documentDirty = true;
        updateDocumentPreview();
      });
    }
    window.addEventListener("se:result-document-updated", (event) => {
      const detail = event.detail || {};
      if (detail.planId && detail.planId !== state.planId) return;
      const updated = detail.document;
      if (!updated) return;
      state.plan.agent_document = updated;
      state.documentMarkdown = updated.markdown || "";
      state.documentDirty = false;
      state.documentLoaded = true;
    });
    const docSave = $("btn-doc-save");
    const designLink = $("doc-source-design");
    const design = sourceDesign();
    if (designLink && design?.url) {
      designLink.href = design.url;
      designLink.textContent = `下载来源设计 ${design.label}`;
      designLink.hidden = false;
    }
    if (docSave) docSave.addEventListener("click", saveDocument);
    const docRegenerate = $("btn-doc-regenerate");
    if (docRegenerate) docRegenerate.addEventListener("click", regenerateDocument);
    const docDownload = $("btn-doc-download");
    if (docDownload) docDownload.addEventListener("click", downloadDocument);

    $("btn-save").addEventListener("click", savePlan);
    $("btn-export").addEventListener("click", downloadJson);
    $("btn-json").addEventListener("click", openJsonModal);
    $("btn-json-close").addEventListener("click", closeJsonModal);
    $("btn-download-json").addEventListener("click", downloadJson);
    $("btn-copy-json").addEventListener("click", copyJson);
    $("json-modal").addEventListener("click", (event) => {
      if (event.target === $("json-modal")) closeJsonModal();
    });

    const closeBanner = $("btn-close-banner");
    if (closeBanner) {
      closeBanner.addEventListener("click", () => {
        $("warning-banner").hidden = true;
      });
    }

    // 侧栏卡片使用事件委托
    $("stage-card").addEventListener("click", (event) => {
      const button = event.target.closest("[data-level]");
      if (!button) return;
      const level = Number(button.dataset.level);
      const stage = state.computed.stages.find((item) => item.level === level);
      if (stage && state.network) {
        state.network.fit({
          nodes: stage.node_ids,
          animation: { duration: 360, easingFunction: "easeInOutQuad" },
        });
      }
    });

    ["agent-card", "legend"].forEach((id) => {
      $(id).addEventListener("click", (event) => {
        const element = event.target.closest("[data-agent-filter]");
        if (!element) return;
        $("filter-agent").value = element.dataset.agentFilter;
        state.filters.agent = element.dataset.agentFilter;
        applyFilters();
      });
    });

    $("parallel-card").addEventListener("click", (event) => {
      const chip = event.target.closest("[data-node]");
      if (chip) selectNode(chip.dataset.node);
    });

    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        if ($("exec-human-modal") && !$("exec-human-modal").hidden) {
          closeHumanModal();
          return;
        }
        if (!$("json-modal").hidden) {
          closeJsonModal();
          return;
        }
        if (state.linkMode) {
          setLinkMode(false);
          return;
        }
        if (state.selectedNodeId || state.selectedEdgeId) clearSelection();
      }
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
        event.preventDefault();
        if (state.activeView === "document") {
          saveDocument();
        } else {
          savePlan();
        }
      }
    });

    window.addEventListener("beforeunload", (event) => {
      if (!state.dirty && !state.documentDirty) return undefined;
      event.preventDefault();
      event.returnValue = "";
      return "";
    });
  }

  function populateAgentFilter() {
    const select = $("filter-agent");
    const current = select.value;
    select.innerHTML =
      '<option value="">全部 Agent</option>' +
      state.agentsCatalog
        .map(
          (agent) =>
            `<option value="${esc(agent.id)}">${esc(agent.icon)} ${esc(agent.name)}</option>`
        )
        .join("");
    if (current) select.value = current;
  }

  // ------------------------------------------------------------------
  // 启动
  // ------------------------------------------------------------------
  function init() {
    populateAgentFilter();
    bindEvents();
    if (state.demoLocked) {
      ["btn-save", "btn-add-node", "btn-link-mode", "btn-reset", "btn-doc-save", "btn-doc-regenerate", "btn-approve"].forEach((id) => {
        const element = $(id);
        if (element) element.hidden = true;
      });
      const docEditor = $("doc-editor");
      if (docEditor) docEditor.readOnly = true;
    }
    try {
      renderGraph({ fit: true, preserveView: false });
      state.lastSavedAt = "";
      updateSaveState();
      updateExecutionToolbar();
      restoreExecution();
      if (["#decompose", "#execution"].includes(location.hash)) switchView(location.hash.slice(1));
      // 调试 / 自动化入口：方便在浏览器控制台检查图数据与编辑动作
      window.__SE_WORKFLOW__ = {
        state,
        get computed() {
          return state.computed;
        },
        selectNode,
        selectEdge,
        clearSelection,
        renderGraph,
        computePlan,
        addEdge,
        removeEdge,
        addNode: addNodeAction,
        savePlan,
        startExecution,
        executionStep,
        stopExecution,
        decideHuman,
        loadDocument,
        showToast,
        switchView,
      };
    } catch (error) {
      console.error(error);
      $("graph").innerHTML = `<div class="graph-empty"><p>方案渲染失败：${esc(
        error.message || error
      )}</p></div>`;
      showToast(`方案渲染失败：${error.message || error}`, "error");
    }
  }

  init();
})();
