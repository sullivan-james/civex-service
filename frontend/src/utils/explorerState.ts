/**
 * Everything the record explorer shows is a function of this state, and all
 * of it lives in the URL: a list is linkable, survives a refresh, and "back"
 * undoes a drill-down. Unset values are left out of the querystring so a
 * bookmarked default stays a default.
 */

import { decodeSort, encodeSort, type SortEntry } from '../api/query'
import type { View } from '../api/views'
import type { FilterTreeWire } from './filterTree'
import { asksForOpenNotes } from './notes'

export interface ExplorerState {
  /** Schema whose records are listed; null = the first level with records. */
  schema: string | null
  /** Record whose descendants are listed; null = the explorer's own scope. */
  within: string | null
  q: string
  /** The one field `q` looks in; null = every searchable field. */
  qin: string | null
  filter: FilterTreeWire | null
  sort: SortEntry[]
  /** Chosen columns; null = the schema's default columns. */
  cols: string[] | null
  /** Saved view the selection started from (or was saved as). */
  view: string | null
  /** 0-based. */
  page: number
  pageSize: number
}

export const DEFAULT_PAGE_SIZE = 50

/** `schema=*` in the address: every kind of record at once. */
export const ALL_KINDS = '*'

/** Whether the explorer lists every kind of record at once: chosen
 * (`schema=*`), or, on the All records tab (no collection, no record) with
 * no kind chosen, when it asks for records with open notes (they may be on
 * any kind). A locked kind never is. */
export function listsAllKinds(
  state: Pick<ExplorerState, 'schema' | 'within' | 'filter'>,
  scope: { collection?: string; record?: string | null; locked?: boolean },
): boolean {
  if (scope.locked) return false
  if (state.schema === ALL_KINDS) return true
  return (
    !state.schema &&
    !scope.collection &&
    !scope.record &&
    !state.within &&
    asksForOpenNotes(state.filter)
  )
}

/** The columns a list of every kind shows: what every record has (its name
 * is the first column of every list). */
export const ALL_KINDS_COLUMNS = ['@kind', '@collection', '@updated_at']

/** Whether `v` has the shape of a filter: a condition naming a field and an
 * operator, or an `and`/`or` list of such. The address is typed and pasted by
 * people: anything else there (`{}`, a list, `{"and": "x"}`) would break
 * whatever reads the tree. */
function isFilterWire(v: unknown): v is FilterTreeWire {
  if (!v || typeof v !== 'object' || Array.isArray(v)) return false
  const node = v as Record<string, unknown>
  if ('and' in node || 'or' in node) {
    const children = 'and' in node ? node.and : node.or
    return Array.isArray(children) && children.every(isFilterWire)
  }
  return typeof node.field === 'string' && typeof node.op === 'string'
}

function parseFilter(raw: string | null): FilterTreeWire | null {
  if (!raw) return null
  try {
    const parsed: unknown = JSON.parse(raw)
    return isFilterWire(parsed) ? parsed : null
  } catch {
    return null
  }
}

function positiveInt(raw: string | null): number | null {
  const n = raw == null ? NaN : Number(raw)
  return Number.isInteger(n) && n > 0 ? n : null
}

export function parseExplorerState(sp: URLSearchParams): ExplorerState {
  return {
    schema: sp.get('schema') || null,
    within: sp.get('within') || null,
    q: sp.get('q') ?? '',
    qin: sp.get('qin') || null,
    filter: parseFilter(sp.get('filter')),
    sort: sp
      .getAll('sort')
      .map(decodeSort)
      .filter((s): s is SortEntry => s !== null),
    cols: sp.get('cols') ? sp.get('cols')!.split(',').filter(Boolean) : null,
    view: sp.get('view') || null,
    page: (positiveInt(sp.get('page')) ?? 1) - 1,
    pageSize: positiveInt(sp.get('size')) ?? DEFAULT_PAGE_SIZE,
  }
}

/** Anything that changes *which* records match sends the list back to page 1. */
const RESETS_PAGE: (keyof ExplorerState)[] = [
  'schema',
  'within',
  'q',
  'qin',
  'filter',
  'sort',
  'view',
  'pageSize',
]

/** The querystring after applying `patch` to `prev`, leaving unrelated
 * params (e.g. a host page's own) untouched. */
export function applyExplorerPatch(
  prev: URLSearchParams,
  patch: Partial<ExplorerState>,
): URLSearchParams {
  const next: ExplorerState = { ...parseExplorerState(prev), ...patch }
  if (!('page' in patch) && RESETS_PAGE.some((k) => k in patch)) next.page = 0

  const out = new URLSearchParams(prev)
  for (const key of [
    'schema',
    'within',
    'q',
    'qin',
    'filter',
    'sort',
    'cols',
    'view',
    'page',
    'size',
  ])
    out.delete(key)
  if (next.schema) out.set('schema', next.schema)
  if (next.within) out.set('within', next.within)
  if (next.q) out.set('q', next.q)
  if (next.qin) out.set('qin', next.qin)
  if (next.filter) out.set('filter', JSON.stringify(next.filter))
  next.sort.forEach((s) => out.append('sort', encodeSort(s)))
  if (next.cols) out.set('cols', next.cols.join(','))
  if (next.view) out.set('view', next.view)
  if (next.page > 0) out.set('page', String(next.page + 1))
  if (next.pageSize !== DEFAULT_PAGE_SIZE)
    out.set('size', String(next.pageSize))
  return out
}

/** Whether two filter trees are the same selection, ignoring key order. */
export function sameFilter(
  a: FilterTreeWire | null,
  b: FilterTreeWire | null,
): boolean {
  const canon = (v: unknown): unknown =>
    Array.isArray(v)
      ? v.map(canon)
      : v && typeof v === 'object'
        ? Object.fromEntries(
            Object.entries(v as Record<string, unknown>)
              .sort(([x], [y]) => x.localeCompare(y))
              .map(([k, val]) => [k, canon(val)]),
          )
        : v
  return JSON.stringify(canon(a)) === JSON.stringify(canon(b))
}

/** The state a saved view stands for: its filter, sort and columns (none
 * saved = the schema's default columns). */
export function viewPatch(view: View): Partial<ExplorerState> {
  return {
    view: view.name,
    filter: view.filter_tree,
    sort: view.sort,
    cols: view.columns.length > 0 ? view.columns : null,
  }
}

/** Whether the current selection is exactly what `view` saved -- when it
 * isn't, the view is "modified" and can be saved over or saved as new. */
export function selectionMatchesView(
  state: ExplorerState,
  view: View,
  defaultColumns: string[],
): boolean {
  const cols = state.cols ?? defaultColumns
  const viewCols = view.columns.length > 0 ? view.columns : defaultColumns
  return (
    sameFilter(state.filter, view.filter_tree) &&
    JSON.stringify(state.sort) === JSON.stringify(view.sort) &&
    JSON.stringify(cols) === JSON.stringify(viewCols)
  )
}

/** Where a schema's records are browsed across collections, optionally
 * opened on one of its saved views. */
export function schemaRecordsPath(schemaId: string, view?: string): string {
  return `/schemas/${schemaId}/records${view ? `?view=${encodeURIComponent(view)}` : ''}`
}
