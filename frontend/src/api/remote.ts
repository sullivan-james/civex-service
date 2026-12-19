import { api } from './client'
import type { RunRow } from './workflows'

/** How this project stands with the authority it follows. */
/** Cancelled files to move again: these, or every one. */
export interface MoveAgain {
  sha256?: string[]
  cancelled?: boolean
}

export interface MovedAgain {
  requested: boolean
  lifted: number
  /** Hashes given that weren't cancelled. */
  unknown: string[]
}

export interface RemoteStatus {
  configured: boolean
  remote: string | null
  project_id: string
  /** The schedule is stopped; Sync now still works. */
  paused: boolean
  interval_seconds: number
  /** How fast files go up in the background: 'auto', 'off' or megabytes a
   * second. */
  upload_limit?: string
  /** Which files this computer keeps a copy of: every file (downloaded in the
   * background), or only those opened or exported. */
  download_files: 'all' | 'opened'
  /** Files the records here cite that aren't on this computer yet. */
  files_to_fetch: number
  /** Files records here cite that nothing can supply: not on a drive here, and
   * the server said it hasn't got them either. Not downloading. */
  files_missing?: number
  /** Like `files_missing`, but a record citing them changed lately: the
   * device that added them may still be uploading them. */
  files_arriving?: number
  /** Files of fields set not to upload to the host: kept on the devices that
   * hold them, so neither missing nor arriving. */
  files_kept?: number
  /** Files records here cite that aren't on this computer and can be
   * downloaded: what keeping every file would fetch. */
  files_not_here?: number
  /** History from before this copy was made can be read from the server. */
  earlier_history?: boolean
  /** Files records here cite that the server hasn't said it holds yet. */
  files_to_send: number
  /** Why those haven't gone; null when there are none. */
  files_waiting?: FilesWaiting | null
  /** Uploads cancelled here: the files stay until sent again. */
  files_cancelled_up?: number
  /** Downloads cancelled here: the files stay on the server until fetched. */
  files_cancelled_down?: number
  /** Files going up or coming down, which happens apart from syncing. */
  files_progress?: SyncProgress | null
  /** This project is itself an authority. */
  serving: boolean
  /** Changes made here that have not been sent. */
  pending: number
  seeding?: number
  open_conflicts: number
  last_synced_at: string | null
  last_error: string | null
  last_error_at: string | null
  running: boolean
  /** What the last sync run by this server did (null until one has run). */
  last_result: SyncResult | null
  /** How far a long step has got while one runs on this server. */
  progress: SyncProgress | null
  /** A connect started here is still running (copying can take a while). */
  connecting: boolean
  /** Why the last connect started here failed, in a person's words, and the
   * technical text behind it. */
  connect_error: string | null
  /** `no_access`: the hub refused this computer; a person there must let it in. */
  connect_error_kind?: string | null
  connect_error_detail?: string | null
  /** The civex this computer runs. */
  version?: string
  /** This computer asked to join and waits for a person to approve the code
   * on the server. */
  awaiting_approval?: {
    code: string
    expires_at: number
    /** Where a person approves it, when the server has a page for that. */
    verify_url?: string | null
    /** The address being joined: a page is opened only on its origin. */
    address?: string | null
  } | null
}

export interface SyncDevice {
  name: string
  /** The id it signs in as: stable where the name may be reused. */
  device_id: string
  /** Its key's short code. */
  fingerprint: string
  created_at: string
  last_seen_at: string | null
  revoked: boolean
  /** It may publish to the library. */
  may_publish: boolean
}

export interface SyncInvite {
  /** The device it is for. */
  name: string
  created_at: string
  expires_at: string
}

/** A device asking to join without an invite, waiting to be approved. */
export interface SyncLogin {
  /** The code the device shows; approve or deny it by this. */
  code: string
  /** The device's key's short code, to compare with what the device shows. */
  fingerprint: string
  requested_at: string
  expires_at: string
}

export interface Authority {
  serving: boolean
  /** This authority's key's short code; null until it first invites. */
  fingerprint: string | null
  devices: SyncDevice[]
  /** Invites not used yet and not expired. */
  invites: SyncInvite[]
  /** Devices asking to join, waiting for a person to approve. */
  logins?: SyncLogin[]
  /** What devices allowed to publish may share: off, workflows, or all
   * (a workflow's own files too, which are code). */
  library: LibraryMode
  /** Files this repo stores: kinds as a file field's accepted types are
   * written ('.raw,image/*'); '' for every file. */
  stores_files?: string
}

export type LibraryMode = 'off' | 'workflows' | 'all'

/** One published version of a library item. */
export interface LibraryVersion {
  version: number
  sha256: string
  published_by: string | null
  published_at: string | null
  /** A workflow: the versions of its own files it was published with. */
  pins: Record<string, number>
}

/** Where this computer's copy stands against a version: not here, exactly
 * it, an earlier version from the library, or changed here. */
export type LibraryHere = 'absent' | 'same' | 'older' | 'different'

/** A workflow shared through the authority's library: one version
 * (the newest, in a list), with its history. */
export interface LibraryItem {
  kind: 'workflow'
  name: string
  filename: string
  sha256: string
  size: number
  version: number
  /** A workflow's own name. */
  title: string | null
  description: string | null
  /** A workflow: the versions of its own files it was published with. */
  pins: Record<string, number>
  /** A workflow: what starts it by itself. */
  triggers: string[]
  published_by: string | null
  published_at: string | null
  /** Every version, newest first. */
  history: LibraryVersion[]
  here: LibraryHere | null
  /** The library version this computer has, if any. */
  local_version: number | null
  content: string | null
}

export interface InstallPlan {
  steps: {
    item: LibraryItem
    path: string
    here: LibraryHere
    local_version: number | null
  }[]
  /** Why it can't be installed as asked. */
  blocked: string[]
  warnings: string[]
}

export interface PublishResult {
  items: LibraryItem[]
  /** What to know about what was stored. */
  warnings: string[]
}

export interface InstallOptions {
  version?: number | null
  replace?: boolean
  force?: boolean
}

export interface SyncProgress {
  /** copying: from the authority; filling: an empty authority from here;
   * history: fetching what happened before this project joined. */
  phase: 'copying' | 'filling' | 'files' | 'sending' | string
  done: number
  total: number | null
  kind: string | null
  /** Moving files: bytes so far, how many in all (null when not known), and
   * how fast (bytes a second). */
  bytes_done?: number
  bytes_total?: number | null
  rate?: number
  /** Sending: files that could not be read here (not counted in `done`). */
  owed?: number
  /** Seconds left at this rate (null when not known). */
  eta?: number | null
  /** One plain sentence on what is holding it up (a wait before trying again,
   * a big file being finished, uploads kept to a share of the connection). */
  note?: string | null
}

/** Why files not on the server haven't gone. */
export interface FilesWaiting {
  /** Sending can move these now. */
  ready: number
  /** Only on drives that can't be read right now, in the drive's own words. */
  offline: { volume: string; files: number; reason: string }[]
  /** Files that stay on this computer: the server doesn't store their kind. */
  staying?: number
  /** Those kinds, by extension ('.raw'; '' for none). */
  staying_kinds?: string[]
}

export interface SyncResult {
  pulled: number
  pushed: number
  conflicts: number
  rejected: number
  /** The civex the server runs, as it said. */
  server_version?: string | null
  /** That the server will stop accepting this civex at its next update. */
  notice?: string | null
}

/** How a conflict is settled. Which of these a row offers is the server's word
 * (`takes`), so this screen keeps no rule of its own. */
export type ConflictTake =
  'theirs' | 'mine' | 'value' | 'edited' | 'delete' | 'retry' | 'restore_above'

/** How a conflict ended: what a person chose, or what settled it by itself:
 * `sent` (a refused record went in once fixed), `replaced` (a later attempt
 * took its place). `retrying` is on an open one: sent again, no answer yet. */
export type ConflictResolution = ConflictTake | 'sent' | 'replaced' | 'retrying'

/** A value that did not go in as made. */
export interface SyncConflict {
  id: string
  /** unfit: the change went in, but the record's values break a data rule
   * (a required field empty, a value outside its restrictions). Nothing to
   * send again: fixing the values clears it. */
  /** not_taken: a change to the project's structure (or part of one action)
   * the server did not take; this copy was put back as the server has it. */
  kind:
    | 'conflict'
    | 'rejected'
    | 'edit_vs_delete'
    | 'not_taken'
    | 'unfit'
    | 'not_applied'
    | string
  entity_type: string
  entity_id: string
  field: string | null
  /** What this device set. */
  yours: unknown
  /** What the authority kept. */
  theirs: unknown
  device_name: string | null
  message: string | null
  status: 'open' | 'resolved'
  created_at: string
  resolved_at: string | null
  resolution: ConflictResolution | null
  /** What the value was before either side changed it. */
  base: unknown
  /** Who wrote the value that stayed, and when. */
  theirs_actor: string | null
  /** The device their change came through (verified by the server). */
  theirs_device?: string | null
  theirs_at: string | null
  /** Worked out when read (records only): what a person recognises. */
  record_name: string | null
  dataset_name: string | null
  schema_name: string | null
  field_label: string | null
  dtype: string | null
  /** The value on the record now. */
  current: unknown
  /** The record's value is no longer the one that stayed: it changed again. */
  stale: boolean
  record_deleted: boolean
  takes: ConflictTake[]
  /** Other values the same edit set that did go in. */
  also_saved: { field_label: string; value: unknown }[]
  /** For a refused change, or an edit that met a delete: what was tried. */
  attempted: 'create' | 'update' | 'delete' | null
  /** ...and the fields it set, to show on the record itself. */
  changes: ConflictChange[]
  /** For a refused record that sits under deleted records here: those records,
   * topmost first. `restore_above` brings them back and sends it again. */
  sits_under?: { id: string; schema_name: string; name: string | null }[]
}

/** One field a refused or colliding change set. */
export interface ConflictChange {
  field_id: string
  field_name: string
  field_label: string
  dtype: string | null
  before: unknown
  after: unknown
  /** The value on the record now. */
  current: unknown
}

export interface ResolveBody {
  take: ConflictTake
  /** The value, for `take: 'value'`. */
  value?: unknown
  /** Put it back even though the record's value changed since. */
  force?: boolean
}

/** Which open conflicts a bulk action covers: the ones given, or every one that
 * matches (nothing given = all of them, not only those on screen). */
export interface ResolveManyBody {
  take: Exclude<ConflictTake, 'value' | 'edited'>
  ids?: string[]
  kind?: string
  record_id?: string
  /** Count what would be settled; change nothing. */
  dry_run?: boolean
}

export interface ResolveManyResult {
  done: number
  settled_ids: string[]
  /** Left open: they don't offer that way of settling. */
  not_offered: number
  /** Left open: failed their checks (for example, changed again since). */
  failed: { id: string; message: string }[]
}

/** One collection's files on this computer. */
export interface CollectionFiles {
  id: string
  name: string
  /** In force: `keep` (a copy stays here) or `opened` (fetched when opened). */
  mode: 'keep' | 'opened'
  /** Set for this collection, rather than following the project's setting. */
  chosen: boolean
  files_here: number
  bytes_here: number
  /** Only on the server: on no drive here. */
  files_on_server: number
}

/** What freeing a collection's space removes (or would), and what it keeps. */
export interface FreeUp {
  files: number
  bytes: number
  /** Kept: also used by a collection kept on this computer. */
  kept_shared: number
  /** Kept: the server hasn't got them yet. */
  not_on_server: number
  done: boolean
}

export const remoteApi = {
  /** Runs on the server waiting for you (to run, or to save); empty when
   * offline or not connected. */
  reviews: () => api.get<RunRow[]>('/remote/reviews'),
  decideReview: (id: string, approve: boolean) =>
    api.post<RunRow>(
      `/remote/reviews/${encodeURIComponent(id)}/${approve ? 'approve' : 'reject'}`,
      {},
    ),
  status: () => api.get<RemoteStatus>('/remote'),
  collectionFiles: () => api.get<CollectionFiles[]>('/remote/files'),
  setCollectionMode: (collection: string, mode: 'keep' | 'opened' | null) =>
    api.patch<CollectionFiles[]>(
      `/remote/files/${encodeURIComponent(collection)}`,
      { mode },
    ),
  freeUp: (collection: string, dryRun: boolean) =>
    api.post<FreeUp>(
      `/remote/files/${encodeURIComponent(collection)}/free-up?dry_run=${dryRun}`,
      {},
    ),
  /** This project as an authority: whether it accepts devices, and which. */
  authority: () => api.get<Authority>('/remote/authority'),
  setServing: (serving: boolean) =>
    api.patch<Authority>('/remote/authority', { serving }),
  /** The answer carries the invite: the only time it is shown. */
  invite: (name: string) =>
    api.post<Authority & { invite: string }>('/remote/authority/invites', {
      name,
    }),
  cancelInvite: (name: string) =>
    api.post<Authority>(
      `/remote/authority/invites/${encodeURIComponent(name)}/cancel`,
      {},
    ),
  /** Let in a device that asked to join, as `name`. */
  approveLogin: ({ code, name }: { code: string; name: string }) =>
    api.post<Authority>(
      `/remote/authority/logins/${encodeURIComponent(code)}/approve`,
      { name },
    ),
  denyLogin: (code: string) =>
    api.post<Authority>(
      `/remote/authority/logins/${encodeURIComponent(code)}/deny`,
      {},
    ),
  revokeDevice: (name: string) =>
    api.post<Authority>(
      `/remote/authority/devices/${encodeURIComponent(name)}/revoke`,
      {},
    ),
  setLibrary: (library: LibraryMode) =>
    api.patch<Authority>('/remote/authority', { library }),
  setStoresFiles: (stores_files: string) =>
    api.patch<Authority>('/remote/authority', { stores_files }),
  allowPublish: ({ name, allowed }: { name: string; allowed: boolean }) =>
    api.post<Authority>(
      `/remote/authority/devices/${encodeURIComponent(name)}/publish`,
      { allowed },
    ),
  /** The library: the same calls whether this project is the authority or
   * follows one. */
  library: () => api.get<LibraryItem[]>('/remote/library'),
  libraryItem: (kind: string, name: string, version?: number | null) =>
    api.get<LibraryItem>(
      `/remote/library/${kind}/${encodeURIComponent(name)}${version ? `?version=${version}` : ''}`,
    ),
  publish: (body: { kind: string; name: string }) =>
    api.post<PublishResult>('/remote/library/publish', body),
  installPlan: (kind: string, name: string, options: InstallOptions) => {
    const p = new URLSearchParams({
      replace: String(!!options.replace),
      force: String(!!options.force),
    })
    if (options.version) p.set('version', String(options.version))
    return api.get<InstallPlan>(
      `/remote/library/${kind}/${encodeURIComponent(name)}/install?${p}`,
    )
  },
  install: (kind: string, name: string, options: InstallOptions) =>
    api.post<InstallPlan>(
      `/remote/library/${kind}/${encodeURIComponent(name)}/install`,
      {
        version: options.version ?? null,
        replace: !!options.replace,
        force: !!options.force,
      },
    ),
  unpublish: (
    kind: string,
    name: string,
    version: number | null,
    force: boolean,
  ) =>
    api.delete<void>(
      `/remote/library/${kind}/${encodeURIComponent(name)}?force=${force}${version ? `&version=${version}` : ''}`,
    ),
  /** Starts connecting: the answer comes once the address and invite are
   * checked (this computer joins with the invite then); copying then runs in
   * the background (see `progress`). Without an invite, this computer must
   * have joined that address before. */
  connect: (url: string, invite?: string) =>
    api.post<{
      mode: string
      code: string | null
      expires_at: number | null
      verify_url?: string | null
    }>('/remote/connect', { url, invite }),
  /** Whether this project's device is known there; null: could not check. */
  known: (url: string) =>
    api.get<{ joined: boolean | null }>(
      `/remote/known?url=${encodeURIComponent(url)}`,
    ),
  /** Stops a connect under way; the remote it set is cleared. */
  cancelConnect: () => api.post<RemoteStatus>('/remote/connect/cancel', {}),
  disconnect: () => api.post<RemoteStatus>('/remote/disconnect', {}),
  syncNow: () => api.post<{ requested: boolean }>('/remote/sync', {}),
  /** Stop warning about every missing file (the records keep citing them). */
  ignoreMissingFiles: () =>
    api.post<{ count: number }>('/remote/files/missing/ignore', {}),
  /** Upload the files the authority lacks now: files go apart from syncing. */
  /** A cancelled upload stays cancelled unless named (`sha256`) or
   * `cancelled` (every one) is asked for. */
  sendFilesNow: (again?: MoveAgain) =>
    api.post<MovedAgain>('/remote/files/send', again ?? {}),
  /** Download the files kept here now; cancels as for `sendFilesNow`. */
  fetchFilesNow: (again?: MoveAgain) =>
    api.post<MovedAgain>('/remote/files/fetch', again ?? {}),
  /** Cancel these files' transfers (they stay where they are). */
  cancelFiles: (sha256: string[], direction?: 'up' | 'down') =>
    api.post<{ cancelled: number }>('/remote/files/cancel', {
      sha256,
      direction,
    }),
  /** Cancel every upload and download queued now. */
  stopAllFiles: () =>
    api.post<{ uploads: number; downloads: number }>('/remote/files/stop', {}),
  update: (body: {
    paused?: boolean
    interval_seconds?: number
    download_files?: 'all' | 'opened'
    upload_limit?: string
  }) => api.patch<RemoteStatus>('/remote', body),
  conflicts: (status: 'open' | 'resolved' | 'all' = 'open', record?: string) =>
    api.get<SyncConflict[]>(
      `/remote/conflicts?status=${status}${record ? `&record=${record}` : ''}`,
    ),
  resolve: (id: string, body: ResolveBody) =>
    api.post<RemoteStatus>(`/remote/conflicts/${id}/resolve`, body),
  resolveMany: (body: ResolveManyBody) =>
    api.post<ResolveManyResult>('/remote/conflicts/resolve-many', body),
  /** Take back conflicts settled with `theirs`. */
  reopen: (ids: string[]) =>
    api.post<{ reopened: number }>('/remote/conflicts/reopen', { ids }),
}
