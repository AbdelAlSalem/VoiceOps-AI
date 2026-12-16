export class ApiError extends Error {
  status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

export async function api<T>(path: string, request: { method?: string; body?: unknown; signal?: AbortSignal } = {}): Promise<T> {
  const { body, method = 'GET', signal } = request
  const multipart = body instanceof FormData
  const response = await fetch(`/api${path}`, {
    method,
    signal,
    headers: body === undefined || multipart ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : multipart ? body : JSON.stringify(body),
  })
  const payload: unknown = response.status === 204 ? null : await response.json().catch(() => null)
  if (!response.ok) {
    const detail = payload && typeof payload === 'object' && 'detail' in payload ? payload.detail : null
    const issues = Array.isArray(detail) ? detail.map((item) => `${item.loc?.at(-1) ?? 'Input'} ${item.msg ?? 'is invalid'}`).join('. ') : ''
    throw new ApiError(response.status, typeof detail === 'string' ? detail : issues || `Request failed (${response.status}).`)
  }
  return payload as T
}

export function queryString(values: Record<string, string | number | undefined>) {
  const params = new URLSearchParams()
  Object.entries(values).forEach(([key, value]) => {
    if (value !== undefined && value !== '') params.set(key, String(value))
  })
  const value = params.toString()
  return value ? `?${value}` : ''
}
