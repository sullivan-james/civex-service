import type { RunNote } from '../../api/workflows'
import { Badge } from '../ui'
import { RecordLink } from '../records/RecordLink'

/** What a run's steps flagged with `civex warn` and `civex fail`, the notes
 * about the same record together (those about no record first, as "This run"). */
export function groupNotes(notes: RunNote[]): [string | null, RunNote[]][] {
  const groups = new Map<string | null, RunNote[]>()
  for (const n of notes) {
    const key = n.record ?? null
    groups.set(key, [...(groups.get(key) ?? []), n])
  }
  return [...groups.entries()].sort(
    ([a], [b]) => Number(a !== null) - Number(b !== null),
  )
}

export default function RunWarnings({ notes }: { notes: RunNote[] }) {
  if (notes.length === 0) return null
  return (
    <section
      aria-label="Warnings"
      className="border border-border rounded-md divide-y divide-border-muted"
    >
      {groupNotes(notes).map(([record, group]) => (
        <div key={record ?? 'run'} className="px-4 py-3 space-y-1.5">
          <div className="text-xs font-medium text-fg-muted">
            {record ? <RecordLink id={record} fallback={null} /> : 'This run'}
          </div>
          <ul className="space-y-1">
            {group.map((n, i) => (
              <li key={i} className="flex items-start gap-2 text-sm">
                <Badge
                  variant={n.level === 'fail' ? 'danger' : 'attention'}
                  className="shrink-0"
                >
                  {n.level === 'fail' ? 'failed' : 'warning'}
                </Badge>
                <span className="min-w-0 whitespace-pre-line [overflow-wrap:anywhere]">
                  {n.message}{' '}
                  <span className="text-xs text-fg-subtle">({n.step})</span>
                </span>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </section>
  )
}
