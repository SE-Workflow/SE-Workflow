# 软件设计规格 SDD-002

依据 SRS-002

## 目标与实现约束

- 为校园社团活动提供在线报名、名额控制与签到核销能力，并完成生产部署与最终发布上线。
- 支持学生提交/取消报名、管理员核销签到码以及导出活动参与报表，所有状态持久化到 SQLite。
- 在线支付、短信通道与第三方单点登录不在本期范围内。
- 后端基于 Python 3.12 + Flask 3.1 + SQLite，前端使用 React + TypeScript，服务端接口统一返回 JSON。

## 系统架构与技术选型

系统按三层模块划分：活动与报名管理模块负责容量控制与事务写库，签到核销模块基于有效报名记录生成与校验一次性核销码，统计导出与发布模块提供活动签到率报表及生产发布前健康检查接口。

## 模块划分

### DES-001 活动管理与报名容量控制

**职责**

- 提供 `POST /api/activities` 创建活动（必填标题、开始时间、最大人数 `capacity` 为 1 到 5000 的正整数），返回 201 与活动编号 `activity_id`。
- 提供 `POST /api/activities/<activity_id>/registrations` 提交报名：使用 SQLite `BEGIN IMMEDIATE` 事务校验剩余名额，同一用户 `user_id` 对同一活动不可重复报名（重复返回 409），名额已满返回 409 且不写入记录。
- 提供 `DELETE /api/activities/<activity_id>/registrations/<user_id>` 取消报名：仅允许取消状态为 `registered` 的记录，取消后释放 1 个名额并返回 200；已核销签到的记录禁止取消（返回 409）。
- [NFR-001] 并发报名场景下通过数据库事务与唯一约束保证最终报名人数不超过 `capacity`，且所有写接口响应头设置 `Cache-Control: no-store`。

**接口**

- POST /api/activities
- POST /api/activities/<activity_id>/registrations
- DELETE /api/activities/<activity_id>/registrations/<user_id>

**依赖模块**

- 无

**关联需求**

- FR-001
- FR-002
- NFR-001

**验收**

- AC-FR-001-01：提交合法活动标题、开始时间与 `capacity=2`，调用 `POST /api/activities` 返回 201 且响应包含非空 `activity_id` 与 `remaining=2`。[FR-001]
- AC-FR-001-02：提交 `capacity=0` 或空标题，调用 `POST /api/activities` 返回 400 且数据库不新增活动记录。[FR-001]
- AC-FR-002-01：容量为 2 的活动依次由 U1、U2、U3 报名，U1 与 U2 返回 201，U3 返回 409；U1 取消报名返回 200 后，U3 再次报名返回 201。[FR-002]
- AC-FR-002-02：U1 重复报名同一活动返回 409，数据库仅保留 U1 一条有效报名记录。[FR-002]
- AC-NFR-001-01：容量为 5 的活动由 10 个并发请求同时报名，恰好 5 个请求返回 201、5 个返回 409，数据库中有效报名总数等于 5，且响应包含 `Cache-Control: no-store`。[NFR-001]

### DES-002 一次性签到码生成与核销

**职责**

- 为状态为 `registered` 的报名记录生成 8 位大写字母数字一次性签到码 `checkin_code`，保存在报名表唯一索引列中。
- 提供 `POST /api/activities/<activity_id>/checkins` 核销接口：需要请求头 `X-Admin-Token` 与配置令牌匹配（缺失或不匹配返回 401）；校验签到码存在且未核销后将状态原子更新为 `checked_in` 并记录 UTC 核销时间 `checked_in_at`。
- 重复提交已核销签到码或已取消报名的签到码返回 409，不覆盖原始核销时间。

**接口**

- POST /api/activities/<activity_id>/checkins

**依赖模块**

- DES-001

**关联需求**

- FR-003

**验收**

- AC-FR-003-01：携带正确 `X-Admin-Token` 提交有效签到码调用 `POST /api/activities/<activity_id>/checkins`，返回 200 且记录状态变为 `checked_in` 并写入 `checked_in_at`。[FR-003]
- AC-FR-003-02：缺少或携带错误 `X-Admin-Token` 时返回 401 且不改变报名状态；对已核销签到码二次核销返回 409 且保留首次 `checked_in_at`。[FR-003]
- AC-FR-003-03：对已核销的报名记录调用取消报名接口返回 409，状态保持 `checked_in`。[FR-003]

### DES-003 统计报表导出与生产发布门禁

**职责**

- 提供 `GET /api/activities/<activity_id>/report.csv` 导出活动报名与签到明细（UTF-8 无 BOM，CRLF 行尾，表头 `user_id,status,checked_in_at`，按 `user_id` 升序排列），并需校验 `X-Admin-Token`。
- 提供 `GET /api/health` 生产就绪检查接口，验证 SQLite 数据库可读写并返回 `{"status":"ok","db":"ready"}`（异常时返回 503），供生产部署前发布检查与发布回滚演练验证使用。
- [NFR-002] 生产发布前必须完成全链路集成测试、回归验收与健康检查验证，输出可复现的发布检查清单。

**接口**

- GET /api/activities/<activity_id>/report.csv
- GET /api/health

**依赖模块**

- DES-001
- DES-002

**关联需求**

- FR-004
- NFR-002

**验收**

- AC-FR-004-01：携带正确 `X-Admin-Token` 请求 `GET /api/activities/<activity_id>/report.csv`，返回 200、`Content-Type: text/csv; charset=utf-8` 及按 `user_id` 升序排列的完整报名与签到状态明细；未鉴权请求返回 401。[FR-004]
- AC-NFR-002-01：调用 `GET /api/health` 在数据库正常时返回 200 与 `{"status":"ok","db":"ready"}`，在数据库不可写时返回 503，满足生产部署发布门禁检查要求。[NFR-002]

## 需求与设计追溯

| 需求编号 | 设计模块 | 追溯说明 |
| --- | --- | --- |
| FR-001 | DES-001 | 活动创建与容量参数校验 |
| FR-002 | DES-001 | 报名提交、去重与取消释放名额 |
| FR-003 | DES-002 | 管理员鉴权与一次性签到码核销 |
| FR-004 | DES-003 | 活动报名与签到明细 CSV 导出 |
| NFR-001 | DES-001 | 并发容量事务一致性与响应头缓存控制 |
| NFR-002 | DES-003 | 生产部署健康检查与发布门禁验收 |
