import type { ReactNode } from 'react'
import { useEffect, useState } from 'react'
import {
  Accordion,
  AccordionDetails,
  AccordionSummary,
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  CircularProgress,
  Typography,
} from '@mui/material'
import { ApiError } from '../api/client'
import {
  getSettings,
  getSettingsPrompts,
  testLlmConnection,
  type PromptPair,
  type PublicSettings,
  type SettingsPrompts,
} from '../api/settings'
import { CodeBlock } from '../components/CodeBlock'
import { InlineCode } from '../components/InlineCode'

type TestResult = {
  severity: 'success' | 'error' | 'info'
  message: string
  hint?: string
}

const EXECUTION_BACKEND_LABELS: Record<string, string> = {
  simulated: '模拟执行',
  http: 'HTTP Agent',
  agent: '内置代码 Agent',
}

const CONFIG_LOCATIONS = [
  {
    code: 'backend/features/task_planning/engine/taskplan_service/',
    description: 'M5 V2 正式任务分解与编排工作流、模型提示词与用途路由',
  },
  {
    code: 'backend/shared/config/settings.py',
    description: '读取 .env、解析类型、掩码 Key',
  },
  {
    code: 'backend/shared/config/prompts.py',
    description: '历史兼容接口 /api/analyze 的任务分解与编排兜底 Prompt',
  },
  {
    code: 'backend/shared/config/agents.py',
    description: 'Agent 类型、职责、颜色与别名归一化',
  },
  {
    code: 'backend/shared/config/rules.py',
    description: '任务数量、工作量、阶段名称、示例需求',
  },
  {
    code: 'backend/shared/engine/llm_client.py',
    description: 'OpenAI 兼容客户端（超时 / 错误映射）',
  },
  {
    code: 'backend/shared/engine/schema.py',
    description: 'JSON 归一化、校验、计划组装',
  },
  {
    code: 'backend/shared/engine/graph.py',
    description: 'DAG 分层、CPM 关键路径、并行分组',
  },
  {
    code: 'backend/shared/engine/mock.py',
    description: '无 Key 时的规则兜底',
  },
  {
    code: 'backend/shared/engine/taskplan_bridge.py',
    description: '历史兼容计划与统一 plan 的转换桥接',
  },
  {
    code: 'vendor/agent_orchestrator/',
    description: '外部 Agent 编排引擎 v1.2.0（HEFT / 报告）',
  },
  {
    code: 'backend/features/task_execution/engine/task_executor.py',
    description: '任务执行：内置模拟 / HTTP Agent 执行器',
  },
  {
    code: 'backend/features/task_execution/engine/agent_execution.py',
    description: '内置代码 Agent：工作区、独立验收、自动返工、最终交付验收',
  },
]

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}

function describeError(error: unknown): { message: string; hint?: string } {
  if (error instanceof ApiError) {
    const data = isRecord(error.data) ? error.data : null
    return {
      message: error.message,
      hint: typeof data?.hint === 'string' ? data.hint : undefined,
    }
  }
  if (error instanceof Error) {
    return { message: error.message }
  }
  return { message: '未知错误' }
}

function FactRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <Box
      sx={{
        display: 'grid',
        gridTemplateColumns: '118px minmax(0, 1fr)',
        gap: 2,
        alignItems: 'start',
        py: 1.15,
        borderBottom: 1,
        borderColor: 'divider',
        '&:last-of-type': { borderBottom: 0 },
      }}
    >
      <Typography variant="body2" color="text.secondary">
        {label}
      </Typography>
      <Box
        sx={{
          minWidth: 0,
          fontSize: 14,
          lineHeight: 1.65,
          color: 'text.primary',
          overflowWrap: 'anywhere',
        }}
      >
        {children}
      </Box>
    </Box>
  )
}

function SectionCard({
  title,
  children,
}: {
  title: string
  children: ReactNode
}) {
  return (
    <Card>
      <CardContent sx={{ p: { xs: 2.5, md: 3 } }}>
        <Typography variant="h6" component="h2" sx={{ fontWeight: 650 }}>
          {title}
        </Typography>
        <Box sx={{ mt: 1.5 }}>{children}</Box>
      </CardContent>
    </Card>
  )
}

function PromptAccordion({
  title,
  prompt,
  defaultExpanded = false,
}: {
  title: string
  prompt: PromptPair
  defaultExpanded?: boolean
}) {
  return (
    <Accordion
      defaultExpanded={defaultExpanded}
      disableGutters
      elevation={0}
      sx={{
        mt: 1.5,
        bgcolor: 'transparent',
        border: 1,
        borderColor: 'divider',
        borderRadius: '12px !important',
        '&::before': { display: 'none' },
      }}
    >
      <AccordionSummary
        expandIcon={
          <Box component="span" aria-hidden="true" sx={{ color: 'text.secondary' }}>
            ▾
          </Box>
        }
        sx={{ minHeight: 48, '& .MuiAccordionSummary-content': { my: 1 } }}
      >
        <Typography variant="subtitle2">{title}</Typography>
      </AccordionSummary>
      <AccordionDetails sx={{ pt: 0 }}>
        <Typography
          variant="caption"
          sx={{ fontWeight: 700, letterSpacing: 1, color: 'text.secondary' }}
        >
          SYSTEM
        </Typography>
        <Box sx={{ mt: 0.75 }}>
          <CodeBlock maxHeight={280}>{prompt.system}</CodeBlock>
        </Box>
        <Typography
          variant="caption"
          sx={{
            display: 'block',
            mt: 1.75,
            fontWeight: 700,
            letterSpacing: 1,
            color: 'text.secondary',
          }}
        >
          USER
        </Typography>
        <Box sx={{ mt: 0.75 }}>
          <CodeBlock maxHeight={280}>{prompt.user}</CodeBlock>
        </Box>
      </AccordionDetails>
    </Accordion>
  )
}

export function SettingsPage() {
  const [settings, setSettings] = useState<PublicSettings | null>(null)
  const [prompts, setPrompts] = useState<SettingsPrompts | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [reloadVersion, setReloadVersion] = useState(0)
  const [testing, setTesting] = useState(false)
  const [testResult, setTestResult] = useState<TestResult | null>(null)

  useEffect(() => {
    const previousTitle = document.title
    document.title = '设置 · LLM 配置 · SE Workflow Studio'
    return () => {
      document.title = previousTitle
    }
  }, [])

  useEffect(() => {
    let cancelled = false

    Promise.all([getSettings(), getSettingsPrompts()])
      .then(([nextSettings, nextPrompts]) => {
        if (cancelled) return
        setSettings(nextSettings)
        setPrompts(nextPrompts)
      })
      .catch((error: unknown) => {
        if (cancelled) return
        setLoadError(describeError(error).message)
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })

    return () => {
      cancelled = true
    }
  }, [reloadVersion])

  const handleTestConnection = async () => {
    if (testing) return
    setTesting(true)
    setTestResult({
      severity: 'info',
      message: '正在向模型发送一条极短的消息…',
    })
    try {
      const result = await testLlmConnection()
      setTestResult({
        severity: 'success',
        message: `连接成功：${result.model} · ${result.latency_ms} ms · 回复「${result.reply || 'OK'}」`,
      })
    } catch (error) {
      const detail = describeError(error)
      setTestResult({
        severity: 'error',
        message: `连接失败：${detail.message}`,
        hint: detail.hint,
      })
    } finally {
      setTesting(false)
    }
  }

  const handleRetry = () => {
    setLoading(true)
    setLoadError(null)
    setReloadVersion((value) => value + 1)
  }

  const header = (
    <Box sx={{ maxWidth: 800 }}>
      <Typography
        variant="overline"
        sx={{
          color: 'primary.main',
          fontWeight: 700,
          letterSpacing: 1.8,
        }}
      >
        CONFIGURATION
      </Typography>
      <Typography variant="h3" component="h1" sx={{ mt: 1 }}>
        LLM 接入与密钥安全
      </Typography>
      <Typography
        sx={{
          mt: 2,
          color: 'text.secondary',
          fontSize: 15,
          lineHeight: 1.8,
        }}
      >
        项目通过 <InlineCode>.env</InlineCode> 读取大模型配置，代码与仓库中不出现真实
        Key。修改 <InlineCode>.env</InlineCode> 后重启服务即可生效；网页只展示掩码后的状态。
      </Typography>
    </Box>
  )

  if (loading && !settings) {
    return (
      <Box sx={{ maxWidth: 1240 }}>
        {header}
        <Box sx={{ display: 'flex', justifyContent: 'center', py: 8 }}>
          <CircularProgress aria-label="正在加载设置" />
        </Box>
      </Box>
    )
  }

  if (loadError) {
    return (
      <Box sx={{ maxWidth: 1240 }}>
        {header}
        <Alert
          severity="error"
          action={
            <Button
              color="inherit"
              size="small"
              onClick={handleRetry}
            >
              重新加载
            </Button>
          }
          sx={{ mt: 3 }}
        >
          设置加载失败：{loadError}
        </Alert>
      </Box>
    )
  }

  if (!settings || !prompts) {
    return null
  }

  const configured = settings.configured
  const executionBackend =
    EXECUTION_BACKEND_LABELS[settings.execution_backend] ??
    settings.execution_backend

  return (
    <Box sx={{ maxWidth: 1240 }}>
      {header}

      <Card
        sx={{
          mt: 4,
          borderLeft: 6,
          borderColor: configured ? 'success.main' : 'warning.main',
        }}
      >
        <CardContent
          sx={{
            display: 'flex',
            alignItems: { xs: 'flex-start', md: 'center' },
            flexDirection: { xs: 'column', md: 'row' },
            gap: 2,
            p: { xs: 2.5, md: 3 },
          }}
        >
          <Box
            sx={{
              width: 11,
              height: 11,
              flexShrink: 0,
              borderRadius: '50%',
              bgcolor: configured ? 'success.main' : 'warning.main',
              boxShadow: configured
                ? '0 0 0 4px rgba(46, 125, 50, .12)'
                : '0 0 0 4px rgba(237, 108, 2, .12)',
            }}
          />
          <Box sx={{ flex: 1 }}>
            <Typography variant="h6" component="h2" sx={{ fontWeight: 650 }}>
              {settings.mode_label}
            </Typography>
            <Typography
              variant="body2"
              color="text.secondary"
              sx={{ mt: 0.5, lineHeight: 1.75 }}
            >
              {configured ? (
                <>
                  已检测到 <InlineCode>LLM_API_KEY</InlineCode>，生成时会真实调用{' '}
                  <b>{settings.model}</b>；任务分解与编排（M5 V2）会调用模型生成任务图与独立审查，不再使用旧版离线 Spec2Plan。
                </>
              ) : (
                <>
                  未检测到 <InlineCode>LLM_API_KEY</InlineCode>。当前会自动使用 Mock
                  规则演示；配置 Key 后重启即可切换为真实 LLM。
                </>
              )}
            </Typography>
          </Box>
          <Button
            variant="contained"
            size="small"
            onClick={() => void handleTestConnection()}
            disabled={testing}
            sx={{
              alignSelf: { xs: 'stretch', md: 'center' },
              flexShrink: 0,
            }}
          >
            {testing ? '测试中…' : '测试连接'}
          </Button>
        </CardContent>
      </Card>

      {testResult && (
        <Alert severity={testResult.severity} sx={{ mt: 1.5 }}>
          <Typography variant="body2">{testResult.message}</Typography>
          {testResult.hint && (
            <Typography
              variant="body2"
              sx={{ mt: 0.5, whiteSpace: 'pre-line' }}
            >
              {testResult.hint}
            </Typography>
          )}
        </Alert>
      )}

      <Box
        sx={{
          display: 'grid',
          gridTemplateColumns: { xs: '1fr', md: 'minmax(0, 1fr) minmax(0, 1fr)' },
          gap: 3,
          mt: 3,
        }}
      >
        <SectionCard title="当前配置">
          <FactRow label="运行模式">{settings.mode_label}</FactRow>
          <FactRow label="模型名">
            <InlineCode>{settings.model || '未设置'}</InlineCode>
          </FactRow>
          <FactRow label="Base URL">
            <InlineCode>{settings.base_url || '未设置'}</InlineCode>
          </FactRow>
          <FactRow label="API Key">
            <InlineCode>{settings.llm_api_key_masked || '未配置'}</InlineCode>
            <Box
              component="span"
              sx={{ ml: 1, color: 'text.secondary', fontSize: 12 }}
            >
              仅掩码显示
            </Box>
          </FactRow>
          <FactRow label="Temperature">{settings.temperature}</FactRow>
          <FactRow label="超时 / 重试">
            {settings.timeout} 秒 · {settings.max_retries} 次纠错
          </FactRow>
          <FactRow label="允许 Mock">{settings.allow_mock ? '是' : '否'}</FactRow>
          <FactRow label="强制 Mock">{settings.force_mock ? '是' : '否'}</FactRow>
          <FactRow label="执行后端">
            <InlineCode>{executionBackend}</InlineCode>
          </FactRow>
          <FactRow label="编码模型">
            <InlineCode>{settings.coding_model || '未设置'}</InlineCode>
            <Box
              component="span"
              sx={{ ml: 1, color: 'text.secondary', fontSize: 12 }}
            >
              {settings.coding_configured ? '· 已配置' : '· 未配置'}
            </Box>
          </FactRow>
          <FactRow label=".env 文件">
            {settings.env_exists ? '已找到' : '未找到'} ·{' '}
            <InlineCode>{settings.env_file}</InlineCode>
          </FactRow>
        </SectionCard>

        <SectionCard title="接入步骤">
          <Box
            component="ol"
            sx={{
              pl: 2.5,
              m: 0,
              display: 'grid',
              gap: 1.5,
              color: 'text.secondary',
              fontSize: 14,
              lineHeight: 1.8,
            }}
          >
            <li>
              复制模板：<InlineCode>copy .env.example .env</InlineCode>（macOS /
              Linux 用 <InlineCode>cp</InlineCode>）。
            </li>
            <li>
              填入自己的 <InlineCode>LLM_API_KEY</InlineCode>，按服务商修改{' '}
              <InlineCode>LLM_BASE_URL</InlineCode> 与{' '}
              <InlineCode>LLM_MODEL</InlineCode>。
            </li>
            <li>
              重启服务：<InlineCode>python app.py</InlineCode>。
            </li>
            <li>
              回到本页点击「测试连接」确认可用，再回工作台生成。
            </li>
          </Box>
          <Box sx={{ mt: 2 }}>
            <CodeBlock>{`LLM_API_KEY=sk-你的Key
LLM_BASE_URL=https://api.deepseek.com/v1
LLM_MODEL=deepseek-chat`}</CodeBlock>
          </Box>
          <Typography
            variant="body2"
            color="text.secondary"
            sx={{ mt: 2, lineHeight: 1.8 }}
          >
            兼容任何 OpenAI 风格的 <InlineCode>/chat/completions</InlineCode>{' '}
            接口。如果服务商不支持 <InlineCode>response_format</InlineCode>
            ，客户端会自动去掉该参数重试。
          </Typography>
        </SectionCard>
      </Box>

      <Box sx={{ mt: 3 }}>
        <SectionCard title="密钥安全约定">
          <Box
            component="ul"
            sx={{
              pl: 2.5,
              m: 0,
              display: 'grid',
              gap: 1.2,
              color: 'text.secondary',
              fontSize: 14,
              lineHeight: 1.8,
            }}
          >
            <li>
              <InlineCode>.gitignore</InlineCode> 已忽略{' '}
              <InlineCode>.env</InlineCode>、<InlineCode>data/</InlineCode>{' '}
              与常见缓存目录，Key 不会被提交。
            </li>
            <li>
              程序只从 <InlineCode>.env</InlineCode> / 环境变量读取 Key；页面与 API
              只返回掩码，不返回完整值。
            </li>
            <li>日志只记录阶段、耗时、任务数等元信息，不打印请求头与 Key。</li>
            <li>方案 JSON 与导出文件不包含 Key，只包含模型名与 base_url。</li>
          </Box>
        </SectionCard>
      </Box>

      <Box sx={{ mt: 3 }}>
        <SectionCard title={`Prompt 模板（${prompts.prompt_version}）`}>
          <Typography variant="body2" color="text.secondary">
            集中在{' '}
            <InlineCode>backend/shared/config/prompts.py</InlineCode>
            （仅用于历史兼容接口 <InlineCode>/api/analyze</InlineCode>；M5 V2 正式任务分解与编排使用{' '}
            <InlineCode>taskplan_service/graph_model.py</InlineCode> 与模型用途路由）。
          </Typography>
          <PromptAccordion
            title="阶段一 · 任务分解 Prompt"
            prompt={prompts.decompose}
            defaultExpanded
          />
          <PromptAccordion
            title="阶段二 · Agent 编排 Prompt"
            prompt={prompts.orchestrate}
          />
        </SectionCard>
      </Box>

      <Box sx={{ mt: 3 }}>
        <SectionCard title="可扩展的位置">
          <Box
            component="ul"
            sx={{
              listStyle: 'none',
              p: 0,
              m: 0,
            }}
          >
            {CONFIG_LOCATIONS.map((location) => (
              <Box
                component="li"
                key={location.code}
                sx={{
                  py: 1.2,
                  borderBottom: 1,
                  borderColor: 'divider',
                }}
              >
                <InlineCode>{location.code}</InlineCode>
                <Typography
                  variant="body2"
                  color="text.secondary"
                  sx={{ mt: 0.5, lineHeight: 1.7 }}
                >
                  {location.description}
                </Typography>
              </Box>
            ))}
            <Box
              component="li"
              sx={{ py: 1.2, borderBottom: 1, borderColor: 'divider' }}
            >
              <InlineCode>EXECUTION_BACKEND</InlineCode>
              <Typography
                variant="body2"
                color="text.secondary"
                sx={{ mt: 0.5, lineHeight: 1.7 }}
              >
                当前：{settings.execution_backend}；HTTP endpoint：
                {settings.execution_endpoint || '未配置'}；编码模型：
                {settings.coding_model || '未配置'}
              </Typography>
            </Box>
            <Box component="li" sx={{ py: 1.2 }}>
              <InlineCode>API_ACCESS_KEY</InlineCode>
              <Typography
                variant="body2"
                color="text.secondary"
                sx={{ mt: 0.5, lineHeight: 1.7 }}
              >
                统一 /api/v1 鉴权：
                {settings.api_auth_enabled ? '已启用' : '未启用（本机匿名）'}
              </Typography>
            </Box>
          </Box>
        </SectionCard>
      </Box>
    </Box>
  )
}
