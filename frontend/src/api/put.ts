import { apiUrl, applyHostHeaders } from '../utils/host'
import { ApiError, signInAgain } from './client'

/** Adding a file failed because the connection to civex dropped or timed
 * out, not because civex refused it: trying again can help. */
export class UploadConnectionError extends Error {}

/** What an upload reports as it goes. */
export interface UploadInfo {
  loaded: number
  total: number
  /** Every byte is sent; the server is still saving the file. */
  saving: boolean
}

export const cancelled = () =>
  new DOMException('Upload cancelled', 'AbortError')

/** `PUT` that says how much has gone (`fetch` can't). Resolves with the
 * request once it is answered, whatever the answer; aborting `signal` rejects
 * with an `AbortError`, a dropped connection with an `UploadConnectionError`. */
export function put(
  url: string,
  body: Blob,
  {
    signal,
    prepare,
    onSent,
    onAllSent,
  }: {
    signal?: AbortSignal
    prepare?: (xhr: XMLHttpRequest) => void
    onSent?: (bytes: number) => void
    onAllSent?: () => void
  },
): Promise<XMLHttpRequest> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) return reject(cancelled())
    const xhr = new XMLHttpRequest()
    xhr.open('PUT', url)
    prepare?.(xhr)
    const abort = () => xhr.abort()
    signal?.addEventListener('abort', abort, { once: true })
    const over = (settle: () => void) => () => {
      signal?.removeEventListener('abort', abort)
      settle()
    }
    xhr.upload.onprogress = (e) => onSent?.(e.loaded)
    xhr.upload.onload = () => onAllSent?.()
    xhr.onabort = over(() => reject(cancelled()))
    xhr.onerror = over(() =>
      reject(new UploadConnectionError('The connection dropped')),
    )
    xhr.onload = over(() => resolve(xhr))
    xhr.send(body)
  })
}

/** Sends files to civex and reads its answer. `onProgress` is told of the
 * files' `total` bytes, which are the last of `body`; once all are sent it is
 * called again with `saving: true`, because the server is still storing them.
 * A refusal rejects with an `ApiError`. */
export async function putToCivex<T>(
  path: string,
  body: Blob,
  total: number,
  onProgress?: (info: UploadInfo) => void,
  signal?: AbortSignal,
  before = 0,
): Promise<T> {
  const xhr = await put(apiUrl(path), body, {
    signal,
    prepare: applyHostHeaders,
    onSent: (bytes) =>
      onProgress?.({
        loaded: Math.min(total, Math.max(0, bytes - before)),
        total,
        saving: false,
      }),
    onAllSent: () => onProgress?.({ loaded: total, total, saving: true }),
  })
  // A proxy in front of civex (the dev server) couldn't reach it.
  if (xhr.status === 502 || xhr.status === 504)
    throw new UploadConnectionError(`Couldn't reach civex (${xhr.status})`)
  if (xhr.status === 401) signInAgain()
  const ok = xhr.status >= 200 && xhr.status < 300
  let answer
  try {
    answer = JSON.parse(xhr.responseText)
  } catch {
    if (ok) throw new Error('civex sent an answer that could not be read')
    answer = {}
  }
  if (!ok) throw new ApiError(answer?.detail, xhr.status, answer ?? {})
  return answer
}
