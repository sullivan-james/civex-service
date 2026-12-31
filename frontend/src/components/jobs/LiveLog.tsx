import { memo, useState } from 'react'
import { useFollowEnd } from '../../hooks/useFollowEnd'
import { Button } from '../ui'

/** How many lines are drawn before the earlier ones are asked for: a run can
 * print hundreds of thousands, and each is an element on the page. */
const DRAWN = 2000
/** The start moves on this many at a time, not with each line, so what someone
 * scrolled up to read rarely moves under them. */
const MOVES_BY = 1000

/** A log that follows its newest line while it is read at the bottom; scrolled
 * up, it stays where it is. A long one starts as its last lines. Not a live
 * region: a screen reader would read out every line a run prints. */
function LiveLog({
  lines,
  empty,
}: {
  lines: string[]
  /** Said while there is nothing yet. */
  empty?: string
}) {
  const { ref, onScroll } = useFollowEnd<HTMLPreElement>(lines)
  const [all, setAll] = useState(false)
  if (lines.length === 0 && !empty) return null
  const over = Math.max(0, lines.length - DRAWN)
  const from = all ? 0 : Math.floor(over / MOVES_BY) * MOVES_BY
  return (
    <div className="flex min-w-0 flex-col items-start gap-1">
      {from > 0 && (
        <Button size="sm" variant="link" onClick={() => setAll(true)}>
          Show {from.toLocaleString()} earlier lines
        </Button>
      )}
      <pre
        ref={ref}
        role="group"
        aria-label="Log"
        // Scrolled with the keyboard once it has the focus.
        tabIndex={0}
        onScroll={onScroll}
        className="max-h-[60vh] min-h-24 w-full overflow-auto rounded-md border border-border bg-canvas-inset p-3 font-mono text-xs whitespace-pre-wrap [overflow-wrap:anywhere]"
      >
        {lines.length === 0 ? (
          <span className="text-fg-muted">{empty}</span>
        ) : (
          lines.slice(from).map((l, k) => (
            <div key={from + k} className="flex gap-3">
              <span
                aria-hidden
                className="min-w-8 shrink-0 select-none text-right text-fg-subtle"
              >
                {from + k + 1}
              </span>
              <span className="min-w-0">{l || ' '}</span>
            </div>
          ))
        )}
      </pre>
    </div>
  )
}

// A run's page draws itself every second for its timer: not the log with it.
export default memo(LiveLog)
