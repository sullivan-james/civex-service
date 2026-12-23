import type { StepExecution, TrialRecordChange } from '../api/workflows'
import type { PortKind } from './workflowModel'

/** A port as a run tells it: what it is and how much it holds. */
interface PortSummary {
  kind: PortKind
  value?: string
  count?: number
  columns?: string[]
}

export type Gave =
  | { kind: 'table'; name: string; columns: string[]; total: number }
  | { kind: 'files'; name: string; total: number }
  | { kind: 'value'; name: string; text: string }

/** What a step gave, one entry per port. */
export function gaveOf(exec: { outputs?: unknown } | undefined): Gave[] {
  const ports = (exec?.outputs as { ports?: Record<string, PortSummary> })
    ?.ports
  return Object.entries(ports ?? {}).map(([name, p]) =>
    p.kind === 'table'
      ? { kind: p.kind, name, columns: p.columns ?? [], total: p.count ?? 0 }
      : p.kind === 'files'
        ? { kind: p.kind, name, total: p.count ?? 0 }
        : { kind: p.kind, name, text: p.value ?? '' },
  )
}

const n = (count: number, word: string) =>
  `${count} ${word}${count === 1 ? '' : 's'}`

const cut = (t: string, max = 40) =>
  t.length > max ? `${t.slice(0, max)}…` : t

/** What a test would do to records, always as what it *would* do: "Would
 * change 56 fields on Selection 2, create 3 Calls". `label` names a kind. */
export function wouldDo(
  list: TrialRecordChange[],
  label: (schema: string) => string = (x) => x,
): string {
  const parts: string[] = []
  const made = new Map<string, number>()
  for (const c of list)
    if (c.action === 'created') {
      const k = c.schema_name ? label(c.schema_name) : 'record'
      made.set(k, (made.get(k) ?? 0) + 1)
    }
  const changed = list.filter((c) => c.action === 'updated')
  const fields = changed.reduce(
    (t, c) => t + c.fields.length + (c.more_fields ?? 0),
    0,
  )
  const on =
    changed.length === 1
      ? (changed[0].name ?? 'a record')
      : n(changed.length, 'record')
  if (changed.length)
    parts.push(
      fields ? `change ${n(fields, 'field')} on ${on}` : `change ${on}`,
    )
  for (const [k, c] of made) parts.push(`create ${n(c, k)}`)
  const gone = list.filter((c) => c.action === 'deleted').length
  if (gone) parts.push(`delete ${n(gone, 'record')}`)
  return parts.length ? `Would ${parts.join(', ')}` : 'Would change nothing'
}

/** A step that saves records says what it would do to them: "1 Selection
 * added, 3 changed" (`kind` is what it saves). Null when it saves nothing. */
export function savedLine(
  exec: StepExecution | undefined,
  kind: string,
): string | null {
  const o = exec?.outputs ?? {}
  const created = typeof o.created === 'number' ? o.created : null
  const updated = typeof o.updated === 'number' ? o.updated : null
  if (created === null && updated === null) return null
  const parts = []
  if (created) parts.push(`would add ${n(created, kind)}`)
  if (updated)
    parts.push(
      created ? `change ${updated}` : `would change ${n(updated, kind)}`,
    )
  return parts.length ? parts.join(', ') : `Would add or change no ${kind}`
}

/** What a saving step of a run did, in the past: "added 8 Selections,
 * changed 2". Null when it saves nothing. */
export function savedDoneLine(
  exec: StepExecution | undefined,
  kind: string,
): string | null {
  const o = exec?.outputs ?? {}
  const created = typeof o.created === 'number' ? o.created : null
  const updated = typeof o.updated === 'number' ? o.updated : null
  if (created === null && updated === null) return null
  const parts = []
  if (created) parts.push(`added ${n(created, kind)}`)
  if (updated)
    parts.push(created ? `changed ${updated}` : `changed ${n(updated, kind)}`)
  return parts.length ? parts.join(', ') : `Added or changed no ${kind}`
}

/** One result in a few words: "means · 4 rows × 11 cols", "plots · 3 files",
 * "count: 7". */
export function gaveLine(g: Gave): string {
  if (g.kind === 'table')
    return `${g.name} · ${n(g.total, 'row')} × ${n(g.columns.length, 'col')}`
  if (g.kind === 'files') return `${g.name} · ${n(g.total, 'file')}`
  return `${g.name}: ${cut(g.text)}`
}

/** The first line of why a step stopped. */
export const firstLine = (t: string | null | undefined) =>
  (t ?? '')
    .split('\n')
    .find((l) => l.trim())
    ?.trim() ?? ''
