import { pluralise } from '../../lib/utils'
import { useEffect, useState } from 'react'
import { ChevronDown, ChevronUp, X } from 'lucide-react'
import {
  canRetry,
  clearFinished,
  retryFailed,
  stopAll,
  useUploads,
  type UploadItem,
} from '../../uploads/uploadStore'
import { formatEstimate } from '../../utils/dbFormat'
import { formatSize } from '../../utils/storage'
import { Button, IconButton, ProgressBar } from '../ui'

function rowText(item: UploadItem): string {
  switch (item.status) {
    case 'queued':
      return 'Waiting'
    case 'uploading': {
      const pct =
        item.size > 0
          ? Math.min(100, Math.floor((item.loaded / item.size) * 100))
          : 0
      return `${pct}% · ${formatSize(item.loaded)} of ${formatSize(item.size)}`
    }
    case 'saving':
      return 'Saving to storage…'
    case 'done':
      return 'Added'
    case 'failed':
      return item.error ?? 'Not added'
  }
}

/** Every file being added, anywhere in the app, in one panel: each file's
 * progress, the whole's speed and time left, a way to stop, to try failed files
 * again and to clear the list. While anything is going the browser asks before
 * the tab is closed, because closing it ends the upload. "Adding", not
 * "uploading": the file goes into storage; sending to a server is sync's word. */
export function UploadPanel() {
  const up = useUploads()
  const [open, setOpen] = useState(true)
  const going = up.active > 0

  useEffect(() => {
    if (!going) return
    const ask = (e: BeforeUnloadEvent) => {
      e.preventDefault()
      e.returnValue = ''
    }
    window.addEventListener('beforeunload', ask)
    return () => window.removeEventListener('beforeunload', ask)
  }, [going])

  if (up.items.length === 0) return null
  const pct = up.size > 0 ? Math.min(1, up.loaded / up.size) : 0
  const total = up.items.length
  const title = going
    ? `Adding ${pluralise(up.active, 'file')}`
    : up.failed > 0
      ? `${pluralise(up.failed, 'file')} not added`
      : `Added ${pluralise(up.done, 'file')}`
  const batches = [
    ...new Set(up.items.filter((i) => canRetry(i)).map((i) => i.batch)),
  ]
  return (
    <section
      aria-label="Files being added"
      className="fixed bottom-4 right-4 z-40 w-[min(24rem,calc(100vw-2rem))] rounded-lg border border-border bg-surface shadow-lg"
    >
      <header className="flex items-center gap-2 px-3 py-2">
        <h2 className="flex-1 text-sm font-medium">{title}</h2>
        {going && (
          <Button size="sm" variant="link" onClick={stopAll}>
            Stop
          </Button>
        )}
        <IconButton
          icon={open ? ChevronDown : ChevronUp}
          onClick={() => setOpen(!open)}
          aria-label={open ? 'Hide the files' : 'Show the files'}
        />
        {!going && (
          <IconButton icon={X} onClick={clearFinished} aria-label="Clear" />
        )}
      </header>
      {/* Said aloud when it starts and when it ends, not at every byte: the
          bar below carries how far it is for whoever asks. */}
      <p role="status" className="sr-only">
        {going
          ? 'Adding files'
          : up.failed > 0
            ? `Finished, ${pluralise(up.failed, 'file')} not added`
            : `Finished, ${pluralise(up.done, 'file')} added`}
      </p>
      {going && (
        <div className="space-y-1 px-3 pb-2">
          <ProgressBar
            fraction={pct}
            label="Adding files"
            thin
            className="w-full"
          />
          <p className="text-xs text-fg-muted">
            {`${Math.round(pct * 100)}% · ${formatSize(up.loaded)} of ${formatSize(up.size)}` +
              (up.rate > 0 ? ` · ${formatSize(up.rate)}/s` : '') +
              (up.eta != null
                ? ` · ${formatEstimate(Math.round(up.eta))} left`
                : '')}
          </p>
        </div>
      )}
      {open && (
        <ul className="max-h-60 divide-y divide-border overflow-y-auto border-t border-border">
          {up.items.map((item) => (
            <li key={item.id} className="space-y-0.5 px-3 py-1.5 text-xs">
              <p className="break-all font-medium text-fg">{item.name}</p>
              <p
                className={
                  item.status === 'failed' ? 'text-danger' : 'text-fg-muted'
                }
              >
                {rowText(item)}
              </p>
              {item.status === 'uploading' && total > 0 && (
                <ProgressBar
                  fraction={item.size > 0 ? item.loaded / item.size : 0}
                  label={`Adding ${item.name}`}
                  thin
                  className="w-full"
                />
              )}
            </li>
          ))}
        </ul>
      )}
      {!going && batches.length > 0 && (
        <div className="border-t border-border px-3 py-2">
          <Button
            size="sm"
            variant="link"
            onClick={() => batches.forEach(retryFailed)}
          >
            Try again
          </Button>
        </div>
      )}
    </section>
  )
}
