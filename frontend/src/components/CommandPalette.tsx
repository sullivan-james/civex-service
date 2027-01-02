import { useDebouncedValue } from '../hooks/useDebouncedValue'
import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router'
import { useQuery } from '@tanstack/react-query'
import { recordsApi, type CivexRecord } from '../api/records'
import { useCollections } from '../hooks/useCollections'
import { usePins, useRecents } from '../hooks/usePins'
import { TargetLabel } from './TargetLabel'
import { useHasFeature } from '../hooks/useFeatures'
import { useSchemas } from '../hooks/useSchemas'
import { useAllViews } from '../hooks/useViews'
import { buildGroups } from '../utils/paletteSearch'
import {
  collectionTarget,
  placeTarget,
  recordTarget,
  viewTarget,
  exportTarget,
} from '../utils/navTargets'
import type { NavTarget } from '../utils/pins'
import { displayLabel } from '../utils/naming'
import { errorMessage } from '../lib/errors'
import { PIN_ICONS } from './pinIcons'
import { SAVED_KINDS } from '../utils/savedKinds'
import { useAllExports } from '../hooks/useExportDefinitions'
import { IconButton } from './ui/IconButton'
import { Modal, ModalHeader } from './ui/Modal'
import { Search, Star } from './ui/icons'

const MIN_RECORD_QUERY = 2
const NO_RECORDS: CivexRecord[] = []

/** Ctrl+K: jump to a collection, schema, saved filter, record or place by
 * typing; with nothing typed, the pinned and recent things. A star on any
 * result pins it. Mounted only while open, so its queries run only then. */
export function CommandPalette({ onClose }: { onClose: () => void }) {
  const navigate = useNavigate()
  const listId = useId()
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)
  const listRef = useRef<HTMLDivElement>(null)

  const { pins, isPinned, toggle } = usePins()
  const recents = useRecents()
  const { data: collections } = useCollections()
  const { data: schemas } = useSchemas()
  const { data: views } = useAllViews()
  const { data: exportDefs } = useAllExports()

  // One request for records of every schema and collection, once the
  // person has paused typing.
  const recordQuery = useDebouncedValue(query.trim(), 250)
  const recordSearch = useQuery({
    queryKey: ['palette-records', recordQuery],
    queryFn: () => recordsApi.search(recordQuery, 8),
    enabled: recordQuery.length >= MIN_RECORD_QUERY,
    staleTime: 10_000,
  })
  const foundRecords = recordSearch.data ?? NO_RECORDS

  const has = useHasFeature()
  const dials = has('remote_dial')
  const importsFolders = has('server_path_import')
  const groups = useMemo(
    () =>
      buildGroups(query, {
        pins,
        recents,
        collections: (collections ?? []).map(collectionTarget),
        schemas: (schemas ?? []).map((s) => ({
          ...placeTarget(
            `/schemas/${s.id}/records`,
            displayLabel(s.name, s.label),
            'Schema',
          ),
        })),
        views: (views ?? []).map((v) =>
          viewTarget({ id: v.schema_id, name: v.schema_name }, v.name),
        ),
        exports: (exportDefs ?? []).map(exportTarget),
        actions: [
          ...(importsFolders
            ? [
                placeTarget(
                  '/import-files',
                  'Import files',
                  'folder, drive, bring in',
                ),
              ]
            : []),
          ...(dials
            ? [
                placeTarget(
                  '/connect',
                  'Connect to a server',
                  'sync, remote, clone',
                ),
              ]
            : []),
        ],
        records:
          recordQuery.length >= MIN_RECORD_QUERY
            ? foundRecords.map(recordTarget)
            : [],
      }),
    [
      query,
      importsFolders,
      pins,
      recents,
      collections,
      schemas,
      views,
      exportDefs,
      dials,
      recordQuery,
      foundRecords,
    ],
  )
  const flat = groups.flatMap((g) => g.items)

  // A new result set starts at its first row.
  const [seenSet, setSeenSet] = useState('')
  const setKey = flat.map((t) => t.key).join('|')
  if (setKey !== seenSet) {
    setSeenSet(setKey)
    setActive(0)
  }

  useEffect(() => {
    listRef.current
      ?.querySelector('[aria-selected="true"]')
      ?.scrollIntoView?.({ block: 'nearest' })
  }, [active, setKey])

  function open(target: NavTarget) {
    onClose()
    navigate(target.to)
  }

  function onKeyDown(e: React.KeyboardEvent) {
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      setActive((i) => Math.min(i + 1, flat.length - 1))
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      setActive((i) => Math.max(i - 1, 0))
    } else if (e.key === 'Enter' && flat[active]) {
      e.preventDefault()
      open(flat[active])
    }
  }

  // Also while the typing has not paused yet: nothing has been asked for it.
  const searching =
    recordSearch.isFetching ||
    (query.trim().length >= MIN_RECORD_QUERY && recordQuery !== query.trim())
  const failed = recordSearch.isError && !searching
  const said = !query.trim()
    ? 'Nothing pinned or opened yet. Start typing to search.'
    : searching
      ? 'Searching…'
      : failed
        ? `Records couldn’t be searched: ${errorMessage(recordSearch.error)}`
        : `Nothing matches “${query.trim()}”.`
  return (
    <Modal onClose={onClose} size="lg" className="self-start sm:mt-[10vh]">
      <ModalHeader onClose={onClose}>Jump to</ModalHeader>
      <div className="flex items-center gap-3 border-b border-border px-4 py-3">
        <Search size={16} className="shrink-0 text-fg-subtle" aria-hidden />
        <input
          autoFocus
          role="combobox"
          aria-autocomplete="list"
          aria-expanded={flat.length > 0}
          aria-controls={listId}
          aria-activedescendant={
            flat[active] ? `${listId}-${active}` : undefined
          }
          aria-label="Jump to a collection, schema, filter or record"
          placeholder="Jump to a collection, schema, filter or record…"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={onKeyDown}
          className="min-w-0 flex-1 bg-transparent text-sm text-fg outline-none placeholder:text-fg-subtle"
        />
        <kbd className="rounded-md border border-border px-1.5 text-xs text-fg-muted">
          Esc
        </kbd>
      </div>
      {/* Beside the list, which may hold only its options. */}
      <div role="status">
        {(groups.length === 0 || failed) && (
          <p className="px-4 py-6 text-center text-sm text-fg-muted">{said}</p>
        )}
      </div>
      <div
        ref={listRef}
        id={listId}
        role="listbox"
        aria-label="Results"
        className="max-h-[60dvh] overflow-y-auto py-2 empty:hidden"
      >
        {groups.map((group) => (
          <div key={group.heading} role="group" aria-label={group.heading}>
            <div className="px-4 pb-1 pt-2 text-xs font-semibold uppercase tracking-wider text-fg-subtle">
              {group.heading}
            </div>
            {group.items.map((item) => {
              const i = flat.indexOf(item)
              const Icon = item.saved
                ? SAVED_KINDS[item.saved].icon
                : PIN_ICONS[item.kind]
              const pinned = isPinned(item.key)
              return (
                <div
                  key={item.key}
                  id={`${listId}-${i}`}
                  role="option"
                  aria-selected={i === active}
                  onMouseMove={() => setActive(i)}
                  onClick={() => open(item)}
                  className={`flex cursor-pointer items-center gap-3 px-4 py-1.5 text-sm ${
                    i === active ? 'bg-accent-subtle' : ''
                  }`}
                >
                  <Icon
                    size={16}
                    className="shrink-0 text-fg-subtle"
                    aria-hidden="true"
                  />
                  <span className="min-w-0 truncate font-medium text-fg">
                    <TargetLabel target={item} />
                  </span>
                  {item.saved && (
                    <span className="shrink-0 text-xs text-fg-muted">
                      {SAVED_KINDS[item.saved].word}
                    </span>
                  )}
                  {item.context && (
                    <span className="truncate text-xs text-fg-subtle">
                      {item.context}
                    </span>
                  )}
                  <IconButton
                    icon={Star}
                    tabIndex={-1}
                    className={`ml-auto ${pinned ? '!text-accent' : ''}`}
                    aria-label={
                      pinned ? `Unpin ${item.label}` : `Pin ${item.label}`
                    }
                    aria-pressed={pinned}
                    iconProps={{ fill: pinned ? 'currentColor' : 'none' }}
                    onClick={(e) => {
                      e.stopPropagation()
                      toggle(item)
                    }}
                  />
                </div>
              )
            })}
          </div>
        ))}
      </div>
    </Modal>
  )
}
