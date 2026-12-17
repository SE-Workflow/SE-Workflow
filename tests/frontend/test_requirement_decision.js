const {test} = require('node:test');
const assert = require('node:assert/strict');
require('../../frontend/static/js/features/design_spec/requirement_decision.js');
const render = globalThis.RequirementDecisionPanel.render;
function state(turns = []) {
  return {stage:'HUMAN_ESCALATION',escalation:'discussion',agenda_index:0,
    meeting:{agenda:[{agenda_id:'AG-001',question:'确定首版目标',rounds:3,stop_reason:'Token 达到上限'}],transcript:turns},round_notes:['上一轮反馈']};
}
const turn = (speaker, round, position, claim) => ({speaker,round,position,claim,agenda_item:'AG-001',utterance_id:`${speaker}-${round}`});
test('latest acceptance replaces earlier objection without claiming consensus', () => {
  const html = render(state([turn('critic',1,'block','旧反对'),turn('critic',3,'accept','已解决')]));
  assert.match(html,/目前没有可直接整理的修改意见/);
  assert.doesNotMatch(html,/旧反对/);
  assert.match(html,/不代表已经形成共识/);
});
test('shows actionable latest objection, proposal, synthesis and stale feedback warning', () => {
  const chair = {...turn('chair',3,null,'待补充预算'),phase:'synthesize',proposed_change:'保留分层'};
  const html=render(state([turn('proposer',3,'accept','最新候选'),turn('critic',3,'accept_with_change','请明确预算'),chair]));
  for(const value of ['最新候选','请明确预算','待补充预算','保留分层','可能早于最新发言','Token 达到上限']) assert.ok(html.includes(value));
  assert.match(visibleText(html),/请明确预算/);
});
test('escapes untrusted model output and handles missing evidence', () => {
  const html=render(state([turn('critic',3,'block','<script>alert(1)</script>')]));
  assert.doesNotMatch(html,/<script>/);
  assert.match(html,/&lt;script&gt;/);
  assert.match(html,/尚未保存候选方案/);
  assert.equal(render({...state(),stage:'COMPLETED'}),'');
});
test('review escalation shows review remediation instead of discussion', () => {
  const html=render({...state(),escalation:'review',scorecards:[{summary:'评审未通过',remediation:[{action:'补充验收',blocker:true,review_id:'R1'}]}]});
  assert.match(html,/补充验收/);
  assert.doesNotMatch(html,/最新候选方案/);
});

test('scope arbitration displays original sources, impact and suggested change', () => {
  const pending = [{issue_id:'REV-001-product-01', originals:{'DEC-001':'保留本地录入'},
    suggested_fix:'加入同步', reason:'首版范围变更', impact:'新增授权 <check>', affected_sections:['A.scope_in']}];
  const html = render({...state(),escalation:'review'}, pending);
  for (const value of ['DEC-001', '保留本地录入', '加入同步', '首版范围变更', 'A.scope_in', '&lt;check&gt;']) {
    assert.ok(html.includes(value));
  }
});

// Check the default reading surface, excluding every collapsed evidence section.
function visibleText(html) {
  let depth=0,result='';
  for(const part of html.split(/(<[^>]+>)/g)) {
    if(/^<details\b/.test(part))depth++;
    else if(/^<\/details/.test(part))depth--;
    else if(depth===0&&!part.startsWith('<'))result+=part;
  }
  return result;
}
test('default view uses plain questions and keeps technical original behind evidence', () => {
  const s=state([turn('proposer',3,'accept','v3 的 P0 是 A/B 验证'),turn('critic',3,'accept_with_change','v3 的 P1 非劣效容差及 alpha 多重检验尚未统一，预算待确认')]);
  s.meeting.agenda[0].topic='goals';
  const html=render(s),visible=visibleText(html);
  assert.match(visible,/第一版产品，最先要做到什么/);
  assert.match(visible,/允许效果比原方案下降多少/);
  assert.match(visible,/预算待确认/);
  assert.doesNotMatch(visible,/v3|P0|P1|alpha|非劣效|Token|A\/B/);
  assert.match(html,/非劣效容差/);
  assert.match(visible,/信息不足，先延期/);
});
test('unknown subject is not invented or silently discarded', () => {
  const html=render(state([turn('critic',3,'block','需要决定花瓣的旋转方式')]));
  assert.match(visibleText(html),/需要决定花瓣的旋转方式/);
  assert.match(html,/花瓣的旋转方式/);
  assert.doesNotMatch(visibleText(html),/怎样判断效果合格/);
});

test('different rounds keep their specific requests even when keywords are the same', () => {
  const first=turn('critic',1,'accept_with_change','请明确预算上限是100元还是500元');
  const second=turn('critic',2,'accept_with_change','预算500元已明确，但需要决定招募20人还是30人');
  const third=turn('critic',3,'accept','同意预算500元和招募30人');
  function at(round,turns) {const s=state(turns);s.meeting.agenda[0].rounds=round;return visibleText(render(s));}
  const one=at(1,[first]),two=at(2,[first,second]),three=at(3,[first,second,third]);
  assert.match(one,/100元还是500元/);
  assert.match(two,/20人还是30人/);
  assert.doesNotMatch(two,/100元还是500元/);
  assert.match(two,/相比上一轮，意见有更新/);
  assert.match(three,/本轮已表示接受/);
  assert.match(three,/目前没有可直接整理的修改意见/);
});
test('old opinions are not represented as current when this round is incomplete', () => {
  const html=visibleText(render(state([turn('critic',2,'block','旧预算未确认'),turn('proposer',3,'accept','新预算已经补充')])));
  assert.match(html,/本轮尚未收到/);
  assert.doesNotMatch(html,/旧预算未确认/);
});
test('unchanged real feedback is explicitly identified rather than rewritten as a new issue', () => {
  const h=visibleText(render(state([turn('critic',2,'block','预算仍缺少确认'),turn('critic',3,'block','预算仍缺少确认')])));
  assert.match(h,/与上一轮意见相同/);
  assert.match(h,/预算仍缺少确认/);
});
