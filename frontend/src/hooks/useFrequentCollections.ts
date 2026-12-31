import { useMemo, useSyncExternalStore } from 'react'
import { useCollections } from './useCollections'
import {
  parseVisits,
  topCollections,
  visitsKey,
} from '../utils/collectionVisits'
import { kept, onKept } from '../utils/kept'

export { recordVisit as recordCollectionVisit } from '../utils/collectionVisits'

/** The collections opened most often in this browser (see
 * utils/collectionVisits), for the nav. Refreshes when a collection is
 * opened here or in another tab. */
export function useFrequentCollections(limit = 5) {
  const { data: collections } = useCollections()
  const visits = useSyncExternalStore(onKept, () => kept(visitsKey()))
  return useMemo(() => {
    const byName = new Map((collections ?? []).map((c) => [c.name, c]))
    return topCollections(parseVisits(visits), [...byName.keys()], limit).map(
      (name) => byName.get(name)!,
    )
  }, [collections, visits, limit])
}
