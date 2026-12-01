import { ChangesSummary } from '../ChangesSummary'
import { useState } from 'react'
import { ArrowDown } from '../../ui/icons'
import type { RecordWrites } from '../../../api/workflows'
import { DataTable } from '../../ui'
import type { StepRan } from '../Sample'
import {
  gaveLine,
  gaveOf,
  savedDoneLine,
  savedLine,
  type Gave,
} from '../../../utils/stepGave'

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
          <li key={f} className="[overflow-wrap:anywhere]">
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

const n = (count: number, word: string) =>
  `${count.toLocaleString()} ${word}${count === 1 ? '' : 's'}`

/** What a step did to records, in a few words: "changes 56 fields on 2
 * Selections", "adds 3 records". */
function writesLine(w: RecordWrites, kind: string): string | null {
  const parts = []
  if (w.created) parts.push(`create ${n(w.created, 'record')}`)
  const changed = w.records - (w.created ?? 0)
  if (changed > 0)
    parts.push(
      `change ${w.fields.length ? `${n(w.fields.length, 'field')} on ` : ''}${n(changed, kind)}`,
    )
  if (w.deleted) parts.push(`delete ${n(w.deleted, 'record')}`)
  if (w.files) parts.push(`store ${n(w.files, 'file')}`)
  return parts.length ? `would ${parts.join(', ')}` : null
}

/** Between two cards: what the step above gave on the sample, as a slim strip
 * of its own with a chip for each thing passed on; a click opens a preview
 * inside the strip (a table to scroll, the file names, the value). Only an
 * arrow until the step has run; greyed and marked once the workflow has
 * changed since. What a commands step left without it being a result is said
 * too ("also left: x.csv"), and what it did to records. */
export function StepGave({
  ran,
  stale,
  saves,
  writes,
  kind = 'record',
  to,
  done = false,
}: {
  ran: StepRan | undefined
  stale: boolean
  /** The kind of record a saving step writes, for "1 Selection added". */
  saves?: string
  /** What the step did to records in its last Run. */
  writes?: RecordWrites | null
  /** The kind of record the workflow runs on. */
  kind?: string
  /** The names the next step takes from this one, to mark their chips. */
  to?: string[]
  /** What a run did, not a test: said in the past, with no "test" mark. */
  done?: boolean
}) {
  const [open, setOpen] = useState<string | null>(null)
  const arrow = (
    <ArrowDown size={16} className="shrink-0 text-fg-subtle" aria-hidden />
  )
  const ok = ran?.exec.status === 'success'
  const gave = ok ? gaveOf(ran.exec) : []
  const saved =
    ok && saves ? (done ? savedDoneLine : savedLine)(ran.exec, saves) : null
  // A saving step's counts are said in its own words, not as values.
  const shown = saved ? gave.filter((g) => g.kind !== 'value') : gave
  const byKind = ok && !saved && writes?.kinds?.length ? writes.kinds : null
  const did =
    ok && !saved && writes && !byKind ? writesLine(writes, kind) : null
  const left = ok
    ? (
        (ran.exec.outputs?.undeclared as
          { name: string; adoptable?: boolean }[] | undefined) ?? []
      )
        .filter((u) => u && typeof u.name === 'string')
        .map((u) => u.name)
    : []
  if (!saved && !did && !byKind && shown.length === 0 && left.length === 0)
    return <div className="flex justify-center py-0.5">{arrow}</div>
  const opened = shown.find((g) => g.name === open)
  return (
    <div
      className={`mx-4 rounded-md border border-dashed border-border bg-canvas-subtle px-2 py-1 ${stale ? 'opacity-60' : ''}`}
      aria-label="Passed on"
    >
      <div className="flex flex-wrap items-center gap-1.5 text-xs">
        {arrow}
        {!done && (
          <span className="rounded bg-attention-subtle px-1 text-xs font-medium text-attention">
            test
          </span>
        )}
        {saved && <span>{saved}</span>}
        {did && <span>{did}</span>}
        {byKind && <ChangesSummary kinds={byKind} />}
        {shown.map((g) => (
          // eslint-disable-next-line no-restricted-syntax -- a chip that opens its preview in the strip
          <button
            key={g.name}
            type="button"
            aria-expanded={open === g.name}
            className={`rounded-full border px-2 py-0.5 hover:border-accent ${open === g.name ? 'border-accent bg-accent-subtle' : 'border-border bg-canvas'} ${to && !to.includes(g.name) ? 'text-fg-muted' : ''}`}
            onClick={() => setOpen(open === g.name ? null : g.name)}
          >
            {gaveLine(g)}
          </button>
        ))}
        {left.length > 0 && (
          <span className="text-fg-muted">
            also left: {left.slice(0, 3).join(', ')}
            {left.length > 3 && ` and ${left.length - 3} more`}
          </span>
        )}
        {stale && <span className="text-fg-muted">· out of date</span>}
      </div>
      {opened && (
        <div className="mt-1 max-h-72 overflow-auto rounded border border-border bg-canvas p-2">
          <GavePreview gave={opened} />
        </div>
      )}
    </div>
  )
}
