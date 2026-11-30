import { Checkbox, CheckRow, Field, Input, Select } from '../../ui'
import { displayLabel } from '../../../utils/naming'
import type { Schema } from '../../../api/schemas'
import type { WorkflowDraft } from '../../../utils/workflowModel'
import type { Problems } from '../../../utils/workflowChecks'
import { fieldsWithInherited } from '../../../utils/schemaFields'
import { WhereFilter } from './WhereFilter'

const isFile = (type: string) => type === 'file' || type === 'file_list'

/** 2 · On what: the kind of record, which of them a schedule starts it on,
 * and the child records it is given along with each. */
export function OnWhatSection({
  draft,
  schemas,
  problems,
  onChange,
}: {
  draft: WorkflowDraft
  schemas: Schema[]
  problems: Problems
  onChange: (patch: Partial<WorkflowDraft>) => void
}) {
  const schema = schemas.find((s) => s.name === draft.schema)
  const kind = schema ? displayLabel(schema.name, schema.label) : 'record'
  const below = schema ? schemas.filter((s) => s.parent_id === schema.id) : []
  const sched = draft.schedule
  const setSched = (patch: Partial<NonNullable<typeof sched>>) =>
    onChange({ schedule: { ...sched!, ...patch } })

  return (
    <div className="space-y-3">
      <Field
        label="Kind of record"
        info="The kind of record it works on: the one it starts from."
        error={problems.schema}
      >
        <Select
          value={draft.schema}
          onChange={(e) =>
            onChange({ schema: e.target.value, watchFields: [] })
          }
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

      {sched && schema && (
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
                    limit:
                      e.target.value === '' ? null : Number(e.target.value),
                  })
                }
              />
            </Field>
          </CheckRow>
          {sched.records && (
            <div className="space-y-1">
              <p className="text-sm text-fg-muted">
                Only the {kind}s that match:
              </p>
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
      )}

      {schema && below.length > 0 && (
        <div className="space-y-2">
          <p className="text-sm text-fg-muted">
            Also give each step the records under each {kind}:
          </p>
          {below.map((child) => {
            const on = draft.children.find((c) => c.schema === child.name)
            const label = displayLabel(child.name, child.label)
            const files = fieldsWithInherited(child, schemas, false)
              .filter((f) => isFile(f.dtype))
              .map((f) => ({ value: f.name, label: f.label }))
            return (
              <CheckRow
                key={child.id}
                compact
                checked={!!on}
                title={label}
                onChange={(checked) =>
                  onChange({
                    children: checked
                      ? [...draft.children, { schema: child.name, files: [] }]
                      : draft.children.filter((c) => c.schema !== child.name),
                  })
                }
              >
                <div className="flex flex-wrap gap-3">
                  {files.map((f) => (
                    <label
                      key={f.value}
                      className="flex items-center gap-2 text-sm"
                    >
                      <Checkbox
                        checked={on?.files.includes(f.value) ?? false}
                        onChange={(e) =>
                          onChange({
                            children: draft.children.map((c) =>
                              c.schema === child.name
                                ? {
                                    ...c,
                                    files: e.target.checked
                                      ? [...c.files, f.value]
                                      : c.files.filter((x) => x !== f.value),
                                  }
                                : c,
                            ),
                          })
                        }
                      />
                      Their {f.label}
                    </label>
                  ))}
                </div>
              </CheckRow>
            )
          })}
        </div>
      )}
      {draft.children
        .filter((c) => !below.some((b) => b.name === c.schema))
        .map((c) => (
          <p key={c.schema} className="text-sm text-fg-muted">
            It is also given the {c.schema} records it names in the YAML.
          </p>
        ))}
      {problems.children && (
        <p className="text-xs text-danger">{problems.children}</p>
      )}
    </div>
  )
}
