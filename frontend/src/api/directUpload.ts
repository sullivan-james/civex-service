import { createSHA256 } from 'hash-wasm'
import { api } from './client'
import { UploadConnectionError, type FileRef, type UploadInfo } from './files'

/** Files at least this big go straight to storage where the server offers it
 * (`direct_files`); smaller ones go in batches through civex. */
export const DIRECT_MIN_BYTES = 8 * 1024 * 1024
/** Parts on their way at once (each its own request). */
export const PARTS_IN_FLIGHT = 6
/** How often a part is sent before the upload gives up (the connection then
 * counts as dropped, and sending the file again carries on from there). */
export const PART_TRIES = 4
/** Bytes read from disk at a time to hash the file. */
export const HASH_CHUNK = 4 * 1024 * 1024

/** What `POST /files/uploads` answers. */
export interface UploadTarget {
  part_size: number
  parts: { number: number; url: string }[]
  expires_at: number
  ticket: string
}

/** One part: which, and the bytes of the file it holds. */
export interface PlannedPart {
  number: number
  start: number
  end: number // exclusive
  url: string
}

/** The file cut as the server asked: a part per URL, `part_size` bytes each
 * (the last shorter). */
export function planParts(size: number, target: UploadTarget): PlannedPart[] {
  return target.parts.map((p) => ({
    number: p.number,
    start: (p.number - 1) * target.part_size,
    end: Math.min(size, p.number * target.part_size),
    url: p.url,
  }))
}

/** A blob's bytes (FileReader where `arrayBuffer` is missing, as in jsdom). */
function bytesOf(blob: Blob): Promise<ArrayBuffer> {
  if (typeof blob.arrayBuffer === 'function') return blob.arrayBuffer()
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(reader.result as ArrayBuffer)
    reader.onerror = () => reject(reader.error)
    reader.readAsArrayBuffer(blob)
  })
}

/** The SHA-256 of a file (hex), read from disk a chunk at a time, so memory
 * holds one chunk however big the file is. */
export async function sha256Of(
  blob: Blob,
  signal?: AbortSignal,
  chunk = HASH_CHUNK,
): Promise<string> {
  const hasher = await createSHA256()
  hasher.init()
  for (let at = 0; at < blob.size; at += chunk) {
    if (signal?.aborted)
      throw new DOMException('Upload cancelled', 'AbortError')
    const piece = await bytesOf(blob.slice(at, at + chunk))
    hasher.update(new Uint8Array(piece))
  }
  return hasher.digest('hex')
}

/** A file part way through going straight to storage, kept for this page
 * session, so sending it again after a dropped connection sends only the
 * parts not yet in. */
interface Pending {
  target: UploadTarget
  etags: Map<number, string>
  sha256?: Promise<string>
}
const pending = new Map<string, Pending>()
const keyOf = (file: File) => `${file.name}\n${file.size}\n${file.lastModified}`

/** Set once storage refused the browser outright (it doesn't let this page
 * send to it): files then go through civex for the rest of the session. */
let refusedHere = false
export const directRefused = () => refusedHere
/** Whether a file goes straight to storage (where the server offers it). */
export const sendsDirect = (file: { size: number }) =>
  file.size >= DIRECT_MIN_BYTES && !refusedHere
export function resetDirectForTests() {
  refusedHere = false
  pending.clear()
}

/** Thrown when storage can't be reached from this page at all, before any
 * byte went in: the caller sends the file through civex instead. */
export class DirectUnavailable extends Error {}

class PartFailed extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message)
  }
}

/** PUT one part to its URL; its ETag. Reports bytes as they go. */
function putPart(
  part: PlannedPart,
  body: Blob,
  onBytes: (sent: number) => void,
  signal: AbortSignal,
): Promise<string> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('PUT', part.url)
    const abort = () => xhr.abort()
    signal.addEventListener('abort', abort, { once: true })
    const done = () => signal.removeEventListener('abort', abort)
    xhr.upload.onprogress = (e) => onBytes(e.loaded)
    xhr.onabort = () => {
      done()
      reject(new DOMException('Upload cancelled', 'AbortError'))
    }
    xhr.onerror = () => {
      done()
      reject(new PartFailed('The connection dropped', 0))
    }
    xhr.onload = () => {
      done()
      const etag = xhr.getResponseHeader('ETag')
      if (xhr.status >= 200 && xhr.status < 300 && etag) resolve(etag)
      else if (xhr.status >= 200 && xhr.status < 300)
        // Storage took it but won't say its tag to this page.
        reject(new PartFailed('Storage did not answer as expected', 0))
      else reject(new PartFailed(`Storage answered ${xhr.status}`, xhr.status))
    }
    xhr.send(body)
  })
}

const pause = (ms: number, signal: AbortSignal) =>
  new Promise<void>((resolve, reject) => {
    const timer = setTimeout(resolve, ms)
    signal.addEventListener(
      'abort',
      () => {
        clearTimeout(timer)
        reject(new DOMException('Upload cancelled', 'AbortError'))
      },
      { once: true },
    )
  })

/** Sends a file straight to storage: the server names a staging place and
 * the parts, which go several at a time (each tried again when it fails)
 * while the file is hashed; then the server checks what arrived against the
 * hash and stores it. Answers the stored file's reference. Progress is the
 * bytes in; `saving` once they all are and the server is checking. A dropped
 * connection rejects with `UploadConnectionError` (sending it again carries on
 * where it stopped); `DirectUnavailable` when storage can't be reached from
 * here at all (send it through civex); aborting `signal`, `AbortError`, and
 * what was sent is dropped. */
export async function sendDirect(
  file: File,
  onProgress: (info: UploadInfo) => void,
  signal: AbortSignal,
): Promise<FileRef> {
  const key = keyOf(file)
  let job = pending.get(key)
  if (job && job.target.expires_at * 1000 < Date.now() + 60_000) {
    pending.delete(key) // its URLs are about to stop working: start again
    job = undefined
  }
  if (!job) {
    const target = await api.post<UploadTarget>('/files/uploads', {
      size: file.size,
    })
    job = { target, etags: new Map() }
    pending.set(key, job)
  }
  const current = job
  const stopped = () => {
    pending.delete(key)
    void api
      .post('/files/uploads/abort', { ticket: current.target.ticket })
      .catch(() => undefined)
  }
  if (signal.aborted) {
    stopped()
    throw new DOMException('Upload cancelled', 'AbortError')
  }
  // Hashed alongside the sending, once per file however often it is resumed.
  current.sha256 ??= sha256Of(file)
  current.sha256.catch(() => pending.delete(key))

  const parts = planParts(file.size, current.target)
  const sent = new Map<number, number>()
  for (const p of parts)
    if (current.etags.has(p.number)) sent.set(p.number, p.end - p.start)
  const report = () => {
    let loaded = 0
    for (const n of sent.values()) loaded += n
    onProgress({ loaded, total: file.size, saving: false })
  }
  report()

  const inner = new AbortController()
  const stopAll = () => inner.abort()
  signal.addEventListener('abort', stopAll, { once: true })
  const todo = parts.filter((p) => !current.etags.has(p.number))
  let failure: unknown = null
  let anyIn = current.etags.size > 0

  async function sendPart(part: PlannedPart) {
    for (let attempt = 1; ; attempt++) {
      try {
        const etag = await putPart(
          part,
          file.slice(part.start, part.end),
          (n) => {
            sent.set(part.number, n)
            report()
          },
          inner.signal,
        )
        current.etags.set(part.number, etag)
        sent.set(part.number, part.end - part.start)
        anyIn = true
        report()
        return
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') throw err
        sent.delete(part.number)
        report()
        // Storage that never let this page in: not a dropped connection.
        if (!anyIn && err instanceof PartFailed && err.status === 0) {
          if (attempt >= 2) throw new DirectUnavailable(err.message)
        } else if (
          err instanceof PartFailed &&
          err.status >= 400 &&
          err.status < 500 &&
          err.status !== 408 &&
          err.status !== 429
        ) {
          pending.delete(key) // its URL is no good: start the file again
          throw new UploadConnectionError(err.message)
        }
        if (attempt >= PART_TRIES)
          throw new UploadConnectionError(
            err instanceof Error ? err.message : String(err),
          )
        await pause(500 * 2 ** (attempt - 1), inner.signal)
      }
    }
  }

  try {
    const queue = [...todo]
    const lanes = Array.from(
      { length: Math.min(PARTS_IN_FLIGHT, queue.length) },
      async () => {
        while (queue.length && !failure) {
          const part = queue.shift()!
          try {
            await sendPart(part)
          } catch (err) {
            failure ??= err
            inner.abort()
          }
        }
      },
    )
    await Promise.all(lanes)
    if (failure) throw failure
    const sha256 = await current.sha256
    if (signal.aborted) throw new DOMException('Upload cancelled', 'AbortError')
    onProgress({ loaded: file.size, total: file.size, saving: true })
    let ref: FileRef
    try {
      ref = await api.post<FileRef>('/files/uploads/complete', {
        ticket: current.target.ticket,
        sha256,
        filename: file.name,
        parts: [...current.etags].map(([number, etag]) => ({ number, etag })),
      })
    } catch (err) {
      // The answer was lost: asking again answers the same.
      if (err instanceof TypeError) throw new UploadConnectionError(err.message)
      throw err
    }
    pending.delete(key)
    return ref
  } catch (err) {
    if (
      signal.aborted ||
      (err instanceof DOMException && err.name === 'AbortError')
    ) {
      stopped()
      throw new DOMException('Upload cancelled', 'AbortError')
    }
    if (err instanceof DirectUnavailable) {
      refusedHere = true
      stopped()
    } else if (!(err instanceof UploadConnectionError)) {
      pending.delete(key) // refused: nothing to carry on from
    }
    throw err
  } finally {
    signal.removeEventListener('abort', stopAll)
  }
}
