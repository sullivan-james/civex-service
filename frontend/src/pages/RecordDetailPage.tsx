import RecordSyncBadge from '../components/records/RecordSyncBadge'
import { useEffect, useState } from 'react'
import { useStored } from '../hooks/useStored'
import {
  Panel,
  normalPanels,
  panelRows,
  PANEL_WIDTH,
  type PanelId,
} from '../components/records/Panel'
import { Link, useParams, useNavigate } from 'react-router'
import {
  useRecord,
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
import { fieldSaveErrors } from '../components/records/saveErrors'
import { recordTrail } from '../utils/recordTrail'
import { recordTarget } from '../utils/navTargets'
import { recordRecent } from '../hooks/usePins'
import { formatRecent } from '../lib/utils'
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
const FIELDS_FIRST = 6

const RECORD_TABS = [
  { id: 'fields' },
  { id: 'resolve' },
  { id: 'contains' },
  { id: 'notes' },
  { id: 'referenced' },
  { id: 'runs' },
  { id: 'history' },
] as const

export default function RecordDetailPage() {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [showDeleted, setShowDeleted] = useState(false)
  const [allFieldsShown, setAllFieldsShown] = useState(false)
  const [tab, setTab, tabHref] = useTabParam(RECORD_TABS, 'fields')

  const { data: record, isLoading, error } = useRecord(id, 3000)
  const { data: collection } = useCollection(record?.dataset_id ?? '')
  const { can, why } = usePermissions()
  const { data: schemas } = useSchemas()
  const { data: presets } = useAvailableExports(
    record ? { schema: record.schema_name } : null,
  )
  const { data: workflows } = useWorkflows()
  // Which panels a record page shows and in what order, for this kind of
  // record, kept in this browser for this project.
  const [savedPanels, setSavedPanels] = useStored<{
    order?: string[]
    hidden?: string[]
  }>(`record.panels.${record?.schema_name ?? 'record'}`, {})
  const layout = normalPanels(savedPanels)
  const togglePanel = (id: PanelId) =>
    setSavedPanels({
      ...layout,
      hidden: layout.hidden.includes(id)
        ? layout.hidden.filter((h) => h !== id)
        : [...layout.hidden, id],
    })
  const movePanel = (id: PanelId, by: -1 | 1) => {
    const at = layout.order.indexOf(id)
    const to = at + by
    if (to < 0 || to >= layout.order.length) return
    const order = [...layout.order]
    ;[order[at], order[to]] = [order[to], order[at]]
    setSavedPanels({ ...layout, order })
  }
  // Where the charts and the filters that decide them are drawn.
  const [chartsEl, setChartsEl] = useState<HTMLElement | null>(null)
  const [filterEl, setFilterEl] = useState<HTMLElement | null>(null)
  const { data: recordJobs } = useJobs(undefined, id)
  const [savingField, setSavingField] = useState<string | null>(null)
  // A save refused because someone else changed that field meanwhile.
  const [clash, setClash] = useState<{
    name: string
    theirs: unknown
    yours: unknown
  } | null>(null)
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
  const { data: descendantCounts } = useRecordCounts(collection?.name ?? '', {
    within: id,
  })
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
  if (error || !record)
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
  const listTitle = 'Contains'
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
    !updateRecord.error
  const foldFields = canFold && !allFieldsShown
  // A failed save is shown under the field it was for.
  // (A clash is shown as one, not as an error.)
  const saveErrors = fieldSaveErrors(
    clash ? null : updateRecord.error,
    (schema?.fields ?? []).map((f) => f.name),
    savingField,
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
    setSavingField(name)
    setClash(null)
    const yours = value ?? null
    updateRecord.mutate(
      {
        id: record!.id,
        changes: { [name]: yours },
        base: { [name]: seen ?? null },
      },
      {
        onError: (err) => {
          const now = editClash(err)
          if (now && name in now) setClash({ name, theirs: now[name], yours })
        },
        // Setting a field that clashed by hand settles the clash: the person
        // has chosen, and it is an edit like any other.
        onSuccess: () => {
          for (const c of conflictLayout.clashes.get(name) ?? [])
            settleConflict.mutate({ id: c.id, take: 'edited' })
        },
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
        onKeepTheirs={() => {
          setClash(null)
          updateRecord.reset()
        }}
        onUseYours={() => saveField(name, yours ?? undefined, theirs)}
      />
    )
  }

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
            onClick: () => setConfirmDelete(true),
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
            Added {formatRecent(record.created_at)}
            {record.created_at !== record.updated_at &&
              ` · Updated ${formatRecent(record.updated_at)}`}
          </>
        }
      >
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
            <div className="flex flex-col gap-3">
              {/* The filters that decide the charts and the list, above both. */}
              <div
                ref={setFilterEl}
                role="search"
                aria-label="Filter what is inside"
                className={
                  layout.hidden.includes('list')
                    ? 'hidden'
                    : 'rounded-lg border border-border bg-canvas p-3'
                }
              />
              {layout.hidden.length > 0 && (
                <div
                  aria-label="Hidden panels"
                  className="flex flex-wrap items-center gap-2 text-sm text-fg-muted"
                >
                  {layout.order
                    .filter((p) => layout.hidden.includes(p))
                    .map((p) => (
                      <span
                        key={p}
                        className="flex items-center gap-2 rounded-lg border border-dashed border-border bg-canvas px-3 py-1.5"
                      >
                        {p === 'fields'
                          ? 'Fields'
                          : p === 'charts'
                            ? 'Charts'
                            : listTitle}
                        <Button
                          size="sm"
                          variant="link"
                          aria-label={`Show ${p === 'fields' ? 'Fields' : p === 'charts' ? 'Charts' : listTitle}`}
                          onClick={() => togglePanel(p)}
                        >
                          Show
                        </Button>
                      </span>
                    ))}
                </div>
              )}
              {panelRows(layout.order, layout.hidden).map((row) => (
                <div
                  key={row.join()}
                  className="grid grid-cols-1 items-stretch gap-3 lg:[grid-template-columns:var(--cols)]"
                  style={
                    {
                      '--cols': row.map((id) => PANEL_WIDTH[id]).join(' '),
                    } as React.CSSProperties
                  }
                >
                  {row.map((id) => {
                    const at = layout.order.indexOf(id)
                    const common = {
                      onToggle: () => togglePanel(id),
                      onMove: (by: -1 | 1) => movePanel(id, by),
                      canMoveEarlier: at > 0,
                      canMoveLater: at < layout.order.length - 1,
                    }
                    if (id === 'fields')
                      return (
                        <Panel
                          key={id}
                          title="Fields"
                          {...common}
                          bodyClassName="max-h-[28rem] overflow-y-auto"
                        >
                          <UploadCollectionContext.Provider
                            value={record.dataset_id}
                          >
                            <div className="mb-3">
                              <RecordStorageSummary
                                recordId={record.id}
                                name={
                                  record.natural_name ?? record.id.slice(0, 8)
                                }
                                filesHref={
                                  showContains ? '?show=files' : undefined
                                }
                              />
                            </div>
                            <RecordFieldGrid
                              stacked={!!(showContains && collection)}
                              fields={
                                foldFields
                                  ? allFields.slice(0, FIELDS_FIRST)
                                  : allFields
                              }
                              data={record.data}
                              computed={{
                                values: record.derived,
                                errors: record.formula_errors,
                              }}
                              referenceLabels={record.reference_labels}
                              referenceCollections={
                                record.reference_collections
                              }
                              onSave={saveField}
                              fileSaver={saveFile}
                              readOnly={
                                can('write_records', record.dataset_id)
                                  ? undefined
                                  : why('write_records')
                              }
                              errors={saveErrors}
                              onDismissError={() => updateRecord.reset()}
                              marked={conflictLayout.marked}
                              extra={(field) => clashView(field.name)}
                            />
                            {canFold && (
                              <Button
                                size="sm"
                                variant="ghost"
                                className="mt-2"
                                aria-expanded={allFieldsShown}
                                onClick={() => setAllFieldsShown((on) => !on)}
                              >
                                {allFieldsShown
                                  ? 'Show fewer'
                                  : `Show all ${allFields.length} fields`}
                              </Button>
                            )}
                            {showDeleted && (
                              <DeletedFieldValues
                                fields={record.deleted_fields ?? []}
                              />
                            )}
                          </UploadCollectionContext.Provider>
                        </Panel>
                      )
                    if (id === 'charts')
                      return (
                        <Panel
                          key={id}
                          title="Charts"
                          {...common}
                          bodyClassName="max-h-[28rem] space-y-3 overflow-y-auto"
                        >
                          <div ref={setChartsEl} />
                        </Panel>
                      )
                    return (
                      <Panel key={id} title={listTitle} {...common}>
                        <RecordsExplorer
                          dataset={collection.name}
                          root={{ id: record.id }}
                          pollMs={hasActiveJobs ? 2000 : 5000}
                          runsBarOutside
                          chartsHost={
                            layout.hidden.includes('charts') ? null : chartsEl
                          }
                          filterHost={filterEl}
                        />
                      </Panel>
                    )
                  })}
                </div>
              ))}
            </div>
          ) : (
            <div className="min-w-0">
              <UploadCollectionContext.Provider value={record.dataset_id}>
                <div className="mb-3">
                  <RecordStorageSummary
                    recordId={record.id}
                    name={record.natural_name ?? record.id.slice(0, 8)}
                    filesHref={showContains ? '?show=files' : undefined}
                  />
                </div>
                <RecordFieldGrid
                  stacked={!!(showContains && collection)}
                  fields={
                    foldFields ? allFields.slice(0, FIELDS_FIRST) : allFields
                  }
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
                  onDismissError={() => updateRecord.reset()}
                  marked={conflictLayout.marked}
                  extra={(field) => clashView(field.name)}
                />
                {canFold && (
                  <Button
                    size="sm"
                    variant="ghost"
                    className="mt-2"
                    aria-expanded={allFieldsShown}
                    onClick={() => setAllFieldsShown((on) => !on)}
                  >
                    {allFieldsShown
                      ? 'Show fewer'
                      : `Show all ${allFields.length} fields`}
                  </Button>
                )}
                {showDeleted && (
                  <DeletedFieldValues fields={record.deleted_fields ?? []} />
                )}
              </UploadCollectionContext.Provider>
            </div>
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
                    ? `Delete ${record.natural_name ?? `record ${record.id.slice(0, 8)}`}? This also deletes its ${descendantTotal.toLocaleString()} child record${descendantTotal === 1 ? '' : 's'}.`
                    : `Delete ${record.natural_name ?? `record ${record.id.slice(0, 8)}`}?`}
                </p>
                <p className="mt-2">
                  You can restore it from Recently Deleted.
                </p>
              </>
            }
            confirmLabel={
              descendantTotal > 0
                ? `Delete record and ${descendantTotal.toLocaleString()} child record${descendantTotal === 1 ? '' : 's'}`
                : 'Delete record'
            }
            variant="danger"
            warning={
              deleteRecord.error ? errorMessage(deleteRecord.error) : undefined
            }
            isPending={deleteRecord.isPending}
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
