import { useMemo, useState } from 'react'
import type { Field as SchemaField } from '../../api/schemas'
import { useCollection, useCollections } from '../../hooks/useCollections'
import { UploadCollectionContext } from '../../hooks/uploadCollection'
import { useSchemas } from '../../hooks/useSchemas'
import { CollectionTimeZone } from '../records/CollectionTimeZone'
import { RecordFieldGrid } from '../records/RecordFieldGrid'
import { displayLabel } from '../../utils/naming'
import { Button } from '../ui'

export const MADE_UP_PARENT = '__parent__'

/** A record made up to test on, as the form holds it: kept for as long as the
 * page is open, never saved. `values` may hold files chosen but not sent. */
export interface MadeUpDraft {
  id: string
  collection: string
  values: Record<string, unknown>
}

/** civex's own record form for the workflow's kind, inside the Test pane:
 * every field, files and references included. Nothing is added; "Test on
 * it" makes it the record every test uses. */
export function MadeUpForm({
  schema: schemaName,
  draft,
  noFiles,
  onDone,
  onCancel,
}: {
  schema: string
  /** The one made up before, to change. */
  draft: MadeUpDraft | null
  /** Files can't go with a test here. */
  noFiles: boolean
  onDone: (draft: MadeUpDraft) => void
  onCancel: () => void
}) {
  const { data: schemas } = useSchemas()
  const { data: collections } = useCollections()
  const live = (collections ?? []).filter((c) => !c.deleted_at)
  const [chosen, setChosen] = useState(draft?.collection ?? '')
  const collectionName =
    chosen ||
    [...live].sort((a, b) => b.record_count - a.record_count)[0]?.name ||
    ''
  const { data: collection } = useCollection(collectionName)
  const [values, setValues] = useState<Record<string, unknown>>(
    draft?.values ?? {},
  )
  const schema = schemas?.find((s) => s.name === schemaName)
  const parentSchema = schema?.parent_id
    ? schemas?.find((s) => s.id === schema.parent_id)
    : undefined
  const parentField = useMemo<SchemaField | null>(
    () =>
      parentSchema
        ? {
            id: MADE_UP_PARENT,
            name: MADE_UP_PARENT,
            label: `Parent ${displayLabel(parentSchema.name, parentSchema.label)}`,
            type: 'reference',
            required: true,
            restrictions: { schema: parentSchema.name },
            default: null,
            position: -1,
          }
        : null,
    [parentSchema],
  )
  if (!schema || !collections) return null
  if (!live.length)
    return (
      <p className="text-sm text-fg-muted">
        There is no collection to make one up in.
      </p>
    )
  const label = displayLabel(schema.name, schema.label)
  const fields = parentField ? [parentField, ...schema.fields] : schema.fields
  return (
    <div className="space-y-2 rounded border border-border bg-canvas p-2">
      <p className="text-sm font-semibold">A made-up {label} · not saved</p>
      {live.length > 1 && (
        <label className="flex items-center gap-2 text-sm">
          <span className="text-fg-muted">In</span>
          <select
            className="rounded border border-border bg-canvas px-1 py-0.5 text-sm"
            value={collectionName}
            onChange={(e) => setChosen(e.target.value)}
          >
            {live.map((c) => (
              <option key={c.id} value={c.name}>
                {c.name}
              </option>
            ))}
          </select>
        </label>
      )}
      {collection && (
        <CollectionTimeZone
          timeZone={collection.timezone}
          collection={collection.name}
        >
          <UploadCollectionContext.Provider value={collection.id}>
            <RecordFieldGrid
              fields={fields}
              data={values}
              holdFiles
              onSave={(name, value) =>
                setValues((prev) => {
                  const next = { ...prev }
                  if (value === undefined) delete next[name]
                  else next[name] = value
                  return next
                })
              }
              extra={(field) =>
                noFiles && field.type.startsWith('file') ? (
                  <p className="text-xs text-fg-muted">
                    Files can’t be sent with a test here yet.
                  </p>
                ) : null
              }
            />
          </UploadCollectionContext.Provider>
        </CollectionTimeZone>
      )}
      <div className="flex gap-2">
        <Button
          size="sm"
          variant="primary"
          disabled={!!parentField && !values[MADE_UP_PARENT]}
          onClick={() =>
            onDone({
              id: draft?.id ?? crypto.randomUUID(),
              collection: collectionName,
              values,
            })
          }
        >
          Test on it
        </Button>
        <Button size="sm" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </div>
  )
}
