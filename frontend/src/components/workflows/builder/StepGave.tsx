import { useState } from 'react'
import { ArrowDown, ChevronDown, ChevronRight } from '../../ui/icons'
import { DataTable } from '../../ui'
import type { StepRan } from '../Sample'
import { gaveLine, gaveOf, savedLine, type Gave } from '../../../utils/stepGave'

const show = (v: unknown) =>
  v === null || v === undefined
    ? ''
    : typeof v === 'object'
      ? JSON.stringify(v)
      : String(v)

/** The first rows, the file names or the whole value of one result. */
export function GavePreview({ gave }: { gave: Gave }) {
  if (gave.kind === 'table') {
    if (gave.total === null)
      return <p className="text-xs text-fg-muted">Too big to show here.</p>
    return (
      <div className="max-w-full overflow-x-auto">
        <DataTable
          columns={gave.columns.map((c, i) => ({
            key: `${i}:${c}`,
            header: c,
            render: (row: { cells: unknown[] }) => (
              <span className="block max-w-48 truncate">
                {show(row.cells[i])}
              </span>
            ),
          }))}
          rows={gave.rows.map((cells, id) => ({ id: String(id), cells }))}
          getRowId={(r) => r.id}
        />
        {gave.total > gave.rows.length && (
          <p className="pt-1 text-xs text-fg-muted">
            and {gave.total - gave.rows.length} more
          </p>
        )}
      </div>
    )
  }
  if (gave.kind === 'files')
    return (
      <ul className="text-xs">
        {gave.files.slice(0, 20).map((f) => (
          <li key={f} className="truncate">
            {f}
          </li>
        ))}
        {gave.files.length > 20 && (
          <li className="text-fg-muted">and {gave.files.length - 20} more</li>
        )}
      </ul>
    )
  return <p className="whitespace-pre-wrap break-words text-xs">{gave.text}</p>
}

/** Between two cards: what the step above gave on the sample, in one quiet
 * line that opens to a small preview. Only an arrow until it has run; greyed
 * and marked once the workflow has changed since. */
export function StepGave({
  ran,
  stale,
  saves,
}: {
  ran: StepRan | undefined
  stale: boolean
  /** The kind of record a saving step writes, for "1 Selection added". */
  saves?: string
}) {
  const [open, setOpen] = useState(false)
  const arrow = (
    <ArrowDown size={16} className="shrink-0 text-fg-subtle" aria-hidden />
  )
  const ok = ran?.exec.status === 'success'
  const gave = ok ? gaveOf(ran.exec) : []
  const saved = ok && saves ? savedLine(ran.exec, saves) : null
  // A saving step's counts are said in its own words, not as values.
  const shown = saved
    ? gave.filter((g) => g.kind !== 'value')
    : gave.slice(0, 3)
  const line = [saved, ...shown.map(gaveLine)].filter(Boolean).join(' · ')
  if (!line) return <div className="flex justify-center py-0.5">{arrow}</div>
  const Chevron = open ? ChevronDown : ChevronRight
  return (
    <div className={`px-2 ${stale ? 'opacity-60' : ''}`}>
      {/* eslint-disable-next-line no-restricted-syntax -- a disclosure row between cards, not a button of the page */}
      <button
        type="button"
        className="flex w-full items-center justify-center gap-1.5 py-0.5 text-xs text-fg-muted hover:text-fg"
        aria-expanded={open}
        disabled={shown.length === 0}
        onClick={() => setOpen((o) => !o)}
      >
        {arrow}
        <span className="min-w-0 truncate">{line}</span>
        {stale && <span className="shrink-0">· out of date</span>}
        {shown.length > 0 && <Chevron size={12} aria-hidden />}
      </button>
      {open && (
        <div className="space-y-2 rounded-md border border-border bg-canvas-subtle p-2">
          {shown.map((g) => (
            <div key={g.name} className="space-y-1">
              {shown.length > 1 && (
                <p className="text-xs font-medium">{g.name}</p>
              )}
              <GavePreview gave={g} />
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
