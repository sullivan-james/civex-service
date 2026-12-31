import { PARENT, parentField } from '../components/records/parentField'
import { useCallback, useMemo, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router'
import { useCollection } from '../hooks/useCollections'
import {
  UploadCollectionContext,
  UploadsBusyContext,
} from '../hooks/uploadCollection'
import { useCreateRecord, useRecord } from '../hooks/useRecords'
import { useSchemas } from '../hooks/useSchemas'
import {
  Badge,
  Button,
  Card,
  DetailSkeleton,
  ErrorState,
  Page,
  Problem,
  useToast,
} from '../components/ui'
import { CollectionTimeZone } from '../components/records/CollectionTimeZone'
import { RecordPageFrame } from '../components/records/RecordPageFrame'
import { fieldSaveErrors } from '../components/records/saveErrors'
import { recordTrail } from '../utils/recordTrail'
import { RecordFieldGrid } from '../components/records/RecordFieldGrid'
import { displayLabel } from '../utils/naming'
import { FromFilenameFill } from '../components/records/FromFilenameFill'
import { errorMessage } from '../lib/errors'
import { useBack } from '../hooks/useBack'
import { useLeaveGuard } from '../hooks/useLeaveGuard'
import { AddFieldRow } from '../components/schemas/AddFieldRow'

/** A new record, laid out exactly like an existing one: the same field rows,
 * all blank, edited in place. Nothing is saved until "Add". Reached from a
 * list's "Add" button, with `?schema=` (what to add) and `?parent=` (the
 * record it goes under, when the list was scoped to one). */
export default function NewRecordPage() {
  const { id } = useParams<{ id: string }>()
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const schemaName = params.get('schema')
  const parentParam = params.get('parent')
  const [values, setValues] = useState<Record<string, unknown>>({})
  // Bumped after "Add and add another", so every field starts again blank.
  const [round, setRound] = useState(0)
  // Files go in as they are chosen; adding the record waits for them.
  const [uploads, setUploads] = useState(0)
  const countUploads = useCallback(
    (delta: 1 | -1) => setUploads((n) => n + delta),
    [],
  )
  const fill = useCallback(
    (name: string, value: unknown) =>
      setValues((prev) => {
        const next = { ...prev }
        if (value === undefined) delete next[name]
        else next[name] = value
        return next
      }),
    [],
  )
  const toast = useToast()

  const { data: collection, isLoading, error } = useCollection(id!)
  const { data: schemas, error: schemasError } = useSchemas()
  const { data: parentRecord, error: parentError } = useRecord(parentParam)
  const createRecord = useCreateRecord(collection?.name ?? '')

  const schema = schemas?.find((s) => s.name === schemaName)
  const parentSchema = schema?.parent_id
    ? schemas?.find((s) => s.id === schema.parent_id)
    : undefined

  // Unless the list this came from already fixed it.
  const parent = useMemo(
    () => (parentSchema && !parentParam ? parentField(parentSchema) : null),
    [parentSchema, parentParam],
  )

  // Where Cancel goes when there is no history to return to: the parent's
  // page for a child record, else the collection's list.
  const fallbackHref = parentParam
    ? `/records/${parentParam}${
        schemaName ? `?${new URLSearchParams({ schema: schemaName })}` : ''
      }`
    : `/collections/${id}${
        schemaName ? `?${new URLSearchParams({ schema: schemaName })}` : ''
      }`
  const goBack = useBack(fallbackHref)
  // Nothing is saved until Add, so a link followed by mistake asks first.
  const leaveQuestion = useLeaveGuard(Object.keys(values).length > 0)
  const parentPath = parentRecord
    ? [...(parentRecord.ancestors ?? []), parentRecord]
    : []
  const breadcrumbs = recordTrail(collection, parentPath)

  if (isLoading || (!schemas && !schemasError))
    return (
      <Page
        breadcrumbs={breadcrumbs}
        loading={<DetailSkeleton metadataRows={4} sections={1} />}
      />
    )
  // Only when there is nothing to fill in: a later read that fails must not
  // take away a form being filled in.
  if (!collection || !schemas || !schema)
    return (
      <Page
        breadcrumbs={breadcrumbs}
        error={
          <ErrorState
            message={
              !collection
                ? error
                  ? errorMessage(error)
                  : 'Collection not found'
                : !schemas
                  ? errorMessage(schemasError)
                  : 'Unknown schema'
            }
          />
        }
      />
    )

  const label = displayLabel(schema.name, schema.label)
  const fields = parent ? [parent, ...schema.fields] : schema.fields
  // Anything the server didn't pin to a field goes on the first row, where
  // it is seen alongside the Add button.
  const errors = fieldSaveErrors(
    createRecord.error,
    schema.fields.map((f) => f.name),
    fields[0]?.name ?? PARENT,
  )

  function submit(another = false) {
    const chosen: Record<string, unknown> = {}
    for (const f of schema!.fields)
      if (values[f.name] !== undefined) chosen[f.name] = values[f.name]
    // Files went in as they were chosen: the record only points at them.
    createRecord.mutate(
      {
        schema_name: schema!.name,
        data: chosen,
        parent_record_id:
          parentParam ?? (values[PARENT] as string | undefined) ?? undefined,
      },
      {
        onSuccess: (created) => {
          if (another) {
            // Stay for the next one: blank form, but the parent chosen stays,
            // since a run of records usually goes under the same one.
            setValues(
              values[PARENT] !== undefined ? { [PARENT]: values[PARENT] } : {},
            )
            setRound((r) => r + 1)
            toast.success(
              `Added ${created.natural_name ?? label.toLowerCase()}.`,
              {
                action: {
                  label: 'View',
                  onClick: () => navigate(`/records/${created.id}`),
                },
              },
            )
            return
          }
          // The form is done with: Back from the new record skips it.
          navigate(`/records/${created.id}`, { replace: true })
        },
      },
    )
  }

  return (
    <CollectionTimeZone
      timeZone={collection.timezone}
      collection={collection.name}
    >
      <RecordPageFrame
        collection={collection.name}
        collectionId={id!}
        path={parentPath}
        current={`New ${label.toLowerCase()}`}
        title={
          <span className="inline-flex items-center gap-2">
            New {label.toLowerCase()}
            <Badge variant="accent">{schema.name}</Badge>
          </span>
        }
        info="Click a value to edit it. Nothing is saved until you add the record."
      >
        {leaveQuestion}
        {parentError && !parentRecord && (
          <Problem
            of={`The record this goes under could not be read: ${errorMessage(parentError)}`}
          />
        )}
        <UploadCollectionContext.Provider value={collection.id}>
          <UploadsBusyContext.Provider value={countUploads}>
            <Card key={round} title="Fields">
              <RecordFieldGrid
                fields={fields}
                data={values}
                onSave={fill}
                errors={errors}
                onDismissError={() => createRecord.reset()}
                footer={<AddFieldRow schema={schema} allSchemas={schemas} />}
                extra={(field) =>
                  field.name === PARENT ? null : (
                    // Filled from the attached file's name, if it has a rule.
                    <FromFilenameFill
                      field={field}
                      values={values}
                      onFill={(v) => fill(field.name, v)}
                    />
                  )
                }
              />
            </Card>
          </UploadsBusyContext.Provider>
        </UploadCollectionContext.Provider>
        <div className="flex flex-wrap gap-2">
          <Button
            variant="primary"
            onClick={() => submit()}
            disabled={
              uploads > 0 ||
              createRecord.isPending ||
              (!!parent && !values[PARENT])
            }
          >
            {uploads > 0
              ? 'Adding files…'
              : createRecord.isPending
                ? 'Adding…'
                : `Add ${label.toLowerCase()}`}
          </Button>
          <Button
            onClick={() => submit(true)}
            disabled={
              uploads > 0 ||
              createRecord.isPending ||
              (!!parent && !values[PARENT])
            }
          >
            Add and add another
          </Button>
          <Button onClick={goBack}>Cancel</Button>
        </div>
      </RecordPageFrame>
    </CollectionTimeZone>
  )
}
