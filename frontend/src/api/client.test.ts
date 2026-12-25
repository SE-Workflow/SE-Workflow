import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, apiFetch, requestJson } from './client'

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('frontend API client', () => {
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

  it('sends the stored API key only for API requests', async () => {
    window.localStorage.setItem('se_api_key', 'stored-key')
    fetchMock.mockResolvedValueOnce(jsonResponse({ ok: true }))

    await apiFetch('/api/settings')
    await apiFetch('/health')

    const apiHeaders = new Headers(
      (fetchMock.mock.calls[0][1] as RequestInit).headers,
    )
    const publicHeaders = new Headers(
      (fetchMock.mock.calls[1][1] as RequestInit).headers,
    )
    expect(apiHeaders.get('X-API-Key')).toBe('stored-key')
    expect(publicHeaders.get('X-API-Key')).toBeNull()
  })

  it('prompts once on 401, stores the key, and retries the request', async () => {
    const prompt = vi.spyOn(window, 'prompt').mockReturnValue(' entered-key ')
    fetchMock
      .mockResolvedValueOnce(new Response(null, { status: 401 }))
      .mockResolvedValueOnce(jsonResponse({ ok: true }))

    await expect(requestJson('/api/plan/1')).resolves.toEqual({ ok: true })

    expect(prompt).toHaveBeenCalledOnce()
    expect(window.localStorage.getItem('se_api_key')).toBe('entered-key')
    expect(fetchMock).toHaveBeenCalledTimes(2)
    const retryHeaders = new Headers(
      (fetchMock.mock.calls[1][1] as RequestInit).headers,
    )
    expect(retryHeaders.get('X-API-Key')).toBe('entered-key')
  })

  it('throws a typed error with the server message', async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse({ error: '保存失败', hint: '请检查字段' }, 400),
    )

    await expect(requestJson('/api/plan/1')).rejects.toMatchObject({
      name: 'ApiError',
      status: 400,
      message: '保存失败',
    } satisfies Partial<ApiError>)
  })
})
