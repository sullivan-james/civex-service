import { countOf } from '../../lib/utils'
import { logHref } from '../../api/logs'
import { RefreshCw } from '../../components/ui/icons'
import type { BackgroundTask } from '../../utils/backgroundTasks'
import { useRemoteStatus, useSyncNow } from '../useRemote'
import { describeSyncProgress } from '../../utils/syncProgress'

const DETAILS = '/settings/sync'
const REVIEW = '/sync/review'

/** Syncing, as a task: shown while a sync is running (with a bar while the
 * project is copied or its history arrives), when the last attempt failed (it
 * tries again by itself), or when values are waiting for a person to choose.
 * Nothing when all is well, so a quiet project has a quiet bar. Files are
 * not syncing: they move apart and are their own task (`useServerFilesTasks`). */
export function useSyncTasks(): BackgroundTask[] {
  const { data } = useRemoteStatus()
  const syncNow = useSyncNow()
  if (!data || (!data.configured && !data.connecting)) return []
  const details = { label: 'Details', to: DETAILS }
  // What the server wrote about it, warnings and errors only.
  const viewLog = { label: 'View log', to: logHref('project', 'warning') }
  const task = (said: Partial<BackgroundTask> & { title: string }) => [
    {
      id: 'sync',
      tone: 'info' as const,
      icon: RefreshCw,
      actions: [details],
      ...said,
    },
  ]

  if (data.progress) {
    const text = describeSyncProgress(data.progress)
    return task({
      spinning: true,
      title: text.title,
      progress:
        text.fraction != null
          ? { fraction: text.fraction, label: text.title, count: text.count }
          : undefined,
      // Without a bar (how many isn't known yet), the count says how far.
      detail: text.fraction != null ? undefined : text.detail,
    })
  }

  if (data.connecting)
    return task({ spinning: true, title: 'Connecting to the server…' })

  if (data.connect_error)
    return task({
      tone: 'attention',
      title: 'Could not connect',
      detail: data.connect_error,
      actions: [details, viewLog],
    })

  if (data.running)
    return task({
      spinning: true,
      title: 'Syncing…',
      detail: toSend(data.pending),
    })

  if (data.last_error)
    return task({
      tone: 'attention',
      title: 'Could not sync',
      detail: data.last_error,
      note: notSent(data.pending),
      actions: [
        {
          label: 'Try now',
          disabled: syncNow.isPending,
          onClick: () => syncNow.mutate(),
        },
        details,
        viewLog,
      ],
    })

  // The server will stop accepting this civex at its next update: said
  // before it happens, so nobody is cut off without warning.
  if (data.last_result?.notice)
    return task({
      tone: 'attention',
      title: 'Update civex soon',
      detail: data.last_result.notice,
    })

  if (data.open_conflicts > 0)
    return task({
      tone: 'attention',
      title: `${data.open_conflicts} change${
        data.open_conflicts === 1 ? ' was' : 's were'
      } not taken as made`,
      actions: [{ label: 'Review', to: REVIEW }],
    })

  return []
}

/** What is still to go up, while a sync runs. */
function toSend(changes: number): string | undefined {
  return changes > 0 ? `${countOf(changes, 'change')} to send` : undefined
}

/** What is saved here but not on the server, when syncing failed. */
function notSent(changes: number): string | undefined {
  return changes > 0
    ? `${countOf(changes, 'change')} saved here, not yet sent`
    : undefined
}
