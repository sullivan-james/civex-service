import { api } from './client'
import { putToCivex, type UploadInfo } from './put'

/** Where a file is stored, stamped on file values in record responses. */
export interface FileLocation {
  /** The volume holding it; null when it isn't on any volume Civex knows. */
  volume: string | null
  /** `remote`: another device added it and it isn't on this computer yet;
   * opening or exporting it downloads it from the server. `absent`: not on
   * this computer and the server said it hasn't got it (missing). */
  state:
    | 'online'
    | 'offline'
    | 'wrong_drive'
    | 'readonly'
    | 'retired'
    | 'unknown'
    | 'remote'
    | 'absent'
    | 'arriving'
    | 'kept'
  /** Can be opened right now; null when unknown. */
  available: boolean | null
  /** Why it can't be opened, in plain words (blank when it can). */
  reason?: string
  /** What to do about it, e.g. which drive to plug in (blank when nothing). */
  fix?: string
  /** Whether the server has said it holds it (`false`: other computers
   * can't open it yet). Absent when the project doesn't sync. */
  sent?: boolean
  /** Its upload (a file here) or download (one not here) was cancelled: it
   * stays where it is until sent or fetched again. */
  cancelled?: boolean
}

export interface FileRef {
  sha256: string
  filename: string
  size: number
  volume: string
  /** Its media (MIME) type, judged by its name when it was stored. */
  media_type?: string
  resolved_filename?: string
  location?: FileLocation | null
}

export { UploadConnectionError, type UploadInfo } from './put'

/** What `PUT /files/batch` answers: the files stored, in order, and where it
 * stopped if one couldn't be stored. */
export interface BatchResult {
  files: FileRef[]
  stopped: { index: number; message: string } | null
}

/** Most files, and most bytes, sent in one request. A file larger than the
 * byte limit goes in a request of its own. */
export const BATCH_FILES = 64
export const BATCH_BYTES = 256 * 1024 * 1024

/** A selection split into requests: in order, each at most `BATCH_FILES`
 * files and `BATCH_BYTES` (or one larger file alone). */
export function fileBatches<T>(
  files: T[],
  maxFiles = BATCH_FILES,
  maxBytes = BATCH_BYTES,
  sizeOf: (item: T) => number = (item) => (item as { size: number }).size,
): T[][] {
  const batches: T[][] = []
  let batch: T[] = []
  let bytes = 0
  for (const file of files) {
    if (
      batch.length &&
      (batch.length >= maxFiles || bytes + sizeOf(file) > maxBytes)
    ) {
      batches.push(batch)
      batch = []
      bytes = 0
    }
    batch.push(file)
    bytes += sizeOf(file)
  }
  if (batch.length) batches.push(batch)
  return batches
}

export interface FileCopy {
  volume: string
  /** Where the object is, or would be, on that volume. */
  path: string
  /** null: recorded there, but the volume can't be checked now. */
  present: boolean | null
  state: string
  network: boolean
  /** Live records whose file is this copy (each points at one). */
  records: number
}

/** Where a file's content is stored and what uses it. */
export interface FileInfo {
  sha256: string
  size: number | null
  copies: FileCopy[]
  records: number
  jobs: number
  collections: { id: string; name: string | null; records: number }[]
  /** The live records that use it, named, with the records above each
   * (at most 200; `records` is the full count). */
  /** Deleted records that still reference it: they keep it while they can
   * be restored, but don't count as using it. */
  deleted_records?: number
  /** The releases that keep it, by name. */
  releases?: string[]
  uses?: {
    id: string
    name: string
    collection: string | null
    trail: string[]
  }[]
}

export const filesApi = {
  /** How many more bytes of files the host will take for this project (null:
   * no limit), so a file that will not fit is refused before it is sent. */
  room: () =>
    api
      .get<{ room_bytes: number | null }>('/files/room')
      .then((r) => r.room_bytes),

  info: (sha256: string) => api.get<FileInfo>(`/files/${sha256}/info`),

  /** Adds files to civex in one streamed request (`PUT /files/batch`): a
   * line listing their names and sizes, then their bytes back to back, so
   * the server writes each straight to storage and many files cost one
   * request. The body is a `Blob` of the `File`s, which the browser reads
   * from disk as it sends (nothing is copied into memory). Use `fileBatches`
   * to split a selection into requests of a sensible size.
   *
   * `onProgress` is told the bytes sent of the files (not counting the list);
   * once every byte is sent it is called again with `saving: true`, because
   * the server is still hashing and writing the last file. A file the server
   * couldn't store ends the batch: the answer holds those before it and
   * `stopped` says which and why. A dropped connection rejects with an
   * `UploadConnectionError`; aborting `signal` with an `AbortError`. */
  uploadBatch: (
    files: File[],
    onProgress?: (info: UploadInfo) => void,
    collectionId?: string,
    signal?: AbortSignal,
  ): Promise<BatchResult> => {
    const list = new TextEncoder().encode(
      JSON.stringify(files.map((f) => ({ name: f.name, size: f.size }))) + '\n',
    )
    return putToCivex(
      `/files/batch${collectionId ? `?collection=${encodeURIComponent(collectionId)}` : ''}`,
      new Blob([list, ...files]),
      files.reduce((n, f) => n + f.size, 0),
      onProgress,
      signal,
      list.length,
    )
  },
}
