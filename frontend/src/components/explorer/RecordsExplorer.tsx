import { useEffect, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { useLocation, useSearchParams } from 'react-router'
import { hostRelease } from '../../utils/host'
import {
  useDeleteManyRecords,
  useDeletePreview,
  useDeleteMatchingRecords,
  useRecordPage,
  useRecordQuality,
  useRecordSummary,
} from '../../hooks/useRecords'
import { queryBody, selectionBody } from '../../api/records'
import { useProgressId, useProgressWatch } from '../../hooks/useStagingProgress'
import {
  useCreateView,
  useDeleteView,
  useUpdateView,
} from '../../hooks/useViews'
import {
  Button,
  Chip,
  SegmentedControl,
  ConfirmDialog,
  EmptyState,
  ErrorState,
  Input,
  Pagination,
  Menu,
  StagingProgress,
  PinButton,
  type MenuEntry,
  type MenuItem,
  TriggerPopover,
  TableSkeleton,
  Field,
  Skeleton,
  SplitPane,
  Subheading,
} from '../ui'
import {
  AlertTriangle,
  BarChart3,
  MessageSquare,
  PanelRightOpen,
  ChevronDown,
  Columns3,
  Plus,
  Upload,
} from '../ui/icons'
import { toTableRows } from '../records/tableRows'
import {
  RecordsTable,
  type RecordsTableRow,
  type RecordsTableSort,
} from '../records/RecordsTable'
import { ColumnPicker, columnLabel } from '../views/ColumnPicker'
import {
  OPEN_NOTES,
  OPEN_NOTES_FILTER,
  asksForOpenNotes,
} from '../../utils/notes'
import { FilterControls } from './FilterControls'
import { DrillLinks } from './DrillLinks'
import { SavedViewBar } from './SavedViewBar'
import { ScopeTrail, type TrailItem } from './ScopeTrail'
import { SelectionBar } from './SelectionBar'
import { MoveRecordsDialog } from './MoveRecordsDialog'
import { BulkEditDialog } from './BulkEditDialog'
import { bulkEditableFields } from '../../utils/bulkEdit'
import { FilesView } from '../files/FilesView'
import type { View } from '../../api/views'
import { SAVED_KINDS } from '../../utils/savedKinds'
import { ChecksView } from './ChecksView'
import { withCondition } from '../../utils/summary'
import { ChartsColumn } from './ChartsColumn'
import { useExplorerCharts } from './useExplorerCharts'
import { OpenChart } from '../charts/ChartBoard'
import { NewChart } from '../charts/NewChart'
import { downloadCharts } from '../charts/downloadCharts'
import { useToast } from '../ui/ToastProvider'
import { CHARTS_AUTO_UP_TO, chartTitle, plural } from '../../utils/charts'
import { totalsCells, totalsMeasures } from '../../utils/totals'
import { useStored } from '../../hooks/useStored'
import { useBulkSelection } from '../../hooks/useBulkSelection'
import { BulkRunWorkflow, bulkRunnable } from '../workflows/BulkRunWorkflow'
import { RunsBar } from '../workflows/RunsBar'
import { FileAccessActions } from '../files/FileAccessActions'
import { selectionFor } from '../../api/fileAccess'
import { useAvailableExports } from '../../hooks/useExportDefinitions'
import { describeDefinition } from '../../utils/exportBuilder'
import { schemaTreeHasFiles } from '../../utils/hierarchy'
import { useWorkflows } from '../../hooks/useWorkflows'
import { useExplorer, type ExplorerScope } from './useExplorer'
import { useCollection } from '../../hooks/useCollections'
import { usePermissions } from '../../hooks/useMe'
import { EmptyCollectionGuide } from './EmptyCollectionGuide'
import { recordRecent } from '../../hooks/usePins'
import { placeTarget, viewTarget } from '../../utils/navTargets'
import type { NavTarget } from '../../utils/pins'
import { applyExplorerPatch, viewPatch } from '../../utils/explorerState'
import { ancestorSchemas } from '../../utils/hierarchy'
import { errorMessage } from '../../lib/errors'
import { pluralise } from '../../lib/utils'
import { displayLabel } from '../../utils/naming'
import { useHasFeature } from '../../hooks/useFeatures'

/** A kind's display name, for a chart's title. */
const listedLabelOf = (
  listed: { name: string; label: string | null } | null | undefined,
) => (listed ? displayLabel(listed.name, listed.label) : '')

/** What the explorer shows of a list: its records, its charts, or both. */
type ExplorerLayout = 'records' | 'both' | 'charts'

/** Past this many listed records, the data check is not run just to count
 * (it reads every record): the count waits until Checks is opened. */
const CHECK_COUNT_UP_TO = 5000

export interface RecordsExplorerProps extends ExplorerScope {
  /** Shown as the first crumb when browsing a whole collection. */
  scopeLabel?: string
  /** Extra buttons on the toolbar (e.g. Import). */
  toolbarActions?: ReactNode
  /** Shown instead of the table when there is nothing in scope at all. */
  /** Choosing a record (e.g. the one a workflow test runs on): a row click
   * and each row's own button call this instead of opening the record, and
   * the tools that change, export, release or pin records are hidden. */
  onPick?: (row: RecordsTableRow) => void
  /** Leave the runs bar to the page around (a record page shows it at the top). */
  runsBarOutside?: boolean
  /** Where the charts go, when the page around draws them as a panel of its own
   * (a record page); the list then has the whole width. */
  chartsHost?: HTMLElement | null
  /** Draw the controls as the header and toolbar of the panel this sits in
   * (a record page): one title row, one row of filters, then the records. */
  panel?: boolean
  /** Where the search, saved filters and filter conditions go, above the
   * charts they also decide (a record page draws both in one place). */
  filterHost?: HTMLElement | null
  /** The label of each row's button when `onPick` is set. */
  pickLabel?: string
}

/** The one way records are browsed: a collection, a single record's
 * descendants at any depth, or a schema across collections. A hierarchy rail
 * picks the level, a trail shows where you are, search + filters + saved
 * filters narrow it, and every row links down to its children. All state is
 * in the URL. */
/** The columns of what every record has, which a list of every kind shows
 * (`ALL_KINDS_COLUMNS`) and any list can sort by. */
const META_COLUMNS: Record<string, { label: string; type: string }> = {
  '@kind': { label: 'Kind', type: 'kind' },
  '@collection': { label: 'Collection', type: 'collection' },
  '@updated_at': { label: 'Last edited', type: 'updated' },
}

/** Why something about one kind's fields is switched off in a list of every
 * kind. */
function pickKind(what: string): string {
  return `Pick a kind of record to ${what}`
}

export function RecordsExplorer({
  scopeLabel,
  toolbarActions,
  onPick,
  runsBarOutside = false,
  chartsHost = null,
  panel = false,
  filterHost = null,
  pickLabel = 'Choose',
  ...scope
}: RecordsExplorerProps) {
  const x = useExplorer(scope)
  const { state, patch, listed, listedName, allKinds } = x
  const dataset = scope.dataset
  // Shown under a record's fields ("Inside this …"): the same tools as a
  // collection, a quieter look (no trail, charts folded, no totals).
  const inside = !!scope.root
  const { data: collection } = useCollection(dataset ?? '')
  const location = useLocation()

  // --- search box: local text, pushed to the URL after a pause
  const [searchInput, setSearchInput] = useState(state.q)
  const [seenQ, setSeenQ] = useState(state.q)
  if (state.q !== seenQ) {
    setSeenQ(state.q)
    setSearchInput(state.q)
  }
  useEffect(() => {
    if (searchInput === state.q) return
    const t = setTimeout(() => patch({ q: searchInput }), 300)
    return () => clearTimeout(t)
  }, [searchInput, state.q, patch])

  // --- selection (only where rows can be deleted)
  const picked = useBulkSelection(
    (x.page.data?.items ?? []).map((r) => r.id),
    JSON.stringify([listedName, x.rootId, x.query, state.page, state.pageSize]),
  )
  const { selected, allMatching } = picked
  // The same records, as their files (and those of everything beneath them):
  // one set of filters for both, held in the address like the rest.
  const [params, setParams] = useSearchParams()
  const show = params.get('show')
  const showFiles = show === 'files'
  /** Open a saved filter: its filter, sort and columns. */
  const openView = (v: View) => patch(viewPatch(v))
  // --- `?view=name` in a shared link: apply it once, when nothing else was
  // chosen. Only ever on arrival -- afterwards the URL is the truth, so
  // clearing the filter of a saved filter stays cleared.
  const seededView = useRef(false)
  useEffect(() => {
    if (seededView.current || !x.viewsLoaded) return
    seededView.current = true
    const v = x.activeView
    if (!v || x.hasSelection) return
    patch(viewPatch(v))
  }, [x.viewsLoaded, x.activeView, x.hasSelection, patch])

  // What in the listed records needs a look (`ChecksView`).
  const showChecks = show === 'checks' && !!listed
  const setShow = (v: string | null) =>
    setParams(
      (prev) => {
        const out = new URLSearchParams(prev)
        if (v === null) out.delete('show')
        else out.set('show', v)
        return out
      },
      { replace: true },
    )
  // How many listed records have something to look at: the data check reads
  // every listed record, so it is asked by itself only for a list up to
  // CHECK_COUNT_UP_TO records; a bigger one is counted once Checks is opened.
  // Shared with ChecksView (the same query, under `records`, so an edit
  // counts again).
  const listedTotal = x.page.data?.total ?? 0
  const checkCount = useRecordQuality(
    listed &&
      !x.page.error &&
      x.page.data !== undefined &&
      (showChecks || listedTotal <= CHECK_COUNT_UP_TO)
      ? queryBody({ ...x.query, sort: undefined }, dataset)
      : null,
  )
  const issuesFound = checkCount.data?.records_with_issues
  // How many of the listed records have an open note: a fact beside the
  // count, like problems, shown only when there are any (one count, asked
  // once the rows are in; not while the list is already narrowed to them).
  const openNotesListed = asksForOpenNotes(x.filter)
  const withOpenNotes = useRecordPage(
    {
      datasetName: dataset,
      schemaName: listedName ?? undefined,
      allKinds,
    },
    {
      ...x.query,
      sort: undefined,
      filter: withCondition(x.filter, OPEN_NOTES),
      limit: 1,
    },
    {
      enabled: x.page.data !== undefined && !x.page.error && !openNotesListed,
    },
  )
  const openNotes = openNotesListed ? 0 : (withOpenNotes.data?.total ?? 0)
  // --- charts: beside the records, counting exactly what is listed. They
  // are asked for once the rows are in, and a very big list waits for a click.
  const records = queryBody({ ...x.query, sort: undefined }, dataset)
  // Whether charts are beside the records, remembered in this browser for
  // this project (not, to start with, on a narrow screen). `charts` is the
  // charts at full width: a screen over the same records, with a way back.
  const [layout, setLayout] = useStored<ExplorerLayout>(
    // Under a record's fields charts start folded, remembered apart from a
    // collection's list.
    inside ? 'explorer.layout.inside' : 'explorer.layout',
    inside || (typeof window !== 'undefined' && window.innerWidth < 1024)
      ? 'records'
      : 'both',
  )
  const chartsHidden = layout === 'records'
  const chartsOnly = layout === 'charts' && !!listed
  const [chartsAsked, setChartsAsked] = useState(false)
  // Problems and files are screens of their own over the same records:
  // the charts, which count records, step aside.
  const aside = showChecks || showFiles
  const rowsIn = x.page.data !== undefined && !x.page.error
  const chartsOn = rowsIn && (listedTotal <= CHARTS_AUTO_UP_TO || chartsAsked)
  const charts = useExplorerCharts(listed ?? null, x.filterFields)
  const setFilter = (filter: typeof x.filter) => patch({ filter })
  // The charts on screen go out with Export too: their numbers, a table
  // each (a map has none).
  const toast = useToast()
  const exportable = charts.charts
    .filter((c) => !c.map)
    .map((chart) => ({
      chart,
      title: chartTitle(chart, charts.usable, listedLabelOf(listed), x.schemas),
    }))
  const sendCharts = (which: typeof exportable) =>
    downloadCharts(which, records, 'csv').catch((e) =>
      toast.error(errorMessage(e)),
    )
  const chartItems: MenuEntry[] =
    listed && exportable.length > 0
      ? [
          { heading: 'Charts' },
          ...(exportable.length > 1
            ? [
                {
                  label: `All ${exportable.length} charts`,
                  onClick: () => sendCharts(exportable),
                },
              ]
            : []),
          ...exportable.map((c) => ({
            label: c.title,
            onClick: () => sendCharts([c]),
          })),
        ]
      : []
  // --- totals under the table, for every record listed.
  const totalsAsk = listed ? totalsMeasures(x.columnNames, listed.fields) : []
  const totals = useRecordSummary(
    rowsIn && !inside && totalsAsk.length > 0 && listedTotal > 0
      ? { ...records, group_by: [], measures: totalsAsk }
      : null,
  )
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [moving, setMoving] = useState(false)
  const [editing, setEditing] = useState(false)
  const deleteMany = useDeleteManyRecords(dataset ?? '')
  const deleteMatching = useDeleteMatchingRecords(dataset ?? '')
  const createView = useCreateView(listedName ?? '')
  const updateView = useUpdateView(listedName ?? '', x.activeView?.name ?? '')
  const deleteView = useDeleteView(listedName ?? '')

  // Whether the listed records can hold files at all, and what to call the
  // folder their files are opened in: the same view gives the same folder.
  // Whether the listed records, or anything beneath them, can hold files: an
  // Encounter holds none itself but its Recordings and Selections do, so its list
  // still offers the files (everything beneath each record listed).
  const canExportFiles = !!x.listed && schemaTreeHasFiles(x.listed, x.schemas)
  const hasFiles = x.baseFields.some(
    (f) => f.type === 'file' || f.type === 'file_list',
  )
  // The exports saved with the listed kind of record (or one above it), and where
  // to set more up.
  const { data: savedExports } = useAvailableExports(
    listedName ? { schema: listedName } : null,
  )
  const exportPresets = (savedExports ?? []).map((d) => ({
    label: d.name,
    hint: describeDefinition(d, x.schemas),
    selection: {
      export: `${d.schema_name}/${d.name}`,
      collection: dataset,
      within: x.rootId ?? undefined,
    },
    folderName: [dataset, d.name].filter(Boolean).join('-'),
    definition: d,
  }))
  const builderHref = x.listed
    ? `/exports?schema=${encodeURIComponent(x.listed.name)}`
    : undefined
  const folderName = [dataset, listedName, x.rootId?.slice(0, 8)]
    .filter(Boolean)
    .join('-')

  const items = x.page.data?.items ?? []
  const total = x.page.data?.total ?? 0
  // How many of the kind there are here before the filter and search.
  const inScope =
    listed && (x.filter || state.q)
      ? (x.levels.find((l) => l.schema.id === listed.id)?.count ?? null)
      : null
  const rows = toTableRows(items)
  // Listing records with open notes (the "Open notes" view): the column says
  // what is open, and a record opens on its Notes tab.
  const openNotesView = asksForOpenNotes(x.filter)
  const columnNames =
    openNotesView && !x.columnNames.includes(OPEN_NOTES_FILTER)
      ? [...x.columnNames, OPEN_NOTES_FILTER]
      : x.columnNames
  const columns = columnNames.map((name) => {
    if (name === OPEN_NOTES_FILTER)
      return { name, label: 'Open notes', type: 'notes', sortable: false }
    const meta = META_COLUMNS[name]
    if (meta) return { name, label: meta.label, type: meta.type }
    const field = x.baseFields.find((f) => f.name === name)
    return {
      name,
      label: columnLabel(name, x.baseFields, x.joinable),
      // A formula's cells are of the type it gives; a list can't be sorted
      // by it (worked out when read, so the database holds nothing to order).
      type:
        field?.type === 'formula'
          ? String(field.restrictions?.result ?? 'string')
          : field?.type,
      sortable: !name.includes('.') && field?.type !== 'formula',
    }
  })
  const sort: RecordsTableSort | undefined = x.sort[0]
    ? { key: x.sort[0].field, direction: x.sort[0].direction }
    : undefined

  function toggleSort(key: string) {
    const cur = x.sort[0]
    if (!cur || cur.field !== key)
      patch({ sort: [{ field: key, direction: 'asc' }] })
    else if (cur.direction === 'asc')
      patch({ sort: [{ field: key, direction: 'desc' }] })
    else patch({ sort: [] })
  }

  // --- moving through the hierarchy
  const scopeRootId = scope.root?.id ?? null
  function goToRecord(index: number) {
    const record = x.chain[index]
    const next = x.chain[index + 1]
    patch({
      within: record.id === scopeRootId ? null : record.id,
      schema: next?.schema_name ?? listedName,
      q: '',
    })
  }
  function pickLevel(schemaName: string) {
    const target = x.byName.get(schemaName)
    if (!target) return
    const above = new Set(ancestorSchemas(target, x.byId).map((s) => s.id))
    const holder = [...x.chain]
      .reverse()
      .find((r) => above.has(x.byName.get(r.schema_name)?.id ?? ''))
    patch({
      schema: schemaName,
      within: holder && holder.id !== scopeRootId ? holder.id : null,
      q: '',
    })
  }
  function drill(row: RecordsTableRow, childSchema: string) {
    patch({ within: row.id, schema: childSchema, q: '' })
  }

  const trail: TrailItem[] = []
  if (!scope.root && x.chain.length > 0 && scopeLabel)
    trail.push({
      key: 'collection',
      label: scopeLabel,
      onClick: () =>
        patch({ within: null, schema: x.chain[0].schema_name, q: '' }),
    })
  x.chain.forEach((r, i) =>
    trail.push({
      key: r.id,
      label: r.natural_name ?? r.id.slice(0, 8),
      onClick:
        i === x.chain.length - 1 && !state.within
          ? undefined
          : () => goToRecord(i),
    }),
  )

  // What an export from here starts as: the rows and columns shown, in their
  // order, as a table; and the files too where this kind of record has any.
  const exportContext = (ids?: string[]) => ({
    ...selectionFor(x.query, dataset, ids, x.activeView?.files_layout, true),
    sort: x.sort,
    tables: [
      {
        format: 'csv' as const,
        // What every record has (its kind, open notes) is shown, not
        // written in a table: a list of every kind writes one per kind.
        columns: x.columnNames.filter((c) => !c.startsWith('@')),
        kind: x.listed?.name ?? null,
      },
    ],
    // A list exports as the table of what is shown; files are added from there.
    files: false,
  })

  const parentIsRoot =
    listed && x.scopeSchema && listed.parent_id === x.scopeSchema.id
  // A new record of the listed schema, under the record being browsed when
  // that is its parent.
  const newRecordHref = `/collections/${dataset}/new?${new URLSearchParams({
    ...(listed ? { schema: listed.name } : {}),
    ...(parentIsRoot && x.rootId ? { parent: x.rootId } : {}),
  })}`
  const bulkCount = allMatching ? total : selected.size
  const { data: allWorkflows } = useWorkflows()
  const runnable = listed ? bulkRunnable(allWorkflows, listed.name) : []
  const listedLabel = listed
    ? displayLabel(listed.name, listed.label)
    : allKinds
      ? 'Record'
      : ''

  const chartsElement =
    listed && !aside && !x.page.error ? (
      <ChartsColumn
        model={charts}
        listed={listed}
        schemas={x.schemas}
        kind={listedLabel}
        records={records}
        scope={{
          collection: collection?.id ?? null,
          within: x.rootId ?? null,
        }}
        onFilter={setFilter}
        enabled={chartsHost ? rowsIn : chartsOn}
        onShow={() => setChartsAsked(true)}
        // Inside a record the switch in the panel's header chooses what to show,
        // so the column has no expand or fold buttons of its own.
        onExpand={inside || chartsOnly ? undefined : () => setLayout('charts')}
        onCollapse={
          inside || chartsOnly ? undefined : () => setLayout('records')
        }
        onBack={!inside && chartsOnly ? () => setLayout('both') : undefined}
      />
    ) : undefined

  // What the star pins: the saved filter when one is applied as saved,
  // otherwise this place in the explorer exactly as the address bar has it.
  const placeLabel = [
    listedLabel,
    x.chain.length > 0 &&
      `in ${x.chain[x.chain.length - 1].natural_name ?? x.chain[x.chain.length - 1].id.slice(0, 8)}`,
    state.q && `matching “${state.q}”`,
  ]
    .filter(Boolean)
    .join(' ')
  const pinTarget: NavTarget | null =
    listed && x.activeView && !x.modified
      ? viewTarget(listed, x.activeView.name)
      : listed
        ? placeTarget(
            location.pathname + location.search,
            placeLabel,
            dataset ?? 'All collections',
          )
        : null

  // Opening a saved filter or a drilled-down place counts as visiting it.
  const recentKey = pinTarget?.key
  const recentLabel = pinTarget?.label
  useEffect(() => {
    if (!pinTarget || !listed || onPick) return
    // A plain, un-drilled list is just the collection or schema page again.
    if (
      pinTarget.kind === 'place' &&
      !state.within &&
      !state.q &&
      !x.hasSelection
    )
      return
    recordRecent(pinTarget)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [recentKey, recentLabel])

  const deleteStageId = useProgressId(confirmDelete)
  const deletePreview = useDeletePreview(
    confirmDelete && dataset
      ? selectionBody(
          allMatching
            ? { query: x.query, collection: dataset }
            : { ids: [...selected] },
        )
      : null,
    deleteStageId,
  )
  const deleteStage = useProgressWatch(
    deleteStageId,
    confirmDelete && deletePreview.isLoading,
  )

  function confirmBulkDelete() {
    const done = {
      onSuccess: () => {
        picked.clear()
        setConfirmDelete(false)
      },
    }
    if (allMatching) deleteMatching.mutate(x.query, done)
    else deleteMany.mutate([...selected], done)
  }

  // The top-level schemas: where a record can start. Levels come from record
  // counts, so a schema with no records yet has none, and without these there
  // would be no way to create the first of its kind. A collection holds
  // records of every schema.
  // What this person may do here: the controls stay, off, saying why.
  const { can, why } = usePermissions()
  const hasFeature = useHasFeature()
  const onRelease = hostRelease()
  const mayWrite = can('write_records', collection?.id)
  const mayDelete = can('delete', collection?.id)
  const starters = dataset ? (x.schemas ?? []).filter((s) => !s.parent_id) : []
  // At the top of a collection, the starters other than the one being listed.
  const otherStarters = x.rootId
    ? []
    : starters.filter((s) => s.name !== listed?.name)
  // Inside a record, what can be made under it: the schemas that are children
  // of its own, whether or not it has any yet (levels come from record counts,
  // so a recording with no selections lists nothing, and without these there
  // would be no way to add its first one).
  const childStarters =
    dataset && x.rootId && x.scopeSchema
      ? (x.schemas ?? []).filter(
          (s) => s.parent_id === x.scopeSchema!.id && s.name !== listed?.name,
        )
      : []

  // One way to create anything: a single New menu. What is being listed comes
  // first (under the record being browsed when that is its parent), then the
  // other places a record can start, then import.
  const newItems: MenuItem[] = dataset
    ? [
        ...(listed
          ? [
              {
                label: `New ${listedLabel.toLowerCase()}`,
                icon: Plus,
                to: newRecordHref,
              },
            ]
          : []),
        ...childStarters.map((s) => ({
          label: `New ${displayLabel(s.name, s.label).toLowerCase()}`,
          icon: Plus,
          to: `/collections/${dataset}/new?${new URLSearchParams({ schema: s.name, parent: x.rootId! })}`,
        })),
        ...otherStarters.map((s) => ({
          label: `New ${displayLabel(s.name, s.label).toLowerCase()}`,
          icon: Plus,
          to: `/collections/${dataset}/new?${new URLSearchParams({ schema: s.name })}`,
        })),
        // Inside a record there is no spreadsheet to put in: an import is of
        // records at the top of a collection.
        ...(x.rootId
          ? []
          : [
              {
                label: 'Import spreadsheet',
                icon: Upload,
                to: `/collections/${dataset}/import${
                  listed
                    ? `?${new URLSearchParams({ schema: listed.name })}`
                    : ''
                }`,
              },
            ]),
      ]
    : []
  const newMenu =
    !onPick &&
    newItems.length > 0 &&
    (mayWrite ? (
      <Menu
        items={newItems}
        trigger={({ open, toggle }) => (
          <Button
            variant="primary"
            size="sm"
            aria-haspopup="menu"
            aria-expanded={open}
            onClick={toggle}
          >
            <Plus size={14} /> New <ChevronDown size={14} />
          </Button>
        )}
      />
    ) : (
      <Button variant="primary" size="sm" disabled title={why('write_records')}>
        <Plus size={14} /> New <ChevronDown size={14} />
      </Button>
    ))

  // Which columns: a choice about the records, so it sits beside their count. A
  // list of every kind shows what every record has (no choice).
  const columnsButton = !allKinds && (
    <TriggerPopover
      label="Choose columns"
      align="right"
      panelClassName="w-[28rem] max-w-[90vw]"
      trigger={({ toggle, open }) => (
        <Button size="sm" onClick={toggle} aria-expanded={open}>
          <Columns3 size={14} /> Columns
          <span className="text-xs font-normal text-fg-muted">
            {x.columnNames.length} of {x.baseFields.length}
          </span>
        </Button>
      )}
    >
      <ColumnPicker
        columns={x.columnNames}
        // Remembered for this kind; the address stays as it was unless a
        // saved filter or a link named its own columns.
        onChange={(cols) => {
          x.rememberColumns(cols)
          if (x.cols) patch({ cols: null })
        }}
        baseFields={x.baseFields}
        joinable={x.joinable}
        extra={[{ name: OPEN_NOTES_FILTER, label: 'Open notes' }]}
        allowHideAll={false}
      />
      {(x.cols || x.columnsRemembered) && (
        <Button
          size="sm"
          variant="ghost"
          className="mt-2"
          onClick={() => {
            x.rememberColumns(null)
            if (x.cols) patch({ cols: null })
          }}
        >
          Reset to default columns
        </Button>
      )}
    </TriggerPopover>
  )

  const kindsInside = x.levels.filter((l) => (l.count ?? 0) > 0)

  const exportActions = (
    <FileAccessActions
      label="Export"
      selection={exportContext()}
      folderName={folderName}
      presets={canExportFiles ? exportPresets : []}
      scopeSchema={listedName ?? undefined}
      builderTo={builderHref}
      leading={chartItems}
    />
  )

  // Until the collection and its counts have answered, nothing is listed and
  // there is no New: a menu opened now would be replaced by the loaded one.
  if (!listed && !allKinds && (!x.countsLoaded || (dataset && !collection)))
    return <Skeleton className="h-32 w-full" />

  if (!listed && !allKinds && !x.page.isLoading && x.levels.length === 0) {
    // Levels come from record counts, so an empty collection has none and the
    // list's own "Add" button never renders -- offer the collection's own
    // top-level schemas here instead, or there is no way to create the first
    // record (a child schema needs a parent record, so it can't start one).
    return (
      <EmptyCollectionGuide
        collection={dataset ? collection : null}
        schemas={x.schemas ?? []}
        within={
          x.rootId && x.scopeSchema
            ? { id: x.rootId, schema: x.scopeSchema }
            : null
        }
        newMenu={newMenu}
        importHref={
          dataset && mayWrite && !x.rootId
            ? `/collections/${dataset}/import`
            : undefined
        }
        cannotAddSchema={
          can('change_structure') ? undefined : why('change_structure')
        }
      />
    )
  }

  const panelMode = panel && inside && !!listed && !aside
  const searchBox = (
    <div className="w-full sm:w-auto sm:min-w-[14rem] sm:max-w-xl sm:flex-1">
      <Field label="Search records" hideLabel>
        <Input
          type="search"
          value={searchInput}
          onChange={(e) => setSearchInput(e.target.value)}
          placeholder={
            showFiles
              ? 'Search files…'
              : `Search ${listedLabel.toLowerCase() || 'records'}…`
          }
          className="w-full"
        />
      </Field>
    </div>
  )
  const viewsBar = (
    <div className="flex flex-wrap items-start gap-2 max-sm:[&_button]:min-h-10 max-sm:[&_input]:min-h-10">
      <div className="w-full min-w-0 sm:w-auto sm:flex-1">
        {/* A saved filter belongs to one kind of record. */}
        {!allKinds && (
          <SavedViewBar
            views={x.views}
            activeView={x.activeView}
            modified={x.modified}
            hasSelection={x.hasSelection}
            onApply={openView}
            onClear={() =>
              patch({ view: null, filter: null, sort: [], cols: null })
            }
            onSave={() =>
              updateView.mutate({
                columns: x.columnNames,
                filter_tree: x.filter,
                sort: x.sort,
              })
            }
            onSaveAs={(name, done) =>
              createView.mutate(
                {
                  name,
                  columns: x.columnNames,
                  filter_tree: x.filter,
                  sort: x.sort,
                },
                {
                  onSuccess: (created) => {
                    done()
                    patch({ view: created.name })
                  },
                },
              )
            }
            onRename={(name, done) =>
              updateView.mutate(
                { rename: name },
                {
                  onSuccess: (updated) => {
                    done()
                    patch({ view: updated.name })
                  },
                },
              )
            }
            onDelete={(done) =>
              deleteView.mutate(x.activeView!.name, {
                onSuccess: () => {
                  done()
                  patch({ view: null })
                },
              })
            }
            filesLayout={hasFiles ? x.activeView?.files_layout : undefined}
            onFilesLayout={
              hasFiles && x.activeView
                ? (files_layout) => updateView.mutate({ files_layout })
                : undefined
            }
            pending={
              createView.isPending ||
              updateView.isPending ||
              deleteView.isPending
            }
            error={createView.error ?? updateView.error ?? deleteView.error}
          />
        )}
      </div>
    </div>
  )
  const filterControls = (
    <>
      {(listed || allKinds) && (
        <FilterControls
          wire={x.filter}
          fields={x.filterFields}
          listedSchema={listed?.name ?? ''}
          records={listed ? records : undefined}
          onChange={(filter) => patch({ filter })}
        />
      )}
      {x.ignoredConditions > 0 && (
        <p className="text-xs text-fg-muted">
          {pluralise(x.ignoredConditions, 'filter')} not used here
        </p>
      )}
    </>
  )

  return (
    <div>
      {chartsHost && chartsElement && createPortal(chartsElement, chartsHost)}
      {filterHost &&
        createPortal(
          <div className="space-y-2">
            {searchBox}
            {viewsBar}
            {filterControls}
          </div>,
          filterHost,
        )}
      <div className={`min-w-0 ${inside ? 'space-y-2' : 'space-y-3'}`}>
        {/* Under a record's own heading ("Inside this …") its name and the
            kind listed would only repeat it: the chips say the kind. */}
        {(!inside || !!state.within) && (
          <ScopeTrail items={trail} heading={listedLabel} />
        )}
        {/* Runs you started, under the heading and above the list. */}
        {!onPick && !runsBarOutside && <RunsBar />}
        {inside && kindsInside.length > 1 && !panelMode && (
          // What it contains, a kind at a time.
          <div
            className="flex flex-wrap items-center gap-2"
            aria-label="Kinds inside"
          >
            {kindsInside.map((l) => (
              <Chip
                key={l.schema.id}
                selected={l.schema.id === listed?.id}
                onClick={() => pickLevel(l.schema.name)}
              >
                {displayLabel(l.schema.name, l.schema.label)}
                <span className="text-xs font-normal opacity-70">
                  {(l.count ?? 0).toLocaleString()}
                </span>
              </Chip>
            ))}
          </div>
        )}

        {panelMode && (
          <>
            <div className="-mx-4 -mt-4 flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
              {kindsInside.length > 1 &&
                kindsInside.map((l) => (
                  <Chip
                    key={l.schema.id}
                    selected={l.schema.id === listed?.id}
                    onClick={() => pickLevel(l.schema.name)}
                  >
                    {displayLabel(l.schema.name, l.schema.label)}
                    <span className="text-xs font-normal opacity-70">
                      {(l.count ?? 0).toLocaleString()}
                    </span>
                  </Chip>
                ))}
              {kindsInside.length === 1 && (
                <Subheading as="h2" className="mr-1">
                  {displayLabel(
                    kindsInside[0].schema.name,
                    kindsInside[0].schema.label,
                  )}{' '}
                  <span className="font-normal text-fg-muted">
                    {(kindsInside[0].count ?? 0).toLocaleString()}
                  </span>
                </Subheading>
              )}
              <div className="ml-auto flex flex-wrap items-center gap-2">
                {columnsButton}
                {!chartsHost && (
                  // What the panel shows: the records, their charts, or both.
                  <SegmentedControl<ExplorerLayout>
                    size="sm"
                    label="Show"
                    value={layout}
                    options={[
                      { value: 'records', label: 'Records' },
                      { value: 'both', label: 'Both' },
                      { value: 'charts', label: 'Charts' },
                    ]}
                    onChange={setLayout}
                  />
                )}
                {toolbarActions}
                {newMenu}
              </div>
            </div>
            <div className="-mx-4 flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-border bg-canvas-subtle px-4 py-2">
              {searchBox}
              {viewsBar}
              {filterControls}
            </div>
          </>
        )}
        {!panelMode && (
          <>
            {/* On a phone the search has its own row, the buttons wrap below
            it, and every control is at least 40px tall. */}
            <div
              className={`flex flex-wrap items-center gap-2 max-sm:[&_button]:min-h-10 max-sm:[&_input]:min-h-10`}
            >
              {inside && kindsInside.length === 1 && (
                <Subheading as="h2" className="mr-1">
                  {displayLabel(
                    kindsInside[0].schema.name,
                    kindsInside[0].schema.label,
                  )}{' '}
                  <span className="font-normal text-fg-muted">
                    {(kindsInside[0].count ?? 0).toLocaleString()}
                  </span>
                </Subheading>
              )}
              {!filterHost && searchBox}
              {inside && listed && !aside && (
                <>
                  {columnsButton}
                  {!chartsHost && (
                    <Button
                      size="sm"
                      aria-pressed={!chartsHidden}
                      onClick={() =>
                        setLayout(chartsHidden ? 'both' : 'records')
                      }
                    >
                      <BarChart3 size={14} /> Charts
                    </Button>
                  )}
                  {!onPick && exportActions}
                </>
              )}
              <div className="ml-auto flex flex-wrap items-center gap-2">
                {toolbarActions}
                {/* The record's own page has its star. */}
                {pinTarget && !inside && !onPick && (
                  <PinButton
                    target={pinTarget}
                    noun={
                      pinTarget.saved
                        ? SAVED_KINDS[pinTarget.saved].word.toLowerCase()
                        : 'place'
                    }
                    size="md"
                  />
                )}
                {newMenu}
              </div>
            </div>

            {/* The view's own controls: which rows (saved filters and the conditions
            below), which columns, and Export of what that leaves. */}
            {!filterHost && (
              <div className="flex flex-wrap items-start gap-2">
                <div className="min-w-0 flex-1">{viewsBar}</div>
                {!(inside && listed && !aside) && (
                  <div className="flex flex-wrap items-center gap-2">
                    {!onPick && exportActions}
                  </div>
                )}
              </div>
            )}
            {filterHost && !(inside && listed && !aside) && (
              <div className="flex flex-wrap items-center gap-2">
                {!onPick && exportActions}
              </div>
            )}

            {!filterHost && filterControls}
          </>
        )}

        {(charts.building || charts.editing) && listed && !aside && (
          <NewChart
            // A fresh builder for each chart it is opened on.
            key={charts.editing?.id ?? 'new'}
            listed={listed}
            schemas={x.schemas}
            usable={charts.usable}
            kind={listedLabel}
            records={records}
            initial={charts.editing ?? undefined}
            onAdd={charts.keep}
            onCancel={() => charts.setOpen(null)}
          />
        )}
        {charts.open && listed && !aside && (
          <OpenChart
            chart={charts.open}
            title={chartTitle(
              charts.open,
              charts.usable,
              listedLabel,
              x.schemas,
            )}
            records={records}
            usable={charts.usable}
            onFilter={setFilter}
            onClose={() => charts.setOpen(null)}
          />
        )}

        {/* A rule sets the results apart from the filters above. */}
        <div className="flex items-start gap-2 border-t border-border pt-4">
          <div className="min-w-0 flex-1">
            <SplitPane
              storageKey="explorer.charts.width"
              label="Charts"
              // Inside a record the list is beside the fields: charts go above it.
              stack={inside}
              // Charts alone: the records step aside (the count stays above).
              sideOnly={chartsOnly && !aside}
              side={
                chartsHost || chartsHidden || aside || x.page.error
                  ? undefined
                  : chartsElement
              }
              main={
                <div className="min-w-0 space-y-3">
                  {!x.page.error && (
                    // The records' own heading: how many, and what is about them. It
                    // is level with the charts panel's heading beside it.
                    <div
                      className={`flex flex-wrap items-center gap-3 ${inside ? '' : 'min-h-9'}`}
                    >
                      {showFiles ? (
                        // The files of what is listed: an occasional job (moving,
                        // downloading), reached from the page's menu, not a peer of
                        // the records.
                        <Subheading as="h2">Files</Subheading>
                      ) : inside ? null : (
                        <p className="text-base" aria-live="polite">
                          <span className="font-semibold text-fg">
                            {total.toLocaleString()}
                          </span>{' '}
                          {inScope !== null && inScope !== total && (
                            <>of {inScope.toLocaleString()} </>
                          )}
                          {total === 1
                            ? listedLabel.toLowerCase()
                            : plural(listedLabel)}
                        </p>
                      )}
                      {listed && !!issuesFound && !showChecks && !showFiles && (
                        // A fact beside the count: nothing is shown when all is well.
                        <Button
                          size="sm"
                          variant="link"
                          onClick={() => setShow('checks')}
                        >
                          <AlertTriangle size={14} className="text-attention" />
                          {issuesFound.toLocaleString()}{' '}
                          {issuesFound === 1 ? 'problem' : 'problems'}
                        </Button>
                      )}
                      {/* Beside the count of the records whose columns they are. */}
                      {!aside && !chartsOnly && !inside && columnsButton}
                      {openNotes > 0 && !aside && (
                        // Clicking it lists them: the filter gains "has open notes".
                        <Button
                          size="sm"
                          variant="link"
                          onClick={() =>
                            patch({
                              filter: withCondition(x.filter, OPEN_NOTES),
                            })
                          }
                        >
                          <MessageSquare size={14} />
                          {openNotes.toLocaleString()}{' '}
                          {openNotes === 1 ? 'open note' : 'open notes'}
                        </Button>
                      )}
                      {(showChecks || showFiles) && (
                        <Button
                          size="sm"
                          variant="link"
                          onClick={() => setShow(null)}
                        >
                          Back to records
                        </Button>
                      )}
                      <div className="ml-auto flex items-center gap-2">
                        {chartsHidden && listed && !aside && !inside && (
                          // Folded away: the way back says what it opens, at
                          // the right-hand edge of the table.
                          <Button size="sm" onClick={() => setLayout('both')}>
                            <PanelRightOpen size={14} /> Charts
                          </Button>
                        )}
                      </div>
                    </div>
                  )}

                  {showChecks && listed ? (
                    <ChecksView
                      query={x.query}
                      collection={dataset}
                      listed={listed}
                      mayWrite={mayWrite}
                      cannotWrite={why('write_records')}
                      // The records: the condition added to the filter, listed, in one
                      // change to the address (as a summary's group).
                      onDrill={(where) =>
                        setParams((prev) => {
                          const out = applyExplorerPatch(prev, {
                            filter: withCondition(x.filter, where),
                          })
                          out.delete('show')
                          return out
                        })
                      }
                    />
                  ) : showFiles ? (
                    <FilesView
                      // The search box looks for files here (their names, and the
                      // records they sit under), not for the records listed above them.
                      // Inside a record, its own files are among "their files" too.
                      // With no record chosen and no filter, they are every file here
                      // (the collection's, or every collection's), whatever level the
                      // rail shows: a kind of record narrows only what is filtered.
                      selection={{
                        ...selectionFor(
                          {
                            ...x.query,
                            search: undefined,
                            schema:
                              x.query.within || x.filter
                                ? x.query.schema
                                : undefined,
                          },
                          dataset,
                          undefined,
                          undefined,
                          true,
                        ),
                        with_within: !!x.query.within,
                      }}
                      search={state.q || undefined}
                    />
                  ) : (
                    <>
                      {dataset && !onPick && (
                        <SelectionBar
                          selectedCount={selected.size}
                          pageCount={rows.length}
                          total={total}
                          allMatching={allMatching}
                          onSelectAllMatching={picked.selectAllMatching}
                          onDelete={() => setConfirmDelete(true)}
                          cannotDelete={mayDelete ? undefined : why('delete')}
                          deleting={
                            deleteMany.isPending || deleteMatching.isPending
                          }
                          actions={
                            <>
                              <FileAccessActions
                                selection={exportContext(
                                  allMatching ? undefined : [...selected],
                                )}
                                folderName={`${folderName}-selected`}
                                scopeSchema={listedName ?? undefined}
                                builderTo={builderHref}
                              />
                              {allKinds && (
                                // Edits and workflows are about one kind's fields.
                                <>
                                  <Button
                                    size="sm"
                                    disabled
                                    title={pickKind('run a workflow on them')}
                                  >
                                    Run workflow
                                  </Button>
                                  <Button
                                    size="sm"
                                    disabled
                                    title={pickKind('edit them together')}
                                  >
                                    Edit…
                                  </Button>
                                </>
                              )}
                              {dataset && !(allKinds && allMatching) && (
                                <BulkRunWorkflow
                                  workflows={runnable}
                                  selection={
                                    allMatching
                                      ? { query: x.query, collection: dataset }
                                      : { ids: [...selected] }
                                  }
                                  count={bulkCount}
                                />
                              )}
                              {listed &&
                                bulkEditableFields(listed).length > 0 && (
                                  <Button
                                    size="sm"
                                    disabled={!mayWrite}
                                    title={
                                      mayWrite
                                        ? undefined
                                        : why('write_records')
                                    }
                                    onClick={() => setEditing(true)}
                                  >
                                    Edit…
                                  </Button>
                                )}
                              {hasFeature('releases') && onRelease && (
                                <Button
                                  size="sm"
                                  disabled={
                                    !can('release') || (allKinds && allMatching)
                                  }
                                  title={
                                    allKinds && allMatching
                                      ? pickKind(
                                          'release every matching record',
                                        )
                                      : can('release')
                                        ? 'Freeze these records, with the files they cite, as a citable release'
                                        : why('release')
                                  }
                                  onClick={() =>
                                    onRelease(
                                      allMatching
                                        ? {
                                            query: queryBody(
                                              { ...x.query, sort: undefined },
                                              dataset,
                                            ),
                                          }
                                        : { records: [...selected] },
                                    )
                                  }
                                >
                                  Release these…
                                </Button>
                              )}
                              {(listed || allKinds) && (
                                // Moving takes the records out of this collection, so
                                // it asks for the same permission as deleting here.
                                <Button
                                  size="sm"
                                  disabled={!mayDelete}
                                  title={mayDelete ? undefined : why('delete')}
                                  onClick={() => setMoving(true)}
                                >
                                  Move to…
                                </Button>
                              )}
                            </>
                          }
                        />
                      )}

                      {x.page.error ? (
                        // In place of the rows only: the filters and search stay editable,
                        // since a bad one is usually what caused this.
                        <div className="space-y-2">
                          <ErrorState message={errorMessage(x.page.error)} />
                          {(x.hasSelection || state.q) && (
                            <Button
                              size="sm"
                              onClick={() =>
                                patch({
                                  filter: null,
                                  sort: [],
                                  cols: null,
                                  view: null,
                                  q: '',
                                })
                              }
                            >
                              Reset
                            </Button>
                          )}
                        </div>
                      ) : x.page.isLoading ? (
                        <TableSkeleton
                          columns={['w-8', 'w-24', 'w-32', 'w-32', 'w-24']}
                          rows={8}
                        />
                      ) : rows.length === 0 ? (
                        <EmptyState
                          title={`No ${listedLabel.toLowerCase()} match`}
                          message={
                            state.q || x.filter
                              ? 'Try removing a filter or clearing the search.'
                              : 'Nothing here yet.'
                          }
                        />
                      ) : (
                        <div aria-busy={x.page.isFetching}>
                          <RecordsTable
                            columns={columns}
                            rows={rows}
                            schemas={x.schemas}
                            recordLink={
                              onPick
                                ? undefined
                                : (r) =>
                                    openNotesView
                                      ? `/records/${r.id}?tab=notes`
                                      : `/records/${r.id}`
                            }
                            onRowClick={onPick}
                            idHeader={allKinds ? 'Name' : undefined}
                            showAddedColumn={!allKinds}
                            sort={sort}
                            onSortChange={toggleSort}
                            selection={
                              dataset && !onPick ? picked.table : undefined
                            }
                            totals={
                              !inside && totalsAsk.length > 0 && totals.data
                                ? {
                                    label: `All ${total.toLocaleString()}`,
                                    cells: totalsCells(
                                      x.columnNames,
                                      totals.data,
                                    ),
                                  }
                                : undefined
                            }
                            trailing={
                              onPick
                                ? {
                                    header: '',
                                    render: (row) => (
                                      <Button
                                        size="sm"
                                        onClick={() => onPick(row)}
                                        aria-label={`${pickLabel}: ${row.natural_name ?? row.id.slice(0, 8)}`}
                                      >
                                        {pickLabel}
                                      </Button>
                                    ),
                                  }
                                : {
                                    header: 'Contains',
                                    render: (row) => (
                                      <DrillLinks
                                        counts={row.child_counts}
                                        byName={x.byName}
                                        onDrill={(child) => drill(row, child)}
                                      />
                                    ),
                                  }
                            }
                          />
                          <Pagination
                            page={state.page}
                            pageSize={state.pageSize}
                            total={total}
                            onPage={(page) => patch({ page })}
                            onPageSize={(pageSize) => patch({ pageSize })}
                          />
                        </div>
                      )}
                    </>
                  )}
                </div>
              }
            />
          </div>
        </div>
      </div>

      {moving && dataset && (listed || allKinds) && (
        <MoveRecordsDialog
          selection={
            allMatching
              ? { query: x.query, collection: dataset }
              : { ids: [...selected] }
          }
          count={bulkCount}
          listed={listed}
          schemas={x.schemas}
          from={dataset}
          onClose={() => setMoving(false)}
          onMoved={picked.clear}
        />
      )}

      {editing && dataset && listed && (
        <BulkEditDialog
          selection={
            allMatching
              ? { query: x.query, collection: dataset }
              : { ids: [...selected] }
          }
          count={bulkCount}
          listed={listed}
          onClose={() => setEditing(false)}
          onDone={picked.clear}
        />
      )}

      {confirmDelete && (
        <ConfirmDialog
          title={`Delete ${pluralise(bulkCount, listedLabel.toLowerCase())}`}
          body={
            <>
              {deletePreview.isLoading && (
                <span className="block">
                  <StagingProgress progress={deleteStage} />
                </span>
              )}
              {deletePreview.data && deletePreview.data.cascading > 0 && (
                <span className="block">
                  {pluralise(deletePreview.data.cascading, 'record')} beneath{' '}
                  {deletePreview.data.cascading === 1 ? 'it goes' : 'them go'}{' '}
                  too.
                </span>
              )}
              <span
                className={
                  deletePreview.isLoading || deletePreview.data?.cascading
                    ? 'mt-2 block'
                    : 'block'
                }
              >
                You can restore them from Recently Deleted.
              </span>
            </>
          }
          confirmLabel={`Delete ${bulkCount.toLocaleString()}`}
          variant="danger"
          confirmDisabled={!deletePreview.data}
          warning={
            deleteMany.error || deleteMatching.error
              ? errorMessage(deleteMany.error ?? deleteMatching.error)
              : undefined
          }
          isPending={deleteMany.isPending || deleteMatching.isPending}
          onConfirm={confirmBulkDelete}
          onClose={() => setConfirmDelete(false)}
        />
      )}
    </div>
  )
}
