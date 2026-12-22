import type { ChangeEvent, FormEvent } from 'react'
import { useEffect, useRef, useState } from 'react'
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  Checkbox,
  Chip,
  FormControlLabel,
  MenuItem,
  Radio,
  RadioGroup,
  Stack,
  TextField,
  Typography,
} from '@mui/material'
import {
  createM5Workflow,
  isM5WorkflowId,
  looksLikeOpenSpec,
  runM5Action,
} from '../api/m5Workflow'
import {
  generatePlannerPlan,
  getPlannerContext,
  type ApprovedDesignOption,
  type PlannerForm,
  type PlannerOption,
  type RecentPlan,
} from '../api/planner'

const FALLBACK_FORM: PlannerForm = {
  spec_text: '',
  project_name: '',
  source_name: 'spec.md',
  input_mode: 'auto',
  granularity: 'medium',
  acceptance_contract: '',
  verification_plan: '',
  scope_map: '',
}

const FALLBACK_GRANULARITIES: PlannerOption[] = [
  { value: 'coarse', label: '粗粒度（模块级任务）' },
  { value: 'medium', label: '中粒度（默认）' },
  { value: 'fine', label: '细粒度（子任务更多）' },
]

const FALLBACK_INPUT_MODES: PlannerOption[] = [
  { value: 'auto', label: '自动识别 Markdown / 交接 JSON' },
  { value: 'markdown', label: '按设计规格 Markdown 处理' },
  { value: 'handoff', label: '按模块 1 交接 JSON 处理' },
]

const STATUS_LABELS: Record<string, string> = {
  ready: '门禁通过',
  blocked: '已阻塞',
  running: '执行中',
  waiting_confirmation: '待确认任务图',
  awaiting_approval: '待发布审批',
  published: '已发布',
  test_approved: '仅测试审批',
  cancelled: '已取消',
}

const MAX_CHARS_FALLBACK = 2_000_000
const FILE_HINT = '文件只会填入输入框，不会直接提交。'
const CODE_SX = {
  px: 0.5,
  py: 0.25,
  borderRadius: 0.75,
  bgcolor: 'action.hover',
  fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
  fontSize: '0.9em',
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : '未知错误'
}

function PlanCard({ plan }: { plan: RecentPlan }) {
  const isV2 = plan.kind === 'm5_v2' || isM5WorkflowId(plan.plan_id)
  const href = isV2
    ? `/result/${plan.plan_id}`
    : `/result/${plan.plan_id}#decompose`
  const statusLabel = plan.status
    ? STATUS_LABELS[plan.status] ?? plan.status
    : ''

  return (
    <Box
      component="a"
      href={href}
      sx={{
        display: 'block',
        height: '100%',
        color: 'inherit',
        textDecoration: 'none',
        borderRadius: 4,
        '&:hover .plan-card': {
          boxShadow: '0 16px 36px rgba(15, 23, 42, .14)',
          transform: 'translateY(-2px)',
        },
      }}
    >
      <Card
        className="plan-card"
        sx={{
          height: '100%',
          transition: 'box-shadow .18s ease, transform .18s ease',
        }}
      >
        <CardContent>
          <Stack
            direction="row"
            spacing={1}
            sx={{ alignItems: 'center', justifyContent: 'space-between', mb: 0.5 }}
          >
            <Typography variant="h6" component="h3" sx={{ fontWeight: 650 }}>
              {plan.title}
            </Typography>
            {isV2 && (
              <Chip
                label={statusLabel ? `M5 V2 · ${statusLabel}` : 'M5 V2'}
                size="small"
                color={
                  plan.status === 'published'
                    ? 'success'
                    : plan.status === 'awaiting_approval'
                      ? 'primary'
                      : plan.status === 'blocked'
                        ? 'warning'
                        : 'default'
                }
                variant="outlined"
              />
            )}
          </Stack>
          <Typography variant="body2" color="text.secondary" sx={{ mt: 0.75 }}>
            计划号 {plan.plan_id.slice(0, 8)}
            {plan.demo ? ' · 演示计划' : isV2 ? ' · 正式任务图工作流' : ''}
          </Typography>
          <Typography
            variant="body2"
            sx={{ mt: 1.5, color: 'primary.main', fontWeight: 650 }}
          >
            打开任务工作台 →
          </Typography>
        </CardContent>
      </Card>
    </Box>
  )
}

export function PlannerPage() {
  const [form, setForm] = useState<PlannerForm>(FALLBACK_FORM)
  const [granularities, setGranularities] = useState(FALLBACK_GRANULARITIES)
  const [inputModes, setInputModes] = useState(FALLBACK_INPUT_MODES)
  const [maxChars, setMaxChars] = useState(MAX_CHARS_FALLBACK)
  const [plans, setPlans] = useState<RecentPlan[]>([])
  const [approvedDesigns, setApprovedDesigns] = useState<ApprovedDesignOption[]>([])
  const [m5Model, setM5Model] = useState<string>('')
  const [plansLoading, setPlansLoading] = useState(true)
  const [contextError, setContextError] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [progressText, setProgressText] = useState(
    '正在解析输入并生成任务计划，请稍候…',
  )
  const [fileHint, setFileHint] = useState(FILE_HINT)

  // M5 V2 正式工作流专用状态
  const [upstreamValue, setUpstreamValue] = useState('')
  const [dirFiles, setDirFiles] = useState<Record<string, string>>({})
  const [activeDirFile, setActiveDirFile] = useState('')
  const [granularityMode, setGranularityMode] = useState<'advisory' | 'auto' | 'strict'>('advisory')
  const [autoRevise, setAutoRevise] = useState(false)
  const [skillSharing, setSkillSharing] = useState(false)
  const [startDate, setStartDate] = useState('')
  const [resourcesJson, setResourcesJson] = useState('')
  const [calendarJson, setCalendarJson] = useState('')

  const formTouched = useRef(false)
  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const dirInputRef = useRef<HTMLInputElement | null>(null)
  const specTextRef = useRef<HTMLTextAreaElement | null>(null)

  useEffect(() => {
    const previousTitle = document.title
    document.title = '任务与编排 · 从设计规格到任务工作台'
    return () => {
      document.title = previousTitle
    }
  }, [])

  useEffect(() => {
    let cancelled = false
    getPlannerContext()
      .then((payload) => {
        if (cancelled) return
        if (!formTouched.current) setForm(payload.form)
        setGranularities(payload.granularities)
        setInputModes(payload.input_modes)
        setMaxChars(payload.max_chars)
        setPlans(payload.plans)
        setApprovedDesigns(payload.approved_designs ?? [])
        setM5Model(payload.m5_model ?? '')
        setContextError(null)
      })
      .catch((reason: unknown) => {
        if (!cancelled) setContextError(errorMessage(reason))
      })
      .finally(() => {
        if (!cancelled) setPlansLoading(false)
      })

    return () => {
      cancelled = true
    }
  }, [])

  const updateField = (key: keyof PlannerForm, value: string) => {
    formTouched.current = true
    setForm((previous) => ({ ...previous, [key]: value }))
    if (key === 'spec_text' && activeDirFile) {
      setDirFiles((prev) => ({ ...prev, [activeDirFile]: value }))
    }
  }

  const handleFileChange = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0]
    if (!file) return
    try {
      const buffer = await file.arrayBuffer()
      let text: string
      try {
        text = new TextDecoder('utf-8', { fatal: true }).decode(buffer)
      } catch {
        text = new TextDecoder('gb18030').decode(buffer)
      }
      formTouched.current = true
      setDirFiles({})
      setActiveDirFile('')
      setForm((previous) => ({
        ...previous,
        spec_text: text,
        source_name:
          !previous.source_name.trim() || previous.source_name === 'spec.md'
            ? file.name
            : previous.source_name,
      }))
      setFileHint(`已载入 ${file.name}（${text.length} 字符）`)
      setError(null)
      event.target.value = ''
    } catch {
      setError(`无法读取 ${file.name}。请确认它是 UTF-8 或 GB18030 文本。`)
    }
  }

  const handleDirectoryChange = async (event: ChangeEvent<HTMLInputElement>) => {
    const fileList = Array.from(event.target.files ?? [])
    event.target.value = ''
    if (!fileList.length) return
    try {
      const filtered = fileList.filter((f) => {
        const rel = (f.webkitRelativePath || f.name).split('/').slice(1).join('/')
        return (
          !rel.includes('/archive/') &&
          /\.(md|ya?ml)$/i.test(f.name) &&
          /^(?:changes\/[^/]+\/|specs\/|schemas\/|config\.yaml$|(?:proposal|design|tasks|orchestration)\.md$|\.openspec\.yaml$)/.test(
            rel,
          )
        )
      })
      if (
        filtered.length > 200 ||
        filtered.reduce((sum, f) => sum + f.size, 0) > 8_000_000
      ) {
        throw new Error('目录过大，请选择单个 change 及所需基线。')
      }
      if (!filtered.length) {
        throw new Error('所选目录中没有找到 OpenSpec 文件（proposal.md / design.md / specs/...）。')
      }
      const loaded: Record<string, string> = {}
      for (const f of filtered) {
        loaded[f.webkitRelativePath || f.name] = await f.text()
      }
      const keys = Object.keys(loaded).sort()
      const firstKey = keys[0] ?? ''
      formTouched.current = true
      setDirFiles(loaded)
      setActiveDirFile(firstKey)
      setForm((prev) => ({ ...prev, spec_text: loaded[firstKey] ?? '' }))
      setFileHint(`已载入 OpenSpec 目录（${keys.length} 个文件，可切换查看和修改）`)
      setError(null)
    } catch (reason) {
      setError(errorMessage(reason))
    }
  }

  const handleDirFileSwitch = (nextKey: string) => {
    setActiveDirFile(nextKey)
    setForm((prev) => ({ ...prev, spec_text: dirFiles[nextKey] ?? '' }))
  }

  const handleClear = () => {
    formTouched.current = true
    setDirFiles({})
    setActiveDirFile('')
    setUpstreamValue('')
    setForm((previous) => ({ ...previous, spec_text: '' }))
    setFileHint(FILE_HINT)
    if (fileInputRef.current) fileInputRef.current.value = ''
    specTextRef.current?.focus()
  }

  const buildM5Payload = (): Record<string, unknown> => {
    const input: Record<string, unknown> = {
      project_name: form.project_name.trim(),
      granularity: form.granularity,
      granularity_mode: granularityMode,
      auto_revise: autoRevise,
      enable_skill_sharing: skillSharing,
    }
    if (upstreamValue) {
      const [runId, version] = upstreamValue.split(':')
      const found = approvedDesigns.find((d) => d.value === upstreamValue)
      input.run_id = runId
      input.version = version
      if (found?.design != null) input.design_version = String(found.design)
    } else if (Object.keys(dirFiles).length > 0) {
      const snapshot = { ...dirFiles }
      if (activeDirFile) snapshot[activeDirFile] = form.spec_text
      input.files = snapshot
    } else {
      input.source_name = form.source_name.trim() || 'design.md'
      input.spec_text = form.spec_text
    }

    const jsonFields: Array<[string, string, string]> = [
      ['acceptance_contract', form.acceptance_contract, '人工验收契约'],
      ['verification_plan', form.verification_plan, '人工验证计划'],
      ['scope_map', form.scope_map, '写域映射'],
      ['resources', resourcesJson, 'Agent 并发容量与效率'],
      ['calendar', calendarJson, '工作日与假期'],
    ]
    for (const [key, raw, label] of jsonFields) {
      if (raw.trim()) {
        try {
          input[key] = JSON.parse(raw)
        } catch {
          throw new Error(`${label} JSON 格式错误，请检查括号与引号。`)
        }
      }
    }
    if (startDate) {
      const prevCal =
        typeof input.calendar === 'object' && input.calendar !== null
          ? (input.calendar as Record<string, unknown>)
          : {}
      input.calendar = { ...prevCal, start_date: startDate }
    }
    return input
  }

  const runM5Submit = async (alsoGenerate: boolean) => {
    if (submitting) return
    setError(null)
    setSubmitting(true)
    setProgressText(
      alsoGenerate
        ? '正在通过 M5 V2 正式工作流验证规格并调用大模型生成任务图，请稍候…'
        : '正在通过 M5 V2 正式工作流验证 OpenSpec 与语义审查，请稍候…',
    )
    try {
      const payload = buildM5Payload()
      let row = await createM5Workflow(payload)
      if (alsoGenerate && row.status === 'ready') {
        setProgressText('规格验证通过，正在调用大模型生成任务图与独立审查，请稍候…')
        row = await runM5Action(row.id, {
          action: 'generate',
          sequence: row.sequence,
        })
      }
      window.location.assign(`/result/${row.id}`)
    } catch (reason) {
      setError(errorMessage(reason))
      setSubmitting(false)
    }
  }

  const shouldUseM5Formal = (): boolean => {
    if (upstreamValue) return true
    if (Object.keys(dirFiles).length > 0) return true
    if (looksLikeOpenSpec(form.spec_text)) return true
    return false
  }

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (submitting) return

    if (shouldUseM5Formal()) {
      await runM5Submit(true)
      return
    }

    setError(null)
    setSubmitting(true)
    setProgressText('正在解析输入并生成任务计划，请稍候…')
    const payload = new FormData()
    for (const [key, value] of Object.entries(form)) {
      payload.append(key, value)
    }
    try {
      const result = await generatePlannerPlan(payload)
      window.location.assign(result.redirect)
    } catch (reason) {
      setError(errorMessage(reason))
      setSubmitting(false)
    }
  }

  const dirFileKeys = Object.keys(dirFiles).sort()
  const detectedOpenSpec = looksLikeOpenSpec(form.spec_text)

  return (
    <Box>
      <Box
        sx={{
          display: 'flex',
          flexWrap: 'wrap',
          alignItems: 'flex-start',
          justifyContent: 'space-between',
          gap: 2,
          mb: 3,
        }}
      >
        <Box sx={{ maxWidth: 820 }}>
          <Typography
            variant="overline"
            sx={{
              color: 'primary.main',
              fontWeight: 700,
              letterSpacing: 1.8,
            }}
          >
            M5 · 任务分解 + 工作台
          </Typography>
          <Typography
            variant="h3"
            component="h1"
            sx={{
              mt: 0.5,
              fontSize: { xs: 32, md: 44 },
              fontWeight: 600,
              letterSpacing: '-1.2px',
            }}
          >
            任务分解与编排
          </Typography>
          <Typography
            sx={{
              mt: 1.5,
              color: 'text.secondary',
              fontSize: 15,
              lineHeight: 1.9,
            }}
          >
            支持 OpenSpec 目录、独立 design.md、模块 1 审批设计与交接 JSON；提交 OpenSpec 或使用 M5 V2 正式工作流将由大模型生成多层业务任务图、15 阶段全生命周期视图与独立审查报告。
          </Typography>
        </Box>
        <Button component="a" href="/requirements" variant="outlined">
          模块 1：需求与规格 →
        </Button>
      </Box>

      {error && (
        <Alert severity="error" sx={{ mb: 2 }}>
          {error}
        </Alert>
      )}
      {contextError && (
        <Alert severity="warning" sx={{ mb: 2 }}>
          页面配置读取失败，已使用默认输入配置：{contextError}
        </Alert>
      )}

      <Card>
        <CardContent sx={{ p: { xs: 2.5, md: 3.5 } }}>
          <Stack
            direction={{ xs: 'column', sm: 'row' }}
            spacing={1}
            sx={{
              alignItems: { xs: 'flex-start', sm: 'center' },
              justifyContent: 'space-between',
              mb: 2,
            }}
          >
            <Typography variant="h5" component="h2" sx={{ fontWeight: 650 }}>
              输入
            </Typography>
            <Typography variant="body2" color="text.secondary">
              {m5Model ? `任务图模型 · ${m5Model} · ` : ''}上限 {maxChars} 字符 · 支持 .md / .txt / .json / OpenSpec 目录
            </Typography>
          </Stack>

          <Box component="form" onSubmit={handleSubmit} noValidate>
            <Stack
              direction="row"
              spacing={1}
              sx={{ mb: 2, flexWrap: 'wrap', gap: 1 }}
            >
              <Chip
                label="OpenSpec 目录 / design.md（M5 V2 大模型）"
                size="small"
                color={detectedOpenSpec || dirFileKeys.length > 0 ? 'primary' : 'default'}
                variant={detectedOpenSpec || dirFileKeys.length > 0 ? 'filled' : 'outlined'}
              />
              <Chip label="模块 1 SDD（自动识别）" size="small" variant="outlined" />
              <Chip label="自定义设计规格 Markdown" size="small" variant="outlined" />
              <Chip label="模块 1 交接 JSON" size="small" variant="outlined" />
            </Stack>

            {approvedDesigns.length > 0 && (
              <TextField
                select
                label="需求与设计的审批版本（可选，走 M5 V2 正式工作流）"
                value={upstreamValue}
                onChange={(event) => setUpstreamValue(event.target.value)}
                fullWidth
                size="small"
                sx={{ mb: 2 }}
              >
                <MenuItem value="">导入本地规格</MenuItem>
                {approvedDesigns.map((item) => (
                  <MenuItem key={item.value} value={item.value}>
                    {item.name} · 需求 v{item.version}
                    {item.design != null ? ` / 设计 v${item.design}` : ''}（{item.count} 条需求）
                  </MenuItem>
                ))}
              </TextField>
            )}

            {dirFileKeys.length > 0 && (
              <TextField
                select
                label="已载入的 OpenSpec 文件（可切换编辑）"
                value={activeDirFile}
                onChange={(event) => handleDirFileSwitch(event.target.value)}
                fullWidth
                size="small"
                sx={{ mb: 1.5 }}
              >
                {dirFileKeys.map((fileKey) => (
                  <MenuItem key={fileKey} value={fileKey}>
                    {fileKey}
                  </MenuItem>
                ))}
              </TextField>
            )}

            <TextField
              id="planner-spec-text"
              label="设计规格或交接 JSON"
              value={form.spec_text}
              onChange={(event) => updateField('spec_text', event.target.value)}
              disabled={Boolean(upstreamValue)}
              placeholder={
                '# 软件设计规格 SDD-001\n\n## 模块划分\n\n### DES-001 ……\n\n**关联需求**\n\n- FR-001\n\n**验收**\n\n- ……'
              }
              multiline
              minRows={16}
              maxRows={28}
              fullWidth
              inputRef={specTextRef}
              slotProps={{ htmlInput: { maxLength: maxChars } }}
              sx={{
                '& textarea': {
                  fontFamily:
                    'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
                  lineHeight: 1.65,
                },
              }}
            />
            <Typography
              variant="body2"
              color="text.secondary"
              sx={{ mt: 1, lineHeight: 1.8 }}
            >
              粘贴 OpenSpec 设计文档（如 <Box component="code" sx={CODE_SX}>design4.md</Box>）或导入 OpenSpec 目录时，会自动走{' '}
              <Box component="strong">M5 V2 正式工作流</Box>（OpenSpec 严格验证 → 大模型任务图生成与审查 → 15 阶段全生命周期视图）。模块 1 的 SDD（
              <Box component="code" sx={CODE_SX}>### DES-###</Box> +{' '}
              <Box component="code" sx={CODE_SX}>**关联需求**</Box> +{' '}
              <Box component="code" sx={CODE_SX}>**验收**</Box>
              ）及交接 JSON（<Box component="code" sx={CODE_SX}>handoff</Box> +{' '}
              <Box component="code" sx={CODE_SX}>spec</Box>）同样支持。
            </Typography>

            <Stack
              direction={{ xs: 'column', sm: 'row' }}
              spacing={1.5}
              sx={{
                mt: 1.5,
                alignItems: { xs: 'flex-start', sm: 'center' },
                flexWrap: 'wrap',
              }}
            >
              <Button
                variant="outlined"
                size="small"
                onClick={() => dirInputRef.current?.click()}
              >
                导入 OpenSpec 目录
              </Button>
              <input
                ref={dirInputRef}
                type="file"
                multiple
                webkitdirectory=""
                hidden
                aria-label="导入 OpenSpec 目录"
                onChange={(event) => void handleDirectoryChange(event)}
              />
              <Button
                variant="outlined"
                size="small"
                onClick={() => fileInputRef.current?.click()}
              >
                载入文件
              </Button>
              <input
                ref={fileInputRef}
                type="file"
                accept=".md,.markdown,.txt,.json"
                hidden
                aria-label="载入文件"
                onChange={(event) => void handleFileChange(event)}
              />
              <Typography variant="body2" color="text.secondary">
                {fileHint}
              </Typography>
              <Typography
                variant="caption"
                color="text.secondary"
                sx={{ ml: { sm: 'auto' } }}
              >
                {form.spec_text.length} 字符
              </Typography>
              <Button variant="outlined" size="small" type="button" onClick={handleClear}>
                清空
              </Button>
            </Stack>

            <Box
              sx={{
                display: 'grid',
                gridTemplateColumns: {
                  xs: '1fr',
                  sm: 'repeat(2, minmax(0, 1fr))',
                  lg: 'repeat(4, minmax(0, 1fr))',
                },
                gap: 2,
                mt: 2.5,
              }}
            >
              <TextField
                label="项目名称（可选）"
                value={form.project_name}
                onChange={(event) => updateField('project_name', event.target.value)}
                placeholder="例如：URL Shortener"
                fullWidth
                size="small"
              />
              <TextField
                label="来源文件名"
                value={form.source_name}
                onChange={(event) => updateField('source_name', event.target.value)}
                fullWidth
                size="small"
              />
              <TextField
                select
                label="分解粒度"
                value={form.granularity}
                onChange={(event) => updateField('granularity', event.target.value)}
                fullWidth
                size="small"
              >
                {granularities.map((option) => (
                  <MenuItem key={option.value} value={option.value}>
                    {option.label}
                  </MenuItem>
                ))}
              </TextField>
              <TextField
                select
                label="输入识别"
                value={form.input_mode}
                onChange={(event) => updateField('input_mode', event.target.value)}
                fullWidth
                size="small"
              >
                {inputModes.map((option) => (
                  <MenuItem key={option.value} value={option.value}>
                    {option.label}
                  </MenuItem>
                ))}
              </TextField>
            </Box>

            <Box
              sx={{
                mt: 2,
                p: 2,
                borderRadius: 2,
                border: 1,
                borderColor: 'divider',
                bgcolor: 'action.hover',
              }}
            >
              <Typography variant="subtitle2" sx={{ fontWeight: 650, mb: 1 }}>
                M5 V2 正式工作流选项（大模型分解、粒度与排期）
              </Typography>
              <Stack
                direction={{ xs: 'column', md: 'row' }}
                spacing={2}
                sx={{ alignItems: { md: 'center' }, flexWrap: 'wrap' }}
              >
                <RadioGroup
                  row
                  value={granularityMode}
                  onChange={(event) =>
                    setGranularityMode(
                      event.target.value as 'advisory' | 'auto' | 'strict',
                    )
                  }
                >
                  <FormControlLabel
                    value="advisory"
                    control={<Radio size="small" />}
                    label="仅提示超限（advisory）"
                  />
                  <FormControlLabel
                    value="auto"
                    control={<Radio size="small" />}
                    label="自动拆分超限（auto）"
                  />
                  <FormControlLabel
                    value="strict"
                    control={<Radio size="small" />}
                    label="严格门禁（strict）"
                  />
                </RadioGroup>
                <FormControlLabel
                  control={
                    <Checkbox
                      size="small"
                      checked={autoRevise}
                      onChange={(e) => setAutoRevise(e.target.checked)}
                    />
                  }
                  label="根据诊断与审查证据自动修订一次"
                />
                <FormControlLabel
                  control={
                    <Checkbox
                      size="small"
                      checked={skillSharing}
                      onChange={(e) => setSkillSharing(e.target.checked)}
                    />
                  }
                  label="启用技能分担排期"
                />
                <TextField
                  type="date"
                  label="排期起点"
                  size="small"
                  value={startDate}
                  onChange={(e) => setStartDate(e.target.value)}
                  slotProps={{ inputLabel: { shrink: true } }}
                  sx={{ minWidth: 165 }}
                />
              </Stack>
            </Box>

            <Box
              component="details"
              sx={{
                mt: 2.5,
                p: 2,
                borderRadius: 2,
                border: 1,
                borderColor: 'divider',
                bgcolor: 'background.paper',
              }}
            >
              <Box
                component="summary"
                sx={{ cursor: 'pointer', fontWeight: 600, lineHeight: 1.6 }}
              >
                可选：日历、资源容量、人工验收契约 / 验证计划 / 写域映射（JSON）
              </Box>
              <Typography
                variant="body2"
                color="text.secondary"
                sx={{ mt: 1.5, lineHeight: 1.8 }}
              >
                验收契约是需求级完成条件的唯一人工来源：按需求 ID 写验收语句、命令或探针。规格没有显式验收时可在此补齐；不填则不生成验收，也不会从 Test Plan / Summary 推测。
              </Typography>
              <TextField
                label="人工验收契约"
                value={form.acceptance_contract}
                onChange={(event) =>
                  updateField('acceptance_contract', event.target.value)
                }
                placeholder='{"requirements": {"FR-001": [{"text": "登录成功返回 200 与会话 Cookie", "method": "Test", "commands": ["pytest tests/test_auth.py"], "probes": ["harness/login.ok"]}]}}'
                multiline
                minRows={6}
                fullWidth
                sx={{
                  mt: 1.5,
                  '& textarea': {
                    fontFamily:
                      'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
                  },
                }}
              />
              <Typography
                variant="body2"
                color="text.secondary"
                sx={{ mt: 1, lineHeight: 1.8 }}
              >
                规格本身没有可执行验证命令时，可在这里补充需求级验证契约；不会自动补造命令，也不会把验证语句当成需求验收。
              </Typography>
              <Box
                sx={{
                  display: 'grid',
                  gridTemplateColumns: { xs: '1fr', md: 'repeat(2, minmax(0, 1fr))' },
                  gap: 2,
                  mt: 2,
                }}
              >
                <TextField
                  label="人工验证计划"
                  value={form.verification_plan}
                  onChange={(event) =>
                    updateField('verification_plan', event.target.value)
                  }
                  placeholder='{"requirements": {"FR-001": {"method": "Test", "statement": "…", "commands": ["pytest tests/test_x.py"]}}}'
                  multiline
                  minRows={7}
                  fullWidth
                  sx={{
                    '& textarea': {
                      fontFamily:
                        'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
                    },
                  }}
                />
                <TextField
                  label="写域映射"
                  value={form.scope_map}
                  onChange={(event) => updateField('scope_map', event.target.value)}
                  placeholder='{"FR-001": ["src/auth/"]}'
                  multiline
                  minRows={7}
                  fullWidth
                  sx={{
                    '& textarea': {
                      fontFamily:
                        'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
                    },
                  }}
                />
                <TextField
                  label="Agent 并发容量与效率（M5 V2）"
                  value={resourcesJson}
                  onChange={(event) => setResourcesJson(event.target.value)}
                  placeholder='{"core-engineer":{"capacity":2,"efficiency":1}}'
                  multiline
                  minRows={4}
                  fullWidth
                  sx={{
                    '& textarea': {
                      fontFamily:
                        'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
                    },
                  }}
                />
                <TextField
                  label="工作日与假期（周一为 0，M5 V2）"
                  value={calendarJson}
                  onChange={(event) => setCalendarJson(event.target.value)}
                  placeholder='{"workdays":[0,1,2,3,4],"holidays":[]}'
                  multiline
                  minRows={4}
                  fullWidth
                  sx={{
                    '& textarea': {
                      fontFamily:
                        'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
                    },
                  }}
                />
              </Box>
            </Box>

            <Stack
              direction={{ xs: 'column', sm: 'row' }}
              spacing={1.5}
              sx={{
                mt: 3,
                alignItems: { xs: 'flex-start', sm: 'center' },
                flexWrap: 'wrap',
              }}
            >
              <Button type="submit" variant="contained" disabled={submitting}>
                生成并进入任务工作台
              </Button>
              <Button
                type="button"
                variant="outlined"
                disabled={submitting}
                onClick={() => void runM5Submit(false)}
              >
                仅验证规格（M5 V2）
              </Button>
              <Button
                type="button"
                variant="outlined"
                color="secondary"
                disabled={submitting}
                onClick={() => void runM5Submit(true)}
              >
                M5 V2 大模型生成任务图
              </Button>
              {submitting && (
                <Typography role="status" variant="body2" color="text.secondary">
                  {progressText}
                </Typography>
              )}
            </Stack>
          </Box>
        </CardContent>
      </Card>

      <Box component="section" sx={{ mt: 4 }}>
        <Box
          sx={{
            display: 'flex',
            flexWrap: 'wrap',
            alignItems: 'baseline',
            justifyContent: 'space-between',
            gap: 1,
            mb: 2,
          }}
        >
          <Typography variant="h5" component="h2" sx={{ fontWeight: 650 }}>
            最近的任务计划
          </Typography>
          {!plansLoading && !contextError && plans.length > 0 && (
            <Typography variant="body2" color="text.secondary">
              {plans.length} 个 · 打开后进入任务工作台
            </Typography>
          )}
        </Box>

        {plansLoading ? (
          <Card>
            <CardContent>
              <Typography color="text.secondary">正在读取最近的任务计划…</Typography>
            </CardContent>
          </Card>
        ) : contextError ? (
          <Card>
            <CardContent>
              <Typography variant="h6" component="h3" sx={{ fontWeight: 650 }}>
                最近的任务计划暂时无法读取
              </Typography>
              <Typography
                variant="body2"
                color="text.secondary"
                sx={{ mt: 1, lineHeight: 1.8 }}
              >
                {contextError}
              </Typography>
            </CardContent>
          </Card>
        ) : plans.length === 0 ? (
          <Card>
            <CardContent>
              <Typography variant="h6" component="h3" sx={{ fontWeight: 650 }}>
                还没有可以继续的任务
              </Typography>
              <Typography
                variant="body2"
                color="text.secondary"
                sx={{ mt: 1, lineHeight: 1.8 }}
              >
                从上面的输入框粘贴模块 1 输出或自定义设计规格，生成第一份任务计划；也可以回到{' '}
                <Box component="a" href="/requirements">
                  需求与规格
                </Box>{' '}
                先完成模块 1。
              </Typography>
            </CardContent>
          </Card>
        ) : (
          <Box
            sx={{
              display: 'grid',
              gridTemplateColumns: {
                xs: '1fr',
                md: 'repeat(auto-fit, minmax(280px, 1fr))',
              },
              gap: 2.5,
            }}
          >
            {plans.map((plan) => (
              <PlanCard key={plan.plan_id} plan={plan} />
            ))}
          </Box>
        )}
      </Box>
    </Box>
  )
}
