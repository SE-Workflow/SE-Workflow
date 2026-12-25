import { screen, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { qualitySummaryFixture } from '../test/fixtures/testing'
import { renderApp } from '../test/render'

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('TestingPage', () => {
  const fetchMock = vi.fn()

  beforeEach(() => {
    window.localStorage.clear()
    fetchMock.mockReset()
    vi.stubGlobal('fetch', fetchMock)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
    window.localStorage.clear()
  })

  function mockSummary(payload: unknown) {
    fetchMock.mockResolvedValue(jsonResponse(payload))
  }

  it('shows the last gate counts and the current command paths', async () => {
    mockSummary(qualitySummaryFixture)
    renderApp('/testing')

    expect(
      await screen.findByRole('heading', { level: 1, name: '测试与质量' }),
    ).toBeInTheDocument()
    const metrics = screen.getByRole('region', { name: '测试规模' })
    expect(await within(metrics).findByText('331')).toBeInTheDocument()
    expect(within(metrics).getByText('127')).toBeInTheDocument()
    expect(within(metrics).getByText('69')).toBeInTheDocument()
    expect(within(metrics).getByText('726')).toBeInTheDocument()
    expect(within(metrics).getByText('1253')).toBeInTheDocument()
    expect(
      screen.getByText('python -m pytest tests/quality_gate -q'),
    ).toBeInTheDocument()
    expect(screen.getByText('最近一次门禁：通过')).toBeInTheDocument()
    expect(document.title).toBe('测试与质量 · SE Workflow Studio')
  })

  it('shows an explicit empty state before a full gate has run', async () => {
    mockSummary({ available: false })
    renderApp('/testing')

    expect(
      await screen.findByText(/尚无完整门禁统计/),
    ).toBeInTheDocument()
    expect(
      screen.getAllByText('python tests/quality_gate/run_all.py').length,
    ).toBeGreaterThan(0)
  })
})
