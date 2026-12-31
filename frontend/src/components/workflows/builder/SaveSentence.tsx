import type { Schema } from '../../../api/schemas'
import { Select } from '../../ui'
import { displayLabel } from '../../../utils/naming'
import { fieldsWithInherited } from '../../../utils/schemaFields'

/** The Save settings the sentence owns. */
export const SENTENCE_KEYS = ['schema', 'match_on', 'if_exists']

/** "Each row becomes a *Selection*. When one with the same *number* exists,
 * *update it*." */
export function SaveSentence({
  config,
  kind,
  unit,
  schemas,
  onChange,
}: {
  config: Record<string, unknown>
  /** The kind saved now: the one chosen, else what the workflow runs on. */
  kind: string
  /** What becomes a record. */
  unit: 'row' | 'file'
  schemas: Schema[]
  onChange: (values: Record<string, unknown>) => void
}) {
  const schema = schemas.find((s) => s.name === kind)
  const keys = Array.isArray(config.match_on) ? config.match_on.map(String) : []
  const fields = schema ? fieldsWithInherited(schema, schemas, false) : []
  return (
    <div className="space-y-2 text-sm">
      <p className="flex flex-wrap items-center gap-2">
        Each {unit} becomes a
        <Select
          size="sm"
          aria-label="Kind of record"
          value={kind}
          onChange={(e) => onChange({ schema: e.target.value, match_on: [] })}
        >
          {!schema && <option value={kind}>{kind || '— choose —'}</option>}
          {schemas.map((s) => (
            <option key={s.id} value={s.name}>
              {displayLabel(s.name, s.label)}
            </option>
          ))}
        </Select>
      </p>
      {schema && (
        <p className="flex flex-wrap items-center gap-2">
          When one with the same
          <Select
            size="sm"
            aria-label="Matched by"
            value={keys.length > 1 ? keys.join() : (keys[0] ?? '')}
            onChange={(e) =>
              onChange({ match_on: e.target.value ? [e.target.value] : [] })
            }
          >
            <option value="">key</option>
            {keys.length > 1 && (
              <option value={keys.join()}>{keys.join(' and ')}</option>
            )}
            {fields.map((f) => (
              <option key={f.name} value={f.name}>
                {f.label}
              </option>
            ))}
          </Select>
          exists,
          <Select
            size="sm"
            aria-label="When it exists"
            value={String(config.if_exists ?? 'update')}
            onChange={(e) => onChange({ if_exists: e.target.value })}
          >
            <option value="update">update it</option>
            <option value="skip">leave it as it is</option>
            <option value="add_new">add another</option>
          </Select>
        </p>
      )}
    </div>
  )
}
