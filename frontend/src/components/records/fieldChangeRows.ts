import type { Field } from '../../api/schemas'
import { toSaved } from './RecordFieldGrid'

/** One field of a change made to many records at once. */
export interface ChangeRow {
  field: string
  mode: 'set' | 'clear'
  draft: unknown
}

export const firstRows = (fields: Field[]): ChangeRow[] =>
  fields.map((f) => ({ field: f.name, mode: 'set', draft: '' }))

/** The changes the rows say, as the API takes them; null while a value is
 * still unusable (half-typed number, say) or a set has no value. */
export function changesOf(
  rows: ChangeRow[],
  byName: Map<string, Field>,
): Record<string, unknown> | null {
  const changes: Record<string, unknown> = {}
  for (const row of rows) {
    const field = byName.get(row.field)
    if (!field) return null
    if (row.mode === 'clear') {
      changes[row.field] = null
      continue
    }
    const value = toSaved(field, row.draft)
    if (value === null || value === undefined) return null
    changes[row.field] = value
  }
  return Object.keys(changes).length ? changes : null
}
