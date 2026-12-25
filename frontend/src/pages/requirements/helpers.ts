import type { AnalysisProfile } from '../../api/requirements'

export const PROFILE_NAMES: Record<AnalysisProfile, string> = {
  quick: '快速',
  standard: '标准',
  rigorous: '严格',
}

export const STAGE_NAMES: Record<string, string> = {
  idea: '想法',
  discussion: '多方讨论',
  proposal: '建设方案',
  review: '多方评审',
  requirements: '需求规格',
  design: '设计规格',
}

export const ACTION_LABELS: Record<string, string> = {
  clarify: '补充信息',
  'accept-idea': '确认暂定边界并进入讨论',
  decide: '裁决当前议题',
  defer: '延期并登记',
  'approve-proposal': '确认建设方案',
  'reject-proposal': '退回建设方案',
  'approve-review': '确认评审',
  'reject-review': '按反馈修订方案',
  'revise-review': '说明整改方向',
  'decide-review': '确认范围或约束变更',
  approve: '批准并冻结需求',
  'reject-spec': '退回需求规格',
  'reject-solution': '退回建设方案',
  'approve-design': '批准并冻结设计',
  'reject-design': '退回设计规格',
  'revise-design': '修订设计规格',
  'revise-spec': '修订需求规格',
  'return-discussion': '返回多方讨论',
  'return-idea': '返回想法澄清',
  'edit-artifact': '提交编辑并校验',
  cancel: '取消流程',
}

export const STATUS_LABELS: Record<string, string> = {
  pending: '待执行',
  running: '运行中',
  validating: '校验中',
  waiting_for_human: '等待人工',
  completed: '已完成',
  failed: '失败',
  stale: '待返工',
  cancelled: '已取消',
  active: '待确认',
  draft: '草案',
  approved: '已确认',
  rejected: '已退回',
  superseded: '已替代',
  frozen: '已冻结',
  invalid: '校验失败',
}

const SEVERITY_LABELS: Record<string, string> = {
  blocker: '阻塞',
  blocking: '阻塞',
  major: '重大',
  minor: '一般',
  suggestion: '建议',
}

const POSITION_LABELS: Record<string, string> = {
  accept: '接受',
  accept_with_change: '修改后接受',
  block: '反对',
  needs_information: '待补信息',
}

const FIELD_NAMES: Record<string, string> = {
  fields: '已确认事实',
  questions: '待补充问题',
  assumptions: '假设',
  pending_items: '待确认事项',
  value: '内容',
  quote: '用户原文',
  decision: '决定',
  rationale: '依据',
  source_ids: '来源编号',
  traceability: '追踪矩阵',
  requirements: '需求条目',
  modules: '模块',
  errors: '校验问题',
}

export const IDEA_FIELDS: Record<string, string> = {
  title: '项目名称',
  background: '背景',
  goals: '项目目标',
  target_users: '目标用户',
  pain_points: '用户痛点',
  scenarios: '使用场景',
  scope: '功能范围',
  constraints: '约束与合规',
  stakeholders: '相关方',
  success_criteria: '验收指标',
}

const SUPPLEMENT_LABELS: Record<string, string> = {
  title: '名称',
  background: '背景',
  goals: '目标',
  target_users: '用户',
  pain_points: '痛点',
  scenarios: '场景',
  scope: '范围',
  constraints: '约束',
  stakeholders: '干系人',
  success_criteria: '验收',
}

const BLOCKING_LABELS: Record<string, string> = {
  scope: '影响范围',
  constraint: '影响约束',
  acceptance: '影响验收',
  technical: '影响实现',
}

export interface IdeaPrompt {
  text: string
  examples: string[]
}

export interface IdeaQuestionRow {
  field: string
  questions: IdeaPrompt[]
  context: string[]
  blockers: string[]
}

export interface ClarificationEntry {
  field: string
  question: string
  answer?: string
}

export type DataChoiceAction = 'provide' | 'generate' | 'skip' | 'not_needed'

export interface DataChoiceDraft {
  action: DataChoiceAction
  input_id?: string
  name?: string
}

export interface DataNeedRecord {
  need_id: string
  name: string
  purpose?: string
  fields?: string[]
  necessity?: string
  status?: string
  evidence?: string | null
  provided_file?: string | null
  asset_id?: string | null
}

export interface DataAssetRecord {
  asset_id: string
  input_id?: string
  name: string
  origin?: string
  need_id?: string | null
  fields?: string[]
  rows?: number
  sample?: string[]
}

export interface ClarificationDraft {
  key: string
  rows: IdeaQuestionRow[]
  answers: Map<string, string>
  dataChoices: Record<string, DataChoiceDraft>
}

export const DATA_CHOICE_LABELS: Record<DataChoiceAction, string> = {
  provide: '上传真实数据',
  generate: '生成示例数据',
  skip: '暂不提供',
  not_needed: '不需要初始数据',
}

export const DATA_NEED_NECESSITY_LABELS: Record<string, string> = {
  required: '核心场景必需',
  optional: '可选',
  runtime: '运行时数据',
  uncertain: '需要确认',
}

export const DATA_NEED_STATUS_LABELS: Record<string, string> = {
  pending: '待处理',
  provided: '真实数据已提供',
  generated: '示例数据已生成',
  skipped: '用户暂不提供',
  not_needed: '无需导入',
}

export function dataNeedStatusLabel(need: DataNeedRecord): string {
  if ((need.status || 'pending') === 'pending' && need.necessity === 'optional') {
    return '可选，不阻塞'
  }
  return DATA_NEED_STATUS_LABELS[need.status || 'pending'] || need.status || '待处理'
}

export function esc(value: unknown): string {
  return String(value ?? '').replace(/[&<>"']/g, (char) => {
    const map: Record<string, string> = {
      '&': '&amp;',
      '<': '&lt;',
      '>': '&gt;',
      '"': '&quot;',
      "'": '&#39;',
    }
    return map[char]
  })
}

export function prettyHtml(value: unknown): string {
  if (value === null || value === undefined) return '—'
  if (Array.isArray(value)) {
    return value.length
      ? `<ul>${value.map((item) => `<li>${prettyHtml(item)}</li>`).join('')}</ul>`
      : '—'
  }
  if (typeof value === 'object') {
    return `<dl class="a-pretty">${Object.entries(value)
      .map(
        ([key, item]) =>
          `<dt>${esc(FIELD_NAMES[key] || key)}</dt><dd>${prettyHtml(item)}</dd>`,
      )
      .join('')}</dl>`
  }
  return esc(value)
}

export function markdownHtml(text: string): string {
  if (!text?.trim()) return ''
  return text
    .trim()
    .split(/\n\s*\n/)
    .map((block) => {
      const lines = block.split('\n')
      if (lines[0].startsWith('|') && /^\|\s*-/.test(lines[1] || '')) {
        const cells = (line: string) =>
          line
            .trim()
            .slice(1, -1)
            .split(/(?<!\\)\|/)
            .map((cell) => esc(cell.trim().replace(/\\\|/g, '|')))
        return (
          `<div class="artifact-table"><table><thead><tr>${cells(lines[0])
            .map((cell) => `<th>${cell}</th>`)
            .join('')}</tr></thead>` +
          `<tbody>${lines
            .slice(2)
            .map(
              (line) =>
                `<tr>${cells(line)
                  .map((cell) => `<td>${cell}</td>`)
                  .join('')}</tr>`,
            )
            .join('')}</tbody></table></div>`
        )
      }
      if (lines.every((line) => line.startsWith('- '))) {
        return `<ul>${lines
          .map((line) => `<li>${esc(line.slice(2))}</li>`)
          .join('')}</ul>`
      }
      const heading = /^(#{1,6})\s+(.+)$/.exec(block)
      if (heading) {
        const tag = heading[1].length <= 2 ? 'h3' : 'h4'
        return `<${tag}>${esc(heading[2])}</${tag}>`
      }
      return `<p>${esc(block).replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')}</p>`
    })
    .join('')
}

export function liveDiscussionHtml(state: any): string {
  const meeting = state.meeting || {}
  const items = meeting.agenda || []
  const current = items[state.agenda_index]
  const specialists: Record<string, string> = {
    user_advocate: '用户体验专家',
    domain_expert: '领域专家',
    test_expert: '测试专家',
    security_reviewer: '安全专家',
  }
  const transcript = meeting.transcript || []
  const roles = [
    ...new Set([
      '主持人',
      '产品经理',
      '技术专家',
      ...(current?.specialists || []).map(
        (role: string) => specialists[role] || role,
      ),
      ...transcript.map((turn: any) => turn.role),
    ]),
  ]
  const agenda = items
    .map(
      (item: any) =>
        `<article class="agenda-item"><b>${esc(item.agenda_id)} · ${esc(item.title)}</b>` +
        `<small>${esc(item.question)} · ${item.rounds} 轮</small>` +
        `<small>${esc(item.termination_reason || item.stop_reason || '')}</small></article>`,
    )
    .join('')
  const messages = transcript
    .map(
      (turn: any) =>
        `<div class="message"><div class="avatar">${esc(turn.role.slice(0, 1))}</div>` +
        `<div class="message-body"><b>${esc(turn.role)}</b>` +
        `<small>${esc(turn.agenda_item)} · 第 ${turn.round} 轮 · ${esc(POSITION_LABELS[turn.position] || '')}</small>` +
        `<div class="bubble"><strong>${esc(turn.claim)}</strong><p>${esc(turn.rationale)}</p></div></div></div>`,
    )
    .join('')
  return (
    `<p>参会角色 ${esc(roles.join('、'))}</p>` +
    (current ? `<p>当前议题 <strong>${esc(current.title)}</strong></p>` : '') +
    `<div class="agenda-grid">${agenda}</div>` +
    '<details open><summary>决策与待确认事项</summary>' +
    prettyHtml({ consensus: meeting.consensus, open_issues: meeting.open_issues }) +
    '</details>' +
    `<details ${current ? 'open' : ''}><summary>发言记录（${transcript.length}）</summary>${messages}</details>`
  )
}

export function reviewIssuesHtml(rows: any[]): string {
  return (rows || [])
    .map(
      (row: any) =>
        `<article class="decision-opinion"><header><strong>${esc(row.issue_id)} · ${esc(row.target_section)}</strong>` +
        `<span class="severity ${esc(row.severity)}">${esc(SEVERITY_LABELS[row.severity] || row.severity)} · ${row.status === 'resolved' ? '已解决' : '待处理'}</span></header>` +
        `<small>${esc((row.reviewers || [row.reviewer]).filter(Boolean).join('、'))} · ${esc(row.target_artifact || '')}</small>` +
        `<p>${esc(row.description)}</p><p>${esc(row.suggested_fix)}</p>` +
        `<details><summary>证据与关联决策</summary>${prettyHtml(row.evidence)}${prettyHtml(row.related_decisions)}</details></article>`,
    )
    .join('')
}

function splitIdeaPrompts(texts: string[]): {
  prompts: IdeaPrompt[]
  context: string[]
} {
  const prompts: IdeaPrompt[] = []
  const context: string[] = []
  const example =
    /^(?:[-•*]\s*)?[（(]?\s*(?:例如|比如|譬如|(?:举例|示例|例子)\s*[：:]|for example\b|e\.g\.|examples?\s*[:：])/i
  for (const text of texts) {
    const parts = text
      .trim()
      .split(
        /(?<=？)\s*|(?<=\?)(?:\s+|(?=[\p{Script=Han}]))|\r?\n(?=\s*(?:例如|比如|譬如|举例|示例|例子|for example\b|e\.g\.))/iu,
      )
    for (const part of parts.map((item) => item.trim()).filter(Boolean)) {
      if (example.test(part)) {
        const target = prompts.at(-1)?.examples || context
        target.push(part)
      } else {
        prompts.push({ text: part, examples: [] })
      }
    }
  }
  return { prompts, context }
}

function uniquePrompts(prompts: IdeaPrompt[]): IdeaPrompt[] {
  const seen = new Set<string>()
  const result: IdeaPrompt[] = []
  for (const prompt of prompts) {
    const key = prompt.text.trim().replace(/[。！？?!\s]+/g, '').toLowerCase()
    if (!key || seen.has(key)) continue
    seen.add(key)
    result.push(prompt)
  }
  return result
}

export function ideaQuestions(brief: any): IdeaQuestionRow[] {
  const byField = new Map<string, IdeaQuestionRow>()
  const group = (field: string) => {
    if (!byField.has(field)) {
      byField.set(field, {
        field,
        questions: [],
        context: [],
        blockers: [],
      })
    }
    return byField.get(field) as IdeaQuestionRow
  }
  const key = (value: string) => value.trim().replace(/[。！？?!]+$/, '')
  for (const [field, question] of Object.entries(brief?.questions || {})) {
    const row = group(field)
    const { prompts, context } = splitIdeaPrompts([String(question)])
    row.questions = uniquePrompts(prompts)
    row.context = context
  }
  for (const item of brief?.pending_items || []) {
    const row = group(item.field)
    const displayed = row.questions.flatMap((prompt) => [
      prompt.text,
      ...prompt.examples,
    ])
    if (
      ![...displayed, ...row.context].some(
        (text) => key(text) === key(item.summary),
      )
    ) {
      row.context.push(item.summary)
    }
    if (BLOCKING_LABELS[item.blocking_reason]) {
      row.blockers = [
        ...new Set([...row.blockers, BLOCKING_LABELS[item.blocking_reason]]),
      ]
    }
  }
  return [...byField.values()]
    .map((row) => {
      if (!row.questions.length) {
        const { prompts, context } = splitIdeaPrompts(row.context)
        row.questions = uniquePrompts(prompts)
        row.context = context
      }
      return row
    })
    .filter((row) => row.questions.length || row.context.length)
    .sort(
      (a, b) =>
        Number(Boolean(b.blockers.length)) - Number(Boolean(a.blockers.length)),
    )
}

export function questionId(field: string, index: number): string {
  return `${field}-${index}`
}

export function clarificationEntries(
  draft: ClarificationDraft,
): ClarificationEntry[] {
  return draft.rows.flatMap((row) =>
    row.questions
      .map((question, index) => ({
        field: row.field,
        question: question.text,
        answer: draft.answers.get(questionId(row.field, index))?.trim(),
      }))
      .filter((entry) => entry.answer),
  )
}

export function clarificationNote(
  entries: ClarificationEntry[],
  extra: string,
): string {
  const byField = new Map<string, ClarificationEntry[]>()
  for (const entry of entries) {
    if (!byField.has(entry.field)) byField.set(entry.field, [])
    byField.get(entry.field)?.push(entry)
  }
  const oneLine = (text: string) => text.replace(/\s*\r?\n\s*/g, ' ')
  const lines = [...byField].flatMap(([field, answers]) => {
    const label = SUPPLEMENT_LABELS[field] || IDEA_FIELDS[field] || field
    const value = answers
      .map((entry) => oneLine(entry.answer || ''))
      .join(' / ')
    return [`${label}：${value}`]
  })
  return [...lines, extra].filter(Boolean).join('\n')
}

export function pendingDataNeeds(needs: DataNeedRecord[]): DataNeedRecord[] {
  return (needs || []).filter(
    (need) =>
      (need.status || 'pending') === 'pending' &&
      ['required', 'uncertain'].includes(need.necessity || 'uncertain'),
  )
}

export function dataChoicePayload(
  draft: ClarificationDraft,
): Array<{ need_id: string; action: DataChoiceAction; input_id?: string }> {
  return Object.entries(draft.dataChoices || {}).flatMap(([need_id, choice]) => {
    if (!choice?.action) return []
    if (choice.action === 'provide' && !choice.input_id) return []
    return [{
      need_id,
      action: choice.action,
      ...(choice.action === 'provide' ? { input_id: choice.input_id } : {}),
    }]
  })
}

export function dataChoiceNote(
  needs: DataNeedRecord[],
  choices: Record<string, DataChoiceDraft>,
): string {
  return (needs || []).flatMap((need) => {
    const choice = choices?.[need.need_id]
    if (!choice) return []
    const file = choice.action === 'provide' && choice.name ? `：${choice.name}` : ''
    return [`运行数据「${need.name}」：${DATA_CHOICE_LABELS[choice.action]}${file}`]
  }).join('\n')
}

function decisionReadable(value: unknown): string {
  return String(value || '')
    .replace(/UT-\d+-\d+-\d+/g, '前面的意见')
    .replace(/\bv\d+\b/gi, '这版方案')
    .replace(/P0/g, '最先完成的目标')
    .replace(/P1/g, '随后关注的目标')
    .replace(/P2/g, '暂时观察的目标')
    .replace(/A\/B/g, '两种方案对比')
    .replace(/非劣效容差/g, '允许效果比原方案下降多少')
    .replace(/留存/g, '用户过几天是否继续使用')
    .replace(/负反馈护栏/g, '用户反感时必须停止或调整的标准')
    .replace(/多重检验/g, '同时检查多个目标时避免误判')
    .replace(/显著性分配|alpha/g, '各项检查允许的误判概率')
    .replace(/样本功效|功效分配/g, '测试人数是否足以支持结论')
    .replace(/MDE/g, '希望识别的最小效果差异')
    .replace(/预注册/g, '在测试前写清楚')
    .replace(/分层/g, '分组')
    .replace(/口径/g, '计算和判断方式')
}

export function decisionPanelHtml(
  state: any,
  changeRequests: any[] = [],
  actions: string[] | null = null,
): string {
  if (state?.stage !== 'HUMAN_ESCALATION') return ''
  const roles: Record<string, string> = {
    proposer: '方案提出视角',
    critic: '审慎评估视角',
    domain_expert: '领域专家视角',
    user_advocate: '用户视角',
    chair: '主持协调',
  }
  const positions: Record<string, string> = {
    accept: '接受本版',
    accept_with_change: '修改后接受',
    block: '反对／阻断',
    needs_information: '缺少必要信息',
  }
  const text = (value: unknown) => `<p class="decision-text">${esc(value)}</p>`
  const speech = (turn: any) =>
    `<article class="decision-opinion"><header><b>${esc(roles[turn.speaker] || turn.speaker)}</b>` +
    `<span>${esc(positions[turn.position] || '尚未明确接受')} · 第 ${esc(turn.round)} 轮</span></header>` +
    text(turn.claim) +
    (turn.proposed_change
      ? `<details><summary>具体修改建议</summary>${text(turn.proposed_change)}</details>`
      : '') +
    `<details><summary>理由与原始记录 ${esc(turn.utterance_id)}</summary>${text(turn.rationale)}` +
    (turn.refs?.length ? text('引用：' + turn.refs.join('、')) : '') +
    '</details></article>'
  const topics: Record<string, [string, string]> = {
    goals: ['第一版产品，最先要做到什么？', '请确定最重要的目标，以及怎样判断它做得好不好。'],
    user_needs: ['第一版主要帮助谁，解决什么问题？', '请确定优先服务的人群和他们最需要完成的事情。'],
    scope: ['第一版做哪些功能，哪些以后再做？', '请确定这次必须完成的内容，以及可以暂缓的内容。'],
    feasibility: ['现有条件，能把这件事做出来吗？', '请确认哪些做法可行，哪些还缺少人员、数据或外部支持。'],
    constraints: ['有哪些必须遵守的条件？', '请明确不能突破的限制，例如数据使用、设备条件和时间要求。'],
    cost: ['准备投入多少时间、人力和费用？', '请确定可接受的投入，以及超出预算时优先保留哪些内容。'],
    risks: ['遇到哪些问题必须先处理？', '请确定需要先防范的风险，以及谁来处理、怎样应对。'],
    acceptance: ['做到什么程度，才算完成？', '请明确检查方法和通过标准，避免开发完成后各方理解不同。'],
  }
  const review = state.escalation === 'review'
  if (review && changeRequests.length) {
    return (
      '<div class="decision-heading"><h2>需要裁决的变更</h2>' +
      '<p>选择评审问题并写明新决定。提交后会保存决定、整改对应章节并复核。</p></div>' +
      changeRequests
        .map(
          (request: any) =>
            `<article class="decision-question"><div><h3>${esc(request.issue_id)} · ${esc((request.affected_sections || []).join('、'))}</h3>` +
            `<b>原决定或用户原文</b>${Object.entries(request.originals || {})
              .map(([id, original]) => text(id + ' · ' + original))
              .join('')}` +
            `<b>变更建议</b>${text(request.suggested_fix)}<b>变更原因</b>${text(request.reason)}` +
            `<b>预期影响</b>${text(request.impact)}</div></article>`,
        )
        .join('')
    )
  }
  const mayDefer = !actions || actions.includes('defer')
  const agenda = state.meeting?.agenda?.[state.agenda_index]
  if (!review && !agenda) {
    return text('当前讨论信息缺失，暂时无法说明需要你决定什么。请先核对记录，暂勿提交决定。')
  }
  const turns = (state.meeting?.transcript || []).filter(
    (turn: any) => turn.agenda_item === agenda?.agenda_id,
  )
  const latest = new Map<string, any>()
  turns.forEach((turn: any) => {
    if (!['chair', 'facilitator'].includes(turn.speaker)) {
      latest.set(turn.speaker, turn)
    }
  })
  const opinions = [...latest.values()]
  const currentRound = Number(
    agenda?.rounds ||
      Math.max(0, ...turns.map((turn: any) => Number(turn.round) || 0)),
  )
  const currentOpinions = opinions.filter(
    (turn) => Number(turn.round) === currentRound,
  )
  const awaiting = opinions.filter((turn) => Number(turn.round) < currentRound)
  const accepted = currentOpinions.filter((turn) => turn.position === 'accept')
  const concerns = review
    ? (state.scorecards?.at(-1)?.remediation || []).map((row: any, index: number) => ({
        claim: row.action,
        utterance_id: row.review_id || String(index),
        speaker: '评审意见',
      }))
    : currentOpinions.filter(
        (turn) =>
          ['block', 'accept_with_change', 'needs_information'].includes(
            turn.position,
          ) || (!turn.position && turn.stance === 'object'),
      )
  const explained = concerns.map((turn: any) => {
    const previous = [...turns]
      .reverse()
      .find(
        (entry: any) =>
          entry.speaker === turn.speaker && entry.round < turn.round,
      )
    const unchanged =
      previous &&
      previous.claim === turn.claim &&
      previous.proposed_change === turn.proposed_change &&
      previous.position === turn.position
    return {
      title: '需要明确的具体要求',
      question: decisionReadable(turn.claim),
      suggestion: decisionReadable(turn.proposed_change),
      sources: [turn],
      previous,
      change: previous
        ? unchanged
          ? '与上一轮意见相同'
          : '相比上一轮，意见有更新'
        : '本轮提出的意见',
    }
  })
  const topic = review
    ? ['这份建设方案，还有哪些地方需要改？', '请给出修改方向，系统会据此修改方案并重新评审。']
    : topics[agenda.topic] || [
        '当前讨论还没有定下来，需要你作决定',
        '请结合下面的意见明确最终要求；信息不足时可以先延期。',
      ]
  const reason = agenda?.stop_reason || agenda?.termination_reason || ''
  const pause = review
    ? state.scorecards?.at(-1)?.summary || '请确认下一步修改方向。'
    : /Token|时间|消息|轮数|上限|预算/i.test(reason)
      ? '自动讨论已用完本议题的时间、轮次或处理额度，系统暂停等你处理。这不代表方案已经通过。'
      : '各方还没有形成可以直接采用的结论，系统暂停等你处理。'
  const gaps =
    !review && state.round_open_questions?.length
      ? `<h3>待确认事项</h3>${state.round_open_questions
          .map((question: any) => text(question.summary))
          .join('')}`
      : ''
  const proposal = [...turns].reverse().find((turn: any) => turn.speaker === 'proposer')
  const synthesis = [...turns].reverse().find((turn: any) => turn.phase === 'synthesize')
  return (
    `<div class="decision-heading"><span class="studio-label">${review ? '需要修改方案' : '第 ' + esc(currentRound) + ' 轮 · 需要你处理'}</span>` +
    `<h2>${esc(topic[0])}</h2>${text(topic[1])}</div>` +
    `<div class="decision-pause"><b>为什么停在这里？</b>${text(pause)}</div>` +
    '<h3>现在需要确认的事情</h3>' +
    gaps +
    '<p class="muted">下面保留本轮发言中的具体要求，只解释部分术语。不同轮次分别展示；尚未收到的新意见不会当作已解决。</p>' +
    (explained.length
      ? '<div class="decision-questions">' +
        explained
          .map(
            (item: any, index: number) =>
              `<article class="decision-question"><span class="decision-question-number">${index + 1}</span><div>` +
              `<h4>${esc(roles[item.sources[0].speaker] || item.sources[0].speaker)}希望明确的事情</h4>` +
              `<small>${esc(item.change)}</small>${text(item.question)}` +
              (item.suggestion
                ? `<details><summary>希望具体怎样修改（易读说明）</summary>${text(item.suggestion)}</details>`
                : '') +
              (item.previous
                ? `<details><summary>与上一轮对照</summary>${text(decisionReadable(item.previous.claim))}</details>`
                : '') +
              `<details><summary>这件事是从哪里提出的？</summary>${item.sources
                .map(
                  (turn: any) =>
                    `<b>${esc(roles[turn.speaker] || turn.speaker)}</b>${text(turn.claim)}${turn.proposed_change ? text(turn.proposed_change) : ''}`,
                )
                .join('')}</details></div></article>`,
          )
          .join('') +
        '</div>'
      : text('目前没有可直接整理的修改意见，但这不代表已经形成共识。请查看原讨论；如果仍不知道需要决定什么，可以先延期，不必猜着填写。')) +
    (!review && accepted.length
      ? '<div class="decision-accepted"><b>本轮已表示接受</b>' +
        accepted
          .map(
            (turn) =>
              text(
                (roles[turn.speaker] || turn.speaker) +
                  '：' +
                  decisionReadable(turn.claim),
              ),
          )
          .join('') +
        '<small>这是该参与者的态度，不代表整个议题已经通过。</small></div>'
      : '') +
    (!review && awaiting.length
      ? '<div class="decision-pause"><b>本轮尚未收到以下参与者的新意见</b>' +
        text(
          awaiting
            .map((turn: any) => roles[turn.speaker] || turn.speaker)
            .join('、'),
        ) +
        '<p>上一轮的态度保留在完整依据中，不能据此判断本轮是否已经同意。</p></div>'
      : '') +
    '<div class="decision-instruction"><h3>接下来，你可以这样做</h3>' +
    (review
      ? '<p>在右侧写明哪些地方要修改、希望改成什么样，再提交修改方向。</p>'
      : '<p>在右侧填写本议题的最终要求。提交后系统会记录你的决定并继续。</p>' +
        (mayDefer ? '<p>可以选择“信息不足，先延期”，并写明待确认的内容。</p>' : '')) +
    '</div>' +
    '<details class="decision-history"><summary>查看完整讨论依据（含技术细节）</summary>' +
    (review
      ? text(state.scorecards?.at(-1)?.summary || '尚无评审摘要。') +
        concerns.map((turn: any) => text(turn.claim)).join('')
      : '<h3>原始讨论问题</h3>' +
        text(agenda?.question || agenda?.title) +
        '<h3>原始暂停原因</h3>' +
        text(reason) +
        '<h3>最近提出的方案</h3>' +
        (proposal ? text(proposal.claim) : text('尚未保存候选方案。')) +
        '<h3>主持人的最近归纳（尚非确认结论）</h3>' +
        (synthesis
          ? text(synthesis.claim) +
            (synthesis.proposed_change ? text(synthesis.proposed_change) : '')
          : text('尚未保存主持归纳。')) +
        opinions.map((turn) => speech(turn)).join('')) +
    '<h3>历史复核反馈（可能早于最新发言）</h3>' +
    ((state.round_notes || []).map((note: any) => text(note)).join('') ||
      text('尚无复核反馈。')) +
    (state.round_constraints || []).map((note: any) => text(note)).join('') +
    (state.round_open_questions || [])
      .map((question: any) => text(question.summary))
      .join('') +
    '</details>'
  )
}
