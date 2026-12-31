import { useState } from 'react'
import { type Look, type PathPart } from '../../api/fileImports'
import { type Schema } from '../../api/schemas'
import { displayLabel } from '../../utils/naming'
import { InfoTip, Input, Options, Select, Subheading } from '../ui'
import { Row, Rows } from './Row'
import { NEW_FIELD, labelOf } from './labels'
import { NamePatterns, Reads } from './NamePatterns'
import { readPart, reading, readingFor, shown, toKey, type Plan } from './plan'
import { notGiven, readsItself } from './tree'

/** The name of a field to be made. What is typed stays as typed until the box
 * is left: made a key at each letter, the space or _ just typed would go. */
function NewFieldName({
  field,
  onField,
}: {
  field: string
  onField: (field: string) => void
}) {
  const [typed, setTyped] = useState<string | null>(null)
  return (
    <Input
      size="sm"
      className="w-full min-w-0"
      aria-label="Name of the new field"
      value={typed ?? field}
      onValue={(v) => {
        setTyped(v)
        // Emptied, it keeps the name it had until there is another.
        if (toKey(v)) onField(toKey(v))
      }}
      onBlur={() => setTyped(null)}
    />
  )
}

/** Where each file is a record: what the parts of its name are. */
export function NameRows({
  kind,
  parts,
  read,
  plan,
  schemas,
  onPlan,
}: {
  kind: string
  parts: PathPart[]
  read: Look['read'][string] | undefined
  plan: Plan
  schemas: Schema[]
  onPlan: (next: Plan) => void
}) {
  const schema = schemas.find((s) => s.name === kind)
  if (!schema) return null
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
          Each file is a record, and its name says which. Civex lists what it
          finds in the names: numbers with the word before them, dates, and what
          changes from one name to the next. Where that isn&apos;t it, write
          your own pattern.
        </InfoTip>
      </Subheading>
      <Rows>
        {own.map((f) => (
          <Row
            key={f.name}
            name={displayLabel(f.name, f.label)}
            about="as its schema says"
            says={
              <span className="text-fg-muted">
                <Reads of={read?.[f.name]} />
              </span>
            }
          >
            {null}
          </Row>
        ))}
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
              says={
                rule &&
                read?.[rule.field] &&
                read[rule.field].reads < read[rule.field].of && (
                  <Reads of={{ ...read[rule.field], examples: [] }} />
                )
              }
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
                  <NewFieldName
                    field={rule.field}
                    onField={(field) =>
                      put(rules.map((r) => (r === rule ? { ...r, field } : r)))
                    }
                  />
                )}
              </div>
            </Row>
          )
        })}
        <NamePatterns schema={schema} rules={rules} read={read} onRules={put} />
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
