import { ThemeProvider } from '@mui/material'
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { OrchestrationDocumentIsland } from './OrchestrationDocumentIsland'
import { theme } from '../theme'
import {
  orchestrationDocumentFixture,
  orchestrationDocumentPlanId,
  readOnlyOrchestrationDocumentFixture,
} from '../test/fixtures/orchestrationDocument'

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function renderIsland(planId = orchestrationDocumentPlanId) {
  return render(
    <ThemeProvider theme={theme}>
      <OrchestrationDocumentIsland planId={planId} />
    </ThemeProvider>,
  )
}

describe('OrchestrationDocumentIsland', () => {
  const fetchMock = vi.fn()
  const documentUrl = `/api/plan/${orchestrationDocumentPlanId}/document`

  beforeEach(() => {
    fetchMock.mockReset()
    vi.stubGlobal('fetch', fetchMock)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  function mockDocument(
    payload = orchestrationDocumentFixture,
  ) {
    fetchMock.mockImplementation(
      async (input: string, init?: RequestInit) => {
        if (input === documentUrl && (!init?.method || init.method === 'GET')) {
          return jsonResponse(payload)
        }
        return new Response('not found', { status: 404 })
      },
    )
  }

  it('renders the document, source design link and Markdown preview', async () => {
    mockDocument()
    renderIsland()

    expect(
      await screen.findByRole('heading', {
        level: 2,
        name: 'Agent 编排任务文档',
      }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('link', { name: '下载来源设计 SDD-001' }),
    ).toHaveAttribute('href', orchestrationDocumentFixture.source_design?.url)
    const editor = screen.getByLabelText(
      'Agent 编排任务文档编辑器',
    ) as HTMLTextAreaElement
    expect(editor.value).toBe(
      orchestrationDocumentFixture.document.markdown,
    )
    expect(
      screen.getByText(
        `${orchestrationDocumentFixture.document.markdown.length} 字符`,
      ),
    ).toBeInTheDocument()
    expect(screen.getByText('任务依赖')).toBeInTheDocument()
    expect(screen.getByText('接口契约')).toBeInTheDocument()
    expect(screen.getByText('编写设计文档')).toBeInTheDocument()
    expect(screen.getByText('python -m pytest')).toBeInTheDocument()
  })

  it('marks edits as dirty and saves through the document API', async () => {
    const nextMarkdown = '# 新文档\n\n保存后的内容。'
    const updates: unknown[] = []
    const onUpdated = (event: Event) => {
      updates.push((event as CustomEvent).detail)
    }
    window.addEventListener('se:result-document-updated', onUpdated)

    fetchMock.mockImplementation(
      async (input: string, init?: RequestInit) => {
        if (input === documentUrl && (!init?.method || init.method === 'GET')) {
          return jsonResponse(orchestrationDocumentFixture)
        }
        if (input === documentUrl && init?.method === 'PUT') {
          return jsonResponse({
            ok: true,
            document: {
              markdown: nextMarkdown,
              generated_at: orchestrationDocumentFixture.document.generated_at,
              updated_at: '2026-12-18 17:25:00',
              edited: true,
              stale: false,
            },
          })
        }
        return new Response('not found', { status: 404 })
      },
    )

    const user = userEvent.setup()
    renderIsland()
    const editor = await screen.findByLabelText(
      'Agent 编排任务文档编辑器',
    )
    fireEvent.change(editor, { target: { value: nextMarkdown } })
    expect(screen.getByText('有未保存修改')).toBeInTheDocument()
    expect(screen.getByText('保存后的内容。')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '保存文档' }))

    await waitFor(() => {
      expect(screen.getByText('编排文档已保存')).toBeInTheDocument()
    })
    expect(fetchMock).toHaveBeenCalledWith(
      documentUrl,
      expect.objectContaining({
        method: 'PUT',
        body: JSON.stringify({ markdown: nextMarkdown }),
      }),
    )
    expect(editor).toHaveValue(nextMarkdown)
    await waitFor(() => {
      expect(
        screen.getByText(/已人工编辑 2026-12-18 17:25:00/),
      ).toBeInTheDocument()
    })
    expect(updates).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          planId: orchestrationDocumentPlanId,
          document: expect.objectContaining({ markdown: nextMarkdown }),
        }),
      ]),
    )
    window.removeEventListener('se:result-document-updated', onUpdated)
  })

  it('regenerates after confirmation', async () => {
    const regenerated = '# 重新生成\n\n新内容。'
    fetchMock.mockImplementation(
      async (input: string, init?: RequestInit) => {
        if (input === documentUrl && (!init?.method || init.method === 'GET')) {
          return jsonResponse(orchestrationDocumentFixture)
        }
        if (
          input === `${documentUrl}/regenerate` &&
          init?.method === 'POST'
        ) {
          return jsonResponse({
            ok: true,
            document: {
              markdown: regenerated,
              generated_at: '2026-12-18 17:30:00',
              edited: false,
              stale: false,
            },
          })
        }
        return new Response('not found', { status: 404 })
      },
    )
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    const user = userEvent.setup()
    renderIsland()
    await screen.findByLabelText('Agent 编排任务文档编辑器')

    await user.click(screen.getByRole('button', { name: '重新生成' }))

    await waitFor(() => {
      expect(screen.getByText('已按当前任务图重新生成文档')).toBeInTheDocument()
    })
    expect(confirm).toHaveBeenCalled()
    expect(
      screen.getByLabelText('Agent 编排任务文档编辑器'),
    ).toHaveValue(regenerated)
  })

  it('is read-only for a locked demo document', async () => {
    mockDocument(readOnlyOrchestrationDocumentFixture)
    renderIsland()

    const editor = (await screen.findByLabelText(
      'Agent 编排任务文档编辑器',
    )) as HTMLTextAreaElement
    expect(editor.readOnly).toBe(true)
    expect(
      screen.queryByRole('button', { name: '保存文档' }),
    ).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: '重新生成' }),
    ).not.toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: '导出 Markdown' }),
    ).toBeInTheDocument()
  })

  it('reloads after the graph saves a plan and the editor is clean', async () => {
    const firstMarkdown = '# 第一版\n\n初始内容。'
    const secondMarkdown = '# 第二版\n\n任务图保存后刷新。'
    let calls = 0
    fetchMock.mockImplementation(async (input: string) => {
      if (input !== documentUrl) {
        return new Response('not found', { status: 404 })
      }
      calls += 1
      return jsonResponse({
        ...orchestrationDocumentFixture,
        document: {
          ...orchestrationDocumentFixture.document,
          markdown: calls === 1 ? firstMarkdown : secondMarkdown,
        },
      })
    })
    renderIsland()
    const editor = await screen.findByLabelText(
      'Agent 编排任务文档编辑器',
    )
    await waitFor(() => expect(editor).toHaveValue(firstMarkdown))

    act(() => {
      window.dispatchEvent(
        new CustomEvent('se:result-plan-saved', {
          detail: { planId: orchestrationDocumentPlanId },
        }),
      )
    })

    await waitFor(() => expect(editor).toHaveValue(secondMarkdown))
    expect(calls).toBe(2)
  })
})
