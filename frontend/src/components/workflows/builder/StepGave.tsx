import { ArrowDown } from '../../ui/icons'
import type { StepRan } from '../Sample'
import {
  gaveLine,
  gaveOf,
  savedDoneLine,
  savedLine,
} from '../../../utils/stepGave'

/** Between two cards: what the step above gave in the last test, a chip for
 * each port (a table's columns on pointing at it), or what a Save step would
 * do. Only an arrow until the step has run; greyed once the workflow has
 * changed since. */
export function StepGave({
  ran,
  stale,
  saves,
  to,
  done = false,
}: {
  ran: StepRan | undefined
  stale: boolean
  /** The kind of record a Save step writes, for "1 Selection added". */
  saves?: string
  /** The ports the next step takes, to mark their chips. */
  to?: string[]
  /** What a run did, not a test: said in the past, with no "test" mark. */
  done?: boolean
}) {
  const arrow = (
    <ArrowDown size={16} className="shrink-0 text-fg-subtle" aria-hidden />
  )
  const ok = ran?.exec.status === 'success'
  const gave = ok ? gaveOf(ran.exec) : []
  const saved =
    ok && saves ? (done ? savedDoneLine : savedLine)(ran.exec, saves) : null
  if (!saved && gave.length === 0)
    return <div className="flex justify-center py-0.5">{arrow}</div>
  return (
    <div
      className={`mx-4 flex flex-wrap items-center gap-1.5 rounded-md border border-dashed border-border bg-canvas-subtle px-2 py-1 text-xs ${stale ? 'opacity-60' : ''}`}
      aria-label="Passed on"
    >
      {arrow}
      {!done && (
        <span className="rounded bg-attention-subtle px-1 font-medium text-attention">
          test
        </span>
      )}
      {saved && <span>{saved}</span>}
      {gave.map((g) => (
        <span
          key={g.name}
          title={g.kind === 'table' ? g.columns.join(', ') : undefined}
          className={`rounded-full border border-border bg-canvas px-2 py-0.5 ${to && !to.includes(g.name) ? 'text-fg-muted' : ''}`}
        >
          {gaveLine(g)}
        </span>
      ))}
      {stale && <span className="text-fg-muted">· out of date</span>}
    </div>
  )
}
