window.RequirementsWorkspace = {
  mount(root, initialRunId) {
    'use strict';
    const $ = id => root.querySelector('#' + id);
    const esc = value => String(value ?? '').replace(/[&<>"']/g, char => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    })[char]);
    const names = {idea: '想法', discussion: '多方讨论', proposal: '建设方案', review: '多方评审',
      requirements: '需求规格', design: '设计规格'};
    const labels = {clarify: '补充信息', 'accept-idea': '裁决澄清缺口并继续', decide: '裁决当前议题', defer: '延期并登记',
      'approve-proposal': '确认建设方案', 'reject-proposal': '退回建设方案', 'approve-review': '确认评审',
      'reject-review': '按反馈修订方案', 'revise-review': '说明整改方向', 'decide-review': '确认范围或约束变更',
      approve: '批准并冻结需求', 'reject-spec': '退回需求规格', 'reject-solution': '退回建设方案',
      'approve-design': '批准并冻结设计', 'reject-design': '退回设计规格', 'revise-design': '修订设计规格',
      'revise-spec': '修订需求规格', 'return-discussion': '返回多方讨论', 'return-idea': '返回想法澄清',
      'edit-artifact': '提交编辑并校验', cancel: '取消流程'};
    const statuses = {pending: '待执行', running: '运行中', validating: '校验中', waiting_for_human: '等待人工',
      completed: '已完成', failed: '失败', stale: '待返工', cancelled: '已取消', active: '待确认', draft: '草案',
      approved: '已确认', rejected: '已退回', superseded: '已替代', frozen: '已冻结', invalid: '校验失败'};
    const severity = {blocker: '阻塞', blocking: '阻塞', major: '重大', minor: '一般', suggestion: '建议'};
    const positions = {accept: '接受', accept_with_change: '修改后接受', block: '反对', needs_information: '待补信息'};
    const fieldNames = {fields: '已确认事实', questions: '待补充问题', assumptions: '假设', pending_items: '待确认事项',
      value: '内容', quote: '用户原文', decision: '决定', rationale: '依据', source_ids: '来源编号',
      traceability: '追踪矩阵', requirements: '需求条目', modules: '模块', errors: '校验问题'};
    let runId = initialRunId, data, tab = 'idea', manualTab = false, inFlight = false, submitting = false;
    let preview, previewKey, draftGate, requestId;
    const selected = new Map();
    const core = () => data?.profile === 'core';
    const recordKey = gate => gate && `${runId}/${gate.artifact_id}/${gate.revision}`;
    const endpoint = () => `runs/${encodeURIComponent(runId)}`;

    function error(message = '') {
      $('a-error').textContent = message;
      $('a-error').hidden = !message;
    }

    async function api(path, body) {
      const options = body ? {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)} : {};
      const response = await fetch('/api/requirements/' + path, options);
      const result = await response.json();
      if (!response.ok) throw Error(result.error || `请求失败（${response.status}）`);
      return result;
    }

    function pretty(value) {
      if (value === null || value === undefined) return '—';
      if (Array.isArray(value)) return value.length ? `<ul>${value.map(item => `<li>${pretty(item)}</li>`).join('')}</ul>` : '—';
      if (typeof value === 'object') return `<dl class="a-pretty">${Object.entries(value).map(([key, item]) =>
        `<dt>${esc(fieldNames[key] || key)}</dt><dd>${pretty(item)}</dd>`).join('')}</dl>`;
      return esc(value);
    }

    function markdown(text) {
      const blocks = text.trim().split(/\n\s*\n/);
      return blocks.map(block => {
        const lines = block.split('\n');
        if (lines[0].startsWith('|') && /^\|\s*-/.test(lines[1] || '')) {
          const cells = line => line.trim().slice(1, -1).split(/(?<!\\)\|/).map(cell => esc(cell.trim().replace(/\\\|/g, '|')));
          return `<div class="artifact-table"><table><thead><tr>${cells(lines[0]).map(cell => `<th>${cell}</th>`).join('')}</tr></thead>` +
            `<tbody>${lines.slice(2).map(line => `<tr>${cells(line).map(cell => `<td>${cell}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
        }
        if (lines.every(line => line.startsWith('- '))) return `<ul>${lines.map(line => `<li>${esc(line.slice(2))}</li>`).join('')}</ul>`;
        const heading = /^(#{1,6})\s+(.+)$/.exec(block);
        if (heading) return heading[1].length <= 2 ? `<h3>${esc(heading[2])}</h3>` : `<h4>${esc(heading[2])}</h4>`;
        return `<p>${esc(block).replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')}</p>`;
      }).join('');
    }

    async function list() {
      const {runs} = await api('runs');
      $('run-select').innerHTML = '<option value="">选择已保存流程…</option>' + runs.map(row =>
        `<option value="${esc(row.run_id)}">${esc(row.idea.slice(0, 60))} · ${row.mode === 'mock' ? 'Mock' : '真实模型'}</option>`).join('');
      $('run-select').value = runId;
    }

    function liveDiscussion(state) {
      const items = state.meeting.agenda;
      const current = items[state.agenda_index];
      const specialists = {user_advocate: '用户体验专家', domain_expert: '领域专家', test_expert: '测试专家', security_reviewer: '安全专家'};
      const roles = [...new Set(['主持人', '产品经理', '技术专家', ...(current?.specialists || []).map(role => specialists[role]),
        ...state.meeting.transcript.map(turn => turn.role)])];
      const list = items.map(item => `<article class="agenda-item"><b>${esc(item.agenda_id)} · ${esc(item.title)}</b>` +
        `<small>${esc(item.question)} · ${item.rounds} 轮</small><small>${esc(item.termination_reason || item.stop_reason || '')}</small></article>`).join('');
      const transcript = state.meeting.transcript.map(turn => `<div class="message"><div class="avatar">${esc(turn.role.slice(0, 1))}</div>` +
        `<div class="message-body"><b>${esc(turn.role)}</b><small>${esc(turn.agenda_item)} · 第 ${turn.round} 轮 · ${esc(positions[turn.position] || '')}</small>` +
        `<div class="bubble"><strong>${esc(turn.claim)}</strong><p>${esc(turn.rationale)}</p></div></div></div>`).join('');
      return `<p>参会角色 ${esc(roles.join('、'))}</p>${current ? `<p>当前议题 <strong>${esc(current.title)}</strong></p>` : ''}` +
        `<div class="agenda-grid">${list}</div><details open><summary>决策与待确认事项</summary>` +
        pretty({consensus: state.meeting.consensus, open_issues: state.meeting.open_issues}) +
        `</details><details ${current ? 'open' : ''}><summary>发言记录（${state.meeting.transcript.length}）</summary>${transcript}</details>`;
    }

    function reviewIssues(rows) {
      return rows.map(row => `<article class="decision-opinion"><header><strong>${esc(row.issue_id)} · ${esc(row.target_section)}</strong>` +
        `<span class="severity ${esc(row.severity)}">${esc(severity[row.severity] || row.severity)} · ${row.status === 'resolved' ? '已解决' : '待处理'}</span></header>` +
        `<small>${esc((row.reviewers || [row.reviewer]).filter(Boolean).join('、'))} · ${esc(row.target_artifact || '')}</small>` +
        `<p>${esc(row.description)}</p><p>${esc(row.suggested_fix)}</p>` +
        `<details><summary>证据与关联决策</summary>${pretty(row.evidence)}${pretty(row.related_decisions)}</details></article>`).join('');
    }

    async function drawDetail() {
      if (!data) return;
      const state = data.state;
      const key = `${runId}/${tab}/${state.revision}/${selected.get(tab) || 'latest'}`;
      if (key === previewKey) return;
      previewKey = key;
      preview = null;
      for (const item of root.querySelectorAll('[data-tab]')) {
        item.classList.toggle('active', item.dataset.tab === tab);
        item.setAttribute('aria-pressed', String(item.dataset.tab === tab));
      }
      const versions = core() ? state.artifacts.filter(item => item.kind === tab).reverse() :
        tab === 'requirements' ? [...state.specs].reverse() : [];
      const choice = versions.find(item => item.version === selected.get(tab)) || versions[0];
      $('version-toolbar').hidden = !choice;
      $('load-edit').hidden = true;
      const target = $('a-detail');
      if (choice) {
        $('download-version').innerHTML = versions.map(item =>
          `<option value="${item.version}">v${item.version} · ${esc(statuses[item.status] || item.status)}</option>`).join('');
        $('download-version').value = choice.version;
        const path = `${endpoint()}/artifacts/${tab}/${choice.version}`;
        for (const format of ['md', 'json']) {
          const link = $('a-' + format);
          link.hidden = false;
          link.href = '/api/requirements/' + (core() ? path + '?format=' + format : `${endpoint()}/spec.${format}?version=${choice.version}`);
        }
        if (core()) {
          target.textContent = '正在读取工件…';
          try {
            const doc = await api(path);
            if (previewKey !== key) return;
            preview = doc;
            const article = doc.structured_data;
            const incoming = doc.artifact.input_artifacts.map(item => item.artifact_id).join('、');
            target.innerHTML = `<div class="artifact-meta">${esc(doc.artifact.artifact_id)} · ${esc(statuses[doc.artifact.status])}` +
              (incoming ? ` · 依据 ${esc(incoming)}` : '') + '</div>' +
              (doc.artifact.validation_result.length ? `<div class="notice">${pretty(doc.artifact.validation_result)}</div>` : '') +
              (tab === 'discussion' && data.stages.some(item => item.kind === 'discussion' && item.active) ? liveDiscussion(state) : '') +
              (tab === 'review' ? reviewIssues(article.issues || []) : '') +
              `<div class="artifact-markdown">${markdown(doc.content)}</div>` +
              `<details><summary>查看结构化内容</summary><pre>${esc(JSON.stringify(article, null, 2))}</pre></details>`;
            $('load-edit').hidden = !doc.editable || data.gate?.kind !== tab || !data.actions.includes('edit-artifact');
          } catch (err) {
            if (previewKey === key) {
              target.textContent = err.message;
              previewKey = undefined;
            }
          }
          actionFields();
          return;
        }
        target.innerHTML = pretty(choice);
      } else if (tab === 'idea') {
        target.innerHTML = `<p>${esc(state.raw_idea)}</p>${state.brief ? pretty(state.brief) : ''}`;
      } else if (tab === 'discussion') {
        target.innerHTML = liveDiscussion(state);
      } else if (tab === 'proposal' || tab === 'review') {
        const rows = tab === 'proposal' ? state.proposals : state.scorecards;
        target.innerHTML = [...rows].reverse().map(row => `<details><summary>${esc(row.proposal_id || row.scorecard_id)}</summary>${pretty(row)}</details>`).join('') || '工件生成后可查看。';
      } else if (tab === 'events') {
        const totals = ['model_calls', 'prompt_tokens', 'completion_tokens'];
        target.innerHTML = `<div class="metric-grid">${['请求次数', '输入 Token', '输出 Token'].map((label, index) =>
          `<div><b>${Number(data.metrics[totals[index]]).toLocaleString()}</b><span>${esc(label)}</span></div>`).join('')}</div>` +
          `<p class="muted">${state.mode === 'mock' ? 'Mock 用量为模拟计数' : 'Token 来自模型响应的用量回执'}</p>` +
          `<details><summary>分阶段用量与耗时</summary>${pretty(data.metrics.stage_usage)}</details>` +
          `<details><summary>人工决定</summary>${pretty(state.human_decisions)}</details><div id="event-list"></div>`;
        try {
          const {events} = await api(`${endpoint()}/events`);
          if (previewKey === key) $('event-list').innerHTML = events.slice(-80).reverse().map(row =>
            `<details><summary>${esc(row.at)} · ${esc(row.kind)}</summary><pre>${esc(JSON.stringify(row.data, null, 2))}</pre></details>`).join('');
        } catch (err) { if (previewKey === key) error(err.message); }
      } else {
        target.textContent = !core() && tab === 'design' ? '此历史流程的设计信息记录在需求规格中。' : '工件生成后可查看。';
      }
      actionFields();
    }

    function jump(kind) {
      manualTab = true;
      tab = kind;
      selected.delete(kind);
      drawDetail();
    }

    function actionFields() {
      if (!data) return;
      const action = $('human-action').value;
      const gate = data.gate;
      const needsVersion = !core() && ['approve', 'reject-spec', 'reject-solution', 'revise-spec'].includes(action);
      $('human-version').hidden = $('version-label').hidden = !needsVersion;
      $('human-version').required = needsVersion;
      if (needsVersion && !$('human-version').value) $('human-version').value = data.state.specs.at(-1)?.version || '';
      const legacyIssue = action === 'decide-review';
      const reopens = action === 'return-discussion';
      const issue = $('human-issue');
      const before = issue.value;
      issue.hidden = $('issue-label').hidden = !(legacyIssue || reopens);
      issue.required = legacyIssue;
      $('issue-label').textContent = reopens ? '需要复议的决策' : '待裁决的评审问题';
      const choices = legacyIssue ? data.change_requests.map(row => [row.issue_id, row.reason]) : reopens ?
        [['', '新增议题'], ...data.state.meeting.consensus.filter(row => row.status === 'confirmed').map(row => [row.decision_id, row.decision])] : [];
      issue.innerHTML = choices.map(([key, label]) => `<option value="${esc(key)}">${esc(key ? `${key} · ${label}` : label)}</option>`).join('');
      if (choices.some(([key]) => key === before)) issue.value = before;
      const needsRead = core() && gate && action && action !== 'cancel';
      const read = preview?.artifact.artifact_id === gate?.artifact_id;
      const editing = action === 'edit-artifact';
      const draftReady = editing && draftGate === recordKey(gate);
      $('open-gate').hidden = !needsRead || read;
      $('artifact-editor').hidden = !editing;
      if (editing && !draftReady && read && preview.editable) loadDraft();
      $('action-submit').disabled = submitting || !action || (needsRead && !read && !(editing && draftGate === recordKey(gate)));
      const hint = {decide: '写明本议题最终采用的做法和条件。', defer: '说明尚缺的信息和确认责任人。',
        'return-discussion': '选择要复议的决策，并说明争议。', 'edit-artifact': '编辑 JSON 后填写修改说明。'}[action];
      $('decision-action-hint').hidden = !hint;
      $('decision-action-hint').textContent = hint || '';
    }

    function loadDraft() {
      if (!preview?.editable || !data.actions.includes('edit-artifact')) return;
      draftGate = recordKey(data.gate);
      $('human-action').value = 'edit-artifact';
      $('artifact-content').value = JSON.stringify(preview.editable, null, 2);
      $('artifact-editor').hidden = false;
    }

    function update() {
      const state = data.state;
      const current = data.stages.find(item => item.active);
      $('a-workspace').hidden = false;
      $('a-title').textContent = state.specs.at(-1)?.overview.product_name || state.raw_idea.slice(0, 80);
      $('a-id').textContent = state.run_id;
      const caption = current ? `${names[current.kind]} · ${statuses[current.status]}` : state.stage;
      $('a-status').textContent = `${state.mode === 'mock' ? 'Mock' : '真实模型'} · ${caption}`;
      $('a-stages').innerHTML = data.stages.map(item => `<button type="button" data-tab="${item.kind}" class="workflow-stage ${item.status}${item.active ? ' current' : ''}"${item.active ? ' aria-current="step"' : ''}>` +
        `<strong>${names[item.kind]}</strong><span>${statuses[item.status]}${item.version ? ` · v${item.version}` : ''}` +
        `${item.rework && item.status !== 'stale' ? ' · 返工' : ''}` +
        `${item.artifact_status === 'approved' && !item.rework && item.status !== 'completed' ? ' · 已确认' : ''}</span></button>`).join('');
      $('a-summary').textContent = `${state.meeting.transcript.length} 条发言 · ${state.proposals.length} 版方案 · ${state.specs.length} 版需求 · ${state.designs.length} 版设计`;
      $('next-step-help').textContent = data.busy ? '后台正在运行。可查看已保存的工件和会议发言。' :
        data.gate && state.stage !== 'COMPLETED' ? '查看待处理工件后，在人工操作区提交决定。' :
        state.stage === 'FAILED' ? '流程已保存。可以处理错误后重试当前节点。' : '可查看阶段工件和历史记录。';
      $('a-focus').innerHTML = `<h3>${esc(caption)}</h3>` + (state.stage === 'WAITING_FOR_USER' ? pretty(state.brief?.questions) :
        data.gate ? `<p>当前工件 ${esc(data.gate.artifact_id)} · v${data.gate.version}</p>` : '');
      $('a-failure').hidden = !state.error;
      $('a-failure').textContent = state.error || '';
      $('resume').hidden = !data.can_resume;
      const budget = data.can_resume && data.retry_budget;
      $('retry-budget').hidden = !budget;
      if (budget) {
        const input = $('retry-max-stage-calls');
        const configured = budget.configured_limit > budget.used;
        input.min = String(budget.used + 1);
        input.required = !configured;
        input.placeholder = configured ? String(budget.configured_limit) : '';
        $('retry-budget-help').textContent = `${names[budget.stage]}已用 ${budget.used}/${budget.limit} 次模型调用。` +
          (configured ? `留空时按配置上限 ${budget.configured_limit} 次恢复。` : `请输入大于 ${budget.used} 的整数。`);
      }
      $('a-artifacts').href = '/api/requirements/' + `${endpoint()}/artifacts.zip`;
      const prior = $('human-action').value;
      $('human-action').innerHTML = data.actions.map(action => `<option value="${esc(action)}">${esc(labels[action] || action)}</option>`).join('');
      if (data.actions.includes(prior)) $('human-action').value = prior;
      $('action-form').hidden = !data.actions.length;
      $('action-help').textContent = data.gate ? `${data.gate.artifact_id} · 已保存修订 ${data.gate.revision}` :
        data.busy ? '当前节点在后台执行。' : '本节点没有待审工件。';
      const handoff = data.handoff;
      $('handoff-link').hidden = !handoff;
      if (handoff) $('handoff-link').href = handoff.url;
      $('handoff-help').textContent = handoff?.design_version ? `已加载设计 v${handoff.design_version} 与需求 v${handoff.version}，进入后可选择生成。` :
        handoff?.kind === 'demo' ? '打开既有课程任务演示。' : handoff ? `使用已冻结需求 v${handoff.version}。` :
          core() ? '设计规格获批后可以打开任务编排工作台。' : '审批冻结旧流程的规格后可以继续。';
      const context = $('decision-context');
      const body = window.RequirementDecisionPanel.render(state, data.change_requests, data.actions);
      context.hidden = !body;
      if (context.dataset.revision !== `${runId}/${state.revision}`) {
        context.innerHTML = body;
        context.dataset.revision = `${runId}/${state.revision}`;
      }
      if (!manualTab && current) tab = current.kind;
      for (const item of root.querySelectorAll('[data-tab]')) {
        item.classList.toggle('active', item.dataset.tab === tab);
        item.setAttribute('aria-pressed', String(item.dataset.tab === tab));
      }
      drawDetail();
      actionFields();
    }

    async function refresh() {
      if (inFlight || !runId) return;
      const requested = runId;
      inFlight = true;
      try {
        const next = await api(endpoint());
        if (requested !== runId) return;
        data = next;
        update();
        $('connection').textContent = data.busy ? '运行中 · 每 3 秒刷新' : '已同步';
      } catch (err) { error(err.message); }
      finally { inFlight = false; }
    }

    function modeHelp() {
      $('mode-help').textContent = $('a-mode').value === 'mock' ?
        '可填入课程案例，或用“名称：…、目标：…、用户：…、范围：…、验收：…”分行输入。Mock 使用离线模拟。' :
        '使用 .env 中配置的模型连接，运行会产生 API 用量。';
    }

    function selectRun(next) {
      runId = next;
      manualTab = false;
      previewKey = draftGate = undefined;
      preview = data = null;
      selected.clear();
      $('human-version').value = $('human-note').value = $('artifact-content').value = '';
      $('retry-max-stage-calls').value = '';
      $('a-workspace').hidden = true;
      location.hash = runId;
    }

    $('a-mode').onchange = () => { requestId = undefined; modeHelp(); };
    $('a-idea').oninput = () => { requestId = undefined; };
    $('fill-example').onclick = () => { $('a-idea').value = JSON.parse($('mock-example').textContent); requestId = undefined; };
    $('create-form').onsubmit = async event => {
      event.preventDefault();
      if (submitting) return;
      submitting = $('start-button').disabled = true;
      error();
      try {
        requestId ??= Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join('');
        const result = await api('runs', {idea: $('a-idea').value.trim(), mode: $('a-mode').value, request_id: requestId});
        requestId = undefined;
        selectRun(result.run_id);
        $('create-panel').hidden = true;
        await list();
        await refresh();
      } catch (err) { error(err.message); }
      finally { submitting = $('start-button').disabled = false; }
    };
    $('action-form').onsubmit = async event => {
      event.preventDefault();
      if (submitting || $('action-submit').disabled) return;
      const action = $('human-action').value;
      const body = {action, actor: $('human-actor').value, note: $('human-note').value};
      if (core()) Object.assign(body, data.gate || {});
      else if ($('human-version').value) body.version = Number($('human-version').value);
      if (action === 'decide-review') body.issue_id = $('human-issue').value;
      if (action === 'return-discussion') body.decision_id = $('human-issue').value || null;
      submitting = $('action-submit').disabled = true;
      error();
      try {
        if (action === 'edit-artifact') body.content = JSON.parse($('artifact-content').value);
        const result = await api(`${endpoint()}/respond`, body);
        data = result;
        draftGate = undefined;
        $('human-note').value = '';
        manualTab = false;
        update();
        await list();
      } catch (err) { error(err instanceof SyntaxError ? '请输入完整有效的 JSON。' : err.message); }
      finally { submitting = false; actionFields(); }
    };
    const resume = $('resume');
    resume.onclick = async () => {
      if (resume.disabled || !data?.can_resume) return;
      const input = $('retry-max-stage-calls');
      const body = {};
      if (data.retry_budget) {
        if (!input.reportValidity()) return;
        if (input.value) body.max_stage_calls = input.valueAsNumber;
      }
      resume.disabled = true;
      try {
        error();
        await api(`${endpoint()}/resume`, body);
        input.value = '';
        await refresh();
      } catch (err) { error(err.message); }
      finally { resume.disabled = false; }
    };
    $('show-create').onclick = () => { $('create-panel').hidden = !$('create-panel').hidden; };
    $('run-select').onchange = () => { selectRun($('run-select').value); refresh(); };
    $('human-action').onchange = actionFields;
    $('open-gate').onclick = () => jump(data.gate.kind);
    $('load-edit').onclick = () => { loadDraft(); actionFields(); $('artifact-content').focus(); };
    $('download-version').onchange = () => { selected.set(tab, Number($('download-version').value)); drawDetail(); };
    for (const nav of [$('a-tabs'), $('a-stages')]) {
      nav.addEventListener('click', event => { const item = event.target.closest('[data-tab]'); if (item) jump(item.dataset.tab); });
    }
    if (runId) $('create-panel').hidden = true;
    modeHelp();
    list().then(refresh).catch(err => error(err.message));
    const timer = setInterval(() => { if (!document.hidden) refresh(); }, 3000);
    return () => clearInterval(timer);
  }
};
