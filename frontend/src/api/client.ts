import { apiUrl, loginRedirect, hostFetch } from '../utils/host'

/** `/api`, under the path the app is served at (`utils/host`). */
const base = () => apiUrl('')

/** Some endpoints (e.g. PUT /workflows/{stem}, CIVEX-109) send structured
 * data as `detail` rather than a plain string. `.detail` carries that raw
 * value so callers who know its shape can use it directly; `.message`
 * stays a human-readable fallback for callers that just display text. */
export class ApiError extends Error {
  status: number
  detail: unknown
  /** The whole response body, for answers that say more than `detail` (a
   * refusal that carries the plan it was based on). */
  body: Record<string, unknown>

  constructor(
    detail: unknown,
    status: number,
    body: Record<string, unknown> = {},
  ) {
    super(typeof detail === 'string' ? detail : `HTTP ${status}`)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
    this.body = body
  }
}

const JSON_HEADERS = { 'Content-Type': 'application/json' }

/** `init.headers`, when given, replaces the JSON default entirely (an upload
 * passes `{}` so the browser sets the multipart boundary). Left out, or
 * `undefined`, it is the default: a body the server can't tell is JSON is
 * refused as a validation error, so this must never be lost. */
async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await hostFetch(`${base()}${path}`, {
    ...init,
    headers: init?.headers ?? JSON_HEADERS,
  })

  if (!res.ok) {
    if (res.status === 401) signInAgain()
    const body = await res.json().catch(() => ({}))
    throw new ApiError(body.detail, res.status, body)
  }
  if (res.status === 204) return undefined as T
  // A web page where data was expected: something answered that isn't this
  // API (an older server that serves the app for addresses it doesn't know,
  // or a proxy's error page). Say that, rather than a JSON parse error.
  if ((res.headers.get('content-type') ?? '').includes('text/html'))
    throw new ApiError(NOT_THE_API, res.status)
  return res.json()
}

/** A session that has ended (401) sends the person to the host's sign-in page,
 * which brings them back here; a local civex has none, so the error stands.
 * The one place this is decided. */
export function signInAgain(): void {
  const to = loginRedirect()
  if (to) window.location.assign(to)
}

export const NOT_THE_API =
  "The server didn't understand this request: it may be running an older " +
  'version of civex than this page. Restart civex, then reload the page.'

export const api = {
  get: <T>(path: string, headers?: Record<string, string>) =>
    request<T>(path, headers ? { headers } : undefined),
  post: <T>(path: string, body: unknown, headers?: Record<string, string>) =>
    request<T>(path, { method: 'POST', body: JSON.stringify(body), headers }),
  put: <T>(path: string, body: unknown) =>
    request<T>(path, { method: 'PUT', body: JSON.stringify(body) }),
  patch: <T>(path: string, body: unknown, headers?: Record<string, string>) =>
    request<T>(path, { method: 'PATCH', body: JSON.stringify(body), headers }),
  delete: <T>(path: string, headers?: Record<string, string>) =>
    request<T>(path, { method: 'DELETE', headers }),
  /** Multipart file upload — does NOT set Content-Type (browser sets it with boundary). */
  upload: <T>(path: string, form: FormData) =>
    request<T>(path, { method: 'POST', body: form, headers: {} }),
}
