import { useState } from 'react'
import { type Schema } from '../../api/schemas'
import { Button, Chip, InfoTip, Options, Select, Subheading } from '../ui'
import { fieldLabel, labelOf, type Looked } from './labels'
import { type Plan } from './plan'
import { Rows } from './Row'

/** Lists of names alike shown at once. */
const SHOWN = 8

/** Names that are one thing written in several ways: those that differ only in
 * capitals, spaces, - or _ are listed, any others can be said. Nothing is
 * joined until the person says so. */
export function SameNames({
  look,
  plan,
  schemas,
  onPlan,
}: {
  look: Looked
  plan: Plan
  schemas: Schema[]
  onPlan: (next: Plan) => void
}) {
  const fields = Object.entries(look.spelt).filter(
    ([id, s]) =>
      s.alike.length > 0 ||
      Object.keys(plan.same?.[id] ?? {}).length > 0 ||
      // Others are said only of what tells records apart.
      (look.naming[id.split('.')[0]] === id.split('.')[1] &&
        s.names.length + s.there.length > 1),
  )
  if (!fields.length) return null
  return (
    <section className="space-y-2">
      <Subheading>
        Names written in more than one way
        <InfoTip>
          Each different name makes a record of its own. Say here which are the
          same one. It is kept with the import, for the next folder too.
        </InfoTip>
      </Subheading>
      <Rows>
        {fields.map(([id, spelt]) => (
          <One
            key={id}
            label={`${labelOf(id.split('.')[0], schemas)}: ${fieldLabel(id, schemas)}`}
            spelt={spelt}
            said={plan.same?.[id] ?? {}}
            onSaid={(said) =>
              onPlan({ ...plan, same: { ...plan.same, [id]: said } })
            }
          />
        ))}
      </Rows>
    </section>
  )
}

function One({
  label,
  spelt,
  said,
  onSaid,
}: {
  label: string
  spelt: Looked['spelt'][string]
  said: Record<string, string>
  onSaid: (said: Record<string, string>) => void
}) {
  const [name, setName] = useState('')
  /** `names` are `is`, and so is what was said to be one of them. */
  const join = (groups: string[][]) => {
    const next = { ...said }
    for (const [is, ...names] of groups)
      for (const n of names) {
        for (const k of Object.keys(next)) if (next[k] === n) next[k] = is
        next[n] = is
        delete next[is]
      }
    onSaid(next)
  }
  const free = spelt.names.filter((n) => !said[n])
  const others = [...new Set([...spelt.there, ...free])].filter(
    (n) => n !== name,
  )
  const joined = Object.entries(said)
  return (
    <div className="space-y-2 px-3 py-2 text-sm">
      <div className="font-medium">{label}</div>
      {spelt.alike.slice(0, SHOWN).map((names) => (
        <div
          key={names[0]}
          className="flex flex-wrap items-center justify-between gap-2"
        >
          <span className="min-w-0 break-words text-attention">
            {names.join(', ')}
          </span>
          <Button size="sm" onClick={() => join([names])}>
            All are {names[0]}
          </Button>
        </div>
      ))}
      {spelt.alike.length > 1 && (
        <Button size="sm" onClick={() => join(spelt.alike)}>
          Join all {spelt.alike.length.toLocaleString()} lists
        </Button>
      )}
      {joined.length > 0 && (
        <div className="flex flex-wrap gap-1">
          {joined.map(([from, to]) => (
            <Chip
              key={from}
              onRemove={() => {
                const next = { ...said }
                delete next[from]
                onSaid(next)
              }}
              removeLabel={`${from} is a name of its own`}
            >
              {from} is {to}
            </Chip>
          ))}
        </div>
      )}
      {free.length > 0 && others.length > 0 && (
        <div className="flex flex-wrap items-center gap-2">
          <Select
            size="sm"
            className="max-w-48"
            aria-label={`A name of ${label}`}
            value={name}
            onValue={setName}
          >
            <option value="">Another two…</option>
            <Options of={free} />
          </Select>
          {name && (
            <>
              is
              <Select
                size="sm"
                className="max-w-48"
                aria-label={`The name ${name} is`}
                value=""
                onValue={(is) => {
                  join([[is, name]])
                  setName('')
                }}
              >
                <option value="">Choose…</option>
                <Options of={others} />
              </Select>
            </>
          )}
        </div>
      )}
    </div>
  )
}
