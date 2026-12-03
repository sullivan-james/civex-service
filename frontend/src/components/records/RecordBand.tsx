import type { Field } from '../../api/schemas'
import { Button } from '../ui'
import { displayLabel } from '../../utils/naming'
import { FieldValue } from './FieldValue'

const isFile = (f: Field) => f.type === 'file' || f.type === 'file_list'
const filled = (v: unknown) =>
  v !== null &&
  v !== undefined &&
  v !== '' &&
  !(Array.isArray(v) && v.length === 0)

/** The record at a glance: up to eight of its fields that have a value (the
 * first in the schema's order, not long text or files) beside its files, which
 * are fields too. "All fields" opens the full, editable list under it. */
export function RecordBand({
  fields,
  data,
  referenceLabels,
  referenceCollections,
  open,
  onToggle,
}: {
  fields: Field[]
  data: Record<string, unknown>
  referenceLabels?: Record<string, string | null> | null
  referenceCollections?: Record<string, string> | null
  open: boolean
  onToggle: () => void
}) {
  // Those with a value first, in the schema's order; empty ones fill what is
  // left, so the summary is the same size for every record.
  const plain = fields.filter((f) => !isFile(f) && f.type !== 'longtext')
  const key = [
    ...plain.filter((f) => filled(data[f.name])),
    ...plain.filter((f) => !filled(data[f.name])),
  ].slice(0, 8)
  const files = fields.filter((f) => isFile(f) && filled(data[f.name]))
  const cell = (f: Field) => (
    <div key={f.name} className="min-w-0">
      <div className="text-xs text-fg-muted">
        {displayLabel(f.name, f.label)}
      </div>
      <div className="break-words text-sm font-medium text-fg">
        <FieldValue
          value={data[f.name]}
          field={f}
          referenceLabels={referenceLabels}
          referenceCollections={referenceCollections}
        />
      </div>
    </div>
  )
  return (
    <section
      aria-label="Fields"
      className="overflow-hidden rounded-lg border border-border bg-canvas"
    >
      <header className="flex items-center border-b border-border px-4 py-2.5">
        <h2 className="flex-1 text-sm font-semibold text-fg">Fields</h2>
        <Button
          size="sm"
          variant="link"
          aria-expanded={open}
          onClick={onToggle}
        >
          {open ? 'Hide all fields' : `All ${fields.length} fields`}
        </Button>
      </header>
      <div className="flex flex-wrap items-start gap-x-8 gap-y-4 p-4">
        <div className="grid min-w-0 flex-[7_1_28rem] grid-cols-2 gap-x-6 gap-y-3 md:grid-cols-4">
          {key.map(cell)}
        </div>
        {files.length > 0 && (
          <div className="flex min-w-0 flex-[3_1_16rem] flex-col gap-3 border-l border-border pl-8 max-md:border-l-0 max-md:pl-0">
            {files.map(cell)}
          </div>
        )}
      </div>
    </section>
  )
}
