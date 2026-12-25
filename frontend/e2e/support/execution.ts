import fs from 'node:fs'
import path from 'node:path'
import type { Page } from '@playwright/test'
import type {
  ExecutionContext,
  ExecutionState,
} from '../../src/api/execution'
import {
  executionContextFixture,
  executionPlanId,
  executionStateFixture,
  executionWorkspaceFixture,
} from '../../src/test/fixtures/execution'

export async function openExecutionIsland(
  page: Page,
  options?: {
    planId?: string
    context?: ExecutionContext
    execution?: ExecutionState | null
    selectedNodeId?: string
    workspace?: boolean
  },
) {
  const planId = options?.planId ?? executionPlanId
  const context = options?.context ?? executionContextFixture
  const execution =
    options?.execution === undefined
      ? executionStateFixture
      : options.execution
  const selectedNodeId = options?.selectedNodeId ?? 'T01'
  const html = fs
    .readFileSync(path.resolve('dist/index.html'), 'utf8')
    .replace(
      '<div id="root"></div>',
      `<div id="pane-execution"><div id="execution-island" data-plan-id="${planId}"></div></div>`,
    )

  await page.addInitScript(
    ({ state }) => {
      const calls: string[] = []
      ;(window as unknown as { __SE_WORKFLOW__: unknown }).__SE_WORKFLOW__ = {
        state,
        calls,
        startExecution: async () => {
          calls.push('start')
        },
        stopExecution: async () => {
          calls.push('stop')
        },
        decideHuman: async (option: string) => {
          calls.push(`decision:${option}`)
        },
      }
    },
    {
      state: {
        selectedNodeId,
        computed: {
          nodeMap: {
            T01: { id: 'T01', name: '设计总体架构' },
            T02: { id: 'T02', name: '实现课程管理接口' },
          },
        },
        execution,
      },
    },
  )
  await page.route(`**/api/plan/${planId}/execution-context`, (route) =>
    route.fulfill({ json: context }),
  )
  await page.route(`**/api/plan/${planId}/execution/workspace`, (route) =>
    route.fulfill({
      json: options?.workspace
        ? executionWorkspaceFixture
        : { ...executionWorkspaceFixture, files: [] },
    }),
  )
  await page.route('**/__execution-island', (route) =>
    route.fulfill({ contentType: 'text/html', body: html }),
  )
  await page.goto('/__execution-island')
}
