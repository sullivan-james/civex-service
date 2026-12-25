import { type PathPart } from '../../api/fileImports'
import { type Schema } from '../../api/schemas'
import { displayLabel } from '../../utils/naming'
import { InfoTip, Input, Options, Select, Subheading } from '../ui'
import { Row, Rows } from './Row'
import { NEW_FIELD, labelOf } from './labels'
import { readPart, reading, readingFor, shown, toKey, type Plan } from './plan'
import { notGiven, readsItself } from './tree'

/** Where each file is a record: what the parts of its name are. */
export function NameRows({
  kind,
  parts,
  plan,
  schemas,
  onPlan,
}: {
  kind: string
  parts: PathPart[]
  plan: Plan
  schemas: Schema[]
  onPlan: (next: Plan) => void
}) {
  const schema = schemas.find((s) => s.name === kind)
  if (!schema || !parts.length) return null
  const own = readsItself(schema, plan.tree ?? {})
  const rules = plan.names?.[kind] ?? []
  const missing = notGiven(plan, schema)
  const put = (next: typeof rules) =>
    onPlan({ ...plan, names: { ...plan.names, [kind]: next } })
  return (
    <section className="space-y-2">
      <Subheading>
        In the names of {labelOf(kind, schemas)} files
        <InfoTip>
          Each file is a record of its own, so its name can say more about it.
        </InfoTip>
      </Subheading>
      <Rows>
        {parts.map((part) => {
          const rule = rules.find((r) => r.where === part.name)
          const is = schema.fields.find((f) => f.name === rule?.field)
          const examples = reading(part, is)?.examples ?? []
          return (
            <Row
              key={part.name}
              name={part.name}
              about={
                examples.slice(0, 3).map(shown).join(', ') +
                (examples.length > 3 ? '…' : '')
              }
              says={null}
            >
              <div className="flex gap-2">
                <Select
                  size="sm"
                  className="w-full min-w-0"
                  aria-label={`What ${part.name} is`}
                  value={rule ? (rule.create ? NEW_FIELD : rule.field) : ''}
                  onValue={(v) =>
                    put(
                      readPart(
                        rules,
                        part,
                        !v
                          ? null
                          : v === NEW_FIELD
                            ? { field: toKey(part.name) }
                            : {
                                field: v,
                                is: schema.fields.find((f) => f.name === v),
                              },
                      ),
                    )
                  }
                >
                  <option value="">Ignore</option>
                  <Options
                    of={schema.fields.filter(
                      (f) => readingFor(part, f.type) && !own.includes(f),
                    )}
                    by={(f) => [f.name, displayLabel(f.name, f.label)]}
                  />
                  <option value={NEW_FIELD}>New field…</option>
                </Select>
                {rule?.create && (
                  <Input
                    size="sm"
                    className="w-full min-w-0"
                    aria-label="Name of the new field"
                    value={rule.field}
                    onValue={(v) =>
                      put(
                        rules.map((r) =>
                          r === rule ? { ...r, field: toKey(v) } : r,
                        ),
                      )
                    }
                  />
                )}
              </div>
            </Row>
          )
        })}
      </Rows>
      {missing.length > 0 && (
        <p className="text-sm text-attention">
          Nothing gives{' '}
          {missing.map((f) => displayLabel(f.name, f.label)).join(', ')} yet.
        </p>
      )}
    </section>
  )
}
