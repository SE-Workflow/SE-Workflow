# Proposal

## Why
用户需要导出本人订单并在离线工具核对金额，现有客户端只能逐条查看。

## What Changes
- 增加本人订单的 CSV 下载，明确无权限和空订单行为。

## Capabilities
### New Capabilities
- `data-export` — 订单 CSV 导出和权限检查

### Modified Capabilities

## Impact
订单服务新增 GET /orders.csv，复用现有会话与订单查询，无新依赖。
