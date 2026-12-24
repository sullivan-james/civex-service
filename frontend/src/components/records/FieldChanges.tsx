import type { Field as SchemaField } from '../../api/schemas'
import { displayLabel } from '../../utils/naming'
import { Button, Field, IconButton, SegmentedControl, Select } from '../ui'
import { Plus, X } from '../ui/icons'
import { DynamicField } from './DynamicField'
import { firstRows, type ChangeRow } from './fieldChangeRows'

/** The fields to set (or, `clearable`, to clear) on many records at once,
 * each entered with its own input. */
export function FieldChanges({
  fields,
  rows,
  onRows,
  clearable = false,
}: {
  fields: SchemaField[]
  rows: ChangeRow[]
  onRows: (next: ChangeRow[]) => void
  clearable?: boolean
}) {
  const byName = new Map(fields.map((f) => [f.name, f]))
  const unused = fields.filter((f) => !rows.some((r) => r.field === f.name))
  const update = (i: number, next: Partial<ChangeRow>) =>
    onRows(rows.map((r, j) => (j === i ? { ...r, ...next } : r)))
  return (
    <>
      {rows.map((row, i) => {
        const field = byName.get(row.field)!
        const label = displayLabel(field.name, field.label)
        return (
          <div
            key={row.field}
            className="space-y-2 rounded-md border border-border p-3"
            data-testid="bulk-edit-row"
          >
            <div className="flex flex-wrap items-center gap-2">
              <Select
                aria-label="Field"
                value={row.field}
                onChange={(e) =>
                  update(i, { field: e.target.value, draft: '' })
                }
                className="min-w-0 flex-1"
              >
                {[field, ...unused].map((f) => (
                  <option key={f.name} value={f.name}>
                    {displayLabel(f.name, f.label)}
                  </option>
                ))}
              </Select>
              {clearable && (
                <SegmentedControl<ChangeRow['mode']>
                  label={`Set or clear ${label}`}
                  size="sm"
                  value={row.mode}
                  onChange={(mode) => update(i, { mode })}
                  options={[
                    { value: 'set', label: 'Set to' },
                    { value: 'clear', label: 'Clear' },
                  ]}
                />
              )}
              {rows.length > 1 && (
                <IconButton
                  icon={X}
                  aria-label={`Don't change ${label}`}
                  onClick={() => onRows(rows.filter((_, j) => j !== i))}
                />
              )}
            </div>
            {row.mode === 'set' ? (
              <Field label={label} hideLabel>
                <DynamicField
                  field={{ ...field, required: false }}
                  value={row.draft}
                  onChange={(draft) => update(i, { draft })}
                />
              </Field>
            ) : (
              <p className="text-sm text-fg-muted">
                {label} will be emptied on every chosen record.
              </p>
            )}
          </div>
        )
      })}
      {unused.length > 0 && rows.length > 0 && (
        <Button
          size="sm"
          onClick={() => onRows([...rows, ...firstRows(unused.slice(0, 1))])}
        >
          <Plus className="h-4 w-4" aria-hidden /> Another field
        </Button>
      )}
    </>
  )
}
