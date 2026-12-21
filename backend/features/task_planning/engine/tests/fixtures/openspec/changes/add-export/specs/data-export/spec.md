# Spec Delta

## Purpose
为已登录用户提供可在电子表格中核对的订单明细下载能力，并通过与订单查询相同的会话身份检查保护其他用户的订单数据。

## ADDED Requirements

### Requirement: FR-001 本人订单导出
The service SHALL return a CSV of the signed-in user's orders with columns id and amount. Ignore query parameters and include all statuses, even null or unknown in ascending numeric id order. Represent signed CNY amounts in yuan with exactly two decimal places, no grouping or exponent. Use unquoted integer IDs, comma delimiters, UTF-8 without BOM, and CRLF including after the last line.

#### Scenario: AC-001 空列表
- **WHEN** 已登录用户无订单并请求 GET /orders.csv
- **THEN** 返回 200 和仅含 id,amount 表头的 CSV

#### Scenario: AC-002 有订单
- **WHEN** 用户 A 与 B 各有一笔订单（A 为 1 号 123 分，B 为 2 号 445 分）且 A 请求 GET /orders.csv
- **THEN** 返回 200 和表头及 A 的一条记录，数据行为 1,1.23，不包含 B 的数据

#### Scenario: AC-004 金额与排序
- **WHEN** 本人仅有 9 号已取消负 2 分、3 号已支付零分订单，携带其他用户的查询参数请求下载
- **THEN** 返回 200，表头后依次为 3,0.00 和 9,-0.02 两行，不含其他记录

#### Scenario: AC-005 异常
- **WHEN** 已认证请求的查询抛错、自查询调用起超过 2 秒、查询替身返回 1001 条或注入的编码器抛异常
- **THEN** 返回 503 和空正文，不出现部分数据或订单信息头，无 Content-Disposition，Cache-Control 为 no-store

#### Scenario: AC-006 下载响应
- **WHEN** 有效会话在请求开始后过期且本人有 1000 条订单
- **THEN** 仍返回 200，表头加 1000 行，Content-Type 为 text/csv; charset=utf-8，Content-Disposition 为 attachment; filename="orders.csv"

### Requirement: NFR-001 身份校验
The service MUST reject unauthenticated requests before querying orders. Check identity only at request start. Set Cache-Control: no-store for all responses. Errors MUST contain no order metadata or body.

#### Scenario: AC-003 缺少会话
- **WHEN** 缺失、无效或已过期会话请求 GET /orders.csv
- **THEN** 返回 401 且正文为空，未调用订单查询，响应头不含订单信息，Cache-Control 为 no-store
