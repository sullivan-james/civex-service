import type { StepExecution } from '../api/workflows'

/** What the server keeps of a program step's records (`outputs.resolved`):
 * about this many, so a longer batch shows its first. */
export const RESOLVED_SHOWN = 50

export interface ResolvedRecord {
  recordId: string
  /** `context:` entries: the value found on a record above, or null. */
  context: { name: string; value: string | null }[]
  /** `lookup:` entries: the file the step is given, by name. */
  lookups: { name: string; file: string }[]
  /** Why the record is left out of the step (`missing: skip`). */
  skipped: string | null
}

const text = (v: unknown): string | null =>
  v === null || v === undefined || v === ''
    ? null
    : typeof v === 'object'
      ? JSON.stringify(v)
      : String(v)

/** The records a program step would be given, with the `context:` values and
 * `lookup:` files each one carries. Empty for a step that has none (a plugin
 * step, or a program step with neither). */
export function resolvedRecords(step: StepExecution): ResolvedRecord[] {
  const raw = step.outputs?.resolved
  if (!raw || typeof raw !== 'object') return []
  const out: ResolvedRecord[] = []
  for (const [recordId, entry] of Object.entries(
    raw as Record<string, Record<string, unknown>>,
  )) {
    const context = Object.entries(
      (entry?.context as Record<string, unknown> | undefined) ?? {},
    ).map(([name, value]) => ({ name, value: text(value) }))
    const lookups = Object.entries(
      (entry?.lookup as Record<string, string> | undefined) ?? {},
    ).map(([name, path]) => ({
      name,
      file: String(path).split('/').pop() ?? String(path),
    }))
    const skipped = text(entry?.skipped)
    if (context.length || lookups.length || skipped)
      out.push({ recordId, context, lookups, skipped })
  }
  return out
}
