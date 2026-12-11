/* Read-only presentation of saved discussion evidence; no model calls or decisions. */
(function (global) {
  'use strict';
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const roles = {proposer:'方案提出视角',critic:'审慎评估视角',domain_expert:'领域专家视角',user_advocate:'用户视角',chair:'主持协调'};
  const positions = {accept:'接受本版',accept_with_change:'修改后接受',block:'反对／阻断',needs_information:'缺少必要信息'};
  const text = value => `<p class="decision-text">${esc(value)}</p>`;
  function speech(turn) {
    return `<article class="decision-opinion"><header><b>${esc(roles[turn.speaker] || turn.speaker)}</b><span>${esc(positions[turn.position] || '尚未明确接受')} · 第 ${esc(turn.round)} 轮</span></header>${text(turn.claim)}${turn.proposed_change ? `<details><summary>具体修改建议</summary>${text(turn.proposed_change)}</details>` : ''}<details><summary>理由与原始记录 ${esc(turn.utterance_id)}</summary>${text(turn.rationale)}${turn.refs?.length ? text('引用：' + turn.refs.join('、')) : ''}</details></article>`;
  }
  // Questions describe what to clarify; they never assert that a suggestion was approved.
  const topics = {
    goals:['第一版产品，最先要做到什么？','请确定最重要的目标，以及怎样判断它做得好不好。'],
    user_needs:['第一版主要帮助谁，解决什么问题？','请确定优先服务的人群和他们最需要完成的事情。'],
    scope:['第一版做哪些功能，哪些以后再做？','请确定这次必须完成的内容，以及可以暂缓的内容。'],
    feasibility:['现有条件，能把这件事做出来吗？','请确认哪些做法可行，哪些还缺少人员、数据或外部支持。'],
    constraints:['有哪些必须遵守的条件？','请明确不能突破的限制，例如数据使用、设备条件和时间要求。'],
    cost:['准备投入多少时间、人力和费用？','请确定可接受的投入，以及超出预算时优先保留哪些内容。'],
    risks:['遇到哪些问题必须先处理？','请确定需要先防范的风险，以及谁来处理、怎样应对。'],
    acceptance:['做到什么程度，才算完成？','请明确检查方法和通过标准，避免开发完成后各方理解不同。']
  };
  // Keep the actual condition and numbers. Do not turn unrelated statements
  // containing the same keyword into one canned question.
  function readable(value) {
    return String(value || '')
      .replace(/UT-\d+-\d+-\d+/g,'前面的意见')
      .replace(/\bv\d+\b/gi,'这版方案')
      .replace(/P0/g,'最先完成的目标').replace(/P1/g,'随后关注的目标').replace(/P2/g,'暂时观察的目标')
      .replace(/A\/B/g,'两种方案对比')
      .replace(/非劣效容差/g,'允许效果比原方案下降多少')
      .replace(/留存/g,'用户过几天是否继续使用')
      .replace(/负反馈护栏/g,'用户反感时必须停止或调整的标准')
      .replace(/多重检验/g,'同时检查多个目标时避免误判')
      .replace(/显著性分配|alpha/g,'各项检查允许的误判概率')
      .replace(/样本功效|功效分配/g,'测试人数是否足以支持结论')
      .replace(/MDE/g,'希望识别的最小效果差异')
      .replace(/预注册/g,'在测试前写清楚')
      .replace(/分层/g,'分组').replace(/口径/g,'计算和判断方式');
  }
  function explain(concerns, turns) {
    return concerns.map(turn => {
      const previous = [...turns].reverse().find(t=>t.speaker===turn.speaker && t.round<turn.round);
      const unchanged = previous && previous.claim === turn.claim && previous.proposed_change === turn.proposed_change && previous.position === turn.position;
      return {title:'需要明确的具体要求',question:readable(turn.claim),suggestion:readable(turn.proposed_change),sources:[turn],previous,
        change:previous?(unchanged?'与上一轮意见相同':'相比上一轮，意见有更新'):'本轮提出的意见'};
    });
  }
  function renderReviewChanges(requests) {
    return `<div class="decision-heading"><h2>需要裁决的变更</h2>
      <p>选择评审问题并写明新决定。提交后会保存决定、整改对应章节并复核。</p></div>
      ${requests.map(request => `<article class="decision-question"><div>
        <h3>${esc(request.issue_id)} · ${esc(request.affected_sections.join('、'))}</h3>
        <b>原决定或用户原文</b>
        ${Object.entries(request.originals).map(([id, original]) => text(id + ' · ' + original)).join('')}
        <b>变更建议</b>${text(request.suggested_fix)}
        <b>变更原因</b>${text(request.reason)}
        <b>预期影响</b>${text(request.impact)}
      </div></article>`).join('')}`;
  }
  function render(state, changeRequests = [], actions = null) {
    if (state.stage !== 'HUMAN_ESCALATION') return '';
    const review = state.escalation === 'review';
    if (review && changeRequests.length) return renderReviewChanges(changeRequests);
    const mayDefer = !actions || actions.includes('defer');
    const agenda = state.meeting?.agenda?.[state.agenda_index];
    if (!review && !agenda) return text('当前讨论信息缺失，暂时无法说明需要你决定什么。请先核对记录，暂勿提交决定。');
    const turns = (state.meeting?.transcript || []).filter(t => t.agenda_item === agenda?.agenda_id);
    const latest = new Map();
    turns.forEach(t => { if (!['chair','facilitator'].includes(t.speaker)) latest.set(t.speaker,t); });
    const opinions = [...latest.values()];
    const currentRound = Number(agenda?.rounds || Math.max(0,...turns.map(t=>Number(t.round)||0)));
    const currentOpinions = opinions.filter(t=>Number(t.round)===currentRound);
    const awaiting = opinions.filter(t=>Number(t.round)<currentRound);
    const accepted = currentOpinions.filter(t=>t.position==='accept');
    const concerns = review ? (state.scorecards?.at(-1)?.remediation || []).map((r,i)=>({claim:r.action,utterance_id:r.review_id||String(i),speaker:'评审意见'})) : currentOpinions.filter(t => ['block','accept_with_change','needs_information'].includes(t.position) || (!t.position && t.stance === 'object'));
    const items = explain(concerns, turns);
    const topic = review ? ['这份建设方案，还有哪些地方需要改？','请给出修改方向，系统会据此修改方案并重新评审。'] : topics[agenda.topic] || ['当前讨论还没有定下来，需要你作决定','请结合下面的意见明确最终要求；信息不足时可以先延期。'];
    const reason = agenda?.stop_reason || agenda?.termination_reason || '';
    const pause = review ? state.scorecards?.at(-1)?.summary || '请确认下一步修改方向。' : /Token|时间|消息|轮数|上限|预算/i.test(reason) ? '自动讨论已用完本议题的时间、轮次或处理额度，系统暂停等你处理。这不代表方案已经通过。' : '各方还没有形成可以直接采用的结论，系统暂停等你处理。';
    const gaps = !review && state.round_open_questions?.length
      ? `<h3>待确认事项</h3>${state.round_open_questions.map(q => text(q.summary)).join('')}` : '';
    const proposal = [...turns].reverse().find(t=>t.speaker==='proposer');
    const synthesis = [...turns].reverse().find(t=>t.phase==='synthesize');
    return `<div class="decision-heading"><span class="studio-label">${review?'需要修改方案':'第 '+esc(currentRound)+' 轮 · 需要你处理'}</span><h2>${esc(topic[0])}</h2>${text(topic[1])}</div>
      <div class="decision-pause"><b>为什么停在这里？</b>${text(pause)}</div>
      <h3>现在需要确认的事情</h3>
      ${gaps}
      <p class="muted">下面保留本轮发言中的具体要求，只解释部分术语。不同轮次分别展示；尚未收到的新意见不会当作已解决。</p>
      ${items.length ? '<div class="decision-questions">'+items.map((item,i)=>`<article class="decision-question"><span class="decision-question-number">${i+1}</span><div><h4>${esc(roles[item.sources[0].speaker]||item.sources[0].speaker)}希望明确的事情</h4><small>${esc(item.change)}</small>${text(item.question)}${item.suggestion?`<details><summary>希望具体怎样修改（易读说明）</summary>${text(item.suggestion)}</details>`:''}${item.previous?`<details><summary>与上一轮对照</summary>${text(readable(item.previous.claim))}</details>`:''}<details><summary>这件事是从哪里提出的？</summary>${item.sources.map(t=>`<b>${esc(roles[t.speaker]||t.speaker)}</b>${text(t.claim)}${t.proposed_change?text(t.proposed_change):''}`).join('')}</details></div></article>`).join('')+'</div>' : text('目前没有可直接整理的修改意见，但这不代表已经形成共识。请查看原讨论；如果仍不知道需要决定什么，可以先延期，不必猜着填写。')}
      ${!review&&accepted.length?'<div class="decision-accepted"><b>本轮已表示接受</b>'+accepted.map(t=>text((roles[t.speaker]||t.speaker)+'：'+readable(t.claim))).join('')+'<small>这是该参与者的态度，不代表整个议题已经通过。</small></div>':''}
      ${!review&&awaiting.length?'<div class="decision-pause"><b>本轮尚未收到以下参与者的新意见</b>'+text(awaiting.map(t=>roles[t.speaker]||t.speaker).join('、'))+'<p>上一轮的态度保留在完整依据中，不能据此判断本轮是否已经同意。</p></div>':''}
      <div class="decision-instruction"><h3>接下来，你可以这样做</h3>${review
        ? '<p>在右侧写明哪些地方要修改、希望改成什么样，再提交修改方向。</p>'
        : '<p>在右侧填写本议题的最终要求。提交后系统会记录你的决定并继续。</p>'
          + (mayDefer ? '<p>可以选择“信息不足，先延期”，并写明待确认的内容。</p>' : '')}</div>
      <details class="decision-history"><summary>查看完整讨论依据（含技术细节）</summary>
      ${review ? text(state.scorecards?.at(-1)?.summary || '尚无评审摘要。') + concerns.map(t=>text(t.claim)).join('') : '<h3>原始讨论问题</h3>'+text(agenda.question || agenda.title)+'<h3>原始暂停原因</h3>'+text(reason)+'<h3>最近提出的方案</h3>'+(proposal?text(proposal.claim):text('尚未保存候选方案。'))+'<h3>主持人的最近归纳（尚非确认结论）</h3>'+(synthesis?text(synthesis.claim)+(synthesis.proposed_change?text(synthesis.proposed_change):''):text('尚未保存主持归纳。'))+opinions.map(speech).join('')}
      <h3>历史复核反馈（可能早于最新发言）</h3>${(state.round_notes || []).map(text).join('') || text('尚无复核反馈。')}
      ${(state.round_constraints || []).map(text).join('')}${(state.round_open_questions || []).map(q=>text(q.summary)).join('')}</details>`;
  }
  global.RequirementDecisionPanel = { render };
})(typeof window === 'undefined' ? globalThis : window);
