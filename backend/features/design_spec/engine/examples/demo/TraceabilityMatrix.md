# 需求追溯矩阵

需求版本 SRS-001 · 有效需求行 100.0%

## 从需求查来源

| 需求 | 想法 | 议题 | 决策 | 人工裁决 | 方案 | 章节 | 评分卡 | 评审 | 验收 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| FR-001 | IDEA-001 | AG-001, AG-002, AG-003 | DEC-001, DEC-002, DEC-003 |  | SP-002 | A.core_functions, A.goals, A.scope_in | SC-002 | RV-002-business | AC-FR-001-01 |
| FR-002 | IDEA-001 | AG-002 | DEC-002 |  | SP-002 | A.core_functions | SC-002 |  | AC-FR-002-01 |
| FR-003 | IDEA-001 | AG-007, AG-008 | DEC-007, DEC-008 |  | SP-002 | A.acceptance, A.process | SC-002 | RV-002-user_experience | AC-FR-003-01 |
| FR-004 | IDEA-001 | AG-002, AG-008 | DEC-002, DEC-008 |  | SP-002 | A.acceptance, A.core_functions | SC-002 |  | AC-FR-004-01 |
| NFR-001 | IDEA-001 | AG-005 | DEC-005 |  | SP-002 | A.risks | SC-002 | RV-001-security, RV-002-security | AC-NFR-001-01 |
| NFR-002 | IDEA-001 | AG-004 | DEC-004 |  | SP-002 | A.architecture | SC-002 | RV-002-technical | AC-NFR-002-01 |
| NFR-003 | IDEA-001 | AG-007 | DEC-007 |  | SP-002 | A.process | SC-002 | RV-002-user_experience | AC-NFR-003-01 |
| NFR-004 | IDEA-001 | AG-006 | DEC-006 |  | SP-002 | A.cost_estimate | SC-002 | RV-002-cost | AC-NFR-004-01 |
| NFR-005 | IDEA-001 | AG-008 | DEC-008 |  | SP-002 | A.acceptance | SC-002 |  | AC-NFR-005-01 |
| NFR-006 | IDEA-001 | AG-002 | DEC-002 |  | SP-002 | A.core_functions | SC-002 |  | AC-NFR-006-01 |
| NFR-007 | IDEA-001 | AG-004 | DEC-004 |  | SP-002 | A.architecture | SC-002 | RV-002-technical | AC-NFR-007-01 |

## 从来源查需求

| 来源 | 需求编号 |
| --- | --- |
| AC-FR-001-01 | FR-001 |
| AC-FR-002-01 | FR-002 |
| AC-FR-003-01 | FR-003 |
| AC-FR-004-01 | FR-004 |
| AC-NFR-001-01 | NFR-001 |
| AC-NFR-002-01 | NFR-002 |
| AC-NFR-003-01 | NFR-003 |
| AC-NFR-004-01 | NFR-004 |
| AC-NFR-005-01 | NFR-005 |
| AC-NFR-006-01 | NFR-006 |
| AC-NFR-007-01 | NFR-007 |
| AG-001 | FR-001 |
| AG-002 | FR-001, FR-002, FR-004, NFR-006 |
| AG-003 | FR-001 |
| AG-004 | NFR-002, NFR-007 |
| AG-005 | NFR-001 |
| AG-006 | NFR-004 |
| AG-007 | FR-003, NFR-003 |
| AG-008 | FR-003, FR-004, NFR-005 |
| DEC-001 | FR-001 |
| DEC-002 | FR-001, FR-002, FR-004, NFR-006 |
| DEC-003 | FR-001 |
| DEC-004 | NFR-002, NFR-007 |
| DEC-005 | NFR-001 |
| DEC-006 | NFR-004 |
| DEC-007 | FR-003, NFR-003 |
| DEC-008 | FR-003, FR-004, NFR-005 |
| IDEA-001 | FR-001, FR-002, FR-003, FR-004, NFR-001, NFR-002, NFR-003, NFR-004, NFR-005, NFR-006, NFR-007 |
| RV-001-security | NFR-001 |
| RV-002-business | FR-001 |
| RV-002-cost | NFR-004 |
| RV-002-security | NFR-001 |
| RV-002-technical | NFR-002, NFR-007 |
| RV-002-user_experience | FR-003, NFR-003 |
| SC-002 | FR-001, FR-002, FR-003, FR-004, NFR-001, NFR-002, NFR-003, NFR-004, NFR-005, NFR-006, NFR-007 |
| SP-002 | FR-001, FR-002, FR-003, FR-004, NFR-001, NFR-002, NFR-003, NFR-004, NFR-005, NFR-006, NFR-007 |
| SP-002/A.acceptance | FR-003, FR-004, NFR-005 |
| SP-002/A.architecture | NFR-002, NFR-007 |
| SP-002/A.core_functions | FR-001, FR-002, FR-004, NFR-006 |
| SP-002/A.cost_estimate | NFR-004 |
| SP-002/A.goals | FR-001 |
| SP-002/A.process | FR-003, NFR-003 |
| SP-002/A.risks | NFR-001 |
| SP-002/A.scope_in | FR-001 |

## 从评审查整改

| 原评审 | 原方案 | 整改方案 | 章节 | 变更 |
| --- | --- | --- | --- | --- |
| RV-001-security | SP-001 | SP-002 | A.risks | 在设置中提供带确认的清空操作，清除本地记录并取消其计划通知。 |
