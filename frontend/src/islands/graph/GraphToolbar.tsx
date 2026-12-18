import {
  Box,
  Button,
  ButtonGroup,
  Chip,
  FormControlLabel,
  Paper,
  Stack,
  Switch,
  TextField,
  Tooltip,
} from '@mui/material'
import type { WorkflowGraphController } from './WorkflowGraphController'
import { useWorkflowGraphController } from './useWorkflowGraphController'

export function GraphToolbar({
  controller,
  onAddNode,
  onRelayout,
  onReset,
  onFit,
  onZoomIn,
  onZoomOut,
  onOpenExecution,
}: {
  controller: WorkflowGraphController
  onAddNode: () => void
  onRelayout: () => void
  onReset: () => void
  onFit: () => void
  onZoomIn: () => void
  onZoomOut: () => void
  onOpenExecution?: () => void
}) {
  useWorkflowGraphController(controller)
  const saveState = controller.getSaveState()

  return (
    <Paper
      variant="outlined"
      elevation={0}
      sx={{ p: 1.5, borderRadius: 3, bgcolor: '#fff' }}
    >
      <Stack
        direction="row"
        spacing={1.25}
        useFlexGap
        sx={{ flexWrap: 'wrap', alignItems: 'center' }}
      >
        <TextField
          type="search"
          size="small"
          placeholder="搜索任务名 / 模块…"
          value={controller.filters.q}
          onChange={(event) =>
            controller.setFilters({ q: event.target.value })
          }
          sx={{ width: 220 }}
          slotProps={{ htmlInput: { 'aria-label': '搜索任务' } }}
        />
        <TextField
          select
          size="small"
          label="Agent"
          value={controller.filters.agent}
          onChange={(event) =>
            controller.setFilters({ agent: String(event.target.value) })
          }
          sx={{ minWidth: 146 }}
          slotProps={{
            select: {
              native: true,
            },
            htmlInput: { 'aria-label': '按 Agent 筛选' },
          }}
        >
          <option value="">全部 Agent</option>
          {controller.agentsCatalog.map((agent) => (
            <option key={agent.id} value={agent.id}>
              {agent.icon} {agent.name}
            </option>
          ))}
        </TextField>
        <TextField
          select
          size="small"
          label="优先级"
          value={controller.filters.priority}
          onChange={(event) =>
            controller.setFilters({ priority: String(event.target.value) })
          }
          sx={{ minWidth: 128 }}
          slotProps={{
            select: {
              native: true,
            },
            htmlInput: { 'aria-label': '按优先级筛选' },
          }}
        >
          <option value="">全部优先级</option>
          <option value="P0">P0 · 必须</option>
          <option value="P1">P1 · 重要</option>
          <option value="P2">P2 · 增强</option>
        </TextField>
        <TextField
          select
          size="small"
          label="布局"
          value={controller.layout}
          onChange={(event) =>
            controller.setLayout(
              event.target.value === 'force' ? 'force' : 'hierarchical',
            )
          }
          sx={{ minWidth: 132 }}
          slotProps={{
            select: {
              native: true,
            },
            htmlInput: { 'aria-label': '布局方式' },
          }}
        >
          <option value="hierarchical">分层布局</option>
          <option value="force">力导向布局</option>
        </TextField>
        <Tooltip title="保留关键链和每个任务的主依赖；选中任务查看上下游，取消勾选查看全部依赖">
          <FormControlLabel
            sx={{ mr: 0.5 }}
            control={
              <Switch
                size="small"
                checked={controller.essentialOnly}
                onChange={(event) =>
                  controller.setEssentialOnly(event.target.checked)
                }
                slotProps={{ input: { 'aria-label': '必要依赖' } }}
              />
            }
            label="必要依赖"
          />
        </Tooltip>
        <Tooltip title="点击起点方框，再点终点方框，创建依赖连线">
          <span>
            <Button
              size="small"
              variant={controller.linkMode ? 'contained' : 'outlined'}
              color={controller.linkMode ? 'warning' : 'primary'}
              disabled={controller.readOnly && !controller.linkMode}
              onClick={() => controller.setLinkMode(!controller.linkMode)}
            >
              连线模式
            </Button>
          </span>
        </Tooltip>
        <Button
          size="small"
          variant="outlined"
          disabled={controller.readOnly}
          onClick={onAddNode}
        >
          ＋ 新增任务
        </Button>
        {onOpenExecution ? (
          <Button size="small" variant="outlined" onClick={onOpenExecution}>
            下一步：执行任务 →
          </Button>
        ) : null}
        <Box sx={{ flexGrow: 1 }} />
        <Tooltip title="清除手动拖拽位置，恢复自动分层排版">
          <span>
            <Button
              size="small"
              variant="outlined"
              disabled={controller.readOnly}
              onClick={onRelayout}
            >
              重排
            </Button>
          </span>
        </Tooltip>
        <Tooltip title="放弃本次编辑，恢复生成时的方案">
          <span>
            <Button
              size="small"
              variant="outlined"
              disabled={controller.readOnly}
              onClick={onReset}
            >
              还原
            </Button>
          </span>
        </Tooltip>
        <ButtonGroup size="small" variant="outlined" aria-label="缩放">
          <Button onClick={onZoomIn} aria-label="放大">
            ＋
          </Button>
          <Button onClick={onZoomOut} aria-label="缩小">
            －
          </Button>
          <Button onClick={onFit} aria-label="适应窗口">
            ⤢
          </Button>
        </ButtonGroup>
        <Chip
          size="small"
          variant="outlined"
          color={
            saveState.tone === 'error'
              ? 'error'
              : saveState.tone === 'dirty'
                ? 'warning'
                : 'success'
          }
          label={saveState.text}
        />
      </Stack>
    </Paper>
  )
}
