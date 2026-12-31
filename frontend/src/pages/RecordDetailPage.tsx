import RecordSyncBadge from '../components/records/RecordSyncBadge'
import { useEffect, useState } from 'react'
import { SiblingArrows } from '../components/records/SiblingArrows'
import { Link, useParams, useNavigate } from 'react-router'
import {
  useRecord,
  useRecords,
  useRecordCounts,
  useRecordFileSaver,
  useUpdateRecord,
  editClash,
  useDeleteRecord,
} from '../hooks/useRecords'
import { recordsApi } from '../api/records'
import { useCollection } from '../hooks/useCollections'
import { UploadCollectionContext } from '../hooks/uploadCollection'
import { RecordStorageSummary } from '../components/records/RecordStorageSummary'
import { useSchemas } from '../hooks/useSchemas'
import { useWorkflows, useJobs } from '../hooks/useWorkflows'
import { RunWorkflowButton } from '../components/workflows/RunWorkflowButton'
import { FileAccessActions } from '../components/files/FileAccessActions'
import { schemaTreeHasFiles } from '../utils/hierarchy'
import { useAvailableExports } from '../hooks/useExportDefinitions'
import { describeDefinition } from '../utils/exportBuilder'
import {
  Button,
  DetailSkeleton,
  ErrorState,
  Page,
  ConfirmDialog,
  PinButton,
  Problem,
  TabNav,
  TabPanel,
  useTabParam,
} from '../components/ui'
import { ReferencedBy } from '../components/records/ReferencedBy'
import { displayLabel } from '../utils/naming'
import { RecordsExplorer } from '../components/explorer/RecordsExplorer'
import { RunsBar } from '../components/workflows/RunsBar'
import { CollectionTimeZone } from '../components/records/CollectionTimeZone'
import { RecordPageFrame } from '../components/records/RecordPageFrame'
import {
  fieldSaveErrors,
  type FieldSaveError,
} from '../components/records/saveErrors'
import { recordTrail } from '../utils/recordTrail'
import { recordTarget } from '../utils/navTargets'
import { recordRecent } from '../hooks/usePins'
import { formatRecent, countOf } from '../lib/utils'
import { errorMessage } from '../lib/errors'
import { ApiError } from '../api/client'
import { RecordMissing } from '../components/records/RecordMissing'
import type { Field as SchemaField } from '../api/schemas'
import JobsTable from '../components/jobs/JobsTable'
import RecordProvenance from '../components/jobs/RecordProvenance'
import { ActivityFeed } from '../components/audit/ActivityFeed'
import { underRecord } from '../utils/auditFilter'
import { DeletedFieldValues } from '../components/records/DeletedFieldValues'
import { RecordFieldGrid } from '../components/records/RecordFieldGrid'
import { usePermissions } from '../hooks/useMe'
import { MergeView } from '../components/sync/MergeView'
import { ReviewStepper } from '../components/sync/ReviewStepper'
import { RecordConflicts } from '../components/sync/RecordConflicts'
import { EditClash } from '../components/records/EditClash'
import { AuditValue } from '../components/audit/AuditValue'
import { OrphanBanner } from '../components/records/OrphanBanner'
import { layoutConflicts } from '../utils/syncConflicts'
import {
  useConflictsAbout,
  useMergeConflicts,
  useResolveConflict,
} from '../hooks/useRemote'
import { Slot } from '../components/host/Slot'
import { NotesPanel } from '../components/notes/NotesPanel'

/** How many fields a record with things inside it shows before "Show all". */
const FIELDS_FIRST = 5

const RECORD_TABS = [
  { id: 'fields' },
  { id: 'resolve' },
  { id: 'contains' },
  { id: 'notes' },
  { id: 'referenced' },
  { id: 'runs' },
  { id: 'history' },
] as const

/** A field's value that could not be saved, kept to be tried again. */
interface UnsavedField {
  value: unknown
  seen: unknown
  error: unknown
}

export default function RecordDetailPage() {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [showDeleted, setShowDeleted] = useState(false)
  const [allFieldsShown, setAllFieldsShown] = useState(false)
  const [tab, setTab, tabHref] = useTabParam(RECORD_TABS, 'fields')

  const { data: record, isLoading, error } = useRecord(id, 3000)
  const { data: collection, error: collectionError } = useCollection(
    record?.dataset_id ?? '',
  )
  const { can, why } = usePermissions()
  // The records beside this one (same kind, same parent), for previous and next.
  const parentId = record?.ancestors?.length
    ? record.ancestors[record.ancestors.length - 1].id
    : null
  const { data: siblingPage } = useRecords(
    parentId && record ? (collection?.name ?? '') : '',
    parentId && record
      ? {
          schema: record.schema_name,
          parent_record_id: parentId,
          limit: 500,
        }
      : undefined,
  )
  const { data: schemas } = useSchemas()
  const { data: presets } = useAvailableExports(
    record ? { schema: record.schema_name } : null,
  )
  const { data: workflows } = useWorkflows()
  const { data: recordJobs } = useJobs(undefined, id)
  // What could not be saved, by record then field: this page stays as the
  // address moves from one record to the next, and one record's value must
  // never be offered on another.
  const [unsaved, setUnsaved] = useState<
    Record<string, Record<string, UnsavedField>>
  >({})
  const unsavedHere = unsaved[id ?? ''] ?? {}
  // A save refused because someone else changed that field meanwhile.
  const [anyClash, setClash] = useState<{
    recordId: string
    name: string
    theirs: unknown
    yours: unknown
  } | null>(null)
  const clash = anyClash?.recordId === id ? anyClash : null
  // quiet: the field itself shows the outcome (new value, or the error under it)
  const updateRecord = useUpdateRecord({ quiet: true })
  // A file chosen in a field is stored and the record saved as one request.
  const saveFile = useRecordFileSaver(id ?? '')
  const deleteRecord = useDeleteRecord(collection?.name ?? '')
  // What the authority did not take of this record's changes (nothing, and not
  // even asked for, while there is nothing to review).
  const conflictsAbout = useConflictsAbout(id ?? '')
  const settleConflict = useResolveConflict()
  // The Resolve tab's rows: the open ones and those settled since it opened.
  const { data: mergeConflicts } = useMergeConflicts(
    id ?? '',
    tab === 'resolve',
  )

  // Everything below this record (children, grandchildren, …) -- the
  // explorer lists it; this total is what deleting the record would take too.
  const { data: descendantCounts, error: countsError } = useRecordCounts(
    collection?.name ?? '',
    { within: id },
  )
  // Not known yet, or not to be had: said when deleting, never taken as none.
  const uncounted = !descendantCounts
  const counting = uncounted && !countsError && !collectionError
  const descendantTotal = Object.values(descendantCounts ?? {}).reduce(
    (sum, n) => sum + n,
    0,
  )
  const hasActiveJobs = (recordJobs ?? []).some(
    (j) => j.status === 'pending' || j.status === 'running',
  )

  // Opened records feed the command palette's recent list.
  const recordKey = record?.id
  const recordLabel = record?.natural_name
  useEffect(() => {
    if (recordKey && record) recordRecent(recordTarget(record))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [recordKey, recordLabel])

  const breadcrumbs = recordTrail(undefined)

  if (isLoading)
    return (
      <Page
        breadcrumbs={breadcrumbs}
        loading={<DetailSkeleton metadataRows={4} sections={2} />}
      />
    )
  // Asked again every few seconds: one failed answer leaves the page, and what
  // is being typed on it, as they are.
  const gone =
    error instanceof ApiError && (error.status === 404 || error.status === 403)
  if (!record || gone)
    return (
      <Page
        breadcrumbs={breadcrumbs}
        error={
          error && !(error instanceof ApiError && error.status === 404) ? (
            <ErrorState message={errorMessage(error)} />
          ) : (
            <RecordMissing id={id ?? ''} />
          )
        }
      />
    )

  const schema = schemas?.find((s) => s.name === record.schema_name)
  const hasChildSchemas = (schemas ?? []).some(
    (s) => s.parent_id === schema?.id,
  )
  const applicableWorkflows = (workflows ?? []).filter(
    (wf) =>
      !wf.cant_read &&
      (!wf.record_schema || wf.record_schema === record.schema_name),
  )
  const showContains = (hasChildSchemas || descendantTotal > 0) && !!collection
  // The Resolve tab is there while there is something to settle, and stays while
  // the rows just settled are still on screen.
  const showResolve =
    conflictsAbout.length > 0 || (mergeConflicts?.length ?? 0) > 0
  // What a record contains is under its fields, not a tab of its own; an
  // old `?tab=contains` link lands there.
  const shownTab =
    tab === 'contains' || (tab === 'resolve' && !showResolve) ? 'fields' : tab
  // A record with things inside it is mostly visited to reach them: its
  // fields fold to the first few, with the rest one click away. Never
  // while a field needs attention (a clash to settle, a save refused).
  const allFields: SchemaField[] =
    schema?.fields ??
    Object.keys(record.data).map(
      (name) =>
        ({
          name,
          label: null,
          type: 'string',
          required: false,
          id: name,
        }) as SchemaField,
    )
  const canFold =
    showContains &&
    allFields.length > FIELDS_FIRST + 2 &&
    conflictsAbout.length === 0 &&
    !clash &&
    Object.keys(unsavedHere).length === 0
  const foldFields = canFold && !allFieldsShown
  // A failed save is shown under the field it was for.
  // (A clash is shown as one, not as an error.)
  const saveErrors: Record<string, FieldSaveError> = {}
  for (const [name, lost] of Object.entries(unsavedHere))
    Object.assign(
      saveErrors,
      fieldSaveErrors(
        lost.error,
        (schema?.fields ?? []).map((f) => f.name),
        name,
      ),
    )

  // Where the conflicts are shown: a clash under its field, a refused change
  // beside the fields it set, the rest in the banner.
  const conflictLayout = layoutConflicts(
    conflictsAbout,
    (schema?.fields ?? []).map((f) => ({ id: f.id, name: f.name })),
  )

  // Only this field is sent (`undefined` clears it), with `seen`, what it
  // showed when the edit began: every other field keeps what the server
  // holds, and a change someone made meanwhile to this one is not lost.
  function saveField(name: string, value: unknown | undefined, seen: unknown) {
    const recordId = record!.id
    const keepUnsaved = (lost: UnsavedField | null) =>
      setUnsaved((all) => {
        const here = { ...all[recordId] }
        if (lost) here[name] = lost
        else delete here[name]
        return { ...all, [recordId]: here }
      })
    keepUnsaved(null)
    setClash((was) => (was?.name === name ? null : was))
    const yours = value ?? null
    // Each save is followed on its own: another field saved before this one
    // is answered must not hide that this one failed.
    updateRecord
      .mutateAsync({
        id: recordId,
        changes: { [name]: yours },
        base: { [name]: seen ?? null },
      })
      .then(
        // Setting a field that clashed by hand settles the clash: the person
        // has chosen, and it is an edit like any other.
        () => {
          for (const c of conflictLayout.clashes.get(name) ?? [])
            settleConflict.mutate({ id: c.id, take: 'edited' })
        },
        (err: unknown) => {
          const now = editClash(err)
          if (now && name in now)
            setClash({ recordId, name, theirs: now[name], yours })
          else keepUnsaved({ value: yours, seen, error: err })
        },
      )
  }

  // Keep theirs: what is there stays (the page already shows it). Use yours:
  // saved again on top of theirs, so a further change is still caught.
  function clashView(name: string) {
    if (!clash || clash.name !== name) return null
    const field = allFields.find((f) => f.name === name)
    const { theirs, yours } = clash
    return (
      <EditClash
        dtype={field?.type}
        theirs={theirs}
        yours={yours}
        busy={updateRecord.isPending}
        onKeepTheirs={() => setClash(null)}
        onUseYours={() => saveField(name, yours ?? undefined, theirs)}
      />
    )
  }

  // The field shows what is stored again, so what was typed is kept here.
  function unsavedView(name: string) {
    const lost = unsavedHere[name]
    if (!lost) return null
    return (
      <div className="mt-1 flex flex-wrap items-center gap-2 font-sans text-sm">
        <span className="min-w-0 whitespace-pre-wrap break-words text-fg-muted">
          Not saved:{' '}
          <AuditValue
            value={lost.value}
            dtype={allFields.find((f) => f.name === name)?.type}
          />
        </span>
        <Button
          size="sm"
          disabled={updateRecord.isPending}
          onClick={() => saveField(name, lost.value ?? undefined, lost.seen)}
        >
          Try again
        </Button>
      </div>
    )
  }

  const fieldValues = (
    <UploadCollectionContext.Provider value={record.dataset_id}>
      <div className="mb-3">
        <RecordStorageSummary
          recordId={record.id}
          name={record.natural_name ?? record.id.slice(0, 8)}
          filesHref={showContains ? '?show=files' : undefined}
        />
      </div>
      <RecordFieldGrid
        fields={foldFields ? allFields.slice(0, FIELDS_FIRST) : allFields}
        data={record.data}
        computed={{
          values: record.derived,
          errors: record.formula_errors,
        }}
        referenceLabels={record.reference_labels}
        referenceCollections={record.reference_collections}
        onSave={saveField}
        fileSaver={saveFile}
        readOnly={
          can('write_records', record.dataset_id)
            ? undefined
            : why('write_records')
        }
        errors={saveErrors}
        onDismissError={(name) =>
          setUnsaved((all) => {
            const here = { ...all[record.id] }
            delete here[name]
            return { ...all, [record.id]: here }
          })
        }
        marked={conflictLayout.marked}
        extra={(field) => clashView(field.name) ?? unsavedView(field.name)}
      />
      {showDeleted && (
        <DeletedFieldValues fields={record.deleted_fields ?? []} />
      )}
    </UploadCollectionContext.Provider>
  )

  return (
    <CollectionTimeZone
      timeZone={collection?.timezone}
      collection={collection?.name}
    >
      <RecordPageFrame
        collection={collection?.name}
        collectionId={record.dataset_id}
        recordId={record.id}
        hierarchy={false}
        path={record.ancestors ?? []}
        current={record.natural_name ?? record.id.slice(0, 8)}
        currentSchema={record.schema_name}
        title={
          // What kind of thing this is comes first, then which one.
          <span className="flex flex-col gap-1">
            <span className="text-sm font-medium text-fg-muted">
              {schema ? (
                <Link className="hover:underline" to={`/schemas/${schema.id}`}>
                  {displayLabel(schema.name, schema.label)}
                </Link>
              ) : (
                displayLabel(record.schema_name)
              )}
            </span>
            <span>
              {record.natural_name ?? (
                <span className="font-mono">{record.id.slice(0, 8)}</span>
              )}
            </span>
            <RecordSyncBadge recordId={record.id} />
          </span>
        }
        action={
          <>
            <Slot name="record.header" props={{ recordId: record.id }} />
            {!!record.open_notes && (
              <Button
                size="sm"
                variant="ghost"
                to={`/records/${record.id}?tab=notes`}
                title="Threads of notes not yet resolved"
              >
                {record.open_notes === 1
                  ? '1 open note'
                  : `${record.open_notes} open notes`}
              </Button>
            )}
            {/* Every file under this record, by name and folder: an Encounter
                holds none itself, but its Recordings and Selections do. */}
            {schema && schemas && schemaTreeHasFiles(schema, schemas) && (
              <FileAccessActions
                selection={{ within: record.id }}
                folderName={record.natural_name ?? record.id.slice(0, 8)}
                // The exports saved with this kind of record (or one above it),
                // run on everything inside this one.
                presets={(presets ?? []).map((p) => ({
                  label: p.name,
                  hint: describeDefinition(p, schemas),
                  selection: {
                    export: `${p.schema_name}/${p.name}`,
                    within: record.id,
                  },
                  folderName: `${record.natural_name ?? record.id.slice(0, 8)}-${p.name}`,
                  definition: p,
                }))}
                scopeSchema={record.schema_name}
                builderTo={`/exports?schema=${encodeURIComponent(schema.name)}`}
                size="md"
              />
            )}
            <RunWorkflowButton
              workflows={applicableWorkflows}
              recordId={record.id}
              onStarted={() => setTab('runs')}
            />
            <PinButton target={recordTarget(record)} noun="record" size="md" />
          </>
        }
        secondaryActions={[
          // The files of this record and of what is inside it.
          ...(showContains ? [{ label: 'Files', to: '?show=files' }] : []),
          // Which fields a kind has is the schema's page, not a record's.
          ...(schema
            ? [
                {
                  label: 'Edit fields',
                  to: `/schemas/${schema.id}`,
                },
              ]
            : []),
          // Rarely wanted: the values of fields deleted since.
          ...((record.deleted_fields ?? []).length > 0
            ? [
                {
                  label: showDeleted ? 'Hide deleted fields' : 'Deleted fields',
                  onClick: () => setShowDeleted((on) => !on),
                },
              ]
            : []),
          {
            label: 'Delete record…',
            variant: 'danger' as const,
            onClick: () => {
              deleteRecord.reset()
              setConfirmDelete(true)
            },
            disabled: !can('delete', record.dataset_id),
          },
        ]}
        tabs={
          <TabNav
            label="Record"
            value={shownTab}
            onChange={setTab}
            hrefFor={tabHref}
            tabs={[
              { id: 'fields' as const, label: 'Fields' },
              ...(showResolve
                ? [
                    {
                      id: 'resolve' as const,
                      label: `Resolve (${conflictsAbout.length})`,
                    },
                  ]
                : []),
              {
                id: 'notes' as const,
                label: record.open_notes
                  ? `Notes (${record.open_notes})`
                  : 'Notes',
              },
              { id: 'referenced' as const, label: 'Linked from' },
              { id: 'runs' as const, label: 'Runs' },
              { id: 'history' as const, label: 'History' },
            ]}
          />
        }
        meta={
          <>
            <SiblingArrows
              records={siblingPage?.items ?? []}
              currentId={record.id}
              to={(rid) => `/records/${rid}`}
            />
            Added {formatRecent(record.created_at)}
            {record.created_at !== record.updated_at &&
              ` · Updated ${formatRecent(record.updated_at)}`}
          </>
        }
      >
        <Problem of={error} />
        <RunsBar />
        <ReviewStepper recordId={record.id} active={shownTab === 'resolve'} />
        <OrphanBanner record={record} onDelete={() => setConfirmDelete(true)} />
        {shownTab === 'fields' && (
          <RecordConflicts
            layout={conflictLayout}
            onResolve={() => setTab('resolve')}
          />
        )}
        <TabPanel id="resolve" value={shownTab}>
          {clash && clashView(clash.name)}
          {Object.entries(unsavedHere).map(([name, lost]) => (
            <div key={name} className="mb-3">
              <Problem
                of={`${displayLabel(name, allFields.find((f) => f.name === name)?.label)}: ${errorMessage(lost.error)}`}
              />
              {unsavedView(name)}
            </div>
          ))}
          <MergeView
            recordId={record.id}
            fields={schema?.fields ?? []}
            data={record.data}
            conflicts={mergeConflicts ?? []}
            referenceLabels={record.reference_labels}
            referenceCollections={record.reference_collections}
            onSave={saveField}
            onClose={() => setTab('fields')}
          />
        </TabPanel>
        <TabPanel id="fields" value={shownTab}>
          {showContains && collection ? (
            <div className="flex flex-col gap-5">
              <section
                aria-label="Fields"
                className="overflow-hidden rounded-lg border border-border bg-canvas"
              >
                <header className="flex items-center border-b border-border px-4 py-2.5">
                  <h2 className="flex-1 text-sm font-semibold text-fg">
                    Fields
                  </h2>
                  {canFold && (
                    <Button
                      size="sm"
                      variant="link"
                      aria-expanded={allFieldsShown}
                      onClick={() => setAllFieldsShown((on) => !on)}
                    >
                      {allFieldsShown
                        ? 'Show fewer'
                        : `Show all ${allFields.length} fields`}
                    </Button>
                  )}
                </header>
                <div className="min-w-0 p-4">{fieldValues}</div>
              </section>
              <section
                aria-label="Contains"
                className="min-w-0 rounded-lg border border-border bg-canvas p-4"
              >
                <RecordsExplorer
                  panel
                  dataset={collection.name}
                  root={{ id: record.id }}
                  pollMs={hasActiveJobs ? 2000 : 5000}
                  runsBarOutside
                />
              </section>
            </div>
          ) : (
            <div className="min-w-0">{fieldValues}</div>
          )}
        </TabPanel>

        <TabPanel id="notes" value={shownTab}>
          <NotesPanel recordId={record.id} collectionId={record.dataset_id} />
        </TabPanel>

        <TabPanel id="referenced" value={shownTab}>
          <ReferencedBy recordId={record.id} />
        </TabPanel>

        <TabPanel id="runs" value={shownTab}>
          <div className="space-y-6">
            <JobsTable recordId={record.id} ns="runs." />
            <RecordProvenance recordId={record.id} />
          </div>
        </TabPanel>

        <TabPanel id="history" value={shownTab}>
          <ActivityFeed
            scope={underRecord(record.id)}
            ns="history."
            emptyMessage="Changes to this record, and to everything beneath it, will appear here."
          />
        </TabPanel>

        {confirmDelete && (
          <ConfirmDialog
            title="Delete record"
            body={
              <>
                <p>
                  {descendantTotal > 0
                    ? `Delete ${record.natural_name ?? `record ${record.id.slice(0, 8)}`}? This also deletes its ${countOf(descendantTotal, 'child record')}.`
                    : `Delete ${record.natural_name ?? `record ${record.id.slice(0, 8)}`}?`}
                </p>
                {uncounted && (
                  <p className="mt-2">
                    {counting
                      ? 'Counting what is inside it…'
                      : 'Everything inside it is deleted too. How many records that is could not be counted.'}
                  </p>
                )}
                <p className="mt-2">
                  You can restore it from Recently Deleted.
                </p>
              </>
            }
            confirmLabel={
              descendantTotal > 0
                ? `Delete record and ${countOf(descendantTotal, 'child record')}`
                : 'Delete record'
            }
            variant="danger"
            error={deleteRecord.error}
            isPending={deleteRecord.isPending}
            confirmDisabled={counting}
            onConfirm={() =>
              deleteRecord.mutate(
                { id: record.id, undo: () => recordsApi.restore(record.id) },
                {
                  onSuccess: () =>
                    navigate(
                      collection
                        ? `/collections/${record.dataset_id}`
                        : '/collections',
                    ),
                },
              )
            }
            onClose={() => setConfirmDelete(false)}
          />
        )}
      </RecordPageFrame>
    </CollectionTimeZone>
  )
}
