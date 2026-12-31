import { countOf } from '../lib/utils'
import { useEffect, useState } from 'react'
import { useParams, useNavigate, useSearchParams } from 'react-router'
import {
  useCollection,
  useUpdateCollection,
  useDeleteCollection,
} from '../hooks/useCollections'
import {
  Button,
  ConfirmDialog,
  DetailSkeleton,
  Badge,
  ErrorState,
  Field,
  Page,
  PinButton,
  Problem,
  TimeZoneSelect,
  TableSkeleton,
  Subheading,
  TabPanel,
  useTabParam,
  TextField,
} from '../components/ui'
import { CollectionTimeZone } from '../components/records/CollectionTimeZone'
import { recordCollectionVisit } from '../hooks/useFrequentCollections'
import { recordRecent } from '../hooks/usePins'
import { usePermissions } from '../hooks/useMe'
import { collectionTarget } from '../utils/navTargets'
import { RecordsExplorer } from '../components/explorer/RecordsExplorer'
import { WithHierarchy } from '../components/explorer/HierarchySidebar'
import { ActivityFeed } from '../components/audit/ActivityFeed'
import { type CollectionScope } from '../api/collections'
import { CollectionScopeFields } from '../components/collections/CollectionScopeFields'
import { inCollection } from '../utils/auditFilter'
import { errorMessage } from '../lib/errors'
import { ApiError } from '../api/client'
import { CollectionExportsSection } from '../components/exports/CollectionExportsSection'
import { Slot } from '../components/host/Slot'
import { WhoCanEdit } from '../components/host/WhoCanEdit'

const COLLECTION_TABS = [
  { id: 'records' },
  { id: 'exports' },
  { id: 'activity' },
] as const

/** A collection's page is its records: the explorer does all the browsing
 * (hierarchy, search, filters, charts, bulk actions), with no tab row above
 * it. Exports, Activity and the collection's own details are in the header's
 * menu. */
export default function CollectionDetailPage() {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const [editing, setEditing] = useState(false)
  const [timezoneValue, setTimezoneValue] = useState('')
  const [nameValue, setNameValue] = useState('')
  const [descriptionValue, setDescriptionValue] = useState('')
  const [scopeValue, setScopeValue] = useState<CollectionScope>('local')
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [tab, , tabHref] = useTabParam(COLLECTION_TABS, 'records')
  const [params, setParams] = useSearchParams()
  // The Storage tab became the records list's "Their files" view: its old
  // links land there.
  const legacyTab = params.get('tab')
  useEffect(() => {
    if (legacyTab !== 'storage') return
    setParams(
      (prev) => {
        const out = new URLSearchParams(prev)
        out.delete('tab')
        out.set('show', 'files')
        return out
      },
      { replace: true },
    )
  }, [legacyTab, setParams])

  const { data: collection, isLoading, error } = useCollection(id!)
  const collectionName = collection?.name
  useEffect(() => {
    if (collectionName) recordCollectionVisit(collectionName)
  }, [collectionName])
  const collectionId = collection?.id
  const { can } = usePermissions()
  useEffect(() => {
    if (collectionId && collectionName)
      recordRecent(collectionTarget({ id: collectionId, name: collectionName }))
  }, [collectionId, collectionName])
  const updateCollection = useUpdateCollection()
  const deleteCollection = useDeleteCollection()

  const breadcrumbs = [{ label: 'Collections', to: '/collections' }]

  if (isLoading)
    return (
      <Page
        breadcrumbs={breadcrumbs}
        loading={
          <>
            <DetailSkeleton metadataRows={0} sections={0} />
            <TableSkeleton
              columns={['w-8', 'w-20', 'w-32', 'w-32', 'w-24']}
              rows={8}
            />
          </>
        }
      />
    )
  // A later read that fails leaves the page, and details being edited, as
  // they are; one that says the collection is gone does not.
  const gone =
    error instanceof ApiError && (error.status === 404 || error.status === 403)
  if (!collection || gone)
    return (
      <Page
        breadcrumbs={breadcrumbs}
        error={
          <ErrorState
            message={error ? errorMessage(error) : 'Collection not found'}
          />
        }
      />
    )

  function startEditing() {
    updateCollection.reset()
    setNameValue(collection!.name)
    setDescriptionValue(collection!.description ?? '')
    setTimezoneValue(collection!.timezone ?? '')
    setScopeValue(collection!.scope)
    setEditing(true)
  }

  function handleSaveEdit() {
    const newName = nameValue.trim()
    // Enter gets here too, whatever the Save button says.
    if (!newName || updateCollection.isPending) return
    const body: {
      rename?: string
      description?: string
      timezone?: string
      scope?: CollectionScope
    } = {}
    if (newName !== collection!.name) body.rename = newName
    if (descriptionValue !== (collection!.description ?? ''))
      body.description = descriptionValue
    // '' clears the zone; omitting leaves it untouched.
    if (timezoneValue !== (collection!.timezone ?? ''))
      body.timezone = timezoneValue
    if (scopeValue !== collection!.scope) body.scope = scopeValue
    if (!Object.keys(body).length) {
      setEditing(false)
      return
    }
    updateCollection.mutate(
      { name: collection!.name, body },
      { onSuccess: () => setEditing(false) },
    )
  }

  const recordCount = collection.record_count

  return (
    <CollectionTimeZone
      timeZone={collection.timezone}
      collection={collection.name}
    >
      <WithHierarchy dataset={collection.name} collectionId={id}>
        <Page
          breadcrumbs={[...breadcrumbs, { label: collection.name }]}
          title={
            <span className="inline-flex flex-wrap items-center gap-3">
              {collection.name}
              <Badge variant="accent">
                {recordCount.toLocaleString()}{' '}
                {recordCount === 1 ? 'record' : 'records'}
              </Badge>
            </span>
          }
          meta={collection.description ?? undefined}
          action={
            <>
              <Slot
                name="collection.header"
                props={{ collectionId: collection.id }}
              />
              <WhoCanEdit collectionId={collection.id} />
              <PinButton
                target={collectionTarget(collection)}
                noun="collection"
                size="md"
              />
            </>
          }
          secondaryActions={[
            // The page is its records; the rest is a step away in this menu
            // (and still in the address, so old `?tab=` links work).
            {
              label: 'Files',
              to: {
                search: (() => {
                  const out = new URLSearchParams(params)
                  out.delete('tab')
                  out.set('show', 'files')
                  return `?${out}`
                })(),
              },
            },
            { label: 'Exports', to: tabHref('exports') },
            { label: 'Activity', to: tabHref('activity') },
            {
              label: 'Edit details',
              onClick: startEditing,
              disabled: !can('change_structure'),
            },
            {
              label: 'Delete collection',
              variant: 'danger',
              onClick: () => {
                deleteCollection.reset()
                setConfirmDelete(true)
              },
              disabled: !can('delete'),
            },
          ]}
        >
          <Problem of={error} />
          {editing && (
            <div className="border border-border rounded-md p-4 bg-canvas-subtle flex flex-col gap-3">
              <TextField
                label="Collection name"
                autoFocus
                value={nameValue}
                onValue={setNameValue}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') handleSaveEdit()
                  if (e.key === 'Escape') setEditing(false)
                }}
              />
              <TextField
                label="Description"
                value={descriptionValue}
                onValue={setDescriptionValue}
                onKeyDown={(e) => {
                  if (e.key === 'Escape') setEditing(false)
                }}
                placeholder="No description"
              />
              <Field
                label="Timezone"
                info="Datetimes without a UTC offset are read in this zone, and everyone sees them in it. Existing values are not changed, only how they are shown."
              >
                <TimeZoneSelect
                  value={timezoneValue}
                  onChange={setTimezoneValue}
                  unsetLabel="Viewer's own"
                />
              </Field>
              <CollectionScopeFields
                scope={scopeValue}
                onScopeChange={setScopeValue}
              />
              {updateCollection.error && (
                <span role="alert" className="text-xs text-danger">
                  {errorMessage(updateCollection.error)}
                </span>
              )}
              <div className="flex gap-2">
                <Button
                  variant="primary"
                  size="sm"
                  onClick={handleSaveEdit}
                  disabled={updateCollection.isPending || !nameValue.trim()}
                >
                  {updateCollection.isPending ? 'Saving…' : 'Save'}
                </Button>
                <Button size="sm" onClick={() => setEditing(false)}>
                  Cancel
                </Button>
              </div>
            </div>
          )}

          {tab !== 'records' && (
            <div className="flex items-center gap-3">
              <Subheading as="h2">
                {tab === 'exports' ? 'Exports' : 'Activity'}
              </Subheading>
              <Button size="sm" variant="link" to={tabHref('records')}>
                Back to records
              </Button>
            </div>
          )}
          <TabPanel id="records" value={tab}>
            <RecordsExplorer
              dataset={collection.name}
              scopeLabel={collection.name}
            />
          </TabPanel>

          <TabPanel id="exports" value={tab}>
            <CollectionExportsSection collection={collection.name} />
          </TabPanel>

          <TabPanel id="activity" value={tab}>
            <ActivityFeed
              scope={inCollection(collection.name)}
              ns="history."
              emptyMessage="Changes to this collection and its records will appear here."
            />
          </TabPanel>

          {confirmDelete && (
            <ConfirmDialog
              title="Delete collection"
              body={
                <>
                  <p>
                    {recordCount > 0
                      ? `Delete "${collection.name}" and its ${countOf(recordCount, 'record')}?`
                      : `Delete "${collection.name}"? It has no records.`}
                  </p>
                  <p className="mt-2">
                    You can restore it from Recently Deleted.
                  </p>
                </>
              }
              confirmLabel={
                recordCount > 0
                  ? `Delete collection and ${countOf(recordCount, 'record')}`
                  : 'Delete collection'
              }
              variant="danger"
              error={deleteCollection.error}
              isPending={deleteCollection.isPending}
              onConfirm={() =>
                deleteCollection.mutate(collection.name, {
                  onSuccess: () => navigate('/collections'),
                })
              }
              onClose={() => setConfirmDelete(false)}
            />
          )}
        </Page>
      </WithHierarchy>
    </CollectionTimeZone>
  )
}
