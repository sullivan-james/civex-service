import {
  keepPreviousData,
  useQuery,
  useMutation,
  useQueryClient,
  type QueryClient,
  type QueryKey,
} from '@tanstack/react-query'
import { useCallback } from 'react'
import {
  recordsApi,
  type CivexRecord,
  type DeleteManyResult,
  type FileSaver,
  type FileUpload,
  type PaginatedRecords,
  type ListParams,
  type BulkEditRequest,
  type MoveRecordsRequest,
  type SummaryRequest,
  type QualityRecordsRequest,
  type RecordSelectionBody,
  type PointsRequest,
} from '../api/records'
import type { RecordQueryParams } from '../api/query'
import { ApiError } from '../api/client'
import { DirectUnavailable, sendDirect, sendsDirect } from '../api/directUpload'
import { offeredNow } from './useFeatures'
import { withProgress } from '../components/files/fileFlows'
import { useToast } from '../components/ui/ToastProvider'
import { errorMessage } from '../lib/errors'
import { invalidateRecordNames } from './useRecordName'
import { livePoll } from './useLiveUpdates'

/**
 * Applies `updater` to every cached record matching `recordId` — the single
 * `['record', id]` query and any `['records', ...]` list page that
 * contains it — so an edit shows up everywhere without a round-trip.
 * Returns a snapshot for rollback in onError.
 */
function optimisticUpdateRecord(
  qc: QueryClient,
  recordId: string,
  updater: (record: CivexRecord) => CivexRecord,
): Map<QueryKey, unknown> {
  const previous = new Map<QueryKey, unknown>()
  for (const [key, data] of qc.getQueriesData<CivexRecord>({
    queryKey: ['record', recordId],
  })) {
    if (!data) continue
    previous.set(key, data)
    qc.setQueryData(key, updater(data))
  }
  for (const [key, data] of qc.getQueriesData<PaginatedRecords>({
    queryKey: ['records'],
  })) {
    if (!data?.items?.some((r) => r.id === recordId)) continue
    previous.set(key, data)
    qc.setQueryData(key, {
      ...data,
      items: data.items.map((r) => (r.id === recordId ? updater(r) : r)),
    })
  }
  return previous
}

function rollbackRecordCache(
  qc: QueryClient,
  previous: Map<QueryKey, unknown> | undefined,
) {
  previous?.forEach((data, key) => qc.setQueryData(key, data))
}

export function useRecords(
  datasetName: string,
  params?: ListParams,
  refetchInterval?: number | false,
) {
  return useQuery({
    queryKey: ['records', datasetName, params],
    queryFn: () => recordsApi.list(datasetName, params),
    enabled: !!datasetName,
    refetchInterval: refetchInterval ? () => livePoll(refetchInterval) : false,
  })
}

/** Whether *any* record of this schema exists, anywhere — not scoped to a
 * collection (schemas aren't dataset-scoped; the same schema's records can
 * live in different collections). Used for "is there a parent to pick from
 * yet" checks that need an answer before a collection is necessarily known
 * (e.g. the import wizard entered from a schema page). Mirrors
 * `RecordSearchPicker`'s own global `searchBySchema` call, just without a
 * search term and capped to 1 result. */
export function useHasSchemaRecords(schemaName: string | null | undefined) {
  const { data } = useQuery({
    queryKey: ['records-exist', schemaName],
    queryFn: () => recordsApi.searchBySchema(schemaName!, undefined, 1),
    enabled: !!schemaName,
  })
  return (data?.length ?? 0) > 0
}

/** One page of records -- of a collection, or (no `datasetName`, a
 * `schemaName`) of a schema across every collection, or (`allKinds`, no
 * `schemaName`) of every kind. The same query either way, so the explorer
 * doesn't care which it is browsing. */
export function useRecordPage(
  scope: { datasetName?: string; schemaName?: string; allKinds?: boolean },
  params: ListParams,
  options: { enabled?: boolean; refetchInterval?: number | false } = {},
) {
  return useQuery({
    queryKey: [
      'records',
      scope.datasetName ?? null,
      scope.schemaName ?? (scope.allKinds ? '*' : undefined),
      params,
    ],
    queryFn: () =>
      scope.datasetName
        ? recordsApi.list(scope.datasetName, params)
        : scope.schemaName
          ? recordsApi.listBySchema(scope.schemaName, params)
          : recordsApi.listAll(params),
    enabled:
      (options.enabled ?? true) &&
      !!(scope.datasetName || scope.schemaName || scope.allKinds),
    refetchInterval: options.refetchInterval
      ? () => livePoll(options.refetchInterval as number)
      : false,
    placeholderData: keepPreviousData,
  })
}

/** Matching records per schema (optionally scoped to one record's
 * descendants via `params.within`). */
/** Records per schema in a collection; `null` counts every collection, and
 * '' waits (the collection isn't known yet). */
export function useRecordCounts(
  datasetName: string | null,
  params?: RecordQueryParams,
) {
  return useQuery({
    queryKey: ['record-counts', datasetName, params ?? null],
    queryFn: () => recordsApi.counts(datasetName ?? '', params),
    enabled: datasetName !== '',
  })
}

/** A summary of the records a query lists (`null` waits). Keyed under
 * `records`, so any record edit refreshes it. */
/** The listed records' locations, for the explorer's map. */
export function useRecordPoints(body: PointsRequest | null) {
  return useQuery({
    queryKey: ['records', 'points', body],
    queryFn: () => recordsApi.points(body!),
    enabled: body !== null,
    placeholderData: keepPreviousData,
  })
}

export function useRecordSummary(body: SummaryRequest | null) {
  return useQuery({
    queryKey: ['records', 'summary', body],
    queryFn: () => recordsApi.summary(body!),
    enabled: body !== null,
    placeholderData: keepPreviousData,
  })
}

/** What needs a look in the records a query lists (`null`: not asked). */
export function useRecordQuality(body: RecordSelectionBody | null) {
  return useQuery({
    queryKey: ['records', 'quality', body],
    queryFn: () => recordsApi.quality(body!),
    enabled: body !== null,
    placeholderData: keepPreviousData,
  })
}

/** The records with one issue, a page at a time (`null`: none chosen). */
export function useQualityRecords(body: QualityRecordsRequest | null) {
  return useQuery({
    queryKey: ['records', 'quality', 'records', body],
    queryFn: () => recordsApi.qualityRecords(body!),
    enabled: body !== null,
    placeholderData: keepPreviousData,
  })
}

export function useRecord(
  id: string | null | undefined,
  refetchInterval?: number | false,
) {
  return useQuery({
    queryKey: ['record', id],
    queryFn: () => recordsApi.get(id!),
    enabled: !!id,
    refetchInterval: (query) => {
      const error = query.state.error
      // Confirmed gone -- polling on a schedule won't make it reappear,
      // so stop instead of re-requesting (and re-retrying) it forever.
      if (error instanceof ApiError && error.status === 404) return false
      return refetchInterval ? livePoll(refetchInterval) : false
    },
  })
}

/** Under `records` so any record edit refreshes the counts. */
export function useReferrers(id: string) {
  return useQuery({
    queryKey: ['records', 'referrers', id],
    queryFn: () => recordsApi.referrers(id),
  })
}

type CreateBody = Parameters<typeof recordsApi.create>[1]

/** Creates a record; with `files` (chosen before it existed), the record and
 * its files go as one request, kept together or not at all. */
export function useCreateRecord(datasetName: string) {
  const qc = useQueryClient()
  const toast = useToast()
  return useMutation({
    mutationFn: ({ files, ...body }: CreateBody & { files?: FileUpload[] }) =>
      files?.length
        ? recordsApi.createWithFiles(datasetName, body, files)
        : recordsApi.create(datasetName, body),
    onSuccess: (created) => {
      qc.invalidateQueries({ queryKey: ['records', datasetName] })
      qc.invalidateQueries({ queryKey: ['record-counts', datasetName] })
      qc.invalidateQueries({ queryKey: ['collections'] })
      qc.invalidateQueries({ queryKey: ['jobs'] })
      // A file attached changes what the drives hold.
      qc.invalidateQueries({ queryKey: ['store', 'volumes'] })
      qc.invalidateQueries({ queryKey: ['store', 'collection'] })
      toast.success(`Record "${created.natural_name ?? created.id}" created`)
    },
  })
}

/** A record edit: only the fields changed (`null` clears one), and what each
 * held when the edit began, so a change someone else made since to one of
 * them is not silently overwritten (the save is refused: `editClash`).
 * Fields not named keep whatever they hold on the server. */
export interface RecordEdit {
  id: string
  changes: Record<string, unknown>
  base: Record<string, unknown>
}

/** `quiet` suppresses the success/failure toasts, for callers (inline cell
 * editing) that show the outcome next to the thing edited instead. */
export function useUpdateRecord({ quiet = false }: { quiet?: boolean } = {}) {
  const qc = useQueryClient()
  const toast = useToast()
  return useMutation({
    mutationFn: ({ id, changes, base }: RecordEdit) =>
      recordsApi.update(id, { data: changes, base }),
    onMutate: async ({ id, changes }) => {
      await qc.cancelQueries({ queryKey: ['record', id] })
      await qc.cancelQueries({ queryKey: ['records'] })
      const previous = optimisticUpdateRecord(qc, id, (r) => {
        const data = { ...r.data }
        for (const [name, value] of Object.entries(changes)) {
          if (value === null) delete data[name]
          else data[name] = value
        }
        return { ...r, data }
      })
      return { previous }
    },
    onError: (err, _vars, context) => {
      rollbackRecordCache(qc, context?.previous)
      if (quiet) return
      if (editClash(err)) {
        toast.error('Someone else changed this record meanwhile. Not saved.')
        return
      }
      toast.error(
        `Couldn't save record changes — reverted. ${errorMessage(err)}`,
      )
    },
    onSuccess: (updated) => {
      if (quiet) return
      toast.success(`Record "${updated.natural_name ?? updated.id}" updated`)
    },
    onSettled: (_data, _err, vars) => settleRecordCaches(qc, vars.id),
  })
}

/** Everything a saved record may have changed on screen: the record, the
 * lists (its natural name, reference labels in rows), its history, what the
 * drives hold, and the runs it may have started. */
function settleRecordCaches(qc: QueryClient, id: string) {
  qc.invalidateQueries({ queryKey: ['record', id] })
  qc.invalidateQueries({ queryKey: ['records'] })
  qc.invalidateQueries({ queryKey: ['record-audit', id] })
  qc.invalidateQueries({ queryKey: ['store', 'volumes'] })
  qc.invalidateQueries({ queryKey: ['store', 'collection'] })
  qc.invalidateQueries({ queryKey: ['jobs'] })
  invalidateRecordNames(qc)
}

/** The record page's `FileSaver`: a file chosen in a field is stored and the
 * record saved with it as one request (`recordsApi.attachFile`), the answer
 * shown at once and the caches settled as after any save. */
export function useRecordFileSaver(recordId: string): FileSaver {
  const qc = useQueryClient()
  return useCallback<FileSaver>(
    async (field, file, onProgress, signal) => {
      const record = await (async () => {
        if (offeredNow('direct_files') && sendsDirect(file)) {
          try {
            // Straight to storage, then onto the record.
            const ref = await sendDirect(file, onProgress, signal)
            return await recordsApi.attachStored(
              recordId,
              field.name,
              ref.sha256,
              file.name,
            )
          } catch (err) {
            if (!(err instanceof DirectUnavailable)) throw err
          }
        }
        return recordsApi.attachFile(
          recordId,
          field.name,
          file,
          onProgress,
          signal,
        )
      })()
      qc.setQueryData(['record', recordId], record)
      settleRecordCaches(qc, recordId)
      return record
    },
    [qc, recordId],
  )
}

/** After a failure part way: what was done stays done, so every list may have
 * changed. */
function refreshAfterFailure(qc: QueryClient) {
  for (const key of [
    'records',
    'record',
    'record-counts',
    'collections',
    'records-deleted',
    'trash',
  ])
    qc.invalidateQueries({ queryKey: [key] })
  invalidateRecordNames(qc)
}

const records = (n: number) =>
  `${n.toLocaleString()} record${n === 1 ? '' : 's'}`

/** What a delete of many records did, or how far it got before it was stopped
 * (what is deleted stays deleted). */
function deletedMessage(result: DeleteManyResult): string {
  const n = records(result.records)
  if (result.problem) return `Stopped. ${n} deleted. ${result.problem}`
  return result.stopped ? `Stopped. ${n} deleted.` : `${n} deleted`
}

export function useDeleteRecord(datasetName: string) {
  const qc = useQueryClient()
  const toast = useToast()
  return useMutation({
    mutationFn: (vars: { id: string; undo?: () => Promise<unknown> }) =>
      withProgress('Deleting records…', (pid) =>
        recordsApi.delete(vars.id, pid),
      ),
    onSuccess: (_data, vars) => {
      qc.invalidateQueries({ queryKey: ['records', datasetName] })
      qc.invalidateQueries({ queryKey: ['record-counts', datasetName] })
      qc.invalidateQueries({ queryKey: ['collections'] })
      qc.invalidateQueries({ queryKey: ['records-deleted'] })
      qc.invalidateQueries({ queryKey: ['trash'] })
      invalidateRecordNames(qc)
      qc.invalidateQueries({ queryKey: ['record-audit', vars.id] })
      toast.success('Record moved to Recently Deleted', {
        action: vars.undo
          ? {
              label: 'Undo',
              onClick: () => {
                vars.undo!().then(
                  () => {
                    qc.invalidateQueries({ queryKey: ['records', datasetName] })
                    qc.invalidateQueries({
                      queryKey: ['record-counts', datasetName],
                    })
                    qc.invalidateQueries({ queryKey: ['collections'] })
                    qc.invalidateQueries({ queryKey: ['records-deleted'] })
                    qc.invalidateQueries({ queryKey: ['trash'] })
                    invalidateRecordNames(qc)
                    toast.success('Record restored')
                  },
                  (err) => toast.error(errorMessage(err)),
                )
              },
            }
          : undefined,
      })
    },
    onError: (err) => {
      refreshAfterFailure(qc)
      toast.error(errorMessage(err))
    },
  })
}

export function useDeletedRecords(datasetName?: string) {
  return useQuery({
    queryKey: ['records-deleted', datasetName],
    queryFn: () => recordsApi.listDeleted(datasetName),
  })
}

export function usePurgeRecord() {
  const qc = useQueryClient()
  const toast = useToast()
  return useMutation({
    mutationFn: (id: string) =>
      withProgress(
        'Deleting records for good…',
        (pid) => recordsApi.purge(id, pid),
        true,
      ),
    onSuccess: (result) => {
      qc.invalidateQueries({ queryKey: ['records-deleted'] })
      qc.invalidateQueries({ queryKey: ['trash'] })
      invalidateRecordNames(qc)
      if (result?.stopped)
        toast.success(
          `Stopped. ${records(result.purged)} deleted.${result.problem ? ` ${result.problem}` : ''}`,
        )
      else toast.success('Record permanently deleted')
    },
    onError: (err) => {
      refreshAfterFailure(qc)
      toast.error(errorMessage(err))
    },
  })
}

export function useDeleteManyRecords(datasetName: string) {
  const qc = useQueryClient()
  const toast = useToast()
  return useMutation({
    mutationFn: (ids: string[]) =>
      withProgress(
        'Deleting records…',
        (pid) => recordsApi.deleteMany(ids, pid),
        true,
      ),
    onSuccess: (result) => {
      qc.invalidateQueries({ queryKey: ['records', datasetName] })
      qc.invalidateQueries({ queryKey: ['record-counts', datasetName] })
      qc.invalidateQueries({ queryKey: ['collections'] })
      qc.invalidateQueries({ queryKey: ['records-deleted'] })
      toast.success(deletedMessage(result))
    },
    onError: (err) => {
      refreshAfterFailure(qc)
      toast.error(errorMessage(err))
    },
  })
}

/** Deletes everything `params` matches -- "select all N matching". */
export function useDeleteMatchingRecords(datasetName: string) {
  const qc = useQueryClient()
  const toast = useToast()
  return useMutation({
    mutationFn: (params: RecordQueryParams) =>
      withProgress(
        'Deleting records…',
        (pid) => recordsApi.deleteMatching(datasetName, params, pid),
        true,
      ),
    onSuccess: (result) => {
      qc.invalidateQueries({ queryKey: ['records', datasetName] })
      qc.invalidateQueries({ queryKey: ['record-counts', datasetName] })
      qc.invalidateQueries({ queryKey: ['collections'] })
      qc.invalidateQueries({ queryKey: ['records-deleted'] })
      toast.success(deletedMessage(result))
    },
    onError: (err) => {
      refreshAfterFailure(qc)
      toast.error(errorMessage(err))
    },
  })
}

/** What a move would do, worked out by the server as the choices change;
 * nothing is asked while `body` is null (the choices are incomplete). */
export function useMovePlan(body: MoveRecordsRequest | null) {
  return useQuery({
    queryKey: ['record-move-plan', body],
    queryFn: () => recordsApi.movePlan(body!),
    enabled: body !== null,
    placeholderData: keepPreviousData,
  })
}

/** What deleting a selection would take and how to confirm it (null waits). */
export function useDeletePreview(
  body: RecordSelectionBody | null,
  progressId?: string,
) {
  return useQuery({
    queryKey: ['record-delete-preview', body],
    queryFn: () => recordsApi.deletePreview(body!, progressId),
    enabled: body !== null,
  })
}

/** What a bulk edit would do, asked again as the choices change (null waits). */
export function useBulkEditPlan(body: BulkEditRequest | null) {
  return useQuery({
    queryKey: ['record-bulk-edit-plan', body],
    queryFn: () => recordsApi.bulkEditPlan(body!),
    enabled: body !== null,
    placeholderData: keepPreviousData,
  })
}

/** Moves records to another collection (or inside another record). Every
 * list of records may have changed: the ones they left, the ones they
 * joined, and the counts of both. */
export function useMoveRecords() {
  const qc = useQueryClient()
  const toast = useToast()
  return useMutation({
    mutationFn: (body: MoveRecordsRequest) =>
      withProgress(
        'Moving records…',
        (pid) => recordsApi.move(body, pid),
        true,
      ),
    onSuccess: (result) => {
      qc.invalidateQueries({ queryKey: ['records'] })
      qc.invalidateQueries({ queryKey: ['record'] })
      qc.invalidateQueries({ queryKey: ['record-counts'] })
      qc.invalidateQueries({ queryKey: ['collections'] })
      qc.invalidateQueries({ queryKey: ['record-move-plan'] })
      toast.success(
        result.stopped
          ? `Stopped. ${records(result.records)} moved.${result.problem ? ` ${result.problem}` : ''}`
          : `${records(result.records)} moved to ${result.collection}`,
      )
    },
    onError: (err) => {
      refreshAfterFailure(qc)
      toast.error(errorMessage(err))
    },
  })
}

/** The fields a refused record edit clashed on, with what each holds now
 * (someone else changed them since the edit began); null for any other
 * error. */
export function editClash(err: unknown): Record<string, unknown> | null {
  if (!(err instanceof ApiError) || err.status !== 409) return null
  const { code, current } = err.body
  if (code !== 'conflict_moved' || !current || typeof current !== 'object')
    return null
  return current as Record<string, unknown>
}
