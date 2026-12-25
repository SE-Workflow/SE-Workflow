import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  createM5Workflow,
  detectsReleaseScope,
  runM5Action,
} from './m5Workflow'

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('m5Workflow queuing and release detection', () => {
  const fetchMock = vi.fn<typeof fetch>()

  beforeEach(() => {
    fetchMock.mockReset()
    vi.stubGlobal('fetch', fetchMock)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('retries 409 service_busy responses and calls onQueueWait', async () => {
    fetchMock
      .mockResolvedValueOnce(
        jsonResponse(
          { ok: false, error: '生成服务忙，请稍后重试', data: { code: 'service_busy' } },
          409,
        ),
      )
      .mockResolvedValueOnce(
        jsonResponse(
          { ok: true, data: { id: 'p' + 'a'.repeat(32), status: 'running', sequence: 1 } },
          202,
        ),
      )

    const waits: Array<[number, number]> = []
    const res = await createM5Workflow(
      { spec_text: 'demo' },
      {
        async: true,
        maxQueueRetries: 3,
        queueRetryDelayMs: 5,
        onQueueWait: (attempt, maxAttempts) => waits.push([attempt, maxAttempts]),
      },
    )

    expect(res.status).toBe('running')
    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(waits).toEqual([[1, 3]])
  })

  it('does not retry version-conflict 409 responses', async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse(
        { ok: false, error: '版本已更新，请刷新后再操作', data: { error: '版本已更新，请刷新后再操作' } },
        409,
      ),
    )

    await expect(
      runM5Action(
        'p' + 'b'.repeat(32),
        { action: 'generate', sequence: 1 },
        { async: true, maxQueueRetries: 3, queueRetryDelayMs: 5 },
      ),
    ).rejects.toThrow('版本已更新，请刷新后再操作')
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('detects release scope while ignoring explicit negations', () => {
    expect(detectsReleaseScope('系统需要完成生产部署和发布门禁检查。')).toBe(true)
    expect(detectsReleaseScope('本阶段不涉及生产部署，不发布上线。')).toBe(false)
  })
})
