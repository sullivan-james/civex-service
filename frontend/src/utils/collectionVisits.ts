/**
 * Which collections get opened most, kept in this browser (civex has no user
 * accounts to attach it to): a visit count and last-visit time per
 * collection name. The nav shows the top few, so the collections someone
 * actually works in are one click away.
 */

import { projectKey } from './host'
import { keep, kept } from './kept'

export const visitsKey = () => projectKey('civex.collectionVisits')

export interface CollectionVisit {
  count: number
  /** ms since epoch. */
  last: number
}

export type CollectionVisits = Record<string, CollectionVisit>

/** The stored visits, dropping anything malformed. */
export function parseVisits(raw: string | null): CollectionVisits {
  try {
    const parsed = JSON.parse(raw ?? '{}')
    if (!parsed || typeof parsed !== 'object') return {}
    const visits: CollectionVisits = {}
    for (const [name, v] of Object.entries(parsed)) {
      const { count, last } = (v ?? {}) as Partial<CollectionVisit>
      if (Number.isFinite(count) && Number.isFinite(last))
        visits[name] = { count: count as number, last: last as number }
    }
    return visits
  } catch {
    return {}
  }
}

/** Counts one more visit to `name`, for the nav's "most used" list. */
export function recordVisit(name: string): void {
  const visits = parseVisits(kept(visitsKey()))
  visits[name] = { count: (visits[name]?.count ?? 0) + 1, last: Date.now() }
  keep(visitsKey(), JSON.stringify(visits))
}

/** Up to `limit` of `names`, most-visited first (ties: most recent first).
 * Collections never visited fill any remaining places in their given order,
 * so a fresh install still shows something. */
export function topCollections(
  visits: CollectionVisits,
  names: string[],
  limit: number,
): string[] {
  const visited = names
    .filter((n) => visits[n])
    .sort(
      (a, b) =>
        visits[b].count - visits[a].count || visits[b].last - visits[a].last,
    )
  const unvisited = names.filter((n) => !visits[n])
  return [...visited, ...unvisited].slice(0, limit)
}
