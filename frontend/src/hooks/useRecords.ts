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
import { livePoll } from './useLiveUpdates'
import { refreshKeys, useToldAction, useUndo } from './useAction'
import { countOf } from '../lib/utils'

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

/** Records per schema in a collection (or beneath one record, `params.within`),
 * of those that match; `null` counts every collection, and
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

/** The listed records' locations, for the explorer's map. */
export function useRecordPoints(body: PointsRequest | null) {
  return useQuery({
    queryKey: ['records', 'points', body],
    queryFn: () => recordsApi.points(body!),
    enabled: body !== null,
    placeholderData: keepPreviousData,
  })
}

/** A summary of the records a query lists (`null` waits). Keyed under
 * `records`, so any record edit refreshes it. */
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

/** What the drives hold. */
const STORED = [
  ['store', 'volumes'],
  ['store', 'collection'],
]

type CreateBody = Parameters<typeof recordsApi.create>[1]

/** Creates a record; with `files` (chosen before it existed), the record and
 * its files go as one request, kept together or not at all. */
export const useCreateRecord = (datasetName: string) =>
  useToldAction(
    ({ files, ...body }: CreateBody & { files?: FileUpload[] }) =>
      files?.length
        ? recordsApi.createWithFiles(datasetName, body, files)
        : recordsApi.create(datasetName, body),
    {
      stale: [
        ['records', datasetName],
        ['record-counts', datasetName],
        'collections',
        'jobs',
        // A file attached changes what the drives hold.
        ...STORED,
      ],
      said: (created) =>
        `Record "${created.natural_name ?? created.id}" created`,
    },
  )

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
  void refreshKeys(qc, [
    ['record', id],
    'records',
    ...STORED,
    'jobs',
    'record-name',
  ])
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
const PART_DONE = {
  staleOnError: [
    'records',
    'record',
    'record-counts',
    'collections',
    'record-name',
  ],
  toastErrors: true,
}

/** What changes when records of a collection go or come back. */
const recordsOf = (datasetName: string) => [
  ['records', datasetName],
  ['record-counts', datasetName],
  'collections',
]

/** What a delete of many records did, or how far it got before it was stopped
 * (what is deleted stays deleted). */
function deletedMessage(result: DeleteManyResult): string {
  const n = countOf(result.records, 'record')
  if (result.problem) return `Stopped. ${n} deleted. ${result.problem}`
  return result.stopped ? `Stopped. ${n} deleted.` : `${n} deleted`
}

export function useDeleteRecord(datasetName: string) {
  const stale = [...recordsOf(datasetName), 'record-name']
  const undone = useUndo(stale)
  return useToldAction(
    (v: { id: string; undo?: () => Promise<unknown> }) =>
      withProgress('Deleting records…', (pid) => recordsApi.delete(v.id, pid)),
    {
      stale,
      said: (_, { undo }) => [
        'Record moved to Recently Deleted',
        undone(undo, 'Record restored'),
      ],
      ...PART_DONE,
    },
  )
}

export const usePurgeRecord = () =>
  useToldAction(
    (id: string) =>
      withProgress(
        'Deleting records for good…',
        (pid) => recordsApi.purge(id, pid),
        true,
      ),
    {
      stale: ['record-name'],
      said: (result) =>
        result?.stopped
          ? `Stopped. ${countOf(result.purged, 'record')} deleted.${result.problem ? ` ${result.problem}` : ''}`
          : 'Record permanently deleted',
      ...PART_DONE,
    },
  )

export const useDeleteManyRecords = (datasetName: string) =>
  useToldAction(
    (ids: string[]) =>
      withProgress(
        'Deleting records…',
        (pid) => recordsApi.deleteMany(ids, pid),
        true,
      ),
    { stale: recordsOf(datasetName), said: deletedMessage, ...PART_DONE },
  )

/** Deletes everything `params` matches -- "select all N matching". */
export const useDeleteMatchingRecords = (datasetName: string) =>
  useToldAction(
    (params: RecordQueryParams) =>
      withProgress(
        'Deleting records…',
        (pid) => recordsApi.deleteMatching(datasetName, params, pid),
        true,
      ),
    { stale: recordsOf(datasetName), said: deletedMessage, ...PART_DONE },
  )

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
export const useMoveRecords = () =>
  useToldAction(
    (body: MoveRecordsRequest) =>
      withProgress(
        'Moving records…',
        (pid) => recordsApi.move(body, pid),
        true,
      ),
    {
      stale: [
        'records',
        'record',
        'record-counts',
        'collections',
        'record-move-plan',
      ],
      said: (result) =>
        result.stopped
          ? `Stopped. ${countOf(result.records, 'record')} moved.${result.problem ? ` ${result.problem}` : ''}`
          : `${countOf(result.records, 'record')} moved to ${result.collection}`,
      ...PART_DONE,
    },
  )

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
