import { useMemo, type ReactNode } from 'react'
import { useSearchParams, type To } from 'react-router'
import type { Schema } from '../../api/schemas'
import { useRecord, useRecordCounts } from '../../hooks/useRecords'
import { useSchemas } from '../../hooks/useSchemas'
import { usePermissions } from '../../hooks/useMe'
import { Button } from '../ui'
import { Plus } from '../ui/icons'
import { newSchemaHref } from './EmptyCollectionGuide'
import {
  ALL_KINDS,
  applyExplorerPatch,
  listsAllKinds,
  parseExplorerState,
} from '../../utils/explorerState'
import { ancestorSchemas, schemasById } from '../../utils/hierarchy'
import { HierarchyRail } from './HierarchyRail'
import { railLevels } from './railLevels'

const NO_SCHEMAS: Schema[] = []

/** The schema hierarchy of a collection, beside whatever is being looked at:
 * the collection's record list (scoped by the URL's `within`) or a single
 * record (`recordId`). Levels at or above that scope are always there, the
 * ones below show how many records they hold in it. Picking one lists that
 * schema in the collection. */
export function HierarchySidebar({
  dataset,
  collectionId,
  recordId,
}: {
  /** Collection name, for the record counts; none for every collection. */
  dataset?: string
  /** Collection id, for the link back to its list. */
  collectionId?: string
  /** Set on a record page: that record is the scope. */
  recordId?: string
}) {
  const [searchParams] = useSearchParams()
  const state = useMemo(() => parseExplorerState(searchParams), [searchParams])
  const { data: schemaList } = useSchemas()
  const schemas = schemaList ?? NO_SCHEMAS
  const byId = useMemo(() => schemasById(schemas), [schemas])
  const byName = useMemo(
    () => new Map(schemas.map((s) => [s.name, s])),
    [schemas],
  )

  const rootId = recordId ?? state.within ?? null
  const { data: scopeRecord } = useRecord(rootId)
  const scopeSchema = scopeRecord
    ? (byName.get(scopeRecord.schema_name) ?? null)
    : null
  const { data: counts } = useRecordCounts(
    dataset ?? null,
    rootId ? { within: rootId } : undefined,
  )
  const levels = useMemo(
    () =>
      railLevels({
        schemas,
        byId,
        scopeSchema,
        counts,
        keep: recordId ? null : state.schema,
      }),
    [schemas, byId, scopeSchema, counts, recordId, state.schema],
  )

  // On a record page the record's own level is the current one; in a list,
  // the schema being listed (the top level until one is chosen).
  const current = recordId
    ? (scopeRecord?.schema_name ?? null)
    : state.schema && levels.some((l) => l.schema.name === state.schema)
      ? state.schema
      : (levels[0]?.schema.name ?? null)

  // Every kind at once: picked, or the open notes on All records.
  const allKinds =
    !recordId &&
    listsAllKinds(state, { collection: dataset, record: recordId ?? null })
  // Picking a level is a link: to the collection from a record page, else
  // this page with the explorer's address changed.
  function hrefWith(patch: Parameters<typeof applyExplorerPatch>[1]): To {
    if (recordId && collectionId)
      return `/collections/${collectionId}?${applyExplorerPatch(new URLSearchParams(), patch)}`
    const search = applyExplorerPatch(
      new URLSearchParams(searchParams),
      patch,
    ).toString()
    return { search: search ? `?${search}` : '' }
  }

  // Everything beneath the record in view (on a record page, that one).
  const allKindsHref = hrefWith({
    schema: ALL_KINDS,
    within: recordId ?? state.within,
    q: '',
  })

  function hrefFor(target: Schema): To {
    // Stay inside the nearest record above the target's level.
    const above = new Set(ancestorSchemas(target, byId).map((s) => s.id))
    const chain = scopeRecord
      ? [...(scopeRecord.ancestors ?? []), scopeRecord]
      : []
    const holder = [...chain]
      .reverse()
      .find((r) => above.has(byName.get(r.schema_name)?.id ?? ''))
    return hrefWith({ schema: target.name, within: holder?.id ?? null, q: '' })
  }

  const { can, why } = usePermissions()
  const cannot = can('change_structure') ? undefined : why('change_structure')
  // A new schema goes inside the record's own kind on a record page, else
  // at the top. It is made on the Schemas page, never from the New menu.
  const footer = (
    <div className="mt-1 border-t border-border px-1 pt-2">
      {cannot ? (
        <Button size="sm" variant="ghost" disabled title={cannot}>
          <Plus size={14} /> New schema…
        </Button>
      ) : (
        <Button
          size="sm"
          variant="ghost"
          to={newSchemaHref(recordId ? scopeSchema?.name : null)}
        >
          <Plus size={14} /> New schema…
        </Button>
      )}
    </div>
  )

  if (levels.length === 0) return null
  return (
    <HierarchyRail
      levels={levels}
      current={current}
      hrefFor={hrefFor}
      allKinds={{ active: allKinds, to: allKindsHref }}
      footer={footer}
    />
  )
}

/** Page content with the collection's hierarchy kept beside it. */
export function WithHierarchy({
  dataset,
  collectionId,
  recordId,
  children,
}: {
  dataset: string | undefined
  collectionId: string | undefined
  recordId?: string
  children: ReactNode
}) {
  return (
    <div className="flex flex-col gap-4 md:flex-row md:items-start">
      {dataset && collectionId && (
        <HierarchySidebar
          dataset={dataset}
          collectionId={collectionId}
          recordId={recordId}
        />
      )}
      <div className="min-w-0 flex-1">{children}</div>
    </div>
  )
}
