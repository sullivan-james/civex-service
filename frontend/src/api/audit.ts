import type { SyncConflict } from './remote'
import { api } from './client'
import { progressHeaders } from './fileAccess'
import type { FilterTreeWire } from '../utils/filterTree'
import type { Blocker } from './restore'
import type { RunFilterField } from './workflows'

/** One field (or, for a schema, collection or view, one attribute) an entry
 * changed. `before` / `after` are null when unset on that side, so a create
 * has only afters and a delete only befores. */
export interface AuditChange {
  field: string
  /** The field's display name now; null when it has since been renamed or
   * deleted, and for entries that aren't about a record. */
  label: string | null
  dtype: string | null
  before: unknown
  after: unknown
  /** Set when this field has since been deleted: `deleted` can still be
   * restored (on `schema_name`), `gone` was deleted for good. */
  deleted?: {
    status: 'deleted' | 'gone'
    id: string
    schema_name?: string
    deleted_at?: string | null
  } | null
}

export interface AuditNow {
  kind: 'record' | 'collection' | 'schema' | 'field'
  /** What to restore or purge it by: a record's or field's id, else its name. */
  ref: string | null
  /** live: it exists; deleted: in Recently Deleted, restorable; gone: purged. */
  status: 'live' | 'deleted' | 'gone'
  name: string | null
  /** Known even for a record that is gone for good; for a field, the schema
   * it belongs to. */
  schema_name: string | null
  collection: string | null
  deleted_at: string | null
}

export interface AuditLogEntry {
  id: string
  /** Who made the change, as the machine that made it reported it (the name
   * chosen in the project, else the OS user). Not verified. Null for entries
   * from before it was recorded. */
  actor?: string | null
  /** For a synced change, the device it came through, as the authority stamped
   * it from that device's token (verified). */
  device?: string | null
  action: string
  entity_type: string
  entity_id: string
  /** Full entity snapshot before the change. Null on create. */
  old_data: Record<string, unknown> | null
  /** Full entity snapshot after the change. Null on delete. */
  new_data: Record<string, unknown> | null
  /** What the entry changed, worked out by the server, in schema order. */
  changes: AuditChange[]
  /** Where the record this is about is now, so a lost one can be told from
   * one that was edited, deleted or purged. Null for anything but a record. */
  now: AuditNow | null
  /** What became of this change when it was sent to the authority, if it did
   * not go in as made: the same rows as the sync review, open or settled. */
  sync?: SyncConflict[]
  /** Its details are no longer kept (retention): who, what and when only. */
  thinned?: boolean
  timestamp: string
}

export interface PaginatedAuditLog {
  items: AuditLogEntry[]
  total: number
  offset: number
  limit: number
}

/** What a history table can ask for: one kind of action, and an order
 * (`timestamp` or `action`, then `:asc` / `:desc`). */
export interface AuditView {
  action?: string
  sort?: string
}

/** `<base>/audit` with paging and the view, for every entity's history. */
export function auditUrl(
  base: string,
  offset: number,
  limit: number,
  view?: AuditView,
): string {
  const qs = new URLSearchParams({
    offset: String(offset),
    limit: String(limit),
  })
  if (view?.action) qs.set('action', view.action)
  if (view?.sort) qs.set('sort', view.sort)
  return `${base}/audit?${qs}`
}

/** apply: still as the entry left it; conflict: edited since (put back only
 * when forced); same: already the older value; skipped: can't be put back. */
export type RevertStatus = 'apply' | 'conflict' | 'same' | 'skipped'

export interface RevertField {
  field: string
  label: string | null
  dtype: string | null
  current: unknown
  target: unknown
  status: RevertStatus
  reason: string | null
}

export interface RevertPlan {
  audit_id: string
  entity_type: string
  entity_id: string
  /** update puts fields back, restore undoes a delete, delete undoes a create. */
  kind: 'update' | 'restore' | 'delete' | null
  fields: RevertField[]
  /** Why nothing can be undone at all. */
  blocked: string | null
  /** When a deleted record can't come back yet, what to restore first. */
  blocker: Blocker | null
  can_apply: boolean
  has_conflicts: boolean
}

export interface RevertResult {
  audit_id: string
  entity_id: string
  kind: string
  applied: string[]
}

/** How history is stored: what is left to convert to what-changed form, how far
 * the background conversion has got, and the room a reclaim would give back. */
export interface HistoryStorage {
  whole_entries: number
  converting: boolean
  done: number | null
  total: number | null
  /** The database file (SQLite) or the project's tables (PostgreSQL). */
  size_bytes: number | null
  free_bytes: number | null
  /** free_bytes is estimated from the catalogs (PostgreSQL). */
  estimate?: boolean
  /** PostgreSQL: the tables a reclaim rewrites; null on SQLite. */
  reclaim_tables?:
    { name: string; size_bytes: number; free_bytes: number }[] | null
  /** False where the host doesn't offer a reclaim. */
  can_reclaim?: boolean
  /** After a reclaim: tables left for later because they were busy. */
  reclaim_skipped?: string[]
}

export const auditApi = {
  storage: () => api.get<HistoryStorage>('/audit/storage'),
  /** Give unused room back to the disk (SQLite VACUUM, PostgreSQL VACUUM FULL). */
  reclaimStorage: () => api.post<HistoryStorage>('/audit/storage/reclaim', {}),

  /** The fields a history filter may test, with their types and operators. */
  filterFields: () => api.get<RunFilterField[]>('/audit/filter-fields'),

  /** The project's history as events: a batch is one, however much it holds. */
  events: (query: AuditEventQuery, offset = 0, limit = 25) =>
    api.get<PaginatedAuditEvents>(eventsUrl(query, offset, limit)),

  /** History from before this project was copied, read from the server now
   * and not kept here. `before` is the previous page's `next_before`. */
  earlier: (before: number | null, limit = 25, under?: string) => {
    const qs = new URLSearchParams({ limit: String(limit) })
    if (before != null) qs.set('before', String(before))
    if (under) qs.set('under', under)
    return api.get<EarlierAudit>(`/audit/earlier?${qs}`)
  },

  /** The changes in one batch. */
  batchEntries: (id: string, offset = 0, limit = 25) =>
    api.get<PaginatedAuditLog>(
      `/audit/batches/${id}/entries?offset=${offset}&limit=${limit}`,
    ),

  /** What restoring every deleted thing the filter matches would do. */
  restoreAllPlan: (query: AuditEventQuery, progressId?: string) => {
    const qs = new URLSearchParams()
    if (query.filter) qs.set('filter', JSON.stringify(query.filter))
    if (query.search) qs.set('q', query.search)
    if (query.batch) qs.set('batch', query.batch)
    return api.get<RestoreAllPlan>(
      `/audit/restore-all?${qs}`,
      progressHeaders(progressId),
    )
  },

  /** Restore every deleted thing the filter matches, as one event in history. */
  restoreAll: (
    query: AuditEventQuery,
    progressId?: string,
    planKey?: string | null,
  ) =>
    api.post<RestoreAllResult>(
      '/audit/restore-all',
      {
        filter: query.filter ?? null,
        q: query.search ?? null,
        batch: query.batch ?? null,
        // The plan just shown: restoring reuses what it found, unless
        // history has moved since.
        plan_key: planKey ?? null,
      },
      progressHeaders(progressId),
    ),

  /** What undoing the entry would do, without doing it. */
  revertPlan: (id: string) => api.get<RevertPlan>(`/audit/${id}/revert`),

  /** Undo the entry. Fields edited since are left alone unless `force`. */
  revert: (id: string, options: { fields?: string[]; force?: boolean } = {}) =>
    api.post<RevertResult>(`/audit/${id}/revert`, options),

  /** What undoing a whole bulk edit would do, each change judged as a single
   * revert would judge it. */
  batchRevertPlan: (batchId: string, force = false) =>
    api.get<BatchRevert>(`/audit/batches/${batchId}/revert?force=${force}`),

  /** Undo a whole bulk edit, as one new event in history. */
  /** Start a batch, for work done over many requests (an import). */
  openBatch: (kind: AuditBatch['kind'], label: string) =>
    api.post<AuditBatch>('/audit/batches', { kind, label }),
  revertBatch: (batchId: string, force = false) =>
    api.post<BatchRevert>(`/audit/batches/${batchId}/revert`, { force }),

  /** What rolling back to a point (undoing everything after an entry or
   * batch, by anyone, narrowed by the filter) would do. */
  revertAfterPlan: (anchor: string, query: AuditEventQuery = {}) => {
    const qs = new URLSearchParams({ anchor })
    if (query.filter) qs.set('filter', JSON.stringify(query.filter))
    if (query.search) qs.set('q', query.search)
    return api.get<BatchRevert>(`/audit/revert-after?${qs}`)
  },

  /** Roll back to the point, as one new event in history. */
  revertAfter: (anchor: string, query: AuditEventQuery = {}) =>
    api.post<BatchRevert>('/audit/revert-after', {
      anchor,
      filter: query.filter ? JSON.stringify(query.filter) : null,
      q: query.search ?? null,
    }),
}

/** Undoing a whole bulk edit: planned, or done. */
export interface BatchRevert {
  batch_id: string
  entries: number
  /** Changes undone, or that would be. */
  applied: number
  /** Changes with a field edited since (left as it is unless forced). */
  conflicts: number
  /** Changes with nothing left to undo. */
  same: number
  /** Changes that can't be undone; the first few, with why, in `reasons`. */
  left: number
  reasons: { record_id: string; reason: string }[]
  /** Distinct records involved. */
  records: number
  /** Fields put back, or that would be. */
  fields: number
  /** Rolling back to a point: changes that are not to records, so not undone. */
  not_undone: { kind: string; action: string; count: number }[]
}

/** What restoring everything deleted that a filter matches would do. */
export interface RestoreAllPlan {
  collections: number
  schemas: number
  fields: number
  records: number
  things: number
  /** Records that would be live afterwards, counting what came back with each. */
  restores: number
  /** Matched, but under something deleted that is not in the set. */
  blocked: number
  /** Send back on restoring, to reuse what this plan found. */
  key?: string | null
}

export interface RestoreAllResult {
  restored: number
  records: number
  blocked: number
}

/** What a bulk operation was: an import, a delete that took a tree with it, a
 * workflow run. */
export interface AuditBatch {
  id: string
  kind:
    | 'import'
    | 'delete'
    | 'restore'
    | 'purge'
    | 'workflow'
    | 'move'
    | 'edit'
    | 'undo'
  /** A workflow's name, or the file imported. */
  label: string | null
  /** What started it: a workflow run's id. */
  ref: string | null
  created_at: string
}

/** What a batch holds, by kind of thing and action. */
export interface AuditPart {
  entity_type: string
  action: string
  count: number
}

/** One line of history: a single change, or a whole batch of them. */
export interface AuditEvent {
  id: string
  kind: 'entry' | 'batch'
  timestamp: string
  /** Changes in it that match the filters. */
  count: number
  entry: AuditLogEntry | null
  batch: AuditBatch | null
  parts: AuditPart[]
  /** Who made it (the OS user on the machine that did); for a batch, who made
   * its changes. Null when it was not recorded. */
  actor?: string | null
  /** The device it came through, when synced. */
  device?: string | null
  /** Deletes the authority found already made by another change (not counted
   * in `count` and `parts`), and who made those. */
  already_done?: {
    count: number
    by: string[]
    own?: number
    own_devices?: string[]
  } | null
}

export interface PaginatedAuditEvents {
  items: AuditEvent[]
  total: number
  offset: number
  limit: number
}

/** A page of history from before the project was copied. `next_before` asks for
 * the page before it (null: that was the start); `offline` means the server
 * could not be reached, so nothing was read. */
export interface EarlierAudit {
  items: AuditEvent[]
  next_before: number | null
  offline: boolean
}

/** What the whole-project history can be asked for: the filter tree (over the
 * fields from `filterFields`), a text search and an order. */
export interface AuditEventQuery {
  filter?: FilterTreeWire | null
  search?: string
  sort?: string
  /** Only for restoring: just what this one bulk delete took. */
  batch?: string
}

export function eventsUrl(
  query: AuditEventQuery,
  offset: number,
  limit: number,
) {
  const qs = new URLSearchParams({
    offset: String(offset),
    limit: String(limit),
  })
  if (query.filter) qs.set('filter', JSON.stringify(query.filter))
  if (query.search) qs.set('q', query.search)
  if (query.sort) qs.set('sort', query.sort)
  return `/audit/events?${qs}`
}
