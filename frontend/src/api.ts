/** Tiny fetch wrapper: adds the bearer token and turns error bodies into readable messages. */

const TOKEN_KEY = 'krikbuzz.token'

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY)
}

export function setToken(t: string | null) {
  if (t) localStorage.setItem(TOKEN_KEY, t)
  else localStorage.removeItem(TOKEN_KEY)
}

export class ApiError extends Error {
  status: number
  retryAfter: number | null
  constructor(status: number, message: string, retryAfter: number | null) {
    super(message)
    this.status = status
    this.retryAfter = retryAfter
  }
}

export async function api<T>(path: string, opts: { method?: string; body?: unknown; auth?: boolean } = {}): Promise<T> {
  const headers: Record<string, string> = {}
  if (opts.body !== undefined) headers['content-type'] = 'application/json'
  const token = getToken()
  if (token && opts.auth !== false) headers.authorization = `Bearer ${token}`
  let res: Response
  try {
    res = await fetch(path, {
      method: opts.method ?? (opts.body !== undefined ? 'POST' : 'GET'),
      headers,
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
    })
  } catch {
    throw new ApiError(0, 'You seem to be offline. Check your connection and try again.', null)
  }
  if (res.status === 204) return undefined as T
  let data: unknown = null
  try {
    data = await res.json()
  } catch {
    /* non-JSON error */
  }
  if (!res.ok) {
    const detail = (data as { detail?: unknown } | null)?.detail
    const msg = typeof detail === 'string' ? detail : `Something went wrong (${res.status})`
    const ra = res.headers.get('retry-after')
    if (res.status === 401 && token) setToken(null)
    throw new ApiError(res.status, msg, ra ? Number(ra) : null)
  }
  return data as T
}

export function wsUrl(path: string): string {
  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${proto}//${location.host}${path}`
}
