import { Link } from 'react-router'
import type { RunChainLink, RunRow } from '../../api/workflows'
import { ListButton, Spinner } from '../ui'
import { AlertTriangle, ArrowRight, Check, House, Minus, X } from '../ui/icons'
import { formatElapsed } from '../../pages/hostedRuns'
import type { RowState, RunPageRow } from '../../pages/runRows'

/** A row's state as a small round mark: hollow waiting, amber spinner going,
 * green check, red cross, grey dash, amber warning. */
export function StateIcon({ state }: { state: RowState }) {
  const box = 'flex size-4 shrink-0 items-center justify-center rounded-full'
  switch (state) {
    case 'running':
      return (
        <span className={`${box} text-attention`} aria-label="In progress">
          <Spinner size={16} />
        </span>
      )
    case 'done':
      return (
        <span
          className={`${box} bg-success-emphasis text-fg-on-emphasis`}
          aria-label="Done"
        >
          <Check size={11} strokeWidth={3} />
        </span>
      )
    case 'failed':
      return (
        <span
          className={`${box} bg-danger-emphasis text-fg-on-emphasis`}
          aria-label="Failed"
        >
          <X size={11} strokeWidth={3} />
        </span>
      )
    case 'warning':
      return (
        <span className={`${box} text-attention`} aria-label="Needs a look">
          <AlertTriangle size={15} />
        </span>
      )
    case 'skipped':
      return (
        <span className={`${box} text-fg-subtle`} aria-label="Skipped">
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
export function RowList({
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

const CHIP: Record<string, string> = {
  completed: 'border-success-muted bg-success-subtle text-success',
  failed: 'border-danger-subtle-border bg-danger-subtle text-danger',
  running: 'border-attention-muted bg-attention-subtle text-attention',
  review: 'border-attention-muted bg-attention-subtle text-attention',
}
const chip = (status: string) =>
  `inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium ${
    CHIP[status] ?? 'border-border bg-canvas-subtle text-fg-muted'
  }`

function ChainChip({ link, prefix }: { link: RunChainLink; prefix?: string }) {
  const body = (
    <>
      {prefix && <span className="font-normal opacity-80">{prefix}</span>}
      {link.status === 'running' && <Spinner size={11} />}
      {link.workflow}
    </>
  )
  return link.run_id ? (
    <Link
      to={`/runs/${link.run_id}`}
      className={`${chip(link.status)} hover:underline`}
    >
      {body}
    </Link>
  ) : (
    <span className={chip(link.status)}>{body}</span>
  )
}

/** The run between the one whose end started it and those its end starts. */
export function ChainStrip({ run }: { run: RunRow }) {
  const then = run.then ?? []
  if (!run.after && then.length === 0) return null
  const arrow = (
    <ArrowRight size={14} className="shrink-0 text-fg-subtle" aria-hidden />
  )
  return (
    <div
      aria-label="Chain"
      className="flex flex-wrap items-center gap-2 text-sm"
    >
      {run.after && (
        <>
          <ChainChip link={run.after} prefix="Started after" />
          {arrow}
        </>
      )}
      <span className={`${chip(run.status)} ring-1 ring-accent`}>
        {run.workflow}
      </span>
      {then.length > 0 && arrow}
      {then.map((l, i) => (
        <ChainChip key={`${l.workflow}-${l.run_id ?? i}`} link={l} />
      ))}
    </div>
  )
}
