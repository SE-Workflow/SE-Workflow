import type { ReactNode } from 'react'
import { useCallback, useEffect, useState } from 'react'
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  Chip,
  CircularProgress,
  LinearProgress,
  Stack,
  Typography,
} from '@mui/material'
import {
  getTestingRunStatus,
  getTestingSummary,
  startTestingRun,
  type QualitySummary,
  type TestingRunStatus,
} from '../api/testing'
import { CodeBlock } from '../components/CodeBlock'
import { InlineCode } from '../components/InlineCode'

const METRICS = [
  { label: '平台与 V5 引擎', summaryLabel: '平台与 V5 引擎' },
  { label: 'M1 需求分析', summaryLabel: 'M1 需求分析' },
  { label: 'M5 任务分解与编排', summaryLabel: 'M5 任务分解与编排' },
  { label: 'M6 测试模块', summaryLabel: 'M6 测试模块' },
]

function formatCount(value: number | null | undefined): string {
  return value === null || value === undefined ? '—' : String(value)
}

function formatDateTime(value?: string): string {
  if (!value) return '时间未知'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return new Intl.DateTimeFormat('zh-CN', {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(date)
}

function suiteCount(summary: QualitySummary | null, label: string): number | null {
  if (!summary?.available) return null
  const suite = summary.suites?.find((item) => item.label === label)
  return suite?.collected ?? null
}

function countLabel(summary: QualitySummary | null, label: string): string {
  const count = suiteCount(summary, label)
  return count === null ? '用例数待统计' : `${count} 个用例`
}

function SectionCard({
  title,
  action,
  children,
}: {
  title: string
  action?: ReactNode
  children: ReactNode
}) {
  return (
    <Card>
      <CardContent sx={{ p: { xs: 2.5, md: 3 } }}>
        <Stack
          direction="row"
          spacing={1.5}
          sx={{
            alignItems: 'center',
            flexWrap: 'wrap',
            rowGap: 1,
            justifyContent: 'space-between',
          }}
        >
          <Typography variant="h6" component="h2" sx={{ fontWeight: 650 }}>
            {title}
          </Typography>
          {action}
        </Stack>
        <Box sx={{ mt: 1.5 }}>{children}</Box>
      </CardContent>
    </Card>
  )
}

function MetricCard({ label, value }: { label: string; value: string }) {
  return (
    <Card sx={{ height: '100%' }}>
      <CardContent sx={{ p: 2.5 }}>
        <Typography
          variant="h4"
          component="p"
          sx={{
            fontWeight: 700,
            color: value === '—' ? 'text.disabled' : 'primary.main',
          }}
        >
          {value}
        </Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
          {label}
        </Typography>
      </CardContent>
    </Card>
  )
}

function CommandRow({
  title,
  detail,
  command,
}: {
  title: string
  detail: string
  command: string
}) {
  return (
    <Box
      sx={{
        display: 'grid',
        gridTemplateColumns: { xs: '1fr', md: 'minmax(180px, .7fr) minmax(0, 1.3fr)' },
        gap: 2,
        alignItems: 'center',
        py: 1.75,
        borderTop: 1,
        borderColor: 'divider',
        '&:first-of-type': { borderTop: 0 },
      }}
    >
      <Box>
        <Typography sx={{ fontWeight: 650 }}>{title}</Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
          {detail}
        </Typography>
      </Box>
      <CodeBlock>{command}</CodeBlock>
    </Box>
  )
}

export function TestingPage() {
  const [summary, setSummary] = useState<QualitySummary | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [runStatus, setRunStatus] = useState<TestingRunStatus | null>(null)
  const [runBusy, setRunBusy] = useState(false)
  const [runError, setRunError] = useState<string | null>(null)

  useEffect(() => {
    const previousTitle = document.title
    document.title = '测试与质量 · SE Workflow Studio'
    return () => {
      document.title = previousTitle
    }
  }, [])

  const loadSummary = useCallback((showSpinner = false) => {
    if (showSpinner) setLoading(true)
    return getTestingSummary()
      .then((nextSummary) => setSummary(nextSummary))
      .catch((error: unknown) => {
        setLoadError(error instanceof Error ? error.message : '未知错误')
      })
      .finally(() => setLoading(false))
  }, [])

  useEffect(() => {
    let cancelled = false
    getTestingSummary()
      .then((nextSummary) => {
        if (!cancelled) setSummary(nextSummary)
      })
      .catch((error: unknown) => {
        if (!cancelled) {
          setLoadError(error instanceof Error ? error.message : '未知错误')
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    let cancelled = false
    getTestingRunStatus()
      .then((status) => {
        if (cancelled) return
        setRunStatus(status)
        setRunBusy(status.running)
      })
      .catch(() => undefined)
    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    if (!runBusy) return
    let cancelled = false
    const timer = window.setInterval(() => {
      getTestingRunStatus()
        .then((status) => {
          if (cancelled) return
          setRunStatus(status)
          if (!status.running) {
            setRunBusy(false)
            void loadSummary(true)
          }
        })
        .catch(() => undefined)
    }, 2000)
    return () => {
      cancelled = true
      window.clearInterval(timer)
    }
  }, [runBusy, loadSummary])

  async function handleRun() {
    setRunError(null)
    setRunBusy(true)
    try {
      setRunStatus(await startTestingRun())
    } catch (error: unknown) {
      setRunBusy(false)
      setRunError(error instanceof Error ? error.message : '未知错误')
    }
  }

  const available = Boolean(summary?.available)
  const total = available ? summary?.total_collected : null

  return (
    <Box sx={{ maxWidth: 1300 }}>
      <Stack
        direction={{ xs: 'column', md: 'row' }}
        spacing={2}
        sx={{
          alignItems: { xs: 'flex-start', md: 'flex-end' },
          justifyContent: 'space-between',
        }}
      >
        <Box sx={{ maxWidth: 760 }}>
          <Typography
            variant="overline"
            sx={{
              color: 'primary.main',
              fontWeight: 700,
              letterSpacing: 1.8,
            }}
          >
            TESTING &amp; QUALITY
          </Typography>
          <Typography variant="h3" component="h1" sx={{ mt: 1 }}>
            测试与质量
          </Typography>
          <Typography
            sx={{
              mt: 2,
              color: 'text.secondary',
              fontSize: 15,
              lineHeight: 1.8,
            }}
          >
            运行一遍，以终端输出的实际结果为准。
          </Typography>
        </Box>
        <Stack
          direction="row"
          spacing={1.5}
          sx={{ alignItems: 'center', flexShrink: 0, flexWrap: 'wrap' }}
        >
          <Chip label="最近一次门禁收集值" color="primary" variant="outlined" />
          <Button variant="contained" onClick={handleRun} disabled={runBusy}>
            {runBusy ? '测试运行中…' : '运行全部测试'}
          </Button>
          <Button
            component="a"
            href="/api/testing/report"
            variant="outlined"
            download
          >
            下载测试报告
          </Button>
        </Stack>
      </Stack>

      {runBusy && <LinearProgress sx={{ mt: 2, borderRadius: 1 }} />}
      {runError && (
        <Alert severity="error" sx={{ mt: 2 }}>
          启动测试失败：{runError}
        </Alert>
      )}
      {!runBusy && runStatus?.finished_at && (
        <Alert
          severity={runStatus.exit_code === 0 ? 'success' : 'error'}
          sx={{ mt: 2 }}
        >
          网页触发的最近一次门禁：
          {runStatus.exit_code === 0
            ? '全部通过'
            : `存在失败（退出码 ${runStatus.exit_code ?? '未知'}）`}
          {' · '}完成于 {formatDateTime(runStatus.finished_at)}
        </Alert>
      )}
      {(runBusy || runStatus?.log_tail) && (
        <Box sx={{ mt: 2, maxHeight: 260, overflow: 'auto' }}>
          <CodeBlock>
            {runStatus?.log_tail?.trim() || '门禁正在执行，输出稍后显示…'}
          </CodeBlock>
        </Box>
      )}

      <Box sx={{ mt: 2 }}>
        {loading ? (
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5 }}>
            <CircularProgress size={20} aria-label="正在加载门禁统计" />
            <Typography variant="body2" color="text.secondary">
              正在读取最近一次门禁统计…
            </Typography>
          </Box>
        ) : loadError ? (
          <Alert severity="warning">
            门禁统计加载失败：{loadError}。可运行下方全量门禁后刷新本页。
          </Alert>
        ) : !available ? (
          <Alert severity="info">
            尚无完整门禁统计。请先运行
            <InlineCode>python tests/quality_gate/run_all.py</InlineCode>
            ，完成后刷新本页。
          </Alert>
        ) : (
          <Stack
            direction="row"
            spacing={1.5}
            sx={{ alignItems: 'center', flexWrap: 'wrap' }}
          >
            <Chip
              size="small"
              color={summary?.failed ? 'error' : 'success'}
              label={summary?.failed ? '最近一次门禁：存在失败' : '最近一次门禁：通过'}
              variant="outlined"
            />
            <Typography variant="body2" color="text.secondary">
              统计时间：{formatDateTime(summary?.generated_at)}
            </Typography>
          </Stack>
        )}
      </Box>

      <Box
        role="region"
        aria-label="测试规模"
        sx={{
          display: 'grid',
          gridTemplateColumns: { xs: 'repeat(2, minmax(0, 1fr))', md: 'repeat(5, minmax(0, 1fr))' },
          gap: 2,
          mt: 3,
        }}
      >
        {METRICS.map((metric) => (
          <MetricCard
            key={metric.label}
            label={metric.label}
            value={formatCount(suiteCount(summary, metric.summaryLabel))}
          />
        ))}
        <MetricCard label="合计用例" value={formatCount(total)} />
      </Box>

      <Box sx={{ mt: 3 }}>
        <SectionCard title="最快用法" action={<Chip label="双击即可" size="small" />}>
          <Box
            component="ol"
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
              双击项目根目录的 <InlineCode>run_tests.bat</InlineCode>。
            </li>
            <li>等待窗口打印四个测试套件的结果。</li>
            <li>
              看到 <InlineCode>门禁结果：全部通过</InlineCode>{' '}
              就完成了；如果失败，把窗口内容发给开发。
            </li>
          </Box>
          <Typography variant="body2" color="text.secondary" sx={{ mt: 2 }}>
            也可以在项目根目录打开终端，执行下面这行：
          </Typography>
          <Box sx={{ mt: 1.5 }}>
            <CodeBlock>python tests/quality_gate/run_all.py</CodeBlock>
          </Box>
        </SectionCard>
      </Box>

      <Box sx={{ mt: 3 }}>
        <SectionCard title="只跑其中一部分">
          <CommandRow
            title="只测 M6 测试模块"
            detail={`约 1 分钟，${countLabel(summary, 'M6 测试模块')}`}
            command="python -m pytest tests/quality_gate -q"
          />
          <CommandRow
            title="只测平台与 V5 引擎"
            detail={`约 1 分钟，${countLabel(summary, '平台与 V5 引擎')}`}
            command="python -m pytest tests/platform tests/vendor -q"
          />
          <CommandRow
            title="只测 M1 需求分析"
            detail={`约 4–6 分钟，${countLabel(summary, 'M1 需求分析')}`}
            command="python -m pytest backend/features/design_spec/engine/tests -q"
          />
        </SectionCard>
      </Box>

      <Box sx={{ mt: 3 }}>
        <SectionCard title="东西在哪">
          <Box
            sx={{
              display: 'grid',
              gridTemplateColumns: { xs: '1fr', sm: 'repeat(2, minmax(0, 1fr))' },
              gap: 2,
            }}
          >
            <Box>
              <Typography sx={{ fontWeight: 650 }}>一键测试</Typography>
              <Box sx={{ mt: 0.75 }}>
                <InlineCode>run_tests.bat</InlineCode>
              </Box>
            </Box>
            <Box>
              <Typography sx={{ fontWeight: 650 }}>全量测试脚本</Typography>
              <Box sx={{ mt: 0.75 }}>
                <InlineCode>tests/quality_gate/run_all.py</InlineCode>
              </Box>
            </Box>
            <Box>
              <Typography sx={{ fontWeight: 650 }}>M6 用例</Typography>
              <Box sx={{ mt: 0.75 }}>
                <InlineCode>tests/quality_gate/</InlineCode>
              </Box>
            </Box>
            <Box>
              <Typography sx={{ fontWeight: 650 }}>操作手册</Typography>
              <Box sx={{ mt: 0.75 }}>
                <InlineCode>docs/guides/操作流程.md</InlineCode>
              </Box>
            </Box>
          </Box>
          <Alert severity="info" sx={{ mt: 2.5 }}>
            第一次运行前，先执行 <InlineCode>python -m pip install -r requirements.txt</InlineCode>{' '}
            安装测试依赖。
          </Alert>
        </SectionCard>
      </Box>
    </Box>
  )
}
