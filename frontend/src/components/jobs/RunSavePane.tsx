import { Link } from 'react-router'
import type { RunChanges, RunNotAllowed, RunRow } from '../../api/workflows'
import { Spinner } from '../ui'
import { ReviewBar } from './RunSaving'

const plural = (n: number, one: string) =>
  `${n.toLocaleString()} ${one}${n === 1 ? '' : 's'}`

interface Line {
  kind: string
  field: string
  saved: number
  refused: number
  reasons: string[]
}

/** Saved and not allowed, per kind and field. */
export function savedByField(changes: RunChanges | undefined): Line[] {
  const lines = new Map<string, Line>()
  const at = (kind: string | null, field: string | null) => {
    const k = kind ?? ''
    const f = field ?? ''
    const key = `${k}\u0000${f}`
    let l = lines.get(key)
    if (!l) {
      l = { kind: k, field: f, saved: 0, refused: 0, reasons: [] }
      lines.set(key, l)
    }
    return l
  }
  for (const f of changes?.fields ?? []) at(f.kind, f.label).saved += f.count
  for (const n of changes?.not_allowed ?? []) {
    const l = at(n.kind, n.field ?? opText(n))
    l.refused += 1
    if (!l.reasons.includes(n.reason)) l.reasons.push(n.reason)
  }
  return [...lines.values()].sort(
    (a, b) =>
      a.kind.localeCompare(b.kind) ||
      b.refused - a.refused ||
      a.field.localeCompare(b.field),
  )
}

const OPS: Record<string, string> = {
  create: 'new records',
  add: 'new records',
  delete: 'deleting',
  add_files: 'adding files',
  remove_files: 'removing files',
}
const opText = (n: RunNotAllowed) => OPS[n.op] ?? n.op

/** The Save changes pane: what was saved, what the workflow may not change
 * (and where to allow it), what was left as it was. */
export function SavePane({
  run,
  changes,
  unchanged,
  allowAt,
}: {
  run: RunRow
  changes: RunChanges | undefined
  unchanged: number | null
  /** Where the workflow's "may change" rules are edited, when open here. */
  allowAt?: string
}) {
  const active = run.status === 'pending' || run.status === 'running'
  const refused = run.not_allowed_count ?? changes?.not_allowed_count ?? 0
  const saved = changes
    ? changes.kinds.reduce((a, k) => a + k.added + k.changed + k.deleted, 0)
    : (run.counts?.changed ?? null)
  const lines = savedByField(changes)
  const listed = (changes?.not_allowed ?? []).length
  if (run.status === 'review') return <ReviewBar run={run} />
  if (active)
    return (
      <p className="flex items-center gap-2 text-sm text-fg-muted">
        {run.stage === 'running' &&
        (run.steps ?? []).every((s) =>
          ['completed', 'success', 'skipped'].includes(s.status),
        ) ? (
          <>
            <Spinner /> Saving…
          </>
        ) : (
          'Saves once the steps are done.'
        )}
      </p>
    )
  return (
    <div className="flex flex-col gap-4 text-sm">
      <p
        className={`font-medium ${refused > 0 ? 'text-attention' : 'text-fg'}`}
      >
        {[
          saved != null && `Saved ${plural(saved, 'change')}`,
          refused > 0 && `${refused.toLocaleString()} not allowed`,
          unchanged && `${unchanged.toLocaleString()} unchanged`,
        ]
          .filter(Boolean)
          .join(' · ') || 'Nothing to save'}
      </p>
      {refused > 0 && (
        <div
          role="note"
          className="flex flex-col gap-2 rounded-md border border-attention-muted bg-attention-subtle px-3 py-2"
        >
          <p>The workflow may not make these changes, so they were left out.</p>
          {allowAt && (
            <p>
              <Link
                to={allowAt}
                className="font-medium text-accent hover:underline"
              >
                Allow these
              </Link>
              <span className="text-fg-muted">
                {' '}
                in what the workflow may change
              </span>
            </p>
          )}
        </div>
      )}
      {lines.length > 0 && (
        // eslint-disable-next-line no-restricted-syntax -- a few rows of counts
        <table aria-label="Saved by field" className="w-full text-left text-sm">
          <thead className="text-xs text-fg-muted">
            <tr>
              <th className="py-1 pr-3 font-medium">Kind</th>
              <th className="py-1 pr-3 font-medium">Field</th>
              <th className="py-1 pr-3 text-right font-medium">Saved</th>
              <th className="py-1 text-right font-medium">Not allowed</th>
            </tr>
          </thead>
          <tbody>
            {lines.map((l) => (
              <tr
                key={`${l.kind}/${l.field}`}
                className="border-t border-border-muted align-top"
              >
                <td className="py-1.5 pr-3">{l.kind || '—'}</td>
                <td className="py-1.5 pr-3">
                  {l.field || '—'}
                  {l.reasons.map((r) => (
                    <p key={r} className="text-xs text-fg-muted">
                      {r}
                    </p>
                  ))}
                </td>
                <td className="py-1.5 pr-3 text-right tabular-nums">
                  {l.saved ? l.saved.toLocaleString() : '—'}
                </td>
                <td
                  className={`py-1.5 text-right tabular-nums ${l.refused ? 'font-medium text-attention' : ''}`}
                >
                  {l.refused ? l.refused.toLocaleString() : '—'}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {refused > listed && listed > 0 && (
        <p className="text-xs text-fg-muted">
          Counted from the first {listed.toLocaleString()} left out.
        </p>
      )}
    </div>
  )
}
