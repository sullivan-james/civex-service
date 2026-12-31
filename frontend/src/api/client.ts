import { apiUrl, loginRedirect, hostFetch } from '../utils/host'

/** `/api`, under the path the app is served at (`utils/host`). */
const base = () => apiUrl('')

/** Some endpoints (e.g. PUT /workflows/{stem}, CIVEX-109) send structured
 * data as `detail` rather than a plain string. `.detail` carries that raw
 * value so callers who know its shape can use it directly; `.message`
 * stays a human-readable fallback for callers that just display text. */
/** What an error answer says, as a sentence, whatever shape its `detail` has:
 * text, `[{step, message}]` (a workflow's problems, per step), or
 * `[{loc, msg}]` (a request that did not fit). Never a bare status code. */
export function detailText(detail: unknown, status?: number): string {
  if (typeof detail === 'string' && detail.trim()) return detail
  if (Array.isArray(detail)) {
    const lines = detail
      .map((d) => {
        if (typeof d === 'string') return d
        if (typeof d !== 'object' || d === null) return ''
        const o = d as Record<string, unknown>
        if (typeof o.message === 'string') return o.message
        if (typeof o.msg === 'string') {
          const where = Array.isArray(o.loc)
            ? o.loc.filter((x) => x !== 'body' && x !== 'query').join('.')
            : ''
          return where ? `${where}: ${o.msg}` : o.msg
        }
        return ''
      })
      .filter(Boolean)
    if (lines.length) return lines.join('\n')
  }
  if (typeof detail === 'object' && detail !== null) {
    const o = detail as Record<string, unknown>
    for (const k of ['message', 'detail', 'error'])
      if (typeof o[k] === 'string' && o[k]) return o[k] as string
  }
  if (status === 401) return 'Sign in to do this.'
  if (status === 403) return 'You are not allowed to do this.'
  if (status === 404) return 'It is not there any more.'
  // Said by what is in front of civex, which gives no reason of its own.
  if (status === 413) return 'This is larger than the server accepts.'
  if (status === 429)
    return 'Too many requests at once. Wait a moment, then try again.'
  if (status && status >= 500)
    return 'The server could not do this. Try again in a moment.'
  return 'The server refused this, without saying why.'
}

/** The problems an error answer pins on steps: `{step id: message}`. */
export function stepProblems(detail: unknown): Record<string, string> {
  const out: Record<string, string> = {}
  if (!Array.isArray(detail)) return out
  for (const d of detail) {
    if (typeof d !== 'object' || d === null) continue
    const { step, message } = d as { step?: unknown; message?: unknown }
    if (typeof step === 'string' && step && typeof message === 'string')
      out[step] = out[step] ? `${out[step]}\n${message}` : message
  }
  return out
}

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
    super(detailText(detail, status))
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
    this.body = body
  }
}

/** A request that got no answer: civex is not running, or the connection
 * dropped. Still a `TypeError`, as `fetch`'s own is, for whoever tells one from
 * a refusal by that; the browser's words for it ("Failed to fetch", "Load
 * failed") mean nothing to a person. */
export class ConnectionError extends TypeError {
  constructor() {
    super(
      'Couldn’t reach civex. Check that it is running and that you are connected, then try again.',
    )
    this.name = 'ConnectionError'
  }
}

const noAnswer = (e: unknown) =>
  e instanceof TypeError ? new ConnectionError() : e

const JSON_HEADERS = { 'Content-Type': 'application/json' }

/** The answer, once it is one that says it worked (else an `ApiError`).
 *
 * `init.headers`, when given, replaces the JSON default entirely (an upload
 * passes `{}` so the browser sets the multipart boundary). Left out, or
 * `undefined`, it is the default: a body the server can't tell is JSON is
 * refused as a validation error, so this must never be lost. */
export async function respond(
  path: string,
  init?: RequestInit,
): Promise<Response> {
  // A full address (a host's, `releaseWriteUrl`) as it is; a path is the API's.
  const url = /^https?:\/\//.test(path) ? path : `${base()}${path}`
  let res: Response
  try {
    res = await hostFetch(url, {
      ...init,
      headers: init?.headers ?? JSON_HEADERS,
    })
  } catch (e) {
    throw noAnswer(e)
  }

  if (!res.ok) {
    if (res.status === 401) signInAgain()
    const body = (await res.json().catch(() => null)) ?? {}
    throw new ApiError(body.detail, res.status, body)
  }
  return res
}

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await respond(path, init)
  if (res.status === 204) return undefined as T
  // A web page where data was expected: something answered that isn't this
  // API (an older server that serves the app for addresses it doesn't know,
  // or a proxy's error page). Say that, rather than a JSON parse error.
  if ((res.headers.get('content-type') ?? '').includes('text/html'))
    throw new ApiError(NOT_THE_API, res.status)
  try {
    return await res.json()
  } catch (e) {
    if (e instanceof SyntaxError) throw new ApiError(UNREADABLE, res.status)
    throw noAnswer(e) // cut off part way
  }
}

/** The name a download is given, as the server says it. */
export function filenameOf(res: Response): string | null {
  const header = res.headers.get('Content-Disposition') ?? ''
  const star = /filename\*=UTF-8''([^;]+)/i.exec(header)
  if (star) return decodeURIComponent(star[1])
  return /filename="?([^";]+)"?/i.exec(header)?.[1] ?? null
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

const UNREADABLE = 'The server’s answer could not be read. Try again.'

/** A path with what is put in it escaped (a list as folders: `a/b`). */
export function url(
  text: TemplateStringsArray,
  ...parts: (string | number | string[])[]
): string {
  const escaped = (part: string | number | string[]) =>
    Array.isArray(part)
      ? part.map(encodeURIComponent).join('/')
      : encodeURIComponent(part)
  return text.reduce((out, t, i) => out + escaped(parts[i - 1]) + t)
}

/** `?a=1&b=x`, or '' when nothing is asked: what is not set (or false, or
 * empty) is left out, a list is its name once for each, a tree is JSON. */
export function query(asked: object): string {
  const out = new URLSearchParams()
  for (const [name, value] of Object.entries(asked)) {
    if (value === undefined || value === null || value === false) continue
    if (value === '') continue
    if (Array.isArray(value)) for (const v of value) out.append(name, v)
    else
      out.set(
        name,
        typeof value === 'object' ? JSON.stringify(value) : String(value),
      )
  }
  const text = out.toString() // (`size` is missing in older web views)
  return text && `?${text}`
}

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
  /** A file the server makes, with the name it gave it. */
  file: async (
    path: string,
    init?: RequestInit,
  ): Promise<{ blob: Blob; filename: string | null }> => {
    const res = await respond(path, init)
    return { blob: await res.blob(), filename: filenameOf(res) }
  },
  /** Multipart file upload — does NOT set Content-Type (browser sets it with boundary). */
  upload: <T>(path: string, form: FormData) =>
    request<T>(path, { method: 'POST', body: form, headers: {} }),
}
