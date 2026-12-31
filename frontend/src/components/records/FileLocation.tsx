import { useEffect, useState, type MouseEvent, type ReactNode } from 'react'
import { Link } from 'react-router'
import type { FileRef } from '../../api/files'
import { hostedFilesNow, useHostedFiles } from '../../hooks/useFeatures'
import {
  hostedMessage,
  hostedState,
  missingOnHub,
  TEMPORARILY_UNAVAILABLE,
} from '../../utils/hostedFiles'
import { useFileLocationDisplay } from '../../hooks/useFileLocationDisplay'
import {
  useCancelFiles,
  useFetchFilesNow,
  useRemoteStatus,
  useSendFilesNow,
} from '../../hooks/useRemote'
import { useLoadedVolumeLabel, useVolumeLabel } from '../../hooks/useStore'
import { formatSize } from '../../utils/storage'
import { PlaceStatus, VolumeStatus } from '../files/Where'
import { Button, Chip, TriggerPopover } from '../ui'
import { AlertTriangle, HardDrive, Upload } from '../ui/icons'
import { FileInfoPanel } from './FileInfoPanel'
import { apiUrl, hostFetch } from '../../utils/host'

type FileLike = Pick<
  FileRef,
  'sha256' | 'filename' | 'resolved_filename' | 'location'
> &
  Partial<Pick<FileRef, 'size'>>

function whyUnavailable(
  file: FileLike,
  hosted: boolean,
  label: (key: string) => string,
): string {
  if (hosted)
    return (
      hostedMessage(hostedState(file.location), file.location?.reason) ??
      TEMPORARILY_UNAVAILABLE
    )
  const where = file.location?.volume
    ? `drive '${label(file.location.volume)}'`
    : 'its drive'
  const fix = file.location?.fix
  return `This file is on ${where}, which isn't available right now.${fix ? ` ${fix}` : ''}`
}

/** A link that downloads a file, or -- when the file is on a volume that can't
 * be reached -- plain text saying so, instead of a link that would fail. */
export function FileLink({
  file,
  className = '',
  title,
  children,
  whenUnavailable,
}: {
  file: FileLike
  className?: string
  title?: string
  children: ReactNode
  /** What to show in place of the link when the file can't be opened. */
  whenUnavailable?: ReactNode
}) {
  // Read, not subscribed: a plain link makes no request of its own.
  const hosted = hostedFilesNow()
  const label = useLoadedVolumeLabel()
  if (file.location?.available === false)
    return (
      <span
        aria-disabled="true"
        title={whyUnavailable(file, hosted, label)}
        className="text-fg-muted"
      >
        {whenUnavailable ?? children}
      </span>
    )
  return (
    <DownloadLink file={file} className={className} title={title}>
      {children}
    </DownloadLink>
  )
}

/** The download link for a file that looked reachable when the page loaded.
 * A drive can be unplugged after that, and the browser would then show only a
 * generic "failed" in its downloads. So a plain click first asks the server
 * (headers only) and, if it can't be served, says why right here, in the
 * server's own words, which name the drive and what to do. Otherwise the
 * browser downloads it as usual, and it says so. Modified clicks (open in a new
 * tab, save as) are left to the browser. */
function DownloadLink({
  file,
  className,
  title,
  children,
}: {
  file: FileLike
  className: string
  title?: string
  children: ReactNode
}) {
  // error: it failed (red, stays); attention: a situation the server
  // explains, such as a file not here yet or its drive unplugged (amber,
  // stays); info: what is happening (fades).
  const [note, setNote] = useState<{
    tone: 'error' | 'attention' | 'info'
    text: string
  } | null>(null)
  const name = file.resolved_filename ?? file.filename
  const href = `${apiUrl(`/files/${file.sha256}`)}?filename=${encodeURIComponent(name)}`

  useEffect(() => {
    if (!note || note.tone !== 'info') return
    const timer = setTimeout(() => setNote(null), 6000)
    return () => clearTimeout(timer)
  }, [note])

  async function onClick(e: MouseEvent<HTMLAnchorElement>) {
    if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey)
      return
    e.preventDefault()
    setNote(
      file.location?.state === 'remote' && !hostedFilesNow()
        ? { tone: 'info', text: 'Downloading it from the server first…' }
        : null,
    )
    const abort = new AbortController()
    try {
      // Only the server's answer is wanted: a project whose files are in a
      // bucket answers with a redirect to it, which is as good as the bytes
      // (the browser follows it when the download starts, below).
      const res = await hostFetch(href, {
        signal: abort.signal,
        redirect: 'manual',
      })
      if (!res.ok && res.type !== 'opaqueredirect') {
        const body = await res.json().catch(() => null)
        // Only words are shown: a refusal can carry a list instead.
        const detail = typeof body?.detail === 'string' ? body.detail : null
        // On a host the server's words may name a drive or a store: say it
        // as the hub does.
        if (hostedFilesNow() && (res.status === 404 || res.status === 503)) {
          setNote({
            tone: 'attention',
            text:
              res.status === 404
                ? missingOnHub(detail)
                : TEMPORARILY_UNAVAILABLE,
          })
          return
        }
        setNote({
          tone:
            res.status === 404 || res.status === 503 ? 'attention' : 'error',
          text: detail ?? `The file couldn't be downloaded (${res.status}).`,
        })
        return
      }
      abort.abort() // only the headers were wanted; the browser fetches the rest
    } catch {
      setNote({
        tone: 'error',
        text: "Couldn't reach the server to download this.",
      })
      return
    }
    const link = document.createElement('a')
    link.href = href
    link.download = name
    link.click()
    // The desktop app asks where to save it, which says enough.
    if (window.pywebview) return
    setNote({
      tone: 'info',
      text: "Download started. It's in your browser's downloads.",
    })
  }

  return (
    <>
      <a
        href={href}
        download={name}
        className={className}
        title={title}
        onClick={onClick}
      >
        {children}
      </a>
      {note && (
        <span
          role={note.tone === 'error' ? 'alert' : 'status'}
          className={`text-xs ${
            note.tone === 'error'
              ? 'text-danger'
              : note.tone === 'attention'
                ? 'text-attention'
                : 'text-fg-muted'
          }`}
        >
          {note.text}
        </span>
      )}
    </>
  )
}

function chipText(file: FileLike, label: (key: string) => string): string {
  const loc = file.location
  if (!loc) return ''
  if (loc.state === 'remote')
    return loc.cancelled ? 'download cancelled' : 'not on this computer'
  if (loc.state === 'arriving') return 'uploading'
  if (loc.state === 'kept') return 'kept on devices'
  if (loc.state === 'absent') return 'missing'
  if (loc.volume === null) return 'location unknown'
  if (loc.available === false)
    return `${label(loc.volume)} · ${loc.state.replace('_', ' ')}`
  if (loc.sent === false)
    return `${label(loc.volume)} · ${loc.cancelled ? 'upload cancelled' : 'not on the server yet'}`
  return label(loc.volume)
}

/** Said of a file here that the server hasn't said it holds. */
const NOT_SENT =
  "Not on the server yet: other computers can't open it until it is sent. It goes up in the background, apart from syncing."

/** What the chip says on hover, before anything is clicked: where, whether it
 * is there, and that there is more. */
function hint(file: FileLike, label: (key: string) => string): string {
  const loc = file.location
  if (loc?.state === 'remote')
    return 'Not downloaded to this computer yet: opening it downloads it.'
  if (loc?.state === 'kept')
    return (
      loc.reason ||
      'Kept on devices: this field does not upload its files to the host.'
    )
  if (loc?.state === 'arriving')
    return 'Uploading: the computer that added it is still sending it.'
  if (loc?.state === 'absent')
    return 'Not on this computer, and the server hasn’t got it. Click for details.'
  if (!loc || loc.volume === null)
    return 'Not found on any drive yet. Click for details.'
  if (loc.available === false)
    return `On '${label(loc.volume)}', which can't be reached now. Click for what to do.`
  if (loc.sent === false) return `On '${label(loc.volume)}'. ${NOT_SENT}`
  return `On '${label(loc.volume)}'. Click for details.`
}

/** Which volume a file is stored on, shown when it matters (see
 * `useFileLocationDisplay`). Clicking it (or pressing Enter) says where the
 * file is and whether it can be opened, and, if its drive isn't there, which
 * drive to plug in. **More details** adds the path on disk, every copy, the
 * hash and everything else that uses the same file. */
export function FileLocationChip({ file }: { file: FileLike }) {
  // A file with no location yet (just uploaded, not saved) has nothing to say,
  // and shouldn't subscribe to anything to find that out.
  if (!file.location) return null
  return <LocationChip file={file} />
}

function LocationChip({ file }: { file: FileLike }) {
  const { show, advanced, unavailable } = useFileLocationDisplay(file.location)
  const hosted = useHostedFiles()
  const label = useVolumeLabel()
  if (!show) return null
  const name = file.resolved_filename ?? file.filename
  if (hosted) return <HostedChip file={file} name={name} />

  return (
    <TriggerPopover
      label="Where this file is stored"
      panelClassName="bg-canvas border border-border rounded-md shadow-lg"
      trigger={({ open, toggle }) => (
        <Chip
          onClick={toggle}
          aria-expanded={open}
          aria-haspopup="dialog"
          aria-label={`Where ${name} is stored: ${chipText(file, label)}`}
          title={hint(file, label)}
          warning={unavailable}
          className="shrink-0"
        >
          {unavailable ? (
            <AlertTriangle size={11} aria-hidden="true" />
          ) : file.location?.sent === false ? (
            <Upload size={11} aria-hidden="true" />
          ) : (
            <HardDrive size={11} aria-hidden="true" />
          )}
          {chipText(file, label)}
        </Chip>
      )}
    >
      <FileLocationPanel file={file} startOpen={advanced} />
    </TriggerPopover>
  )
}

/** On a host: only that a file isn't on the server yet, is uploading, or can't be
 * had right now, as a chip whose hover says the same in full. */
function HostedChip({ file, name }: { file: FileLike; name: string }) {
  const state = hostedState(file.location)
  const full = hostedMessage(state, file.location?.reason) ?? ''
  const short =
    state === 'missing'
      ? 'missing'
      : state === 'unavailable'
        ? 'temporarily unavailable'
        : state === 'kept'
          ? 'kept on devices'
          : 'not on the server yet'
  return (
    <span title={full} role="status" aria-label={`${name}: ${full}`}>
      <Chip
        warning={state !== 'arriving' && state !== 'kept'}
        className="shrink-0"
      >
        {state === 'arriving' || state === 'kept' ? (
          <Upload size={11} aria-hidden="true" />
        ) : (
          <AlertTriangle size={11} aria-hidden="true" />
        )}
        {short}
      </Chip>
    </span>
  )
}

/** The answer to "where is this file, and can I get at it?", in plain words,
 * with the technical detail one click away. */
function FileLocationPanel({
  file,
  startOpen,
}: {
  file: FileLike
  startOpen: boolean
}) {
  const [more, setMore] = useState(startOpen)
  const label = useVolumeLabel()
  const loc = file.location
  if (!loc) return null
  const name = file.resolved_filename ?? file.filename

  return (
    <div className="w-96 max-w-full text-sm">
      <div className="space-y-3 p-3">
        <div>
          <p className="break-all font-medium text-fg">{name}</p>
          {file.size != null && !more && (
            <p className="text-xs text-fg-muted">{formatSize(file.size)}</p>
          )}
        </div>

        <p className="flex flex-wrap items-center gap-2 text-fg">
          {loc.state === 'remote' ? (
            <PlaceStatus
              place=""
              kind="server"
              reason="Another device added it. Opening or exporting it downloads it."
            />
          ) : loc.state === 'kept' ? (
            <PlaceStatus place="" kind="kept" reason={loc.reason} />
          ) : loc.state === 'arriving' ? (
            <PlaceStatus place="" kind="arriving" reason={loc.reason} />
          ) : loc.volume === null ? (
            <PlaceStatus
              place=""
              kind="missing"
              reason={
                loc.state === 'absent'
                  ? [loc.reason, loc.fix].filter(Boolean).join(' ')
                  : "It isn't on any drive Civex knows about here."
              }
            />
          ) : (
            <>
              On <strong>{label(loc.volume)}</strong>
              <VolumeStatus
                state={loc.state}
                reason={loc.reason}
                fix={loc.fix}
              />
            </>
          )}
        </p>
        {loc.sent === false && loc.volume && !loc.cancelled && (
          <p className="text-fg-muted">{NOT_SENT}</p>
        )}
        <TransferControl file={file} />
        {loc.available === false && loc.volume && (
          <Link
            to={`/settings/storage/volumes/${encodeURIComponent(loc.volume)}`}
            className="inline-block text-accent hover:underline"
          >
            Open &lsquo;{label(loc.volume)}&rsquo;
          </Link>
        )}

        {!more && (
          <Button size="sm" variant="link" onClick={() => setMore(true)}>
            More details
          </Button>
        )}
      </div>
      {more && (
        <div className="border-t border-border">
          <FileInfoPanel sha256={file.sha256} />
        </div>
      )}
    </div>
  )
}

/** Cancel a file's upload or download, or, once cancelled, send or fetch
 * it again. Downloads are offered a Cancel only while files are coming. */
function TransferControl({ file }: { file: FileLike }) {
  const { data } = useRemoteStatus()
  const cancel = useCancelFiles()
  const send = useSendFilesNow()
  const fetchNow = useFetchFilesNow()
  const loc = file.location
  if (!loc) return null
  const up = loc.sent === false && loc.volume !== null
  const down = loc.state === 'remote'
  if (!up && !down) return null
  const sha256 = [file.sha256]
  if (loc.cancelled)
    return (
      <p className="flex flex-wrap items-center gap-2 text-fg-muted">
        {up ? 'Upload cancelled.' : 'Download cancelled.'}
        <Button
          size="sm"
          disabled={send.isPending || fetchNow.isPending}
          onClick={() =>
            up ? send.mutate({ sha256 }) : fetchNow.mutate({ sha256 })
          }
        >
          {up ? 'Send now' : 'Fetch'}
        </Button>
      </p>
    )
  if (down && !data?.files_progress) return null
  return (
    <Button
      size="sm"
      disabled={cancel.isPending}
      onClick={() => cancel.mutate({ sha256, direction: up ? 'up' : 'down' })}
    >
      {up ? 'Cancel upload' : 'Cancel download'}
    </Button>
  )
}
