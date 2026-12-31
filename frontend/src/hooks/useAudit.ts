import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { auditApi, type AuditEventQuery } from '../api/audit'
import { useAction, useToldAction } from './useAction'
import { countOf } from '../lib/utils'

/** What undoing a history entry would do, fetched only once it is asked for. */
export function useRevertPlan(entryId: string, enabled: boolean) {
  return useQuery({
    queryKey: ['audit-revert-plan', entryId],
    queryFn: () => auditApi.revertPlan(entryId),
    enabled,
    // A plan describes the record as it is now, so never reuse an old one.
    gcTime: 0,
  })
}

/** Undo a history entry. Refreshes everything a record edit refreshes, since a
 * revert is one: the record, lists it appears in, its history and the trash. */
export const useRevertEntry = (onDone?: () => void) =>
  useToldAction(
    (v: { id: string; force?: boolean }) =>
      auditApi.revert(v.id, { force: v.force }),
    {
      stale: REVERTED,
      always: true,
      said: (result) =>
        result.kind === 'restore'
          ? 'Record restored'
          : result.kind === 'delete'
            ? 'Record deleted'
            : 'Change reverted',
      done: () => onDone?.(),
      toastErrors: true,
    },
  )

/** Everything a revert can change: the record, lists it appears in, its
 * history and the trash. */
const REVERTED = ['record', 'records', 'audit', 'collections', 'record-name']

/** What undoing a whole bulk edit would do. */
export function useBatchRevertPlan(batchId: string, force: boolean) {
  return useQuery({
    queryKey: ['audit-batch-revert-plan', batchId, force],
    queryFn: () => auditApi.batchRevertPlan(batchId, force),
    // Describes the records as they are now, so never reuse an old one.
    gcTime: 0,
    placeholderData: keepPreviousData,
  })
}

/** Undo a whole bulk edit; refreshes what a single revert refreshes. */
export const useRevertBatch = (onDone?: () => void) =>
  useToldAction(
    (v: { batchId: string; force: boolean }) =>
      auditApi.revertBatch(v.batchId, v.force),
    {
      stale: REVERTED,
      always: true,
      said: (result) =>
        `Undid the edit on ${countOf(result.applied, 'record')}` +
        (result.left
          ? `. ${countOf(result.left, 'record')} could not be undone.`
          : ''),
      done: () => onDone?.(),
      toastErrors: true,
    },
  )

/** What rolling back to a point would do: counts only, nothing changes. */
export function useRevertAfterPlan(anchor: string, query: AuditEventQuery) {
  return useQuery({
    queryKey: ['audit-revert-after-plan', anchor, query],
    queryFn: () => auditApi.revertAfterPlan(anchor, query),
    gcTime: 0,
  })
}

/** Roll back to a point: everything after it undone, as one event. */
export const useRevertAfter = (onDone?: () => void) =>
  useToldAction(
    (v: { anchor: string; query: AuditEventQuery }) =>
      auditApi.revertAfter(v.anchor, v.query),
    {
      stale: REVERTED,
      always: true,
      said: (result) =>
        `Undid ${countOf(result.applied, 'change')}` +
        (result.left
          ? `. ${countOf(result.left, 'change')} could not be undone.`
          : ''),
      done: () => onDone?.(),
      toastErrors: true,
    },
  )

/** The fields a history filter may test, from the server. */
export function useAuditFilterFields() {
  return useQuery({
    queryKey: ['audit', 'filter-fields'],
    queryFn: auditApi.filterFields,
    staleTime: Infinity,
  })
}

/** A page of history as events, for a filter, a search and an order. */
export function useAuditEvents(
  query: AuditEventQuery,
  page: number,
  size: number,
) {
  return useQuery({
    queryKey: ['audit', 'events', query, page, size],
    queryFn: () => auditApi.events(query, page * size, size),
    placeholderData: keepPreviousData,
  })
}

/** The changes in one batch, a page at a time. */
export function useBatchEntries(batchId: string, page: number, size: number) {
  return useQuery({
    queryKey: ['audit', 'batch', batchId, page, size],
    queryFn: () => auditApi.batchEntries(batchId, page * size, size),
    placeholderData: keepPreviousData,
  })
}

/** How history is stored. Read often while it is being converted (a bar moves),
 * rarely otherwise. */
export function useHistoryStorage() {
  return useQuery({
    queryKey: ['audit', 'storage'],
    queryFn: auditApi.storage,
    refetchInterval: (q) => (q.state.data?.converting ? 2000 : 60_000),
  })
}

export const useReclaimHistoryStorage = () =>
  useAction(auditApi.reclaimStorage, { answers: ['audit', 'storage'] })
