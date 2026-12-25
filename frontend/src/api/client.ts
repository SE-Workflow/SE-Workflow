const API_KEY_STORAGE_KEY = 'se_api_key'
const API_KEY_PROMPT =
  '该接口需要 API Key（X-API-Key）。请输入服务端配置的 Key：'

export class ApiError extends Error {
  readonly status: number
  readonly data: unknown

  constructor(message: string, status: number, data: unknown) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.data = data
  }
}

function isApiPath(path: string): boolean {
  try {
    return new URL(path, window.location.origin).pathname.startsWith('/api/')
  } catch {
    return path.startsWith('/api/')
  }
}

function readApiKey(): string {
  try {
    return window.localStorage.getItem(API_KEY_STORAGE_KEY) ?? ''
  } catch {
    return ''
  }
}

function rememberApiKey(value: string): void {
  try {
    window.localStorage.setItem(API_KEY_STORAGE_KEY, value)
  } catch {
    // Private mode or browser storage restrictions: keep the request usable.
  }
}

export async function apiFetch(
  path: string,
  init: RequestInit = {},
  retried = false,
): Promise<Response> {
  const headers = new Headers(init.headers)
  const apiRequest = isApiPath(path)

  if (apiRequest) {
    const apiKey = readApiKey()
    if (apiKey && !headers.has('X-API-Key')) {
      headers.set('X-API-Key', apiKey)
    }
  }

  const response = await fetch(path, { ...init, headers })

  if (!apiRequest || response.status !== 401 || retried) {
    return response
  }

  const entered = window.prompt(API_KEY_PROMPT)
  if (!entered?.trim()) {
    return response
  }

  rememberApiKey(entered.trim())
  return apiFetch(path, init, true)
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}

function errorMessage(data: unknown, status: number, statusText: string): string {
  if (isRecord(data)) {
    if (typeof data.error === 'string' && data.error.trim()) {
      return data.error
    }
    if (typeof data.message === 'string' && data.message.trim()) {
      return data.message
    }
  }
  const suffix = statusText ? ` ${statusText}` : ''
  return `请求失败（${status}${suffix}）`
}

export async function requestJson<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const headers = new Headers(init.headers)
  if (!headers.has('Accept')) {
    headers.set('Accept', 'application/json')
  }

  const response = await apiFetch(path, { ...init, headers })
  const text = await response.text()
  let data: unknown

  if (text) {
    try {
      data = JSON.parse(text)
    } catch {
      data = text
    }
  }

  if (!response.ok) {
    throw new ApiError(
      errorMessage(data, response.status, response.statusText),
      response.status,
      data,
    )
  }

  return data as T
}
