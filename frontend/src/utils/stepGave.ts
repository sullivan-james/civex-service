import type { StepExecution, TrialRecordChange } from '../api/workflows'

/** Outputs every step has that are not something it gives to the next. */
const MACHINERY = new Set([
  'undeclared',
  'notes',
  'log',
  'setup_log',
  'warnings',
  'resolved',
  'environment',
  'exit_code',
  'items',
  'items_failed',
  'ok',
  'error',
  'files_staged',
])

export type Gave =
  | {
      kind: 'table'
      name: string
      columns: string[]
      rows: unknown[][]
      total: number | null
    }
  | { kind: 'files'; name: string; files: string[] }
  | { kind: 'value'; name: string; text: string }

const isTable = (
  v: unknown,
): v is {
  encoding: string
  columns?: string[]
  data?: Record<string, unknown[]>
} =>
  typeof v === 'object' &&
  v !== null &&
  !Array.isArray(v) &&
  ['inline', 'ndjson_path'].includes(
    (v as { encoding?: string }).encoding ?? '',
  )

const isFiles = (v: unknown): v is { name: string }[] =>
  Array.isArray(v) &&
  v.length > 0 &&
  v.every(
    (x) =>
      typeof x === 'object' &&
      x !== null &&
      typeof (x as { name?: unknown }).name === 'string',
  )

/** How many rows of a table are kept for the preview. */
export const PREVIEW_ROWS = 50

/** What a step gave on the sample, one entry per named result. */
export function gaveOf(exec: StepExecution | undefined): Gave[] {
  const out: Gave[] = []
  for (const [name, v] of Object.entries(exec?.outputs ?? {})) {
    if (MACHINERY.has(name) || name.startsWith('records_')) continue
    if (isTable(v)) {
      const columns = v.columns ?? Object.keys(v.data ?? {})
      const data = v.data ?? {}
      const total = v.data
        ? Math.max(0, ...columns.map((c) => data[c]?.length ?? 0))
        : null
      const rows = Array.from(
        { length: Math.min(total ?? 0, PREVIEW_ROWS) },
        (_, r) => columns.map((c) => data[c]?.[r]),
      )
      out.push({ kind: 'table', name, columns, rows, total })
    } else if (isFiles(v)) {
      out.push({ kind: 'files', name, files: v.map((f) => f.name) })
    } else if (['string', 'number', 'boolean'].includes(typeof v)) {
      out.push({ kind: 'value', name, text: String(v) })
    }
  }
  return out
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

/** What a test's save stage leaves out, after `wouldDo`: " · 56 changes not
 * allowed" (empty when nothing is). */
export function notAllowedTail(stage: { not_allowed: number } | null) {
  const k = stage?.not_allowed ?? 0
  return k > 0 ? ` · ${n(k, 'change')} not allowed` : ''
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

/** One result in a few words: "table · 4 rows × 11 columns", "3 files",
 * "Annotation: Y". */
export function gaveLine(g: Gave): string {
  if (g.kind === 'table')
    return g.total === null
      ? `${g.name} · a table`
      : `${g.name} · ${n(g.total, 'row')} × ${n(g.columns.length, 'col')}`
  if (g.kind === 'files')
    return g.files.length === 1 ? cut(g.files[0]) : n(g.files.length, 'file')
  return `${g.name}: ${cut(g.text)}`
}

/** The first line of why a step stopped. */
export const firstLine = (t: string | null | undefined) =>
  (t ?? '')
    .split('\n')
    .find((l) => l.trim())
    ?.trim() ?? ''
