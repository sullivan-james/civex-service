import { CheckRow, Field, Input, Select } from '../../ui'
import { displayLabel } from '../../../utils/naming'
import type { Schema } from '../../../api/schemas'
import type { WorkflowDraft } from '../../../utils/workflowModel'
import { WhereFilter } from './WhereFilter'

/** The kind of record the workflow runs on. */
export function KindSelect({
  draft,
  schemas,
  error,
  onChange,
}: {
  draft: WorkflowDraft
  schemas: Schema[]
  error?: string
  onChange: (patch: Partial<WorkflowDraft>) => void
}) {
  const schema = schemas.find((s) => s.name === draft.schema)
  return (
    <Field
      label="Kind of record"
      info="The kind of record it works on: the one it starts from."
      error={error}
    >
      <Select
        value={draft.schema}
        onChange={(e) => onChange({ schema: e.target.value, watchFields: [] })}
      >
        <option value="">— choose a kind of record —</option>
        {draft.schema && !schema && (
          <option value={draft.schema}>{draft.schema}</option>
        )}
        {schemas.map((s) => (
          <option key={s.id} value={s.name}>
            {displayLabel(s.name, s.label)}
          </option>
        ))}
      </Select>
    </Field>
  )
}

/** Which records a schedule starts it on: under "On a schedule", while the
 * schedule is on and it works on a kind of record. */
export function RunsForSection({
  draft,
  schemas,
  onChange,
}: {
  draft: WorkflowDraft
  schemas: Schema[]
  onChange: (patch: Partial<WorkflowDraft>) => void
}) {
  const schema = schemas.find((s) => s.name === draft.schema)
  const kind = schema ? displayLabel(schema.name, schema.label) : 'record'
  const sched = draft.schedule
  const setSched = (patch: Partial<NonNullable<typeof sched>>) =>
    onChange({ schedule: { ...sched!, ...patch } })

  if (!sched || !schema) return null
  return (
    <div className="space-y-2">
      <CheckRow
        compact
        checked={sched.records}
        onChange={(records) => setSched({ records })}
        title={`Each time the schedule comes round, start it on ${kind}s`}
      >
        <Field label="At most">
          <Input
            size="sm"
            type="number"
            min={1}
            max={10000}
            value={sched.limit ?? ''}
            placeholder="1000"
            onChange={(e) =>
              setSched({
                limit: e.target.value === '' ? null : Number(e.target.value),
              })
            }
          />
        </Field>
      </CheckRow>
      {sched.records && (
        <div className="space-y-1">
          <p className="text-sm text-fg-muted">Only the {kind}s that match:</p>
          <WhereFilter
            key={schema.name}
            schema={schema}
            schemas={schemas}
            value={sched.where}
            onChange={(where) => setSched({ where })}
          />
        </div>
      )}
    </div>
  )
}
