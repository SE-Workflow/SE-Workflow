import { Alert, Box, Button, Chip, Stack, Typography } from '@mui/material'
import type { AnalysisProfile, JsonRecord, RequirementStage, RequirementsSnapshot } from '../../api/requirements'
import {
  DATA_NEED_NECESSITY_LABELS,
  IDEA_FIELDS,
  PROFILE_NAMES,
  STAGE_NAMES,
  STATUS_LABELS,
  dataNeedStatusLabel,
  pendingDataNeeds,
  type DataNeedRecord,
} from './helpers'

const guidance: Record<string, string> = {
  idea: '请核对我们对项目的理解，先补充你能确定的内容。',
  discussion: '请查看各方的意见，说明你对当前分歧的决定。',
  proposal: '请核对首版范围、实现方案和风险，确认后进入多方评审。',
  review: '请核对评审结论和整改意见，决定是否进入需求规格阶段。',
  requirements: '请核对每项需求和验收条件，批准后将冻结此版需求。',
  design: '请核对模块职责和实现细节，批准后可开始任务分解。',
}

export function GuidedStages({ stages = [] }: { stages?: RequirementStage[] }) {
  return (
    <Box component="ol" aria-label="项目进度" sx={{
      listStyle: 'none', display: 'grid', p: 0, mt: 0, mb: 2.5, gap: 1,
      gridTemplateColumns: { xs: 'repeat(2, 1fr)', sm: 'repeat(3, 1fr)', md: 'repeat(6, 1fr)' },
    }}>
      {Object.entries(STAGE_NAMES).map(([kind, name], index) => {
        const stage = stages.find((row) => row.kind === kind)
        const active = stage?.active ?? (!stages.length && index === 0)
        const color = active ? 'primary.main' : stage?.status === 'completed' ? 'success.main' : 'text.secondary'
        return (
          <Box component="li" key={kind} aria-current={active ? 'step' : undefined} sx={{
            borderTop: 3, borderColor: color === 'text.secondary' ? 'divider' : color,
            pt: 1, px: 0.5, color,
          }}>
            <Typography variant="body2" sx={{ fontWeight: 650 }}>0{index + 1}　{name}</Typography>
            {stage && <Typography variant="caption">
              {stage.status === 'waiting_for_human' ? '等你确认' : STATUS_LABELS[stage.status] || stage.status}
            </Typography>}
          </Box>
        )
      })}
    </Box>
  )
}

function SummaryList({ title, items = [] }: { title: string; items?: string[] }) {
  const rows = [...new Set(items.filter(Boolean))]
  if (!rows.length) return null
  return (
    <Box sx={{ mt: 1.5 }}>
      <Typography component="h4" variant="subtitle2" sx={{ fontWeight: 650 }}>{title}</Typography>
      <Box component="ul" sx={{ my: 0.5, pl: 2.5, typography: 'body2', lineHeight: 1.8 }}>
        {rows.map((text) => <li key={text}>{text}</li>)}
      </Box>
    </Box>
  )
}

function recommended(proposal?: JsonRecord) {
  return proposal?.options?.find((row: JsonRecord) => row.option_id === proposal.recommended_option_id)
}

export function GuidedOverview({ data, title, onEvents }: {
  data: RequirementsSnapshot
  title: string
  onEvents: () => void
}) {
  const { state, metrics, gate } = data
  const brief = state.brief
  const selection = metrics.analysis_profile || state.profile_history?.at(-1)
  const budget = metrics.loop_budget
  const option = recommended(state.proposals?.at(-1))
  const facts = ['goals', 'target_users', 'scope', 'constraints', 'success_criteria']
    .filter((key) => brief?.fields?.[key]?.length)
  const unresolved = (state.issue_ledger || []).filter((row: JsonRecord) => row.status !== 'closed')
  const dataNeeds = (state.data_needs || []) as DataNeedRecord[]
  const dataInputIds = new Set(
    (state.data_assets || []).map((asset: JsonRecord) => String(asset.input_id)),
  )
  const active = data.stages.find((stage) => stage.active)
  const parts = (state.inputs || []).reduce((total: number, ref: JsonRecord) =>
    total + (ref.source === 'document' && !dataInputIds.has(String(ref.input_id)) ? ref.count : 0), 0)
  const instruction = data.demo ? '只读回放，可在高级视图查看各阶段记录。'
    : data.busy ? '分析正在进行，结果会自动更新。'
    : state.stage === 'COMPLETED' ? '需求与设计均已确认，可以查看或下载规格。'
    : state.stage === 'CANCELLED' ? '流程已取消，已保存的内容仍可查看。'
    : state.stage === 'FAILED' ? '分析已暂停，请查看下方原因。'
    : gate ? guidance[gate.kind] : null
  return (
    <Box sx={{ overflowWrap: 'anywhere' }}>
      <GuidedStages stages={data.stages} />
      <Stack direction="row" spacing={1.5} useFlexGap sx={{ flexWrap: 'wrap', alignItems: 'center' }}>
        <Typography variant="h5" component="h2" sx={{ fontWeight: 650 }}>{title}</Typography>
        {selection && <Chip color="primary" size="small" variant="outlined"
          label={PROFILE_NAMES[selection.selected as AnalysisProfile] + '分析'} />}
        <Typography variant="body2" color="text.secondary">
          {state.mode === 'mock' ? '离线模拟' : '真实模型'}
        </Typography>
      </Stack>
      {selection && <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
        {selection.requested ? '手动指定 · 系统建议' + PROFILE_NAMES[selection.recommended as AnalysisProfile] : '自动选择'}
        {' · '}{selection.reasons.join('，')}
      </Typography>}
      {instruction && <Alert id="a-focus" severity="info" sx={{ mt: 2 }}>
        {active && !data.demo && <strong>{STAGE_NAMES[active.kind]}　</strong>}{instruction}
        {active?.kind === 'idea' && parts > 0 && (
          <span> 已核对文档 {state.document_cursor || 0} / {parts} 段。</span>
        )}
      </Alert>}
      {state.inputs?.length > 0 && <Box component="details" sx={{ mt: 2 }}>
        <summary>导入资料与原文引用（{state.inputs.length}）</summary>
        {state.inputs.map((ref: JsonRecord) => (
          <Box key={ref.input_id} sx={{ mt: 1 }}>
            <strong>{ref.name}</strong>
            <Typography variant="body2" color="text.secondary">
              {ref.source === 'data' ? '生成的初始数据' : dataInputIds.has(String(ref.input_id)) ? '已识别的初始数据' : '需求资料'}
              {' · '}{ref.size} 字节 · {new Date(ref.parsed_at).toLocaleString()} · SHA-256 {ref.sha256}
            </Typography>
            {(state.document_citations || []).filter((row: JsonRecord) => row.document_id === ref.input_id)
              .map((row: JsonRecord, index: number) => (
                <Typography key={index} variant="body2">
                  {row.location} · {IDEA_FIELDS[row.field]} · {row.fact.quote}
                </Typography>
              ))}
          </Box>
        ))}
      </Box>}
      {state.inputs?.some((ref: JsonRecord) => ref.source === 'document' && !dataInputIds.has(String(ref.input_id)))
        && state.brief &&
        !state.document_citations?.length && (
          <Alert severity="warning" sx={{ mt: 1 }}>
            文档中没有提取到可核对的事实，请补充目标、用户、范围和验收条件。
            {state.mode === 'mock' && '离线模式支持按“目标、用户、范围、验收”等标签分行填写。'}
          </Alert>
        )}
      {state.project_impact && <>
        <SummaryList title="已有项目基线" items={state.project_impact.baseline} />
        <SummaryList title="影响分析与增量设计" items={state.project_impact.impact} />
        <Typography variant="body2" color="text.secondary">{state.project_impact.reason}</Typography>
      </>}
      {facts.length > 0 && <>
        <Typography component="h3" variant="subtitle1" sx={{ mt: 2, fontWeight: 650 }}>理解摘要</Typography>
        <Box component="dl" sx={{ display: 'grid', gridTemplateColumns: 'auto minmax(0, 1fr)', gap: 1, my: 1, typography: 'body2' }}>
          {facts.flatMap((key) => [
            <Box key={key} component="dt" sx={{ color: 'text.secondary' }}>{IDEA_FIELDS[key]}</Box>,
            <Box key={key + '-value'} component="dd" sx={{ m: 0 }}>{brief.fields[key].map((fact: JsonRecord) => fact.value).join('、')}</Box>,
          ])}
        </Box>
      </>}
      <SummaryList title="暂用假设" items={[
        ...(brief?.assumptions || []),
        ...(state.meeting?.consensus || []).filter((row: JsonRecord) => row.status === 'confirmed')
          .flatMap((row: JsonRecord) => row.assumptions || []),
      ]} />
      <SummaryList title="初始数据" items={dataNeeds.map((need: DataNeedRecord) =>
        `${need.name} · ${DATA_NEED_NECESSITY_LABELS[need.necessity || 'uncertain'] || need.necessity}`
        + ` · ${dataNeedStatusLabel(need)}`)} />
      <SummaryList title="尚待确认" items={[
        ...(brief?.pending_items || []).map((row: JsonRecord) => row.summary),
        ...pendingDataNeeds(dataNeeds).map((need: DataNeedRecord) => `运行数据：${need.name}`),
        ...(state.meeting?.open_issues || []).map((row: JsonRecord) => row.summary),
        ...unresolved.map((row: JsonRecord) => (row.status === 'blocked' ? '需先处理 · ' : '') + row.description),
      ]} />
      <SummaryList title="需要关注的风险" items={[
        ...(selection?.risks || []),
        ...(option?.risks || []).map((risk: JsonRecord) => risk.description + ' · ' + risk.mitigation),
      ]} />
      {budget?.stop_reason && <Alert severity="warning" sx={{ mt: 1.5 }}>{budget.stop_reason}</Alert>}
      <Stack direction="row" sx={{ mt: 1.5, justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap' }}>
        <Typography variant="body2" color="text.secondary">
          {budget && `待处理问题 ${budget.open_count} 项 · 自动修订剩余 ${budget.total_remaining} / ${budget.total_limit} 次`}
        </Typography>
        <Button size="small" onClick={onEvents}>事件与用量</Button>
      </Stack>
    </Box>
  )
}

export function GuidedSummary({ kind, article }: { kind: string; article: JsonRecord }) {
  if (kind === 'proposal') {
    const option = recommended(article)
    return option && <>
      <Typography>{option.architecture}</Typography>
      <SummaryList title="首版范围" items={option.scope_in} />
      <SummaryList title="核心功能" items={option.core_functions} />
      <SummaryList title="暂不包含" items={option.scope_out} />
      <SummaryList title="验收条件" items={option.acceptance} />
    </>
  }
  if (kind === 'review') return <>
    <Typography>{article.verdict === 'conditional_approval' ? '有条件通过' : article.passed ? '评审通过' : '评审未通过'}</Typography>
    <Typography variant="body2">{article.summary}</Typography>
    <SummaryList title="评审意见" items={(article.issues || []).map((row: JsonRecord) =>
      [row.description, row.suggested_fix].filter(Boolean).join(' · '))} />
  </>
  if (kind === 'requirements') return (article.requirements || []).map(({ details, requirement_id }: JsonRecord) => (
    <Box key={requirement_id} sx={{ mb: 2 }}>
      <Typography component="h4" variant="subtitle1" sx={{ fontWeight: 650 }}>{details.name}</Typography>
      <Typography variant="body2">{details.description}</Typography>
      <SummaryList title="验收条件" items={details.acceptance} />
    </Box>
  ))
  if (kind === 'design') return <>
    <Typography>{article.architecture}</Typography>
    {(article.modules || []).map((row: JsonRecord) =>
      <SummaryList key={row.design_id} title={row.name} items={row.responsibilities} />)}
  </>
  return null
}
