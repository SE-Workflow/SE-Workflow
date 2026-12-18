import type { OrchestrationDocumentPayload } from '../../api/orchestrationDocument'

export const orchestrationDocumentPlanId = 'a9bf519442015cd69e31c57b4fc28c7f'

const documentMarkdown = `# Agent 编排任务文档

生成于 2026-12-18 17:20:00

## 目标任务

按 **任务依赖** 安排 Agent 工作，并保留 \`接口契约\`。

### 工作项

- 编写设计文档
- 实现课程管理接口

1. 第一步：冻结基线
2. 第二步：执行验收

\`\`\`text
python -m pytest
\`\`\`

## 交接关系

完成后移交验收 Agent。`

export const orchestrationDocumentFixture: OrchestrationDocumentPayload = {
  document: {
    markdown: documentMarkdown,
    generated_at: '2026-12-18 17:20:00',
    edited: false,
    stale: false,
  },
  read_only: false,
  source_design: {
    label: 'SDD-001',
    url: '/api/requirements/runs/8579f19f3e254ff7a2954e23d58a00ad/artifacts/design/1?format=md',
  },
}

export const readOnlyOrchestrationDocumentFixture: OrchestrationDocumentPayload = {
  ...orchestrationDocumentFixture,
  read_only: true,
}
