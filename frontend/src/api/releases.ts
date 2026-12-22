import type { AuditChange } from './audit'
import type { Citation } from './citation'
import { ApiError, api } from './client'
import {
  filenameOf,
  progressHeaders,
  type FileExportResult,
  type FilePlanSummary,
  type GatherResult,
} from './fileAccess'
import { apiUrl, hostFetch, releaseWriteUrl } from '../utils/host'

/** What a release covers: the whole project (`{}`), some collections, the
 * records a query lists, or chosen records (each with the records above it). */
export interface ReleaseScope {
  collections?: string[]
  query?: Record<string, unknown>
  records?: string[]
}

/** A frozen, citable copy of the data (`GET /releases`). */
export interface Release {
  id: string
  name: string
  title: string
  description: string | null
  /** The project's citation as it was when the release was made (its title
   * and description are the release's own). */
  citation: Citation
  doi: string | null
  scope: ReleaseScope
  content_hash: string
  bundle_sha256: string
  bundle_size: number
  counts: Record<string, number | string[]>
  local_seq: number | null
  feed_seq: number | null
  civex_version: string
  created_at: string
  created_by: string | null
  updated_at: string | null
  withdrawn_at: string | null
  withdrawn_by: string | null
  withdrawn_reason: string | null
  /** When its data was given up: what is left is this record of it. */
  yanked_at: string | null
  yanked_by: string | null
  yanked_reason: string | null
  file_name: string
  /** Comparing it with the data now is long: run it as a job. */
  compare_in_background: boolean
  /** The views it offers (open standards): what every download and deposit
   * of it gives, besides release.json and CITATION.cff. */
  views: string[]
  /** Whether kinds' and fields' descriptions go with every view. */
  descriptions: boolean
  /** Every view a release can offer, in order. */
  view_options: ReleaseViewOption[]
  /** Why a view it offers can't be made now, by view. */
  view_problems: Record<string, string[]>
  /** The workflow code it holds, to be looked at before it is published. */
  code?: ReleaseCode | null
}

export interface ReleaseCodeFile {
  name: string
  size: number
  /** Whether the secret check read it (not when not text or over 1 MiB). */
  checked: boolean
  /** What the check found, and on which line; null when nothing. */
  flag: string | null
  line: number | null
  /** Flagged, but its maker said it holds no secret: it goes with every copy. */
  included: boolean
}

export interface ReleaseCode {
  hash: string
  /** Those the check flagged first. */
  files: ReleaseCodeFile[]
  needed: boolean
  confirmed_by: string | null
  confirmed_at: string | null
}

export interface ReleaseViewOption {
  key: string
  label: string
  /** What it is for, in one line. */
  line: string
  version: string
  default: boolean
}

/** What of the chosen records a release publishes (`ReleaseRulesRequest`). */
export interface ReleaseRulesBody {
  only_kinds?: string[]
  not_kinds?: string[]
  max_file_bytes?: number | null
  only_file_fields?: string[]
  leave_out_fields?: string[]
}

export interface ReleaseScopeBody {
  collections?: string[] | null
  query?: Record<string, unknown> | null
  records?: string[] | null
  rules?: ReleaseRulesBody | null
  include_workflows?: boolean
}

/** What the rules left out of a release (`counts.omitted`). */
export interface ReleaseOmitted {
  files: number
  bytes: number
  kinds: Record<string, number>
  reasons: Record<string, number>
  fields: string[]
}

export interface KindTotals {
  files: number
  bytes: number
}

/** `POST /releases/plan`: what a release would hold, after the rules. */
export interface ReleasePlanResult {
  records: number
  files: number
  file_bytes: number
  omitted_files: number
  omitted_bytes: number
  omitted_by_kind: Record<string, KindTotals>
  omitted_by_reason: Record<string, number>
  kept_by_kind: Record<string, KindTotals>
  fit: {
    fits: boolean
    bytes: number
    over_bytes: number
    largest_file_too_big: boolean
    drop: { kind: string; files: number; bytes: number; accept: string }[]
    enough: boolean
  } | null
}

export interface ReleaseMetadata {
  title?: string
  description?: string | null
  doi?: string | null
  /** Corrections to the release's frozen copy of the citation. */
  citation?: Partial<Citation>
  /** The views it offers. */
  views?: string[]
  /** Whether kinds' and fields' descriptions go with every view. */
  descriptions?: boolean
}

/** What yanking would give up, counted by the clean-up's own rule. */
export interface YankPlan {
  name: string
  files: number
  unused_files: number
  unused_bytes: number
  kept_files: number
}

export interface ReleaseFilePlan extends FilePlanSummary {
  /** Small enough to download as one zip. */
  zip_allowed: boolean
}

export interface ReleaseCitation {
  text: string
  bibtex: string
  cff: string
}

export interface ReleaseVerify {
  name: string
  matches: boolean
  expected: string
  actual: string | null
  bundle_intact: boolean
  files: number
  files_not_here: number
  files_unchecked: number
  files_read: number
  files_bad: string[]
  deep: boolean
  problems: string[]
  notes: string[]
}

export interface CollectionComparison {
  collection_id: string
  collection: string | null
  added: number
  changed: number
  removed: number
  in_scope: boolean
}

export interface StructureChange {
  kind: 'schema' | 'field'
  change: 'added' | 'removed' | 'changed'
  name: string | null
  schema: string | null
  what: string[]
}

/** A release compared with the data now, record by record. */
export interface ReleaseComparison {
  name: string
  records: number
  unchanged: number
  added: number
  changed: number
  removed: number
  collections: CollectionComparison[]
  structure: StructureChange[]
  at: number
}

export type ComparedKind = 'added' | 'changed' | 'removed'

export interface ComparedRecord {
  id: string
  name: string | null
  collection: string | null
  schema: string | null
  live: boolean
}

const at = (name: string) => `/releases/${encodeURIComponent(name)}`

export const releasesApi = {
  list: () => api.get<Release[]>('/releases'),
  /** What a release of this scope and rules would hold; with `target` (or the
   * limits) whether it fits and what to leave out if not. */
  plan: (
    body: ReleaseScopeBody & {
      target?: string
      max_bytes?: number
      max_file_bytes?: number
    },
  ) => api.post<ReleasePlanResult>('/releases/plan', body),
  get: (name: string) => api.get<Release>(at(name)),
  correct: (name: string, body: ReleaseMetadata) =>
    api.patch<Release>(releaseWriteUrl(name), body),
  confirmCode: (name: string, hash: string, include: string[]) =>
    api.post<Release>(releaseWriteUrl(name, '/code-review'), { hash, include }),
  /** One workflow file of the release, to read before confirming. */
  codeFile: (name: string, path: string) =>
    api.get<{ file: ReleaseCodeFile; text: string | null }>(
      `${at(name)}/code/${path.split('/').map(encodeURIComponent).join('/')}`,
    ),
  withdraw: (name: string, reason: string) =>
    api.post<Release>(releaseWriteUrl(name, '/withdraw'), { reason }),
  planYank: (name: string) => api.get<YankPlan>(`${at(name)}/yank`),
  yank: (name: string, reason: string) =>
    api.post<Release>(
      `${releaseWriteUrl(name, '/yank')}?confirm=${encodeURIComponent(name)}`,
      { reason },
    ),
  citation: (name: string) => api.get<ReleaseCitation>(`${at(name)}/citation`),
  verify: (name: string, deep = false, progressId?: string) =>
    api.post<ReleaseVerify>(
      `${at(name)}/verify${deep ? '?deep=true' : ''}`,
      {},
      progressHeaders(progressId),
    ),
  filePlan: (name: string) =>
    api.post<ReleaseFilePlan>(`${at(name)}/files/plan`, {}),
  exportFiles: (
    name: string,
    body: {
      mode: 'link' | 'copy'
      volume?: string
      /** Any folder of this computer to make it in. */
      folder?: string
      /** Also put the records in, in the form civex reads back. */
      allow_partial?: boolean
      open?: boolean
    },
    progressId?: string,
  ) =>
    api.post<FileExportResult>(
      `${at(name)}/files/export`,
      body,
      progressHeaders(progressId),
    ),
  zipFiles: async (
    name: string,
    allowPartial: boolean,
    progressId?: string,
  ) => {
    const res = await hostFetch(
      apiUrl(`${at(name)}/files/zip?allow_partial=${allowPartial}`),
      { method: 'POST', headers: progressHeaders(progressId) },
    )
    if (!res.ok) {
      const body = await res.json().catch(() => ({}))
      throw new ApiError(body.detail, res.status, body)
    }
    return { blob: await res.blob(), filename: filenameOf(res) }
  },
  gatherFiles: (name: string, volume: string) =>
    api.post<GatherResult>(`${at(name)}/files/gather`, { volume }),
  compare: (name: string, progressId?: string) =>
    api.post<ReleaseComparison>(
      `${at(name)}/compare`,
      {},
      progressHeaders(progressId),
    ),
  comparedRecords: (
    name: string,
    kind: ComparedKind,
    offset: number,
    limit: number,
    collection?: string,
  ) => {
    const q = new URLSearchParams({
      kind,
      offset: String(offset),
      limit: String(limit),
    })
    if (collection) q.set('collection', collection)
    return api.get<{ total: number; items: ComparedRecord[] }>(
      `${at(name)}/compare/records?${q}`,
    )
  },
  recordDifferences: (name: string, id: string) =>
    api.get<AuditChange[]>(
      `${at(name)}/compare/records/${encodeURIComponent(id)}`,
    ),
  /** Where the bundle downloads from (fetched from the server first on a
   * copy that hasn't got it). */
  bundleUrl: (name: string) => apiUrl(`${at(name)}/bundle`),
  /** Writes its copy straight onto a drive of this computer (none: the
   * project folder). */
  save: (name: string, folder: string | null) =>
    api.post<{ path: string; opened: boolean }>(`${at(name)}/save`, { folder }),
}
