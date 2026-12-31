import { Link } from 'react-router'
import type { RunChainLink } from '../../api/workflows'
import { ListButton, Spinner } from '../ui'
import { AlertTriangle, Check, House, Minus, X } from '../ui/icons'
import { formatElapsed } from '../../pages/hostedRuns'
import type { RowState, RunPageRow } from '../../pages/runRows'

/** A row's state as a small round mark: hollow waiting, amber spinner going,
 * green check, red cross, grey dash, amber warning. */
export function StateIcon({ state }: { state: RowState }) {
  const box = 'flex size-4 shrink-0 items-center justify-center rounded-full'
  switch (state) {
    case 'running':
      return (
        <span
          className={`${box} text-attention`}
          role="img"
          aria-label="In progress"
        >
          <Spinner size={16} />
        </span>
      )
    case 'done':
      return (
        <span
          className={`${box} bg-success-emphasis text-fg-on-emphasis`}
          role="img"
          aria-label="Done"
        >
          <Check size={11} strokeWidth={3} />
        </span>
      )
    case 'failed':
      return (
        <span
          className={`${box} bg-danger-emphasis text-fg-on-emphasis`}
          role="img"
          aria-label="Failed"
        >
          <X size={11} strokeWidth={3} />
        </span>
      )
    case 'warning':
      return (
        <span
          className={`${box} text-attention`}
          role="img"
          aria-label="Needs a look"
        >
          <AlertTriangle size={15} />
        </span>
      )
    case 'skipped':
      return (
        <span
          className={`${box} text-fg-subtle`}
          role="img"
          aria-label="Skipped"
        >
          <Minus size={15} />
        </span>
      )
    case 'plain':
      return (
        <span className={`${box} text-fg-muted`} aria-hidden>
          <House size={14} />
        </span>
      )
    default:
      return (
        <span
          className={`${box} border-2 border-fg-subtle`}
          role="img"
          aria-label="Waiting"
        />
      )
  }
}

/** "42s", counting while the row goes. */
export function rowTime(row: RunPageRow, now: number): string {
  if (row.state === 'running' && row.since)
    return formatElapsed(now - new Date(row.since).getTime())
  if (row.seconds != null && row.seconds > 0)
    return row.seconds < 1 ? '<1s' : formatElapsed(row.seconds * 1000)
  return ''
}

/** The run's rows, one picked; the one in progress stands out. */
const LINK_STATE: Record<string, RowState> = {
  completed: 'done',
  failed: 'failed',
  running: 'running',
  cancelled: 'skipped',
  rejected: 'skipped',
  expired: 'skipped',
  review: 'warning',
}

/** The workflow before or after this one: a link to its run (or, for one that
 * will start when this ends, plain text), in the rail with the steps. */
function ChainRow({ link, label }: { link: RunChainLink; label: string }) {
  const state = LINK_STATE[link.status] ?? 'waiting'
  const body = (
    <>
      <StateIcon state={state} />
      <span className="flex min-w-0 flex-1 flex-col">
        <span className="truncate text-xs text-fg-muted">{label}</span>
        <span className="truncate">{link.workflow}</span>
      </span>
    </>
  )
  return link.run_id ? (
    <Link
      to={`/runs/${encodeURIComponent(link.run_id)}`}
      className="flex items-center gap-2.5 border-l-2 border-transparent px-3 py-1.5 text-sm hover:bg-canvas-subtle"
    >
      {body}
    </Link>
  ) : (
    <div className="flex items-center gap-2.5 border-l-2 border-transparent px-3 py-1.5 text-sm text-fg-muted">
      {body}
    </div>
  )
}

/** The steps of a run, with the run that started it above and those it
 * starts below. */
export function RowList({
  rows,
  picked,
  now,
  onPick,
  before,
  after = [],
}: {
  rows: RunPageRow[]
  picked: string
  now: number
  onPick: (id: string) => void
  before?: RunChainLink | null
  after?: RunChainLink[]
}) {
  return (
    <>
      {before && (
        <div className="border-b border-border-muted py-1">
          <ChainRow link={before} label="Started by" />
        </div>
      )}
      <StepRows rows={rows} picked={picked} now={now} onPick={onPick} />
      {after.length > 0 && (
        <div className="border-t border-border-muted py-1">
          {after.map((l, i) => (
            <ChainRow
              key={`${l.workflow}-${l.run_id ?? i}`}
              link={l}
              label={l.run_id ? 'Then' : 'Then, when this ends'}
            />
          ))}
        </div>
      )}
    </>
  )
}

function StepRows({
  rows,
  picked,
  now,
  onPick,
}: {
  rows: RunPageRow[]
  picked: string
  now: number
  onPick: (id: string) => void
}) {
  return (
    <ol aria-label="Run steps" className="flex flex-col py-1">
      {rows.map((r) => {
        const on = r.id === picked
        const time = rowTime(r, now)
        return (
          <li
            key={r.id}
            className={
              r.kind === 'summary'
                ? 'mb-1 border-b border-border-muted pb-1'
                : ''
            }
          >
            <ListButton
              active={on}
              aria-current={on ? 'step' : undefined}
              onClick={() => onPick(r.id)}
              className={`flex items-center gap-2.5 border-l-2 ${
                on
                  ? 'border-accent'
                  : r.state === 'running'
                    ? 'border-attention'
                    : 'border-transparent'
              } ${r.state === 'waiting' || r.state === 'skipped' ? 'text-fg-muted' : ''}`}
            >
              <StateIcon state={r.state} />
              <span className="flex min-w-0 flex-1 flex-col">
                <span
                  className={`truncate ${
                    r.state === 'running' || on ? 'font-medium text-fg' : ''
                  }`}
                >
                  {r.label}
                </span>
                {r.detail && (
                  <span className="truncate text-xs text-fg-muted">
                    {r.detail}
                  </span>
                )}
              </span>
              {time && (
                <span className="shrink-0 text-xs tabular-nums text-fg-muted">
                  {time}
                </span>
              )}
            </ListButton>
          </li>
        )
      })}
    </ol>
  )
}
