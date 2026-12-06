# API 协议

本机交互式接口文档位于 http://127.0.0.1:8010/docs 。写操作使用 JSON。失败响应的 detail 字段提供中文原因。不存在的本地资源返回 404，状态冲突返回 409，请求无效返回 422，来源或模型失败返回 502，缺少模型配置返回 503，超时返回 504。

## 需求同步

以下路径相对于 `/api/integrations/requirements`。

| 方法 | 路径 | 参数或返回值 |
| --- | --- | --- |
| POST | /connect | name、base_url、可选的 token、四个路径模板及 field_map。仅返回 has_token |
| GET | /connections | 已配置来源及最近连接测试结果 |
| POST | /test | 传 connection_id，实测项目列表并返回数量 |
| GET | /projects | 查询参数 connection_id，返回来源项目数组 |
| GET | /{project_id}/versions | 查询参数 connection_id，返回版本、原始状态、审批编号及 eligible |
| POST | /sync | 传 connection_id、project_id 和可选字符串 version。省略 version 读取最新已审批规格 |

同步响应包含快照 id、项目名、文件名、版本、哈希、时间和 change。change 可为 first、unchanged 或 changed。GET /api/snapshots 列出本地快照。GET /api/snapshots/{id} 返回快照及结构化需求。附加 /file 下载原始 JSON。

## 计划及文档

下表相对于 `/api/task-plans`，个别请求体的精确字段类型见 OpenAPI。

| 方法 | 路径 | 行为 |
| --- | --- | --- |
| POST | /generate | 传 snapshot_id、可选 reason、可选 request_id。相同请求编号重试可取回已提交版本 |
| GET | 空路径 | 列出版本，可按本地 project_id 过滤 |
| GET | /{id} | 返回完整 TaskPlan |
| GET | /{id}/tasks | 取得所有可执行任务 |
| GET | /{id}/dependencies | 取得前驱、后继、边、拓扑序和关键路径 |
| GET | /{id}/traceability | 查询追溯矩阵，可按 requirement_id 过滤 |
| PUT | /{id} | 传 revision、reason、content，派生新的草稿，返回 201 |
| POST | /{id}/review | 传 revision、actor、note、decision（approve 或 return） |
| POST | /{id}/publish | 传 revision、actor、note，从已审核状态发布 |
| POST | /{id}/documents/generate | 根据计划确保当前修订的 Markdown 已生成 |
| GET | /{id}/documents | 列出该计划的文档修订 |
| GET | /{id}/documents/preview | text/markdown，可传 revision |
| GET | /{id}/documents/download | 下载 TaskPlan.md，可传 revision |

## 来源端契约

随项目提供的网关实现 GET /api/integration/projects 和 /api/integration/projects/{project_id}/requirements 下的 /versions、/latest-approved、/{version}。项目列表含 id、name、mode、stage；版本列表含 version、status、approval_id、mode。规格端点以原始字节返回 idea2req 版本文件，同时发送 X-Source-Project、X-Source-File 和 X-Content-SHA256。

其他来源也可以提供规范 JSON。必需字段为 project_id、project_name、document_id、filename、status（approved）、summary、requirements。version 缺失时显示“未提供正式版本号”。每条需求含 id、title、kind、description 和 acceptance 数组，每条验收含 id 和 text。可提供 context、approval_id 和需求 details。

连接的 projects_path、versions_path、latest_path、version_path 均为同一来源地址下的路径。缺少版本列表或指定版本端点时可将相应路径留空。field_map 支持用点路径选择来源字段，例如 {"projects.root":"data.projects","projects.id":"projectId","projects.name":"displayName","spec.root":"result","requirement.id":"code","acceptance.text":"criterion"}。其它命名空间为 versions、spec 和 acceptance。字段映射在各自的列表项或已选择的根对象内求值。审批语义由来源保证，idea2req 原生适配会额外核查冻结状态与审批编号。
