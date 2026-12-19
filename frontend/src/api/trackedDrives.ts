import { api } from './client'
import type { ImportJob } from './fileImports'

/** A folder of a tracked drive and its fingerprinted files. */
export interface TrackedFolder {
  /** From the drive's root ('' = all of it). */
  path: string
  files: number
  bytes: number
  /** Not as they were fingerprinted. */
  changed: number
  /** Not there when last looked. */
  missing: number
}

/** A drive whose files Civex uses where they are, read only. */
export interface TrackedDrive {
  key: string
  label: string
  path: string
  state: 'readonly' | 'offline' | 'wrong_drive'
  reason: string
  fix: string
  /** False: the drive took no marker and is known by its path. */
  marker: boolean
  folders: TrackedFolder[]
  files: number
  bytes: number
  changed: number
  missing: number
}

export interface TrackedFile {
  path: string
  sha256: string
  size: number
  state: 'ok' | 'changed' | 'missing'
}

/** A connected drive the person may pick as a tracked drive. */
export interface DriveCandidate {
  path: string
  label: string
  folders_found: number
  marker: string | null
}

export interface CheckReport {
  looked: number
  ok: number
  changed: number
  missing: number
  back: number
  stopped: boolean
}

export interface AcceptReport {
  accepted: number
  /** Records now using the new content. */
  records_moved: number
  /** Records left on the old content, which is still kept elsewhere. */
  records_kept: number
  stopped: boolean
}

export interface UntrackPlan {
  folder: string
  files: number
  bytes: number
  /** Records whose every file is only in this folder. */
  records_only_here: number
  records_removed: number
  done: boolean
  examples: string[]
}

const base = '/tracked-drives'
const one = (key: string) => `${base}/${encodeURIComponent(key)}`

export const trackedDrivesApi = {
  list: () => api.get<TrackedDrive[]>(base),
  get: (key: string) => api.get<TrackedDrive>(one(key)),
  files: (
    key: string,
    opts: { state?: TrackedFile['state'][]; after?: string; limit?: number },
  ) => {
    const q = new URLSearchParams()
    for (const s of opts.state ?? []) q.append('state', s)
    if (opts.after) q.set('after', opts.after)
    if (opts.limit) q.set('limit', String(opts.limit))
    return api.get<TrackedFile[]>(`${one(key)}/files?${q.toString()}`)
  },
  check: (key: string) =>
    api.post<ImportJob<CheckReport>>(`${one(key)}/check`, {}),
  candidates: (key: string) =>
    api.get<DriveCandidate[]>(`${one(key)}/candidates`),
  pick: (key: string, path: string) =>
    api.post<ImportJob<TrackedDrive>>(`${one(key)}/pick`, { path }),
  accept: (key: string, paths: string[]) =>
    api.post<ImportJob<AcceptReport>>(`${one(key)}/accept`, { paths }),
  untrackPreview: (key: string, folder: string) =>
    api.post<UntrackPlan>(`${one(key)}/untrack/preview`, { folder }),
  untrack: (key: string, folder: string, removeRecords: boolean) =>
    api.post<ImportJob<UntrackPlan>>(`${one(key)}/untrack`, {
      folder,
      remove_records: removeRecords,
    }),
}
