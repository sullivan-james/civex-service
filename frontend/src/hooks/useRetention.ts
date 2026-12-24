import { useQuery } from '@tanstack/react-query'
import { retentionApi, type RetentionRequest } from '../api/retention'
import { useToldAction } from './useAction'

/** What a clean-up would remove, countOf without removing it. */
export function useRetentionPreview(request: RetentionRequest) {
  return useQuery({
    queryKey: ['retention', 'preview', request],
    queryFn: () => retentionApi.run(request, true),
    gcTime: 0,
  })
}

/** Run a clean-up for real, and refresh everything it can have changed. */
export const useRunRetention = (onDone?: () => void) =>
  useToldAction(
    (request: RetentionRequest) => retentionApi.run(request, false),
    {
      stale: [
        'audit',
        'records',
        'collections',
        'schemas',
        'jobs',
        'retention',
        'record-counts',
      ],
      always: true,
      said: 'Clean-up finished',
      done: () => onDone?.(),
      toastErrors: true,
    },
  )

/** How many history entries still hold the values of records that were
 * permanently deleted. Zero once permanent deletes do their own clean-up. */
export function usePurgedHistory() {
  return useQuery({
    queryKey: ['retention', 'purged-history'],
    queryFn: () => retentionApi.purgedHistory(true),
  })
}

/** Delete that history, leaving each record a tombstone. */
export const useForgetPurgedHistory = (onDone?: () => void) =>
  useToldAction(() => retentionApi.purgedHistory(false), {
    stale: ['retention', 'audit'],
    always: true,
    said: (result) =>
      `Deleted ${result.entries.toLocaleString()} history entries`,
    done: () => onDone?.(),
    toastErrors: true,
  })
