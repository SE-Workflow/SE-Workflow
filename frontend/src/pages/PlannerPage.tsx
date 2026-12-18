import type { ChangeEvent, FormEvent } from 'react'
import { useEffect, useRef, useState } from 'react'
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  Chip,
  MenuItem,
  Stack,
  TextField,
  Typography,
} from '@mui/material'
import {
  generatePlannerPlan,
  getPlannerContext,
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
  return (
    <Box
      component="a"
      href={`/result/${plan.plan_id}#decompose`}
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
          <Typography variant="h6" component="h3" sx={{ fontWeight: 650 }}>
            {plan.title}
          </Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mt: 0.75 }}>
            计划号 {plan.plan_id.slice(0, 8)}
            {plan.demo ? ' · 演示计划' : ''}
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
  const [plansLoading, setPlansLoading] = useState(true)
  const [contextError, setContextError] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [fileHint, setFileHint] = useState(FILE_HINT)
  const formTouched = useRef(false)
  const fileInputRef = useRef<HTMLInputElement | null>(null)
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

  const handleClear = () => {
    formTouched.current = true
    setForm((previous) => ({ ...previous, spec_text: '' }))
    setFileHint(FILE_HINT)
    if (fileInputRef.current) fileInputRef.current.value = ''
    specTextRef.current?.focus()
  }

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (submitting) return
    setError(null)
    setSubmitting(true)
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
            粘贴模块 1 输出的设计规格，或自定义设计规格 / 交接 JSON，生成任务分解与编排；生成后直接进入任务工作台，继续编辑任务图、查看排期并下载文档。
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
              上限 {maxChars} 字符 · 支持 .md / .txt / .json
            </Typography>
          </Stack>

          <Box component="form" onSubmit={handleSubmit} noValidate>
            <Stack
              direction="row"
              spacing={1}
              sx={{ mb: 2, flexWrap: 'wrap' }}
            >
              <Chip label="模块 1 SDD（自动识别）" size="small" variant="outlined" />
              <Chip label="自定义设计规格 Markdown" size="small" variant="outlined" />
              <Chip label="模块 1 交接 JSON" size="small" variant="outlined" />
            </Stack>

            <TextField
              id="planner-spec-text"
              label="设计规格或交接 JSON"
              value={form.spec_text}
              onChange={(event) => updateField('spec_text', event.target.value)}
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
              模块 1 的 SDD（<Box component="code" sx={CODE_SX}>### DES-###</Box> +{' '}
              <Box component="code" sx={CODE_SX}>**关联需求**</Box> +{' '}
              <Box component="code" sx={CODE_SX}>**验收**</Box>
              ）会自动识别；普通规格按需求条目解析。结构化交接 JSON 需同时包含
              <Box component="code" sx={CODE_SX}>handoff</Box> 与{' '}
              <Box component="code" sx={CODE_SX}>spec</Box>。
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
                可选：人工验收契约 / 验证计划 / 写域映射（JSON）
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
              </Box>
            </Box>

            <Stack
              direction={{ xs: 'column', sm: 'row' }}
              spacing={2}
              sx={{
                mt: 3,
                alignItems: { xs: 'flex-start', sm: 'center' },
                flexWrap: 'wrap',
              }}
            >
              <Button type="submit" variant="contained" disabled={submitting}>
                生成并进入任务工作台
              </Button>
              {submitting && (
                <Typography role="status" variant="body2" color="text.secondary">
                  正在解析输入并生成任务计划，请稍候…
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
