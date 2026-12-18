import { Download, Upload } from '../../components/ui/icons'
import type { FilesWaiting, RemoteStatus } from '../../api/remote'
import type { BackgroundTask } from '../../utils/backgroundTasks'
import { describeSyncProgress } from '../../utils/syncProgress'
import { formatSize } from '../../utils/storage'
import { useFileListing } from '../useFileListing'
import {
  useFetchFilesNow,
  useRemoteStatus,
  useSendFilesNow,
  useStopAllFiles,
  useUpdateRemote,
} from '../useRemote'
import { useLoadedVolumeLabel } from '../useStore'

/** Every collection's files, as the explorer lists them, narrowed. */
export const ALL_FILES = '/collections?tab=records&show=files'
const UNSENT = `${ALL_FILES}&files.server=unsent`
const MISSING = `${ALL_FILES}&files.place=missing`

/** Files and the server, as tasks of their own: files move apart from
 * syncing (a sync carries records only), so they are shown apart too. A bar
 * while files go up or come down; otherwise how many files this computer made
 * that aren't on the server yet and why, with **Send now** only when some can
 * go; and, apart, files cited by records that came from the server and that
 * the server hasn't got (the device that added them hasn't uploaded them: not
 * this computer's to send). One offer to keep every file, for a computer that
 * fetches files only when they are opened. */
export function useServerFilesTasks(): BackgroundTask[] {
  const { data } = useRemoteStatus()
  const sendNow = useSendFilesNow()
  const fetchNow = useFetchFilesNow()
  const stopAll = useStopAllFiles()
  const update = useUpdateRemote()
  const name = useLoadedVolumeLabel()
  const offered = Boolean(
    data &&
    data.configured &&
    !data.serving &&
    data.download_files === 'opened' &&
    (data.files_not_here ?? 0) > 0,
  )
  // How big they are, once the listing has said (it can take a moment).
  const sizes = useFileListing({ limit: 1 }, offered)
  const bytes = sizes.data?.summary
    ?.filter((p) => p.kind === 'server')
    .reduce((n, p) => n + p.bytes, 0)
  return data
    ? serverFilesTasks(
        data,
        {
          disabled: sendNow.isPending,
          onClick: () => sendNow.mutate(undefined),
        },
        {
          disabled: update.isPending,
          bytes,
          onClick: () => update.mutate({ download_files: 'all' }),
        },
        name,
        {
          stopAll: {
            disabled: stopAll.isPending,
            onClick: () => stopAll.mutate(),
          },
          fetch: {
            disabled: fetchNow.isPending,
            onClick: () => fetchNow.mutate({ cancelled: true }),
          },
          sendCancelled: {
            disabled: sendNow.isPending,
            onClick: () => sendNow.mutate({ cancelled: true }),
          },
        },
      )
    : []
}

type Action = { disabled: boolean; onClick: () => void }

export function serverFilesTasks(
  data: RemoteStatus,
  send: { disabled: boolean; onClick: () => void },
  keepAll?: { disabled: boolean; onClick: () => void; bytes?: number },
  /** What a drive is called, from its key. */
  name: (key: string) => string = (key) => key,
  /** Stop all (cancels what is queued), and fetching cancelled downloads. */
  moves?: { stopAll: Action; fetch: Action; sendCancelled: Action },
): BackgroundTask[] {
  if (!data.configured) return []
  const tasks: BackgroundTask[] = []
  const waiting = data.files_waiting
  // While the project is still being copied, the file counts cover only the
  // records copied so far: said once the copy is done.
  const copying = !!data.connecting || data.progress?.phase === 'copying'

  if (data.files_progress) {
    const text = describeSyncProgress(data.files_progress)
    tasks.push({
      id: 'server-files',
      tone: 'info',
      icon: Upload,
      spinning: true,
      title: text.title,
      progress:
        text.fraction != null
          ? { fraction: text.fraction, label: text.title, count: text.count }
          : undefined,
      detail: text.note ?? (text.fraction != null ? undefined : text.detail),
      actions: [
        ...(moves ? [{ label: 'Stop all', ...moves.stopAll }] : []),
        { label: 'See files', to: UNSENT },
      ],
    })
  } else if (data.files_to_send > 0) {
    const canGo = waiting ? waiting.ready > 0 : true
    tasks.push({
      id: 'server-files',
      tone: canGo ? 'info' : 'attention',
      icon: Upload,
      title: `${plural(data.files_to_send, 'file')} to send to the server`,
      detail: waiting
        ? whyWaiting(waiting, name)
        : 'Other computers can’t open them yet. They go up in the background.',
      actions: [
        ...(canGo ? [{ label: 'Send now', ...send }] : []),
        { label: 'See files', to: UNSENT },
      ],
    })
  }

  const cancelledUp = data.files_cancelled_up ?? 0
  if (cancelledUp > 0 && moves)
    tasks.push({
      id: 'server-files-cancelled-up',
      tone: 'info',
      icon: Upload,
      title: `${plural(cancelledUp, 'upload')} cancelled`,
      actions: [{ label: 'Send them', ...moves.sendCancelled }],
    })
  const cancelledDown = data.files_cancelled_down ?? 0
  if (cancelledDown > 0 && moves)
    tasks.push({
      id: 'server-files-cancelled-down',
      tone: 'info',
      icon: Download,
      title: `${plural(cancelledDown, 'download')} cancelled`,
      actions: [{ label: 'Fetch them', ...moves.fetch }],
    })

  const staying = waiting?.staying ?? 0
  if (staying > 0)
    tasks.push({
      id: 'server-files-staying',
      tone: 'info',
      icon: Upload,
      title: `${plural(staying, 'file')} ${staying === 1 ? 'stays' : 'stay'} on this computer`,
      detail: `${notTaken(waiting?.staying_kinds ?? [])}.`,
    })

  const arriving = copying ? 0 : (data.files_arriving ?? 0)
  if (arriving > 0)
    tasks.push({
      id: 'server-files-arriving',
      tone: 'info',
      icon: Upload,
      title: `${plural(arriving, 'file')} ${arriving === 1 ? 'isn’t' : 'aren’t'} on the server yet`,
      detail: `The device that added ${arriving === 1 ? 'it hasn’t uploaded it' : 'them hasn’t uploaded them'}.`,
      actions: [{ label: 'See which', to: MISSING }],
    })
  const lacked = copying ? 0 : (data.files_missing ?? 0)
  if (lacked > 0)
    tasks.push({
      id: 'server-files-lacked',
      tone: 'attention',
      icon: Upload,
      title: `${plural(lacked, 'file')} missing`,
      detail: `The device that added ${lacked === 1 ? 'it' : 'them'} never uploaded ${lacked === 1 ? 'it' : 'them'}.`,
      actions: [{ label: 'See which', to: MISSING }],
    })

  const notHere = data.files_not_here ?? 0
  if (
    keepAll &&
    !copying &&
    !data.serving &&
    data.download_files === 'opened' &&
    notHere > 0 &&
    !data.files_progress
  ) {
    const size = keepAll.bytes ? `, ${formatSize(keepAll.bytes)}` : ''
    tasks.push({
      id: 'download-all-files',
      tone: 'info',
      icon: Download,
      title: 'Files download when opened',
      actions: [
        {
          label: `Download all files (${plural(notHere, 'file')}${size})`,
          variant: 'primary',
          disabled: keepAll.disabled,
          onClick: keepAll.onClick,
        },
      ],
    })
  }
  return tasks
}

/** Why files here haven't gone, in sentences: what will go by itself, and
 * what is on a drive that can't be read (in the drive's own words). */
export function whyWaiting(
  w: FilesWaiting,
  name: (key: string) => string = (key) => key,
): string {
  const parts: string[] = []
  if (w.ready > 0)
    parts.push(`${plural(w.ready, 'file')} will go up in the background.`)
  for (const d of w.offline)
    parts.push(
      `${plural(d.files, 'file')} ${d.files === 1 ? 'is' : 'are'} on the drive “${name(d.volume)}”, which can’t be read${d.reason ? ` (${d.reason})` : ''}; ${d.files === 1 ? 'it goes' : 'they go'} once it is plugged in.`,
    )
  return parts.join(' ')
}

function plural(n: number, what: string): string {
  return `${n.toLocaleString()} ${what}${n === 1 ? '' : 's'}`
}

/** Why files stay on this computer, as the server says it: "This repo
 * doesn't take .raw files". */
export function notTaken(kinds: string[]): string {
  const words = [...new Set(kinds)].sort().map((k) => k || 'extensionless')
  if (words.length === 0) return 'This repo doesn’t take files of that kind'
  if (words.length === 1)
    return words[0] === 'extensionless'
      ? 'This repo doesn’t take files without an extension'
      : `This repo doesn’t take ${words[0]} files`
  if (words.length > 3)
    return `This repo doesn’t take ${words.slice(0, 3).join(', ')} or ${words.length - 3} more kinds of file`
  return `This repo doesn’t take ${words.slice(0, -1).join(', ')} or ${words[words.length - 1]} files`
}
