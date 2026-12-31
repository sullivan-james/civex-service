import { useEffect, useRef, useState } from 'react'
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query'
import { useHasFeature } from './useFeatures'
import {
  remoteApi,
  type InstallOptions,
  type MoveAgain,
  type ResolveBody,
  type ResolveManyBody,
  type SyncConflict,
} from '../api/remote'
import { refreshKeys, useAction } from './useAction'

const KEY = ['remote']

/** Where the project stands with its authority. Polls quickly while a sync is
 * running or one is waiting to go, slowly otherwise. */
export function useRemoteStatus() {
  // A host without `remote_dial` answers 501 here: don't ask.
  const dials = useHasFeature()('remote_dial')
  return useQuery({
    queryKey: KEY,
    queryFn: remoteApi.status,
    enabled: dials,
    refetchInterval: (q) => {
      const s = q.state.data
      // Copying, or files moving, shows a bar: read often enough to move.
      if (s?.connecting || s?.progress || s?.files_progress) return 1000
      if (!s?.configured) return 30_000
      return s.running || s.pending > 0 ? 2000 : 15_000
    },
  })
}

/** Whatever page is open, refresh what it shows when a sync has finished
 * having changed something (records came in or went out, values to review),
 * or when a download of files has finished. Mounted once, in the layout. */
export function useRefreshOnSync() {
  const { data } = useRemoteStatus()
  const qc = useQueryClient()
  const seen = useRef<{ synced: string | null; busy: boolean } | null>(null)
  useEffect(() => {
    if (!data?.configured) {
      seen.current = null
      return
    }
    const now = { synced: data.last_synced_at, busy: !!data.progress }
    const before = seen.current
    seen.current = now
    if (!before) return
    const r = data.last_result
    const changed = !!r && r.pulled + r.pushed + r.conflicts + r.rejected > 0
    const synced = now.synced !== before.synced && changed
    const downloaded = before.busy && !now.busy
    if (synced || downloaded) void qc.invalidateQueries()
  }, [data, qc])
}

export function useSyncConflicts(enabled: boolean) {
  return useQuery({
    queryKey: [...KEY, 'conflicts'],
    queryFn: () => remoteApi.conflicts('open'),
    enabled,
  })
}

const NONE: SyncConflict[] = []

/** The open conflicts about one thing (a record's page says so). The same list
 * as `useSyncConflicts`, narrowed, so it costs no request of its own, and is not
 * even fetched while there is nothing to review. */
export function useConflictsAbout(entityId: string) {
  const { data: status } = useRemoteStatus()
  const { data } = useQuery({
    queryKey: [...KEY, 'conflicts'],
    queryFn: () => remoteApi.conflicts('open'),
    enabled: (status?.open_conflicts ?? 0) > 0,
    select: (all) => all.filter((c) => c.entity_id === entityId),
  })
  return data ?? NONE
}

/** A moment as a time, reading one with no zone as UTC (the server's). */
function utcMs(iso: string): number {
  return Date.parse(/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : `${iso}Z`)
}

/** A record's conflicts for its merge view: the ones still open, and the ones
 * settled since the page was opened (so a row stays on screen, marked settled,
 * instead of vanishing under the person's hand). */
export function useMergeConflicts(entityId: string, enabled: boolean) {
  // A minute early, so a clock a little behind the server's still shows them.
  const [since] = useState(() => Date.now() - 60_000)
  return useQuery({
    queryKey: [...KEY, 'conflicts', 'record', entityId],
    queryFn: () => remoteApi.conflicts('all', entityId),
    enabled,
    select: (all) =>
      all.filter(
        (c) =>
          c.status === 'open' ||
          // A refusal a later attempt replaced was never the person's to settle.
          (c.resolution !== 'replaced' &&
            c.resolved_at !== null &&
            utcMs(c.resolved_at) >= since),
      ),
  })
}

/** Everything that changes what a sync shows: the status, the conflicts, and the
 * data itself, which a sync may have changed under the page. */
const SYNCED = { stale: [KEY, 'records', 'audit'] }

export const useConnectRemote = () =>
  useAction(
    (v: { url: string; invite?: string }) => remoteApi.connect(v.url, v.invite),
    { stale: [[]] },
  )

export const useCancelConnect = () => useAction(remoteApi.cancelConnect, SYNCED)

export const useDisconnectRemote = () => useAction(remoteApi.disconnect, SYNCED)

/** Upload the files the authority lacks now, apart from syncing; a cancelled
 * upload goes again only when named, or when every one is asked for. */
export const useSendFilesNow = () =>
  useAction((again?: MoveAgain) => remoteApi.sendFilesNow(again), SYNCED)

/** Download the files kept here now; cancels as for `useSendFilesNow`. */
export const useFetchFilesNow = () =>
  useAction((again?: MoveAgain) => remoteApi.fetchFilesNow(again), SYNCED)

/** Cancel a file's upload or download: it stays where it is. */
export const useCancelFiles = () =>
  useAction(
    (v: { sha256: string[]; direction?: 'up' | 'down' }) =>
      remoteApi.cancelFiles(v.sha256, v.direction),
    SYNCED,
  )

/** Cancel every upload and download queued now. */
export const useStopAllFiles = () => useAction(remoteApi.stopAllFiles, SYNCED)

export const useSyncNow = () => useAction(remoteApi.syncNow, SYNCED)

/** Whether files can live only on a server: the project follows one (and isn't
 * one). Everything about keeping files on this computer shows only then. */
export function useFollowsServer(): boolean {
  const { data } = useRemoteStatus()
  return !!data?.configured && !data.serving
}

/** Each collection's files on this computer, and whether it keeps a copy. */
export function useCollectionFiles(enabled = true) {
  return useQuery({
    queryKey: [...KEY, 'files'],
    queryFn: remoteApi.collectionFiles,
    enabled,
  })
}

export const useSetCollectionMode = () =>
  useAction(
    (v: { id: string; mode: 'keep' | 'opened' | null }) =>
      remoteApi.setCollectionMode(v.id, v.mode),
    SYNCED,
  )

/** Free a collection's space: `dryRun` only counts (and refreshes nothing). */
export function useFreeUp() {
  const qc = useQueryClient()
  return useAction(
    (v: { id: string; dryRun: boolean }) => remoteApi.freeUp(v.id, v.dryRun),
    { done: (r) => void (r.done && refreshKeys(qc, SYNCED.stale)) },
  )
}

export const useUpdateRemote = () => useAction(remoteApi.update, SYNCED)

/** Settle many in one request: the ticked ones (`ids`) or everything matching
 * (`kind`, `record_id`, or all). Those that fail their checks stay open and are
 * listed in the answer; the rest still go. A `dry_run` only counts, and changes
 * nothing, so it does not refresh. */
export function useResolveMany() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: ResolveManyBody) => remoteApi.resolveMany(body),
    onSettled: (_data, _error, body) => {
      if (!body.dry_run) void refreshKeys(qc, SYNCED.stale)
    },
  })
}

/** Take back what was settled with "keep theirs": it changed nothing, so the
 * conflicts simply open again. */
export const useReopenConflicts = () =>
  useAction(remoteApi.reopen, { ...SYNCED, always: true })

export const useResolveConflict = () =>
  useAction(
    ({ id, ...body }: { id: string } & ResolveBody) =>
      remoteApi.resolve(id, body),
    // Also when it is refused: the list then says what changed (`stale`).
    { ...SYNCED, always: true },
  )

/** This project as an authority (what `civex sync authority|device` do). */
export function useAuthority() {
  return useQuery({
    queryKey: [...KEY, 'authority'],
    queryFn: remoteApi.authority,
  })
}

export function useAuthorityActions() {
  const qc = useQueryClient()
  const options = {
    answers: [...KEY, 'authority'],
    done: () => void qc.invalidateQueries({ queryKey: KEY, exact: true }),
  }
  return {
    setServing: useAction(remoteApi.setServing, options),
    invite: useAction(remoteApi.invite, options),
    cancelInvite: useAction(remoteApi.cancelInvite, options),
    revokeDevice: useAction(remoteApi.revokeDevice, options),
    approveLogin: useAction(remoteApi.approveLogin, options),
    denyLogin: useAction(remoteApi.denyLogin, options),
    setLibrary: useAction(remoteApi.setLibrary, options),
    setStoresFiles: useAction(remoteApi.setStoresFiles, options),
    allowPublish: useAction(remoteApi.allowPublish, options),
  }
}

const LIBRARY = [...KEY, 'library']

/** What the library holds (the newest version of each, with its history) and
 * where each stands here. Empty when this project shares with no server. */
export function useLibrary() {
  return useQuery({
    queryKey: LIBRARY,
    queryFn: remoteApi.library,
    retry: false,
  })
}

export function useLibraryItem(
  kind: string,
  name: string | null,
  version?: number | null,
) {
  return useQuery({
    queryKey: [...LIBRARY, kind, name, version ?? null],
    queryFn: () => remoteApi.libraryItem(kind, name!, version),
    enabled: !!name,
  })
}

export function useInstallPlan(
  item: { kind: string; name: string } | null,
  options: InstallOptions,
) {
  return useQuery({
    queryKey: [
      ...LIBRARY,
      'plan',
      item?.kind,
      item?.name,
      options.version ?? null,
      !!options.replace,
      !!options.force,
    ],
    queryFn: () => remoteApi.installPlan(item!.kind, item!.name, options),
    enabled: !!item,
    retry: false,
    // Choosing to replace asks again: what was shown stays until it is answered.
    placeholderData: keepPreviousData,
  })
}

export function useLibraryActions() {
  // Installing writes workflows here.
  const options = { stale: [LIBRARY, 'workflows'] }
  return {
    publish: useAction(remoteApi.publish, options),
    install: useAction(
      (v: { kind: string; name: string } & InstallOptions) =>
        remoteApi.install(v.kind, v.name, v),
      options,
    ),
    unpublish: useAction(
      (v: {
        kind: string
        name: string
        version: number | null
        force: boolean
      }) => remoteApi.unpublish(v.kind, v.name, v.version, v.force),
      options,
    ),
  }
}
