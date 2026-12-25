import type { ReactNode } from 'react'
import { useEffect, useState } from 'react'
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  Chip,
  Stack,
  Typography,
} from '@mui/material'
import {
  getDemoCases,
  getRequirementRuns,
  type DemoCase,
  type RequirementRun,
} from '../api/home'

const RUN_STAGE_LABELS: Record<string, string> = {
  INITIALIZED: '已创建',
  IDEA_CLARIFICATION: '正在澄清需求',
  WAITING_FOR_USER: '等待你补充信息',
  DISCUSSION: 'Agent 正在讨论',
  CONSENSUS_CHECK: '正在核对讨论结论',
  HUMAN_ESCALATION: '需要你作出决定',
  SOLUTION_GENERATION: '正在生成方案',
  SOLUTION_VALIDATION: '正在校验方案',
  SOLUTION_REVISION: '正在修改方案',
  INDEPENDENT_REVIEW: '正在独立评审',
  REVIEW_AGGREGATION: '正在汇总评审',
  REQUIREMENTS_GENERATION: '正在生成设计规格',
  REQUIREMENTS_VALIDATION: '正在检查设计规格',
  HUMAN_APPROVAL: '等待你审批规格',
  COMPLETED: '规格已确认',
  FAILED: '运行失败，可查看后重试',
  CANCELLED: '已取消',
}

const STAGES = [
  {
    number: '01',
    tag: '已接入',
    title: '需求与设计规格',
    description:
      '输入想法后进行讨论、方案评审、需求确认和设计审查。',
    output: '需求与设计规格 · MD / JSON',
    action: '开始或继续分析 →',
    href: '/requirements',
  },
  {
    number: '02',
    tag: 'M5 V2',
    title: '任务分解与编排',
    description:
      '以模块 1 SDD 标准文档（design-v001.md）为唯一输入，通过 M5 V2 正式工作流生成任务图、独立审查与 15 阶段编排。',
    output: '产出：任务图 / 任务分解文档 / 任务编排文档',
    action: '打开任务分解 →',
    href: '/tools/planner',
  },
  {
    number: '03',
    tag: 'M5 V2',
    title: 'Agent 编排',
    description:
      '按工作日历、Agent 容量与资源约束计算排期。可在任务工作台查看指派、15 阶段视图、关键路径、资源等待与编排文档。',
    output: '产出：编排图 / 排期 / 编排文档',
    action: '查看编排工具 →',
    href: '/tools/planner',
  },
  {
    number: '04',
    tag: '已接入',
    title: '执行与监控',
    description:
      '支持模拟执行、HTTP Agent 服务和内置代码 Agent 真实执行。真实模式会在独立工作区写入代码、运行命令，并由独立验收 Agent 核验后生成交付物。',
    output: '产出：真实代码、验收证据与可下载交付物',
    action: '进入任务工具 →',
    href: '/tools/planner',
  },
  {
    number: '05',
    tag: '已接入',
    title: '测试与质量',
    description:
      '一键运行平台、需求分析、任务分解和 M6 四套测试，看到「全部通过」即可。',
    output: '产出：质量门禁结果',
    action: '打开测试面板 →',
    href: '/testing',
  },
]

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : '未知错误'
}

function sectionHeading({
  eyebrow,
  title,
  description,
  action,
}: {
  eyebrow: string
  title: string
  description?: string
  action?: ReactNode
}) {
  return (
    <Stack
      direction={{ xs: 'column', md: 'row' }}
      spacing={2}
      sx={{
        alignItems: { xs: 'flex-start', md: 'flex-end' },
        justifyContent: 'space-between',
        mb: 2.5,
      }}
    >
      <Box sx={{ maxWidth: 800 }}>
        <Typography
          variant="overline"
          sx={{
            color: 'primary.main',
            fontWeight: 700,
            letterSpacing: 1.8,
          }}
        >
          {eyebrow}
        </Typography>
        <Typography variant="h5" component="h2" sx={{ mt: 0.5, fontWeight: 650 }}>
          {title}
        </Typography>
        {description && (
          <Typography
            variant="body2"
            color="text.secondary"
            sx={{ mt: 1, lineHeight: 1.7 }}
          >
            {description}
          </Typography>
        )}
      </Box>
      {action}
    </Stack>
  )
}

function StageCard({ stage }: { stage: (typeof STAGES)[number] }) {
  return (
    <Card sx={{ height: '100%' }}>
      <CardContent
        sx={{
          display: 'flex',
          flexDirection: 'column',
          height: '100%',
          p: 2.5,
        }}
      >
        <Stack
          direction="row"
          spacing={1}
          sx={{ alignItems: 'center', justifyContent: 'space-between' }}
        >
          <Typography
            aria-hidden="true"
            sx={{
              color: 'rgba(21, 101, 192, .18)',
              fontSize: 28,
              fontWeight: 800,
              lineHeight: 1,
            }}
          >
            {stage.number}
          </Typography>
          <Chip label={stage.tag} size="small" color="primary" variant="outlined" />
        </Stack>
        <Typography
          variant="h6"
          component="h3"
          sx={{ mt: 1.5, fontSize: 17, fontWeight: 650 }}
        >
          {stage.title}
        </Typography>
        <Typography
          variant="body2"
          color="text.secondary"
          sx={{ mt: 1.25, lineHeight: 1.75, flex: 1 }}
        >
          {stage.description}
        </Typography>
        <Typography
          variant="caption"
          color="text.secondary"
          sx={{ mt: 2, pt: 1.5, borderTop: 1, borderColor: 'divider', lineHeight: 1.6 }}
        >
          {stage.output}
        </Typography>
        <Button
          component="a"
          href={stage.href}
          size="small"
          sx={{ mt: 1.5, alignSelf: 'flex-start', px: 0, minWidth: 0 }}
        >
          {stage.action}
        </Button>
      </CardContent>
    </Card>
  )
}

function DemoCard({ demoCase }: { demoCase: DemoCase }) {
  return (
    <Card sx={{ height: '100%', display: 'flex', flexDirection: 'column' }}>
      <CardContent sx={{ flex: 1 }}>
        <Stack direction="row" spacing={1} sx={{ mb: 1.5, flexWrap: 'wrap' }}>
          <Chip label="演示案例" color="primary" size="small" />
          <Chip label="真实交付物" size="small" variant="outlined" />
        </Stack>
        <Typography variant="h6" component="h3" sx={{ fontWeight: 650 }}>
          {demoCase.title}
        </Typography>
        <Typography
          variant="body2"
          color="text.secondary"
          sx={{ mt: 1.25, lineHeight: 1.8 }}
        >
          {demoCase.summary}
        </Typography>
        {demoCase.steps.length > 0 && (
          <Box
            component="ol"
            sx={{
              pl: 2.5,
              m: 0,
              mt: 2,
              display: 'grid',
              gap: 0.75,
              color: 'text.secondary',
              fontSize: 13,
              lineHeight: 1.7,
            }}
          >
            {demoCase.steps.map((step) => (
              <li key={step}>{step}</li>
            ))}
          </Box>
        )}
      </CardContent>
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: 2,
          px: 2.5,
          pb: 2.5,
        }}
      >
        <Typography variant="body2" color="text.secondary">
          {demoCase.deliverable_label || '可运行交付物'}
        </Typography>
        <Button
          component="a"
          href={`/demo/${demoCase.id}`}
          variant="contained"
          size="small"
        >
          打开完整流程 →
        </Button>
      </Box>
    </Card>
  )
}

function RunCard({ run }: { run: RequirementRun }) {
  const idea = run.idea.length > 70 ? `${run.idea.slice(0, 70)}…` : run.idea
  const href = `/requirements#${encodeURIComponent(run.run_id)}`
  const stage = RUN_STAGE_LABELS[run.stage] ?? run.stage
  const mode = run.mode === 'mock' ? 'Mock 演示' : '真实模型'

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
        '&:hover .run-card': {
          boxShadow: '0 16px 36px rgba(15, 23, 42, .14)',
          transform: 'translateY(-2px)',
        },
      }}
    >
      <Card
        className="run-card"
        sx={{
          height: '100%',
          transition: 'box-shadow .18s ease, transform .18s ease',
        }}
      >
        <CardContent>
          <Chip
            label={mode}
            size="small"
            color={run.mode === 'mock' ? 'default' : 'primary'}
            variant="outlined"
          />
          <Typography
            variant="h6"
            component="h3"
            sx={{ mt: 1.25, fontSize: 16, fontWeight: 650, lineHeight: 1.5 }}
          >
            {idea}
          </Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mt: 0.75 }}>
            {stage}
          </Typography>
          <Stack
            direction="row"
            spacing={1.5}
            sx={{ mt: 2, alignItems: 'center', justifyContent: 'space-between' }}
          >
            <Typography variant="caption" color="text.secondary">
              {new Date(run.at).toLocaleString('zh-CN')}
            </Typography>
            <Typography variant="body2" sx={{ color: 'primary.main', fontWeight: 650 }}>
              继续查看 →
            </Typography>
          </Stack>
        </CardContent>
      </Card>
    </Box>
  )
}

function EmptyRuns() {
  return (
    <Card>
      <CardContent>
        <Typography variant="h6" component="h3" sx={{ fontWeight: 650 }}>
          还没有需求流程
        </Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mt: 1, lineHeight: 1.8 }}>
          点击“开始需求分析”，从一个想法开始。也可以先选择 Mock 课程案例体验完整流程。
        </Typography>
      </CardContent>
    </Card>
  )
}

export function HomePage() {
  const [demoCases, setDemoCases] = useState<DemoCase[]>([])
  const [demoError, setDemoError] = useState<string | null>(null)
  const [runs, setRuns] = useState<RequirementRun[]>([])
  const [runsLoading, setRunsLoading] = useState(true)
  const [runsError, setRunsError] = useState<string | null>(null)

  useEffect(() => {
    const previousTitle = document.title
    document.title = '工作台 · SE Workflow Studio'
    return () => {
      document.title = previousTitle
    }
  }, [])

  useEffect(() => {
    let cancelled = false
    getDemoCases()
      .then((nextCases) => {
        if (!cancelled) setDemoCases(nextCases)
      })
      .catch((error: unknown) => {
        if (!cancelled) setDemoError(errorMessage(error))
      })

    getRequirementRuns()
      .then((nextRuns) => {
        if (!cancelled) setRuns(nextRuns)
      })
      .catch((error: unknown) => {
        if (!cancelled) setRunsError(errorMessage(error))
      })
      .finally(() => {
        if (!cancelled) setRunsLoading(false)
      })

    return () => {
      cancelled = true
    }
  }, [])

  const handleRefreshRuns = async () => {
    setRunsLoading(true)
    setRunsError(null)
    try {
      setRuns(await getRequirementRuns())
    } catch (error) {
      setRunsError(errorMessage(error))
    } finally {
      setRunsLoading(false)
    }
  }

  return (
    <Box>
      <Box
        sx={{
          display: 'grid',
          gridTemplateColumns: {
            xs: '1fr',
            md: 'minmax(0, 1.35fr) minmax(300px, .65fr)',
          },
          gap: { xs: 3, md: 5 },
          alignItems: 'center',
          pt: 1,
        }}
      >
        <Box>
          <Typography
            variant="overline"
            sx={{
              color: 'primary.main',
              fontWeight: 700,
              letterSpacing: 1.8,
            }}
          >
            SOFTWARE ENGINEERING WORKFLOW
          </Typography>
          <Typography
            variant="h3"
            component="h1"
            sx={{
              mt: 1,
              maxWidth: 760,
              fontSize: { xs: 36, md: 52 },
              fontWeight: 600,
              letterSpacing: '-1.5px',
              lineHeight: 1.15,
            }}
          >
            从一个想法，
            <br />
            <Box component="span" sx={{ color: 'secondary.main' }}>
              走向清晰的软件开发流程。
            </Box>
          </Typography>
          <Typography
            sx={{
              mt: 2.5,
              maxWidth: 700,
              color: 'text.secondary',
              fontSize: 15,
              lineHeight: 1.9,
            }}
          >
            先把需求讨论清楚，再形成设计规格、拆分任务和编排开发。每个阶段都有明确的输入、结果与下一步。
          </Typography>
          <Stack
            direction="row"
            spacing={1.5}
            sx={{ mt: 3, flexWrap: 'wrap' }}
          >
            <Button component="a" href="/requirements" variant="contained">
              ＋ 开始需求分析
            </Button>
            <Button component="a" href="/tools/planner" variant="outlined">
              已有规格？进入任务编排 →
            </Button>
          </Stack>
        </Box>

        <Card
          sx={{
            alignSelf: 'stretch',
            background: 'linear-gradient(145deg, #ffffff, #f3faf9)',
          }}
        >
          <CardContent sx={{ p: 3 }}>
            <Chip label="从这里开始" size="small" color="primary" variant="outlined" />
            <Typography variant="h5" component="h2" sx={{ mt: 1.5, fontWeight: 600 }}>
              只有一个想法，也没关系。
            </Typography>
            <Box
              component="ol"
              sx={{
                pl: 2.5,
                m: 0,
                mt: 2.5,
                display: 'grid',
                gap: 1.75,
                color: 'text.secondary',
                fontSize: 14,
                lineHeight: 1.8,
              }}
            >
              <li>
                <Box component="strong" sx={{ color: 'text.primary' }}>
                  描述你想做的产品
                </Box>
                <Box>说明目标用户和核心功能，不完整的信息可以后续补充。</Box>
              </li>
              <li>
                <Box component="strong" sx={{ color: 'text.primary' }}>
                  与 Agent 一起澄清需求
                </Box>
                <Box>查看讨论、补充信息，必要时作出决定。</Box>
              </li>
              <li>
                <Box component="strong" sx={{ color: 'text.primary' }}>
                  审阅并确认设计规格
                </Box>
                <Box>下载可阅读的文档与结构化数据，为任务分解做好准备。</Box>
              </li>
            </Box>
          </CardContent>
        </Card>
      </Box>

      {(demoCases.length > 0 || demoError) && (
        <Box sx={{ mt: 6 }}>
          {sectionHeading({
            eyebrow: 'DEMO CASE',
            title: '演示案例',
            description:
              '选择一个案例，直接查看它从需求讨论到真实代码交付的完整流程。',
          })}
          {demoError ? (
            <Alert severity="warning">演示案例加载失败：{demoError}</Alert>
          ) : (
            <Box
              sx={{
                display: 'grid',
                gridTemplateColumns: { xs: '1fr', md: 'repeat(auto-fit, minmax(320px, 1fr))' },
                gap: 3,
              }}
            >
              {demoCases.map((demoCase) => (
                <DemoCard key={demoCase.id} demoCase={demoCase} />
              ))}
            </Box>
          )}
        </Box>
      )}

      <Box component="section" aria-label="完整开发流程" sx={{ mt: 6 }}>
        {sectionHeading({
          eyebrow: 'YOUR DEVELOPMENT JOURNEY',
          title: '你可以清楚地知道，每一步在做什么。',
        })}
        <Box
          sx={{
            display: 'grid',
            gridTemplateColumns: {
              xs: '1fr',
              sm: 'repeat(2, minmax(0, 1fr))',
              lg: 'repeat(5, minmax(0, 1fr))',
            },
            gap: 2,
          }}
        >
          {STAGES.map((stage) => (
            <StageCard key={stage.number} stage={stage} />
          ))}
        </Box>
        <Typography
          variant="body2"
          color="text.secondary"
          sx={{ mt: 2, lineHeight: 1.8 }}
        >
          设计规格审批冻结后，可进入「任务与编排」加载来源版本并生成 TaskPlan。进入结果页后可查看依赖图和编排。
        </Typography>
      </Box>

      <Box component="section" sx={{ mt: 6 }}>
        {sectionHeading({
          eyebrow: 'CONTINUE YOUR WORK',
          title: '继续之前的需求流程',
          action: (
            <Button
              variant="outlined"
              size="small"
              onClick={() => void handleRefreshRuns()}
              disabled={runsLoading}
            >
              刷新记录
            </Button>
          ),
        })}
        <Box aria-live="polite">
          {runsLoading ? (
            <Card>
              <CardContent>
                <Typography color="text.secondary">
                  正在读取服务端记录…
                </Typography>
              </CardContent>
            </Card>
          ) : runsError ? (
            <Card>
              <CardContent>
                <Typography variant="h6" component="h3" sx={{ fontWeight: 650 }}>
                  暂时无法读取记录
                </Typography>
                <Typography
                  variant="body2"
                  color="text.secondary"
                  sx={{ mt: 1, lineHeight: 1.8 }}
                >
                  {runsError}
                </Typography>
                <Button
                  component="a"
                  href="/requirements"
                  size="small"
                  sx={{ mt: 1.5, px: 0 }}
                >
                  前往需求工作区检查 →
                </Button>
              </CardContent>
            </Card>
          ) : runs.length === 0 ? (
            <EmptyRuns />
          ) : (
            <Box
              sx={{
                display: 'grid',
                gridTemplateColumns: { xs: '1fr', md: 'repeat(auto-fit, minmax(340px, 1fr))' },
                gap: 2.5,
              }}
            >
              {runs.map((run) => (
                <RunCard key={run.run_id} run={run} />
              ))}
            </Box>
          )}
        </Box>
      </Box>
    </Box>
  )
}
