import type { QualitySummary } from '../../api/testing'

export const qualitySummaryFixture: QualitySummary = {
  available: true,
  schema_version: 1,
  generated_at: '2026-12-18T15:15:00+08:00',
  suites: [
    {
      name: '平台与 V5 引擎',
      label: '平台与 V5 引擎',
      collected: 329,
      passed: 329,
    },
    {
      name: 'M1 idea2req',
      label: 'M1 需求分析',
      collected: 127,
      passed: 127,
    },
    {
      name: 'M5 任务分解与编排',
      label: 'M5 任务分解与编排',
      collected: 69,
      passed: 69,
    },
    {
      name: 'M6 测试模块',
      label: 'M6 测试模块',
      collected: 726,
      passed: 721,
    },
  ],
  total_collected: 1251,
  total_passed: 1246,
  skipped: 5,
  failed: false,
}
