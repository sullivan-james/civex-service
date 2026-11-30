import type { Schema } from '../../../api/schemas'
import { Select } from '../../ui'
import { displayLabel } from '../../../utils/naming'
import { fieldsWithInherited } from '../../../utils/schemaFields'

/** "Each row becomes a *Selection*. Update it when *number* matches." The kind
 * saved and the field a row and a record are matched by, as one sentence. */
export function SaveSentence({
  config,
  schemas,
  onChange,
}: {
  config: Record<string, unknown>
  schemas: Schema[]
  onChange: (values: Record<string, unknown>) => void
}) {
  const kind = String(config.schema ?? '')
  const schema = schemas.find((s) => s.name === kind)
  const label = schema ? displayLabel(schema.name, schema.label) : 'record'
  const key = Array.isArray(config.match_on)
    ? String(config.match_on[0] ?? '')
    : ''
  const fields = schema ? fieldsWithInherited(schema, schemas, false) : []
  return (
    <div className="space-y-2 text-sm">
      <p className="flex flex-wrap items-center gap-2">
        Each row becomes a
        <Select
          size="sm"
          aria-label="Kind of record"
          value={kind}
          onChange={(e) => onChange({ schema: e.target.value, match_on: [] })}
        >
          <option value="">— choose —</option>
          {schemas.map((s) => (
            <option key={s.id} value={s.name}>
              {displayLabel(s.name, s.label)}
            </option>
          ))}
        </Select>
      </p>
      {schema && (
        <p className="flex flex-wrap items-center gap-2">
          Update a {label} when
          <Select
            size="sm"
            aria-label="Matched by"
            value={key}
            onChange={(e) =>
              onChange({ match_on: e.target.value ? [e.target.value] : [] })
            }
          >
            <option value="">its key</option>
            {fields.map((f) => (
              <option key={f.name} value={f.name}>
                {f.label}
              </option>
            ))}
          </Select>
          matches; otherwise add one.
        </p>
      )}
    </div>
  )
}
