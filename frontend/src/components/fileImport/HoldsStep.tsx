import { type Schema } from '../../api/schemas'
import { labelOf } from './labels'
import { useFolderLook } from '../../hooks/useFileImports'
import { useDebouncedValue } from '../../hooks/useDebouncedValue'
import { CollectionTimeZone } from '../records/CollectionTimeZone'
import { RecordSearchPicker } from '../records/RecordSearchPicker'
import { Button, Field, FormError, Options, SelectField } from '../ui'
import { GroupRows } from './FolderRows'
import { NameRows } from './NameRows'
import { Gets } from './Gets'
import { type Plan, ALL, giveRecord } from './plan'
import { whyNot, withMade } from './tree'

/** Step 2: what each folder is, asked by what the folders are in, and what that
 * makes. One menu a name; the server says what it comes to. */
export function HoldsStep({
  scan,
  plan,
  onPlan,
  collections,
  schemas,
  error,
  onBack,
  onNext,
}: {
  scan: string
  plan: Plan
  onPlan: (next: Plan) => void
  collections: string[]
  schemas: Schema[]
  error: string | null
  onBack: () => void
  onNext: () => void
}) {
  const asked = useFolderLook(scan, useDebouncedValue(plan, 150))
  const look = asked.data
  const tree = plan.tree ?? {}
  const all = withMade(schemas, tree)
  const problem = whyNot(plan, look)
  return (
    <CollectionTimeZone timeZone={null} collection={plan.collection || null}>
      <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_18rem]">
        <div className="min-w-0 space-y-6">
          {(collections.length > 1 || !plan.collection) && (
            <div className="max-w-xs">
              <SelectField
                label="Collection"
                value={plan.collection}
                onValue={(collection) => onPlan({ ...plan, collection })}
              >
                <option value="">Choose…</option>
                <Options of={collections} />
              </SelectField>
            </div>
          )}
          {look?.found.groups.map((g) => (
            <GroupRows
              key={g.key}
              group={g}
              look={look}
              plan={plan}
              schemas={all}
              onPlan={onPlan}
            />
          ))}
          {look && !look.whole && (
            <p className="text-sm text-attention">
              There are too many folders to list them all.
            </p>
          )}
          {Object.entries(look?.names ?? {}).map(([kind, parts]) => (
            <NameRows
              key={kind}
              kind={kind}
              parts={parts}
              plan={plan}
              schemas={all}
              onPlan={onPlan}
            />
          ))}
          {plan.collection &&
            // The lowest one says those above it too.
            look?.unplaced.map((kind) => (
              <div key={kind} className="max-w-md">
                <Field label={`${labelOf(kind, all)} they are all in`}>
                  <RecordSearchPicker
                    schemaName={kind}
                    collection={plan.collection}
                    placeholder="Search…"
                    value={plan.given?.[kind]?.[ALL]?.id}
                    onChange={(id) =>
                      onPlan({
                        ...plan,
                        given: giveRecord(plan.given ?? {}, kind, ALL, id),
                      })
                    }
                  />
                </Field>
              </div>
            ))}
        </div>
        <div className="space-y-4 lg:sticky lg:top-4">
          <Gets look={look} plan={plan} schemas={all} />
          <FormError
            message={error ?? (asked.error ? asked.error.message : null)}
          />
          <div className="flex flex-wrap items-center gap-2">
            <Button onClick={onBack}>Back</Button>
            <Button variant="primary" disabled={!!problem} onClick={onNext}>
              Next: check
            </Button>
          </div>
          {problem && <p className="text-sm text-fg-muted">{problem}</p>}
        </div>
      </div>
    </CollectionTimeZone>
  )
}
