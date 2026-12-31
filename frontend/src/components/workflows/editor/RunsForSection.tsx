import { CheckRow, Options, SelectField, TextField } from '../../ui'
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
    <SelectField
      label="Kind of record"
      info="The kind of record it works on: the one it starts from."
      error={error}
      value={draft.schema}
      onValue={(v) => onChange({ schema: v, watchFields: [] })}
    >
      <option value="">Any kind</option>
      {draft.schema && !schema && (
        <option value={draft.schema}>{draft.schema}</option>
      )}
      <Options
        of={schemas}
        by={(s) => [s.name, displayLabel(s.name, s.label)]}
      />
    </SelectField>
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
        <TextField
          label="At most"
          size="sm"
          type="number"
          min={1}
          max={10000}
          value={sched.limit ?? ''}
          placeholder="1000"
          onValue={(v) =>
            setSched({
              limit: v === '' ? null : Number(v),
            })
          }
        />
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
