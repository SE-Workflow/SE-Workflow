import type { OrchestrationReportData } from '../../api/orchestrationReport'

// Generated from the course demo plan and the report data endpoint contract.
export const orchestrationReportFixture = {
  "plan": {
    "schema_version": 1,
    "requirement": "每日待办",
    "policy": "heft",
    "edges": [
      {
        "from": "T01",
        "to": "T02",
        "kind": "dependency",
        "label": "",
        "critical": false,
        "essential": true
      },
      {
        "from": "T01",
        "to": "T03",
        "kind": "dependency",
        "label": "",
        "critical": false,
        "essential": true
      },
      {
        "from": "T01",
        "to": "T04",
        "kind": "dependency",
        "label": "",
        "critical": false,
        "essential": true
      },
      {
        "from": "T01",
        "to": "T05",
        "kind": "dependency",
        "label": "",
        "critical": false,
        "essential": true
      },
      {
        "from": "T01",
        "to": "T06",
        "kind": "dependency",
        "label": "",
        "critical": true,
        "essential": true
      },
      {
        "from": "T01",
        "to": "T07",
        "kind": "dependency",
        "label": "",
        "critical": false,
        "essential": true
      },
      {
        "from": "T01",
        "to": "T10",
        "kind": "dependency",
        "label": "",
        "critical": false,
        "essential": false
      },
      {
        "from": "T02",
        "to": "T08",
        "kind": "dependency",
        "label": "",
        "critical": false,
        "essential": false
      },
      {
        "from": "T02",
        "to": "T09",
        "kind": "dependency",
        "label": "",
        "critical": false,
        "essential": false
      },
      {
        "from": "T02",
        "to": "T10",
        "kind": "dependency",
        "label": "",
        "critical": false,
        "essential": false
      },
      {
        "from": "T03",
        "to": "T08",
        "kind": "dependency",
        "label": "",
        "critical": false,
        "essential": false
      },
      {
        "from": "T03",
        "to": "T09",
        "kind": "dependency",
        "label": "",
        "critical": false,
        "essential": false
      },
      {
        "from": "T03",
        "to": "T10",
        "kind": "dependency",
        "label": "",
        "critical": false,
        "essential": false
      },
      {
        "from": "T04",
        "to": "T08",
        "kind": "dependency",
        "label": "",
        "critical": false,
        "essential": false
      },
      {
        "from": "T04",
        "to": "T09",
        "kind": "dependency",
        "label": "",
        "critical": false,
        "essential": false
      },
      {
        "from": "T04",
        "to": "T10",
        "kind": "dependency",
        "label": "",
        "critical": false,
        "essential": false
      },
      {
        "from": "T05",
        "to": "T09",
        "kind": "dependency",
        "label": "",
        "critical": false,
        "essential": false
      },
      {
        "from": "T05",
        "to": "T10",
        "kind": "dependency",
        "label": "",
        "critical": false,
        "essential": false
      },
      {
        "from": "T06",
        "to": "T09",
        "kind": "dependency",
        "label": "",
        "critical": false,
        "essential": false
      },
      {
        "from": "T06",
        "to": "T10",
        "kind": "dependency",
        "label": "",
        "critical": false,
        "essential": false
      },
      {
        "from": "T07",
        "to": "T08",
        "kind": "dependency",
        "label": "",
        "critical": false,
        "essential": true
      },
      {
        "from": "T07",
        "to": "T09",
        "kind": "dependency",
        "label": "",
        "critical": true,
        "essential": true
      },
      {
        "from": "T07",
        "to": "T10",
        "kind": "dependency",
        "label": "",
        "critical": false,
        "essential": true
      },
      {
        "from": "T08",
        "to": "T11",
        "kind": "dependency",
        "label": "",
        "critical": false,
        "essential": false
      },
      {
        "from": "T09",
        "to": "T11",
        "kind": "dependency",
        "label": "",
        "critical": true,
        "essential": true
      },
      {
        "from": "T10",
        "to": "T11",
        "kind": "dependency",
        "label": "",
        "critical": false,
        "essential": false
      }
    ],
    "assignments": [
      {
        "task_id": "T01",
        "agent_id": "backend",
        "start": 0.0,
        "finish": 5.56,
        "score": {
          "agent_id": "backend",
          "est": 0.0,
          "eft": 5.56,
          "skill_score": 0.6,
          "locality_score": 0.25,
          "balance_score": 1.0,
          "cost": 5.562,
          "cost_score": 1.0,
          "eft_score": 1.0,
          "total_score": 0.8075,
          "reasons": [
            "符合业务先验 Agent（LLM 偏好或任务分解建议）"
          ]
        },
        "source": "heft",
        "overridden": false,
        "override_reason": "",
        "data_ready": 0.0,
        "agent_ready_at": 0.0,
        "duration": 5.56,
        "wait_reason": "",
        "wait_kind": "",
        "owner_role": "后端接口工程师",
        "requirement_ids": [],
        "acceptance_ids": []
      },
      {
        "task_id": "T02",
        "agent_id": "backend",
        "start": 5.56,
        "finish": 6.56,
        "score": {
          "agent_id": "backend",
          "est": 5.56,
          "eft": 6.56,
          "skill_score": 0.6,
          "locality_score": 0.85,
          "balance_score": 0.0,
          "cost": 1.0,
          "cost_score": 1.0,
          "eft_score": 1.0,
          "total_score": 0.7975,
          "reasons": [
            "1/1 个前置同 Agent，省去交接",
            "符合业务先验 Agent（LLM 偏好或任务分解建议）"
          ]
        },
        "source": "heft",
        "overridden": false,
        "override_reason": "",
        "data_ready": 5.56,
        "agent_ready_at": 5.56,
        "duration": 1.0,
        "wait_reason": "",
        "wait_kind": "",
        "owner_role": "后端核心工程师",
        "requirement_ids": [
          "FR-001"
        ],
        "acceptance_ids": []
      },
      {
        "task_id": "T03",
        "agent_id": "backend",
        "start": 5.56,
        "finish": 6.56,
        "score": {
          "agent_id": "backend",
          "est": 5.56,
          "eft": 6.56,
          "skill_score": 0.6,
          "locality_score": 1.0,
          "balance_score": 0.0,
          "cost": 1.0,
          "cost_score": 1.0,
          "eft_score": 1.0,
          "total_score": 0.82,
          "reasons": [
            "1/1 个前置同 Agent，省去交接",
            "符合业务先验 Agent（LLM 偏好或任务分解建议）",
            "同模块「核心实现」已有 1 个任务在该 Agent"
          ]
        },
        "source": "heft",
        "overridden": false,
        "override_reason": "",
        "data_ready": 5.56,
        "agent_ready_at": 5.56,
        "duration": 1.0,
        "wait_reason": "",
        "wait_kind": "",
        "owner_role": "后端核心工程师",
        "requirement_ids": [
          "FR-002"
        ],
        "acceptance_ids": []
      },
      {
        "task_id": "T04",
        "agent_id": "backend",
        "start": 5.56,
        "finish": 6.56,
        "score": {
          "agent_id": "backend",
          "est": 5.56,
          "eft": 6.56,
          "skill_score": 0.6,
          "locality_score": 1.0,
          "balance_score": 0.0,
          "cost": 1.0,
          "cost_score": 1.0,
          "eft_score": 1.0,
          "total_score": 0.82,
          "reasons": [
            "1/1 个前置同 Agent，省去交接",
            "符合业务先验 Agent（LLM 偏好或任务分解建议）",
            "同模块「核心实现」已有 2 个任务在该 Agent"
          ]
        },
        "source": "heft",
        "overridden": false,
        "override_reason": "",
        "data_ready": 5.56,
        "agent_ready_at": 5.56,
        "duration": 1.0,
        "wait_reason": "",
        "wait_kind": "",
        "owner_role": "后端核心工程师",
        "requirement_ids": [
          "FR-003"
        ],
        "acceptance_ids": []
      },
      {
        "task_id": "T06",
        "agent_id": "backend",
        "start": 5.56,
        "finish": 6.56,
        "score": {
          "agent_id": "backend",
          "est": 5.56,
          "eft": 6.56,
          "skill_score": 0.6,
          "locality_score": 1.0,
          "balance_score": 0.0,
          "cost": 1.0,
          "cost_score": 1.0,
          "eft_score": 1.0,
          "total_score": 0.82,
          "reasons": [
            "1/1 个前置同 Agent，省去交接",
            "符合业务先验 Agent（LLM 偏好或任务分解建议）",
            "同模块「核心实现」已有 3 个任务在该 Agent"
          ]
        },
        "source": "heft",
        "overridden": false,
        "override_reason": "",
        "data_ready": 5.56,
        "agent_ready_at": 5.56,
        "duration": 1.0,
        "wait_reason": "",
        "wait_kind": "",
        "owner_role": "后端核心工程师",
        "requirement_ids": [
          "NFR-001"
        ],
        "acceptance_ids": []
      },
      {
        "task_id": "T05",
        "agent_id": "data",
        "start": 6.06,
        "finish": 7.06,
        "score": {
          "agent_id": "data",
          "est": 6.06,
          "eft": 7.06,
          "skill_score": 0.6,
          "locality_score": 0.25,
          "balance_score": 1.0,
          "cost": 1.0,
          "cost_score": 1.0,
          "eft_score": 1.0,
          "total_score": 0.8075,
          "reasons": [
            "符合业务先验 Agent（LLM 偏好或任务分解建议）"
          ]
        },
        "source": "heft",
        "overridden": false,
        "override_reason": "",
        "data_ready": 6.06,
        "agent_ready_at": 6.06,
        "duration": 1.0,
        "wait_reason": "",
        "wait_kind": "",
        "owner_role": "数据工程师",
        "requirement_ids": [
          "FR-004"
        ],
        "acceptance_ids": []
      },
      {
        "task_id": "T07",
        "agent_id": "backend",
        "start": 6.56,
        "finish": 7.56,
        "score": {
          "agent_id": "backend",
          "est": 6.56,
          "eft": 7.56,
          "skill_score": 0.6,
          "locality_score": 1.0,
          "balance_score": 1.0,
          "cost": 1.0,
          "cost_score": 1.0,
          "eft_score": 1.0,
          "total_score": 0.92,
          "reasons": [
            "1/1 个前置同 Agent，省去交接",
            "符合业务先验 Agent（LLM 偏好或任务分解建议）",
            "同模块「核心实现」已有 4 个任务在该 Agent"
          ]
        },
        "source": "heft",
        "overridden": false,
        "override_reason": "",
        "data_ready": 5.56,
        "agent_ready_at": 6.56,
        "duration": 1.0,
        "wait_reason": "并发槽已满（已占 4/4）",
        "wait_kind": "capacity",
        "owner_role": "后端核心工程师",
        "requirement_ids": [
          "FR-005"
        ],
        "acceptance_ids": []
      },
      {
        "task_id": "T09",
        "agent_id": "qa",
        "start": 8.06,
        "finish": 12.56,
        "score": {
          "agent_id": "qa",
          "est": 8.06,
          "eft": 12.56,
          "skill_score": 0.6,
          "locality_score": 0.25,
          "balance_score": 1.0,
          "cost": 4.5,
          "cost_score": 1.0,
          "eft_score": 1.0,
          "total_score": 0.8075,
          "reasons": [
            "符合业务先验 Agent（LLM 偏好或任务分解建议）"
          ]
        },
        "source": "heft",
        "overridden": false,
        "override_reason": "",
        "data_ready": 8.06,
        "agent_ready_at": 8.06,
        "duration": 4.5,
        "wait_reason": "",
        "wait_kind": "",
        "owner_role": "测试工程师",
        "requirement_ids": [
          "FR-001",
          "FR-002",
          "FR-003",
          "FR-004",
          "FR-005",
          "NFR-001"
        ],
        "acceptance_ids": [
          "AC-FR-001-01",
          "AC-FR-002-01",
          "AC-FR-003-01",
          "AC-FR-004-01",
          "AC-NFR-001-01"
        ]
      },
      {
        "task_id": "T08",
        "agent_id": "qa",
        "start": 8.06,
        "finish": 9.56,
        "score": {
          "agent_id": "qa",
          "est": 8.06,
          "eft": 9.56,
          "skill_score": 0.6,
          "locality_score": 0.4,
          "balance_score": 1.0,
          "cost": 1.5,
          "cost_score": 1.0,
          "eft_score": 1.0,
          "total_score": 0.83,
          "reasons": [
            "符合业务先验 Agent（LLM 偏好或任务分解建议）",
            "同模块「测试与验证」已有 1 个任务在该 Agent"
          ]
        },
        "source": "heft",
        "overridden": false,
        "override_reason": "",
        "data_ready": 8.06,
        "agent_ready_at": 8.06,
        "duration": 1.5,
        "wait_reason": "",
        "wait_kind": "",
        "owner_role": "测试工程师",
        "requirement_ids": [
          "FR-005"
        ],
        "acceptance_ids": [
          "AC-FR-005-01"
        ]
      },
      {
        "task_id": "T10",
        "agent_id": "pm",
        "start": 8.06,
        "finish": 10.19,
        "score": {
          "agent_id": "pm",
          "est": 8.06,
          "eft": 10.19,
          "skill_score": 0.6,
          "locality_score": 0.25,
          "balance_score": 1.0,
          "cost": 2.125,
          "cost_score": 1.0,
          "eft_score": 1.0,
          "total_score": 0.8075,
          "reasons": [
            "符合业务先验 Agent（LLM 偏好或任务分解建议）"
          ]
        },
        "source": "heft",
        "overridden": false,
        "override_reason": "",
        "data_ready": 8.06,
        "agent_ready_at": 8.06,
        "duration": 2.12,
        "wait_reason": "",
        "wait_kind": "",
        "owner_role": "文档工程师",
        "requirement_ids": [],
        "acceptance_ids": []
      },
      {
        "task_id": "T11",
        "agent_id": "devops",
        "start": 13.06,
        "finish": 15.19,
        "score": {
          "agent_id": "devops",
          "est": 13.06,
          "eft": 15.19,
          "skill_score": 0.6,
          "locality_score": 0.25,
          "balance_score": 1.0,
          "cost": 2.125,
          "cost_score": 1.0,
          "eft_score": 1.0,
          "total_score": 0.8075,
          "reasons": [
            "符合业务先验 Agent（LLM 偏好或任务分解建议）"
          ]
        },
        "source": "heft",
        "overridden": false,
        "override_reason": "",
        "data_ready": 13.06,
        "agent_ready_at": 13.06,
        "duration": 2.12,
        "wait_reason": "",
        "wait_kind": "",
        "owner_role": "运维发布工程师",
        "requirement_ids": [],
        "acceptance_ids": []
      }
    ],
    "stages": [
      {
        "level": 0,
        "name": "阶段 1",
        "nodes": [
          "T01"
        ],
        "parallel": false,
        "effort": 5.6,
        "start": 0.0,
        "finish": 5.56,
        "peak": 1,
        "waiting": 0
      },
      {
        "level": 1,
        "name": "阶段 2",
        "nodes": [
          "T02",
          "T03",
          "T04",
          "T05",
          "T06",
          "T07"
        ],
        "parallel": true,
        "effort": 6.0,
        "start": 5.56,
        "finish": 7.56,
        "peak": 5,
        "waiting": 1
      },
      {
        "level": 2,
        "name": "阶段 3",
        "nodes": [
          "T08",
          "T09",
          "T10"
        ],
        "parallel": true,
        "effort": 8.1,
        "start": 8.06,
        "finish": 12.56,
        "peak": 3,
        "waiting": 0
      },
      {
        "level": 3,
        "name": "阶段 4",
        "nodes": [
          "T11"
        ],
        "parallel": false,
        "effort": 2.1,
        "start": 13.06,
        "finish": 15.19,
        "peak": 1,
        "waiting": 0
      }
    ],
    "parallel_groups": [
      {
        "name": "阶段 2 · 同层并发 5",
        "nodes": [
          "T02",
          "T03",
          "T04",
          "T05",
          "T06",
          "T07"
        ],
        "level": 1
      },
      {
        "name": "阶段 3 · 同层并发 3",
        "nodes": [
          "T08",
          "T09",
          "T10"
        ],
        "level": 2
      }
    ],
    "timeline": {
      "pm": [
        {
          "task_id": "T10",
          "start": 8.06,
          "finish": 10.19,
          "resources": {},
          "data_ready": 8.06,
          "wait_reason": "",
          "wait_kind": ""
        }
      ],
      "ux": [],
      "architect": [],
      "backend": [
        {
          "task_id": "T01",
          "start": 0.0,
          "finish": 5.56,
          "resources": {},
          "data_ready": 0.0,
          "wait_reason": "",
          "wait_kind": ""
        },
        {
          "task_id": "T02",
          "start": 5.56,
          "finish": 6.56,
          "resources": {},
          "data_ready": 5.56,
          "wait_reason": "",
          "wait_kind": ""
        },
        {
          "task_id": "T03",
          "start": 5.56,
          "finish": 6.56,
          "resources": {},
          "data_ready": 5.56,
          "wait_reason": "",
          "wait_kind": ""
        },
        {
          "task_id": "T04",
          "start": 5.56,
          "finish": 6.56,
          "resources": {},
          "data_ready": 5.56,
          "wait_reason": "",
          "wait_kind": ""
        },
        {
          "task_id": "T06",
          "start": 5.56,
          "finish": 6.56,
          "resources": {},
          "data_ready": 5.56,
          "wait_reason": "",
          "wait_kind": ""
        },
        {
          "task_id": "T07",
          "start": 6.56,
          "finish": 7.56,
          "resources": {},
          "data_ready": 5.56,
          "wait_reason": "并发槽已满（已占 4/4）",
          "wait_kind": "capacity"
        }
      ],
      "frontend": [],
      "mobile": [],
      "data": [
        {
          "task_id": "T05",
          "start": 6.06,
          "finish": 7.06,
          "resources": {},
          "data_ready": 6.06,
          "wait_reason": "",
          "wait_kind": ""
        }
      ],
      "ai": [],
      "security": [],
      "qa": [
        {
          "task_id": "T09",
          "start": 8.06,
          "finish": 12.56,
          "resources": {},
          "data_ready": 8.06,
          "wait_reason": "",
          "wait_kind": ""
        },
        {
          "task_id": "T08",
          "start": 8.06,
          "finish": 9.56,
          "resources": {},
          "data_ready": 8.06,
          "wait_reason": "",
          "wait_kind": ""
        }
      ],
      "devops": [
        {
          "task_id": "T11",
          "start": 13.06,
          "finish": 15.19,
          "resources": {},
          "data_ready": 13.06,
          "wait_reason": "",
          "wait_kind": ""
        }
      ],
      "ops": []
    },
    "metrics": {
      "makespan": 15.19,
      "critical_path_length": 15.19,
      "total_effort": 21.8,
      "agent_stats": {
        "pm": {
          "tasks": 1,
          "effort": 2.1,
          "busy_time": 2.12,
          "allocated_time": 2.12,
          "utilization": 0.14,
          "slot_utilization": 0.035,
          "capacity": 4
        },
        "ux": {
          "tasks": 0,
          "effort": 0,
          "busy_time": 0.0,
          "allocated_time": 0,
          "utilization": 0.0,
          "slot_utilization": 0.0,
          "capacity": 4
        },
        "architect": {
          "tasks": 0,
          "effort": 0,
          "busy_time": 0.0,
          "allocated_time": 0,
          "utilization": 0.0,
          "slot_utilization": 0.0,
          "capacity": 4
        },
        "backend": {
          "tasks": 6,
          "effort": 10.6,
          "busy_time": 7.56,
          "allocated_time": 10.56,
          "utilization": 0.498,
          "slot_utilization": 0.174,
          "capacity": 4
        },
        "frontend": {
          "tasks": 0,
          "effort": 0,
          "busy_time": 0.0,
          "allocated_time": 0,
          "utilization": 0.0,
          "slot_utilization": 0.0,
          "capacity": 4
        },
        "mobile": {
          "tasks": 0,
          "effort": 0,
          "busy_time": 0.0,
          "allocated_time": 0,
          "utilization": 0.0,
          "slot_utilization": 0.0,
          "capacity": 4
        },
        "data": {
          "tasks": 1,
          "effort": 1.0,
          "busy_time": 1.0,
          "allocated_time": 1.0,
          "utilization": 0.066,
          "slot_utilization": 0.016,
          "capacity": 4
        },
        "ai": {
          "tasks": 0,
          "effort": 0,
          "busy_time": 0.0,
          "allocated_time": 0,
          "utilization": 0.0,
          "slot_utilization": 0.0,
          "capacity": 4
        },
        "security": {
          "tasks": 0,
          "effort": 0,
          "busy_time": 0.0,
          "allocated_time": 0,
          "utilization": 0.0,
          "slot_utilization": 0.0,
          "capacity": 4
        },
        "qa": {
          "tasks": 2,
          "effort": 6.0,
          "busy_time": 4.5,
          "allocated_time": 6.0,
          "utilization": 0.296,
          "slot_utilization": 0.099,
          "capacity": 4
        },
        "devops": {
          "tasks": 1,
          "effort": 2.1,
          "busy_time": 2.12,
          "allocated_time": 2.12,
          "utilization": 0.14,
          "slot_utilization": 0.035,
          "capacity": 4
        },
        "ops": {
          "tasks": 0,
          "effort": 0,
          "busy_time": 0.0,
          "allocated_time": 0,
          "utilization": 0.0,
          "slot_utilization": 0.0,
          "capacity": 4
        }
      },
      "utilization": {
        "mean": 0.095,
        "mean_all": 0.095,
        "mean_engaged": 0.228,
        "min": 0.0,
        "max": 0.498,
        "spread": 0.498,
        "agents_total": 12,
        "agents_engaged": 5,
        "agents_idle": 7
      },
      "capacity_utilization": {
        "mean": 0.03,
        "min": 0.0,
        "max": 0.174
      },
      "load_balance": {
        "cv": 0.6774,
        "cv_all": 1.5815,
        "gini": 0.7325,
        "basis": "engaged_agents"
      },
      "parallelism": {
        "avg_parallelism": 1.44,
        "avg_concurrency": 1.44,
        "workload_intensity": 1.44,
        "parallel_ratio": 0.818,
        "parallel_time_ratio": 0.239,
        "parallel_time": 3.62,
        "peak_concurrency": 5,
        "parallel_tasks": 9,
        "critical_tasks": 5,
        "critical_links": 4
      },
      "deadlines": {
        "total": 0,
        "late": 0,
        "details": []
      },
      "cost": {
        "total": 21.81,
        "by_agent": {
          "backend": 10.56,
          "data": 1.0,
          "qa": 6.0,
          "pm": 2.12,
          "devops": 2.12
        }
      },
      "health_score": 0.279
    },
    "critical_path": [
      "T01",
      "T06",
      "T07",
      "T09",
      "T11"
    ],
    "critical_links": [
      {
        "from": "T01",
        "to": "T06",
        "type": "dependency",
        "wait": 0.0
      },
      {
        "from": "T06",
        "to": "T07",
        "type": "resource",
        "wait": 0.0
      },
      {
        "from": "T07",
        "to": "T09",
        "type": "dependency",
        "wait": 0.5
      },
      {
        "from": "T09",
        "to": "T11",
        "type": "dependency",
        "wait": 0.5
      }
    ],
    "warnings": [],
    "float_analysis": {
      "T01": {
        "es": 0.0,
        "ef": 5.562,
        "ls": 0.0,
        "lf": 5.562,
        "tf": 0.0,
        "ff": 0.0,
        "is_critical": true,
        "actual_start": 0.0,
        "actual_finish": 5.56,
        "actual_duration": 5.56,
        "start_delta": 0.0,
        "finish_delta": 0.0,
        "schedule_free_float": 0.0,
        "deadline": null,
        "deadline_slack": null,
        "is_late": false,
        "status": "on_schedule",
        "wait_kind": "",
        "wait_reason": "",
        "schedule_critical": true
      },
      "T02": {
        "es": 5.562,
        "ef": 6.562,
        "ls": 5.562,
        "lf": 6.562,
        "tf": 0.0,
        "ff": 0.0,
        "is_critical": true,
        "actual_start": 5.56,
        "actual_finish": 6.56,
        "actual_duration": 1.0,
        "start_delta": 0.0,
        "finish_delta": 0.0,
        "schedule_free_float": 1.0,
        "deadline": null,
        "deadline_slack": null,
        "is_late": false,
        "status": "on_schedule",
        "wait_kind": "",
        "wait_reason": "",
        "schedule_critical": false
      },
      "T03": {
        "es": 5.562,
        "ef": 6.562,
        "ls": 5.562,
        "lf": 6.562,
        "tf": 0.0,
        "ff": 0.0,
        "is_critical": true,
        "actual_start": 5.56,
        "actual_finish": 6.56,
        "actual_duration": 1.0,
        "start_delta": 0.0,
        "finish_delta": 0.0,
        "schedule_free_float": 1.0,
        "deadline": null,
        "deadline_slack": null,
        "is_late": false,
        "status": "on_schedule",
        "wait_kind": "",
        "wait_reason": "",
        "schedule_critical": false
      },
      "T04": {
        "es": 5.562,
        "ef": 6.562,
        "ls": 5.562,
        "lf": 6.562,
        "tf": 0.0,
        "ff": 0.0,
        "is_critical": true,
        "actual_start": 5.56,
        "actual_finish": 6.56,
        "actual_duration": 1.0,
        "start_delta": 0.0,
        "finish_delta": 0.0,
        "schedule_free_float": 1.0,
        "deadline": null,
        "deadline_slack": null,
        "is_late": false,
        "status": "on_schedule",
        "wait_kind": "",
        "wait_reason": "",
        "schedule_critical": false
      },
      "T05": {
        "es": 5.562,
        "ef": 6.562,
        "ls": 5.562,
        "lf": 6.562,
        "tf": 0.0,
        "ff": 0.0,
        "is_critical": true,
        "actual_start": 6.06,
        "actual_finish": 7.06,
        "actual_duration": 1.0,
        "start_delta": 0.5,
        "finish_delta": 0.5,
        "schedule_free_float": 0.5,
        "deadline": null,
        "deadline_slack": null,
        "is_late": false,
        "status": "on_schedule",
        "wait_kind": "",
        "wait_reason": "",
        "schedule_critical": false
      },
      "T06": {
        "es": 5.562,
        "ef": 6.562,
        "ls": 5.562,
        "lf": 6.562,
        "tf": 0.0,
        "ff": 0.0,
        "is_critical": true,
        "actual_start": 5.56,
        "actual_finish": 6.56,
        "actual_duration": 1.0,
        "start_delta": 0.0,
        "finish_delta": 0.0,
        "schedule_free_float": 1.0,
        "deadline": null,
        "deadline_slack": null,
        "is_late": false,
        "status": "on_schedule",
        "wait_kind": "",
        "wait_reason": "",
        "schedule_critical": true
      },
      "T07": {
        "es": 5.562,
        "ef": 6.562,
        "ls": 5.562,
        "lf": 6.562,
        "tf": 0.0,
        "ff": 0.0,
        "is_critical": true,
        "actual_start": 6.56,
        "actual_finish": 7.56,
        "actual_duration": 1.0,
        "start_delta": 1.0,
        "finish_delta": 1.0,
        "schedule_free_float": 0.0,
        "deadline": null,
        "deadline_slack": null,
        "is_late": false,
        "status": "resource_wait",
        "wait_kind": "capacity",
        "wait_reason": "并发槽已满（已占 4/4）",
        "schedule_critical": true
      },
      "T08": {
        "es": 6.562,
        "ef": 8.062,
        "ls": 9.562,
        "lf": 11.062,
        "tf": 3.0,
        "ff": 3.0,
        "is_critical": false,
        "actual_start": 8.06,
        "actual_finish": 9.56,
        "actual_duration": 1.5,
        "start_delta": 1.5,
        "finish_delta": 1.5,
        "schedule_free_float": 3.0,
        "deadline": null,
        "deadline_slack": null,
        "is_late": false,
        "status": "on_schedule",
        "wait_kind": "",
        "wait_reason": "",
        "schedule_critical": false
      },
      "T09": {
        "es": 6.562,
        "ef": 11.062,
        "ls": 6.562,
        "lf": 11.062,
        "tf": 0.0,
        "ff": 0.0,
        "is_critical": true,
        "actual_start": 8.06,
        "actual_finish": 12.56,
        "actual_duration": 4.5,
        "start_delta": 1.5,
        "finish_delta": 1.5,
        "schedule_free_float": 0.0,
        "deadline": null,
        "deadline_slack": null,
        "is_late": false,
        "status": "on_schedule",
        "wait_kind": "",
        "wait_reason": "",
        "schedule_critical": true
      },
      "T10": {
        "es": 6.562,
        "ef": 8.688,
        "ls": 8.938,
        "lf": 11.062,
        "tf": 2.375,
        "ff": 2.375,
        "is_critical": false,
        "actual_start": 8.06,
        "actual_finish": 10.19,
        "actual_duration": 2.12,
        "start_delta": 1.5,
        "finish_delta": 1.5,
        "schedule_free_float": 2.38,
        "deadline": null,
        "deadline_slack": null,
        "is_late": false,
        "status": "on_schedule",
        "wait_kind": "",
        "wait_reason": "",
        "schedule_critical": false
      },
      "T11": {
        "es": 11.062,
        "ef": 13.188,
        "ls": 11.062,
        "lf": 13.188,
        "tf": 0.0,
        "ff": 0.0,
        "is_critical": true,
        "actual_start": 13.06,
        "actual_finish": 15.19,
        "actual_duration": 2.12,
        "start_delta": 2.0,
        "finish_delta": 2.0,
        "schedule_free_float": 0.0,
        "deadline": null,
        "deadline_slack": null,
        "is_late": false,
        "status": "on_schedule",
        "wait_kind": "",
        "wait_reason": "",
        "schedule_critical": true
      }
    },
    "meta": {
      "mode": "algorithmic",
      "requested_mode": "algorithmic",
      "llm_degraded": false,
      "degraded_reason": "",
      "summary": "确定性算法编排（HEFT）",
      "duration_ms": 3,
      "llm_attempts": 0,
      "schema_version": "orchestrator/1.0",
      "config": {
        "weights": {
          "eft": 0.55,
          "skill": 0.2,
          "locality": 0.15,
          "balance": 0.1,
          "cost": 0.0
        },
        "min_skill_score": 0.35,
        "communication_cost": 0.5,
        "network": null,
        "suggestion_tolerance": 0.15,
        "honor_suggestion": true,
        "fail_open": true,
        "enforce_deadline": false,
        "reduce_edges": false,
        "stage_name_prefix": "阶段"
      },
      "agent_profiles": [
        {
          "id": "pm",
          "name": "PM Agent",
          "role": "需求澄清、范围管理、验收把关",
          "color": "#6366f1",
          "icon": "🧭",
          "skills": [
            "project-management",
            "requirements",
            "acceptance-gate"
          ],
          "skill_aliases": [],
          "capacity": 4,
          "efficiency": 1.0,
          "cost_weight": 1.0,
          "enabled": true,
          "available_from": 0.0,
          "resource_capacity": {
            "cpu": 4.0
          }
        },
        {
          "id": "ux",
          "name": "UX Agent",
          "role": "信息架构、交互流程与视觉规范",
          "color": "#ec4899",
          "icon": "🎨",
          "skills": [
            "ux-design",
            "interaction-design",
            "visual-design"
          ],
          "skill_aliases": [],
          "capacity": 4,
          "efficiency": 1.0,
          "cost_weight": 1.0,
          "enabled": true,
          "available_from": 0.0,
          "resource_capacity": {
            "cpu": 4.0
          }
        },
        {
          "id": "architect",
          "name": "Architect Agent",
          "role": "总体架构、技术选型、接口契约",
          "color": "#f59e0b",
          "icon": "🏗️",
          "skills": [
            "architecture",
            "api-contract",
            "tech-selection"
          ],
          "skill_aliases": [],
          "capacity": 4,
          "efficiency": 1.0,
          "cost_weight": 1.0,
          "enabled": true,
          "available_from": 0.0,
          "resource_capacity": {
            "cpu": 4.0
          }
        },
        {
          "id": "backend",
          "name": "Backend Agent",
          "role": "服务端业务逻辑、接口与数据层",
          "color": "#10b981",
          "icon": "⚙️",
          "skills": [
            "backend",
            "business-logic",
            "database",
            "api"
          ],
          "skill_aliases": [],
          "capacity": 4,
          "efficiency": 1.0,
          "cost_weight": 1.0,
          "enabled": true,
          "available_from": 0.0,
          "resource_capacity": {
            "cpu": 4.0
          }
        },
        {
          "id": "frontend",
          "name": "Frontend Agent",
          "role": "Web 前端、组件与交互实现",
          "color": "#3b82f6",
          "icon": "🖥️",
          "skills": [
            "frontend",
            "web-ui",
            "components"
          ],
          "skill_aliases": [],
          "capacity": 4,
          "efficiency": 1.0,
          "cost_weight": 1.0,
          "enabled": true,
          "available_from": 0.0,
          "resource_capacity": {
            "cpu": 4.0
          }
        },
        {
          "id": "mobile",
          "name": "Mobile Agent",
          "role": "iOS / Android / 小程序客户端",
          "color": "#8b5cf6",
          "icon": "📱",
          "skills": [
            "mobile",
            "ios",
            "android",
            "miniprogram"
          ],
          "skill_aliases": [],
          "capacity": 4,
          "efficiency": 1.0,
          "cost_weight": 1.0,
          "enabled": true,
          "available_from": 0.0,
          "resource_capacity": {
            "cpu": 4.0
          }
        },
        {
          "id": "data",
          "name": "Data Agent",
          "role": "数据模型、指标、推荐与实验",
          "color": "#14b8a6",
          "icon": "📊",
          "skills": [
            "data-modeling",
            "analytics",
            "metrics",
            "recommendation"
          ],
          "skill_aliases": [],
          "capacity": 4,
          "efficiency": 1.0,
          "cost_weight": 1.0,
          "enabled": true,
          "available_from": 0.0,
          "resource_capacity": {
            "cpu": 4.0
          }
        },
        {
          "id": "ai",
          "name": "AI Agent",
          "role": "模型接入、RAG、Agent 编排与评测",
          "color": "#a855f7",
          "icon": "🤖",
          "skills": [
            "ml",
            "rag",
            "model-integration"
          ],
          "skill_aliases": [],
          "capacity": 4,
          "efficiency": 1.0,
          "cost_weight": 1.0,
          "enabled": true,
          "available_from": 0.0,
          "resource_capacity": {
            "cpu": 4.0
          }
        },
        {
          "id": "security",
          "name": "Security Agent",
          "role": "安全、风控、隐私与合规",
          "color": "#0ea5e9",
          "icon": "🛡️",
          "skills": [
            "security",
            "risk-control",
            "compliance",
            "privacy"
          ],
          "skill_aliases": [],
          "capacity": 4,
          "efficiency": 1.0,
          "cost_weight": 1.0,
          "enabled": true,
          "available_from": 0.0,
          "resource_capacity": {
            "cpu": 4.0
          }
        },
        {
          "id": "qa",
          "name": "QA Agent",
          "role": "测试设计、自动化、质量收口",
          "color": "#ef4444",
          "icon": "🧪",
          "skills": [
            "testing",
            "test-automation",
            "quality"
          ],
          "skill_aliases": [],
          "capacity": 4,
          "efficiency": 1.0,
          "cost_weight": 1.0,
          "enabled": true,
          "available_from": 0.0,
          "resource_capacity": {
            "cpu": 4.0
          }
        },
        {
          "id": "devops",
          "name": "DevOps Agent",
          "role": "环境、CI/CD、监控与发布",
          "color": "#64748b",
          "icon": "🚀",
          "skills": [
            "devops",
            "ci-cd",
            "monitoring",
            "release"
          ],
          "skill_aliases": [],
          "capacity": 4,
          "efficiency": 1.0,
          "cost_weight": 1.0,
          "enabled": true,
          "available_from": 0.0,
          "resource_capacity": {
            "cpu": 4.0
          }
        },
        {
          "id": "ops",
          "name": "Ops Agent",
          "role": "运营配置、内容管理与数据看板",
          "color": "#f97316",
          "icon": "📈",
          "skills": [
            "operations",
            "content-management",
            "dashboard"
          ],
          "skill_aliases": [],
          "capacity": 4,
          "efficiency": 1.0,
          "cost_weight": 1.0,
          "enabled": true,
          "available_from": 0.0,
          "resource_capacity": {
            "cpu": 4.0
          }
        }
      ],
      "critical_path_basis": "resource_constrained_schedule",
      "float_basis": "CPM_without_resources"
    }
  },
  "tasks": {
    "T01": {
      "id": "T01",
      "name": "设计工作包：每日待办首版规格（2 个子项）",
      "description": "合并设计子项：总体设计：架构基线、组件边界与需求映射；设计 需求：接口、状态与数据契约",
      "module": "接口与契约",
      "priority": "P0",
      "effort": 5.5625,
      "acceptance": "",
      "suggested_agent": "backend",
      "required_skills": [],
      "resources": {},
      "release_time": 0.0,
      "deadline": null,
      "optimistic": null,
      "pessimistic": null,
      "cost": null,
      "wbs_code": ""
    },
    "T02": {
      "id": "T02",
      "name": "实现 FR-001：系统必须提供一个本地网页任务列表，支持新增、编辑和删除任务",
      "description": "实现需求 FR-001：系统必须提供一个本地网页任务列表，支持新增、编辑和删除任务；任务包含标题、备注、可选提醒时间和完成状态。。验收与完整原文见规格出处，不能以任务描述代替验收。",
      "module": "核心实现",
      "priority": "P0",
      "effort": 1.0,
      "acceptance": "任务列表能显示任务；创建后任务出现在列表中；编辑后标题、备注和提醒时间更新；删除后任务不再显示。",
      "suggested_agent": "backend",
      "required_skills": [],
      "resources": {},
      "release_time": 0.0,
      "deadline": null,
      "optimistic": null,
      "pessimistic": null,
      "cost": null,
      "wbs_code": ""
    },
    "T03": {
      "id": "T03",
      "name": "实现 FR-002：系统必须支持把任务勾选为已完成，并可以再次操作恢复未完成",
      "description": "实现需求 FR-002：系统必须支持把任务勾选为已完成，并可以再次操作恢复未完成；完成状态在刷新页面和重启应用后保持。。验收与完整原文见规格出处，不能以任务描述代替验收。",
      "module": "核心实现",
      "priority": "P0",
      "effort": 1.0,
      "acceptance": "勾选完成后任务显示已完成状态并持久化；再次操作可恢复未完成；刷新与重启后状态保持。",
      "suggested_agent": "backend",
      "required_skills": [],
      "resources": {},
      "release_time": 0.0,
      "deadline": null,
      "optimistic": null,
      "pessimistic": null,
      "cost": null,
      "wbs_code": ""
    },
    "T04": {
      "id": "T04",
      "name": "实现 FR-003：系统必须允许为每个任务保存一个一次性日期时间提醒",
      "description": "实现需求 FR-003：系统必须允许为每个任务保存一个一次性日期时间提醒。页面保持打开时，到达提醒时间应触发一次页内提醒，并在浏览器允许时发送浏览器通知；关闭页面期间不触发，重新打开页面后不补发已经过期的提醒；同一次提醒不得重复触发。。验收与完整原文见规格出处，不能以任务描述代替验收。",
      "module": "核心实现",
      "priority": "P0",
      "effort": 1.0,
      "acceptance": "任务可保存一个提醒时间；页面打开时到点只触发一次页内提醒并尝试浏览器通知；关闭页面不触发，重新打开不补发过期提醒。",
      "suggested_agent": "backend",
      "required_skills": [],
      "resources": {},
      "release_time": 0.0,
      "deadline": null,
      "optimistic": null,
      "pessimistic": null,
      "cost": null,
      "wbs_code": ""
    },
    "T05": {
      "id": "T05",
      "name": "实现 FR-004：系统必须使用 SQLite 持久化任务，应用重启后数据仍然存在",
      "description": "实现需求 FR-004：系统必须使用 SQLite 持久化任务，应用重启后数据仍然存在；应用固定运行在 http://127.0.0.1:5050，界面为中文。。验收与完整原文见规格出处，不能以任务描述代替验收。",
      "module": "数据与存储",
      "priority": "P1",
      "effort": 1.0,
      "acceptance": "应用可在 127.0.0.1:5050 打开中文页面；任务保存在 SQLite 文件，重启 Flask 进程后任务和完成状态仍在。",
      "suggested_agent": "data",
      "required_skills": [],
      "resources": {},
      "release_time": 0.0,
      "deadline": null,
      "optimistic": null,
      "pessimistic": null,
      "cost": null,
      "wbs_code": ""
    },
    "T06": {
      "id": "T06",
      "name": "实现 NFR-001：系统必须使用 Flask、SQLite 和原生…",
      "description": "实现需求 NFR-001：系统必须使用 Flask、SQLite 和原生 HTML、CSS、JavaScript，不依赖外部服务；不包含账号登录、多人协作、重复提醒、优先级、搜索或排序。。验收与完整原文见规格出处，不能以任务描述代替验收。",
      "module": "核心实现",
      "priority": "P0",
      "effort": 1.0,
      "acceptance": "项目仅使用 Flask、SQLite 与原生前端，不要求登录、不依赖外部服务，不包含重复提醒、优先级、搜索和排序。",
      "suggested_agent": "backend",
      "required_skills": [],
      "resources": {},
      "release_time": 0.0,
      "deadline": null,
      "optimistic": null,
      "pessimistic": null,
      "cost": null,
      "wbs_code": ""
    },
    "T07": {
      "id": "T07",
      "name": "实现 FR-005：项目必须提供 README、自动化测试和清晰的启动方式",
      "description": "项目必须提供 README、自动化测试和清晰的启动方式；自动化测试必须覆盖任务增删改、完成状态切换、SQLite 持久化以及页面打开时的提醒触发逻辑。",
      "module": "核心实现",
      "priority": "P1",
      "effort": 1.0,
      "acceptance": "README 提供启动步骤；python -m pytest -q 通过，覆盖增删改、完成切换、持久化和页面打开时的提醒逻辑。",
      "suggested_agent": "backend",
      "required_skills": [],
      "resources": {},
      "release_time": 0.0,
      "deadline": null,
      "optimistic": null,
      "pessimistic": null,
      "cost": null,
      "wbs_code": ""
    },
    "T08": {
      "id": "T08",
      "name": "验证 FR-005：项目必须提供 README、自动化测试和清晰的启动方式",
      "description": "实现需求 FR-005：项目必须提供 README、自动化测试和清晰的启动方式；自动化测试必须覆盖任务增删改、完成状态切换、SQLite 持久化以及页面打开时的提醒触发逻辑。。验收与完整原文见规格出处，不能以任务描述代替验收。",
      "module": "测试与验证",
      "priority": "P0",
      "effort": 1.5,
      "acceptance": "README 提供启动步骤；python -m pytest -q 通过，覆盖增删改、完成切换、持久化和页面打开时的提醒逻辑。",
      "suggested_agent": "qa",
      "required_skills": [],
      "resources": {},
      "release_time": 0.0,
      "deadline": null,
      "optimistic": null,
      "pessimistic": null,
      "cost": null,
      "wbs_code": ""
    },
    "T09": {
      "id": "T09",
      "name": "验证 需求：Test（6 条需求）",
      "description": "按 Test 方法验证 需求 的 6 条需求；逐条记录输入、预期/实际结果和证据链接：FR-001：Test。任务列表能显示任务；创建后任务出现在列表中；编辑后标题、备注和提醒时间更新；删除后任务不再显示。；FR-002：Test。勾选完成后任务显示已完成状态并持久化；再次操作可恢复未完成；刷新与重启后状态保持。；FR-003：Test。任务可保存一个提醒时间；页面打开时到点只触发一次页内提醒并尝试浏览器通知；关闭页面不触发，重新打开不补发过期提醒。；FR-004：Test。应用可在 127.0.0.1:5050 打开中文页面；任务保存在 SQLite 文件，重启 Flask 进程后任务和完成状态仍在。；FR-005：Test。README 提供启动步骤；python -m pytest -q 通过，覆盖增删改、完成切换、持久化和页面打开时的提醒逻辑。；NFR-001：Test。项目仅使用 Flask、SQLite 与原生前端，不要求登录、不依赖外部服务，不包含重复提醒、优先级、搜索和排序。",
      "module": "测试与验证",
      "priority": "P1",
      "effort": 4.5,
      "acceptance": "任务列表能显示任务；创建后任务出现在列表中；编辑后标题、备注和提醒时间更新；删除后任务不再显示。；勾选完成后任务显示已完成状态并持久化；再次操作可恢复未完成；刷新与重启后状态保持。；任务可保存一个提醒时间；页面打开时到点只触发一次页内提醒并尝试浏览器通知；关闭页面不触发，重新打开不补发过期提醒。；应用可在 127.0.0.1:5050 打开中文页面；任务保存在 SQLite 文件，重启 Flask 进程后任务和完成状态仍在。；README 提供启动步骤；python -m pytest -q 通过，覆盖增删改、完成切换、持久化和页面打开时的提醒逻辑。；项目仅使用 Flask、SQLite 与原",
      "suggested_agent": "qa",
      "required_skills": [],
      "resources": {},
      "release_time": 0.0,
      "deadline": null,
      "optimistic": null,
      "pessimistic": null,
      "cost": null,
      "wbs_code": ""
    },
    "T10": {
      "id": "T10",
      "name": "交付文档：安装、配置、接口与需求追溯说明",
      "description": "为 每日待办首版规格 编写可执行交付文档：安装/构建、配置项、外部接口、运行限制、错误处理、需求追溯索引和验证入口；文档必须能由未参与开发的人复现。",
      "module": "文档与可观测性",
      "priority": "P1",
      "effort": 2.125,
      "acceptance": "交付文档已写入工作区，包含安装/构建、配置项、外部接口、运行限制、错误处理和验证入口。；需求追溯索引与验证入口可用于复核；未参与开发的人可按文档在当前环境复现。",
      "suggested_agent": "pm",
      "required_skills": [],
      "resources": {},
      "release_time": 0.0,
      "deadline": null,
      "optimistic": null,
      "pessimistic": null,
      "cost": null,
      "wbs_code": ""
    },
    "T11": {
      "id": "T11",
      "name": "发布准备与验收基线",
      "description": "完成集成验证、需求覆盖核对、发布检查清单、版本与兼容性说明、回滚/回退条件和验收签字；发布前必须确认没有未关闭的 P0 需求或验证缺口。",
      "module": "发布与交付",
      "priority": "P0",
      "effort": 2.125,
      "acceptance": "集成验证与需求覆盖核对已完成，发布检查清单、版本与兼容性说明、回滚条件已写入工作区。；发布前没有未关闭的 P0 需求或验证缺口，并保留了可复核的验收记录。",
      "suggested_agent": "devops",
      "required_skills": [],
      "resources": {},
      "release_time": 0.0,
      "deadline": null,
      "optimistic": null,
      "pessimistic": null,
      "cost": null,
      "wbs_code": ""
    }
  },
  "agents": {
    "pm": {
      "id": "pm",
      "name": "PM Agent",
      "role": "需求澄清、范围管理、验收把关",
      "color": "#6366f1",
      "icon": "🧭",
      "capacity": 4,
      "efficiency": 1.0,
      "enabled": true,
      "resource_capacity": {
        "cpu": 4.0
      },
      "cost_weight": 1.0,
      "available_from": 0.0
    },
    "ux": {
      "id": "ux",
      "name": "UX Agent",
      "role": "信息架构、交互流程与视觉规范",
      "color": "#ec4899",
      "icon": "🎨",
      "capacity": 4,
      "efficiency": 1.0,
      "enabled": true,
      "resource_capacity": {
        "cpu": 4.0
      },
      "cost_weight": 1.0,
      "available_from": 0.0
    },
    "architect": {
      "id": "architect",
      "name": "Architect Agent",
      "role": "总体架构、技术选型、接口契约",
      "color": "#f59e0b",
      "icon": "🏗️",
      "capacity": 4,
      "efficiency": 1.0,
      "enabled": true,
      "resource_capacity": {
        "cpu": 4.0
      },
      "cost_weight": 1.0,
      "available_from": 0.0
    },
    "backend": {
      "id": "backend",
      "name": "Backend Agent",
      "role": "服务端业务逻辑、接口与数据层",
      "color": "#10b981",
      "icon": "⚙️",
      "capacity": 4,
      "efficiency": 1.0,
      "enabled": true,
      "resource_capacity": {
        "cpu": 4.0
      },
      "cost_weight": 1.0,
      "available_from": 0.0
    },
    "frontend": {
      "id": "frontend",
      "name": "Frontend Agent",
      "role": "Web 前端、组件与交互实现",
      "color": "#3b82f6",
      "icon": "🖥️",
      "capacity": 4,
      "efficiency": 1.0,
      "enabled": true,
      "resource_capacity": {
        "cpu": 4.0
      },
      "cost_weight": 1.0,
      "available_from": 0.0
    },
    "mobile": {
      "id": "mobile",
      "name": "Mobile Agent",
      "role": "iOS / Android / 小程序客户端",
      "color": "#8b5cf6",
      "icon": "📱",
      "capacity": 4,
      "efficiency": 1.0,
      "enabled": true,
      "resource_capacity": {
        "cpu": 4.0
      },
      "cost_weight": 1.0,
      "available_from": 0.0
    },
    "data": {
      "id": "data",
      "name": "Data Agent",
      "role": "数据模型、指标、推荐与实验",
      "color": "#14b8a6",
      "icon": "📊",
      "capacity": 4,
      "efficiency": 1.0,
      "enabled": true,
      "resource_capacity": {
        "cpu": 4.0
      },
      "cost_weight": 1.0,
      "available_from": 0.0
    },
    "ai": {
      "id": "ai",
      "name": "AI Agent",
      "role": "模型接入、RAG、Agent 编排与评测",
      "color": "#a855f7",
      "icon": "🤖",
      "capacity": 4,
      "efficiency": 1.0,
      "enabled": true,
      "resource_capacity": {
        "cpu": 4.0
      },
      "cost_weight": 1.0,
      "available_from": 0.0
    },
    "security": {
      "id": "security",
      "name": "Security Agent",
      "role": "安全、风控、隐私与合规",
      "color": "#0ea5e9",
      "icon": "🛡️",
      "capacity": 4,
      "efficiency": 1.0,
      "enabled": true,
      "resource_capacity": {
        "cpu": 4.0
      },
      "cost_weight": 1.0,
      "available_from": 0.0
    },
    "qa": {
      "id": "qa",
      "name": "QA Agent",
      "role": "测试设计、自动化、质量收口",
      "color": "#ef4444",
      "icon": "🧪",
      "capacity": 4,
      "efficiency": 1.0,
      "enabled": true,
      "resource_capacity": {
        "cpu": 4.0
      },
      "cost_weight": 1.0,
      "available_from": 0.0
    },
    "devops": {
      "id": "devops",
      "name": "DevOps Agent",
      "role": "环境、CI/CD、监控与发布",
      "color": "#64748b",
      "icon": "🚀",
      "capacity": 4,
      "efficiency": 1.0,
      "enabled": true,
      "resource_capacity": {
        "cpu": 4.0
      },
      "cost_weight": 1.0,
      "available_from": 0.0
    },
    "ops": {
      "id": "ops",
      "name": "Ops Agent",
      "role": "运营配置、内容管理与数据看板",
      "color": "#f97316",
      "icon": "📈",
      "capacity": 4,
      "efficiency": 1.0,
      "enabled": true,
      "resource_capacity": {
        "cpu": 4.0
      },
      "cost_weight": 1.0,
      "available_from": 0.0
    }
  },
  "extras": {
    "quality": null,
    "risk": null,
    "execution": null,
    "tradeoffs": null
  }
} as unknown as OrchestrationReportData
