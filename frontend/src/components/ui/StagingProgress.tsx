import type { FileProgress } from '../../api/fileAccess'
import { ProgressBar } from './ProgressBar'

/** A bar for work the server is doing before anything is changed: the stage
 * and a count while it counts, a pulsing bar when how many isn't known yet. */
export function StagingProgress({
  progress,
  fallback = 'Working it out',
}: {
  progress: FileProgress | null
  fallback?: string
}) {
  const known = !!progress && progress.total > 0
  const label = progress?.phase || fallback
  const count = !progress
    ? ''
    : known
      ? `${progress.done.toLocaleString()} of ${progress.total.toLocaleString()}`
      : progress.done > 0
        ? progress.done.toLocaleString()
        : ''
  return (
    <div className="space-y-1">
      <div className="flex justify-between gap-3 text-sm text-fg-muted">
        {/* The stage is read out as it changes; not the count, which does
            every second. */}
        <span role="status">{label}…</span>
        {count && <span>{count}</span>}
      </div>
      <ProgressBar
        label={label}
        className="w-full"
        busy={!known}
        fraction={known ? Math.min(1, progress.done / progress.total) : 0}
      />
    </div>
  )
}
