import { type Schema } from '../../api/schemas'
import { useCollections, useUpdateCollection } from '../../hooks/useCollections'
import { errorMessage } from '../../lib/errors'
import { Field, FormError, TimeZoneSelect } from '../ui'
import { type Plan } from './plan'

/** Times read from names say no zone. Where the collection has none either,
 * they would be taken as UTC: so it is asked. */
export function TimesZone({
  plan,
  schemas,
}: {
  plan: Plan
  schemas: Schema[]
}) {
  const { data: collections = [] } = useCollections()
  const update = useUpdateCollection()
  const collection = collections.find((c) => c.name === plan.collection)
  const read = [
    ...Object.values(plan.tree ?? {}).flatMap((rows) =>
      rows.flatMap((r) =>
        r.parts.flatMap((p) =>
          p?.goes === 'field' ? [[p.kind, p.field] as const] : [],
        ),
      ),
    ),
    ...Object.entries(plan.names ?? {}).flatMap(([kind, rules]) =>
      rules.map((r) => [kind, r.field] as const),
    ),
  ]
  const unsaid = read.some(([kind, name]) => {
    const f = schemas
      .find((s) => s.name === kind)
      ?.fields.find((x) => x.name === name)
    return f?.type === 'datetime' && !f.restrictions.timezone
  })
  if (!collection || collection.timezone || !unsaid) return null
  return (
    <div className="space-y-2">
      <Field
        label="Time zone of the times in names"
        info="It is set for the whole collection. Until it is, times are taken as UTC."
      >
        <TimeZoneSelect
          value=""
          unsetLabel="Not set: taken as UTC"
          onChange={(timezone) =>
            update.mutate({ name: collection.name, body: { timezone } })
          }
        />
      </Field>
      <FormError message={update.error ? errorMessage(update.error) : null} />
    </div>
  )
}
