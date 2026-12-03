import { useState } from 'react'
import { Link } from 'react-router'
import { Button } from '../ui'
import type { KindChanges } from '../../api/workflows'
import { formatBytes } from '../../utils/format'

export type { KindChanges }

const count = (n: number, word: string) =>
  `${n.toLocaleString()} ${word}${n === 1 ? '' : 's'}`

const listed = (fields: string[]) =>
  fields.length <= 3
    ? fields.join(', ')
    : `${fields.slice(0, 3).join(', ')} and ${fields.length - 3} more`

/** A value in a cell: a file by its name (and size). */
const show = (v: unknown): string => {
  if (v === null || v === undefined || v === '') return '—'
  if (typeof v !== 'object') return String(v)
  const f = v as { file?: unknown; size?: unknown }
  if (typeof f.file === 'string')
    return typeof f.size === 'number'
      ? `${f.file} (${formatBytes(f.size)})`
      : f.file
  return JSON.stringify(v)
}

/** "Creates 14 Selection records · Updates Status on 1 Recording · Attaches 2
 * files · Deletes 1 Recording"; '' when nothing changes. `past` says it of a
 * run that happened ("Created …"). */
export function changesSentence(kinds: KindChanges[], past = false): string {
  const v = (now: string, then: string) => (past ? then : now)
  const parts: string[] = []
  for (const k of kinds) {
    const kind = k.kind ?? 'record'
    if (k.created)
      parts.push(
        `${v('Creates', 'Created')} ${count(k.created, `${kind} record`)}`,
      )
    if (k.updated)
      parts.push(
        `${v('Updates', 'Updated')} ${k.fields.length ? `${listed(k.fields)} on ` : ''}${count(k.updated, kind)}`,
      )
  }
  const files = kinds.reduce((n, k) => n + (k.files || 0), 0)
  if (files) parts.push(`${v('Attaches', 'Attached')} ${count(files, 'file')}`)
  for (const k of kinds) {
    if (k.deleted)
      parts.push(
        `${v('Deletes', 'Deleted')} ${count(k.deleted, k.kind ?? 'record')}`,
      )
    if (k.restored)
      parts.push(
        `${v('Restores', 'Restored')} ${count(k.restored, k.kind ?? 'record')}`,
      )
  }
  return parts.join(' · ')
}

const OP: Record<string, string> = {
  create: 'New',
  update: 'Updated',
  delete: 'Deleted',
  restore: 'Restored',
}

/** A table per kind of record: a column per field set, a row per record, old →
 * new for an update. */
export function ChangesTables({
  kinds,
  linkRecords,
  wrap,
}: {
  kinds: KindChanges[]
  /** Link each record's name to its page. */
  linkRecords?: boolean
  /** A row per record, stacked, its values whole: for a narrow place. */
  wrap?: boolean
}) {
  const name = (r: KindChanges['rows'][number]) =>
    linkRecords && r.record && r.op !== 'delete' ? (
      <Link to={`/records/${r.record}`} className="text-accent hover:underline">
        {r.name || r.record.slice(0, 8)}
      </Link>
    ) : (
      r.name || (r.record ? r.record.slice(0, 8) : '')
    )
  if (wrap)
    return (
      <div className="flex flex-col gap-3">
        {kinds
          .filter((k) => k.rows.length > 0)
          .map((k) => (
            <ul
              key={k.kind ?? ''}
              aria-label={`Changes to ${k.kind ?? 'records'}`}
              className="flex flex-col gap-1.5 text-xs"
            >
              {k.rows.map((r, i) => (
                <li
                  key={`${r.record ?? 'new'}-${r.op}-${i}`}
                  className="flex flex-col gap-0.5 border-b border-border-muted pb-1.5"
                >
                  <span>
                    {name(r)}{' '}
                    <span className="text-fg-muted">
                      {OP[r.op] ?? r.op} {k.kind ?? ''}
                    </span>
                  </span>
                  {Object.entries(r.values).map(([f, c]) => (
                    <span
                      key={f}
                      className="whitespace-pre-wrap [overflow-wrap:anywhere]"
                    >
                      <span className="text-fg-muted">{f}: </span>
                      {r.op === 'update'
                        ? `${show(c.old)} → ${show(c.new)}`
                        : show(c.new)}
                    </span>
                  ))}
                </li>
              ))}
            </ul>
          ))}
      </div>
    )
  return (
    <div className="flex flex-col gap-3">
      {kinds
        .filter((k) => k.rows.length > 0)
        .map((k) => {
          const fields = k.fields.length
            ? k.fields
            : [...new Set(k.rows.flatMap((r) => Object.keys(r.values)))]
          return (
            <div key={k.kind ?? ''} className="overflow-x-auto">
              <table
                aria-label={`Changes to ${k.kind ?? 'records'}`}
                className="w-full text-left text-xs"
              >
                <caption className="pb-1 text-left text-xs font-semibold text-fg">
                  {k.kind ?? 'Records'}
                </caption>
                <thead>
                  <tr className="border-b border-border text-fg-muted">
                    <th className="px-2 py-1 font-medium">Record</th>
                    {fields.map((f) => (
                      <th key={f} className="px-2 py-1 font-medium">
                        {f}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {k.rows.map((r, i) => (
                    <tr
                      key={`${r.record ?? 'new'}-${r.op}-${i}`}
                      className="border-b border-border-muted"
                    >
                      <td className="px-2 py-1 whitespace-nowrap">
                        {name(r)}{' '}
                        <span className="text-fg-muted">
                          {OP[r.op] ?? r.op}
                        </span>
                      </td>
                      {fields.map((f) => {
                        const c = r.values[f]
                        return (
                          <td key={f} className="max-w-48 truncate px-2 py-1">
                            {!c
                              ? ''
                              : r.op === 'update'
                                ? `${show(c.old)} → ${show(c.new)}`
                                : show(c.new)}
                          </td>
                        )
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        })}
    </div>
  )
}

/** The sentence, and a View that opens the tables. */
export function ChangesSummary({
  kinds,
  past,
  linkRecords,
  more,
}: {
  kinds: KindChanges[]
  past?: boolean
  linkRecords?: boolean
  /** Changes not in the tables ("and 40 more changes"). */
  more?: number
}) {
  const [open, setOpen] = useState(false)
  const sentence = changesSentence(kinds, past)
  if (!sentence) return null
  const hasRows = kinds.some((k) => k.rows.length > 0)
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2">
        <span>{sentence}</span>
        {hasRows && (
          <Button
            size="sm"
            variant="ghost"
            aria-expanded={open}
            onClick={() => setOpen(!open)}
          >
            {open ? 'Hide' : 'View'}
          </Button>
        )}
      </div>
      {open && <ChangesTables kinds={kinds} linkRecords={linkRecords} />}
      {open && !!more && (
        <p className="text-xs text-fg-muted">
          and {count(more, 'more change')}
        </p>
      )}
    </div>
  )
}
