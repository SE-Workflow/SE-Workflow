import type {
  RequirementArtifactDocument,
  RequirementRun,
  RequirementsSnapshot,
} from '../../api/requirements'

export const requirementsRunId = '11111111111111111111111111111111'

export const courseExampleFixture =
  '名称：课程管理系统\n目标：管理课程、班级和成绩。\n用户：教师和学生。\n范围：课程、班级、成绩。\n验收：教师可以创建课程并录入成绩。'

export const requirementsRunsFixture: RequirementRun[] = [
  {
    run_id: requirementsRunId,
    idea: '课程管理系统',
    mode: 'mock',
    stage: 'WAITING_FOR_USER',
    at: '2026-12-18T08:00:00+00:00',
    busy: false,
  },
]

const brief = {
  alternative_request: null,
  assumptions: [],
  completeness: 0,
  confirmed_constraints: [],
  corrections: [],
  fields: {},
  idea_id: 'IDEA-001',
  missing_fields: [
    'title',
    'background',
    'goals',
    'target_users',
    'pain_points',
    'scenarios',
    'scope',
    'constraints',
    'stakeholders',
    'success_criteria',
  ],
  pending_items: [],
  questions: {
    goals: '优先希望解决哪些问题、取得哪些成果？',
    scope: '首版包含哪些能力，哪些排除在外？',
    success_criteria: '能用哪些可执行的检查判断项目成功？',
    target_users: '主要用户是谁？',
  },
  resolved_pending: {},
}

export const ideaGateSnapshot: RequirementsSnapshot = {
  profile: 'core',
  actions: ['clarify', 'accept-idea', 'cancel'],
  busy: false,
  can_resume: false,
  retry_budget: null,
  change_requests: [],
  handoff: null,
  metrics: {
    model_calls: 0,
    prompt_tokens: 0,
    completion_tokens: 0,
    stage_usage: {},
  },
  gate: {
    artifact_id: 'IDEA-001',
    kind: 'idea',
    revision: 3,
    version: 1,
    validation_result: [],
  },
  stages: [
    {
      kind: 'idea',
      status: 'waiting_for_human',
      version: 1,
      active: true,
      artifact_status: 'draft',
      rework: false,
      error: null,
    },
    {
      kind: 'discussion',
      status: 'pending',
      version: null,
      active: false,
      artifact_status: null,
      rework: false,
      error: null,
    },
    {
      kind: 'proposal',
      status: 'pending',
      version: null,
      active: false,
      artifact_status: null,
      rework: false,
      error: null,
    },
    {
      kind: 'review',
      status: 'pending',
      version: null,
      active: false,
      artifact_status: null,
      rework: false,
      error: null,
    },
    {
      kind: 'requirements',
      status: 'pending',
      version: null,
      active: false,
      artifact_status: null,
      rework: false,
      error: null,
    },
    {
      kind: 'design',
      status: 'pending',
      version: null,
      active: false,
      artifact_status: null,
      rework: false,
      error: null,
    },
  ],
  state: {
    run_id: requirementsRunId,
    raw_idea: '课程管理系统',
    revision: 3,
    stage: 'WAITING_FOR_USER',
    mode: 'mock',
    error: null,
    brief,
    data_needs: [],
    data_assets: [],
    data_choices: [],
    configuration: {
      workflow: {
        required_core_fields: [
          'goals',
          'target_users',
          'scope',
          'success_criteria',
        ],
      },
    },
    human_decisions: [],
    specs: [],
    designs: [],
    proposals: [],
    scorecards: [],
    meeting: { transcript: [], agenda: [], consensus: [], open_issues: [] },
    round_open_questions: [],
    artifacts: [
      {
        artifact_id: 'IDEA-001',
        kind: 'idea',
        version: 1,
        status: 'draft',
        source_revision: 3,
        input_artifacts: [],
        validation_result: [],
      },
    ],
  },
}

export const ideaArtifactDocument: RequirementArtifactDocument = {
  artifact: {
    artifact_id: 'IDEA-001',
    kind: 'idea',
    version: 1,
    status: 'draft',
    source_revision: 3,
    input_artifacts: [],
    validation_result: [],
  },
  content: '# 想法 IDEA-001\n\n课程管理系统',
  structured_data: {
    brief,
    raw_idea: '课程管理系统',
    ruling: null,
    supplements: [],
  },
  editable: null,
  mode: 'mock',
}
