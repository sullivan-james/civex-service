import { useCallback, useMemo, useSyncExternalStore } from 'react'
import { kept, onKept } from '../utils/kept'
import {
  pinsKey,
  recentsKey,
  parseTargets,
  togglePin,
  type NavTarget,
} from '../utils/pins'

export { recordRecent } from '../utils/pins'

/** The stored list, refreshed when it changes here or in another tab. The
 * raw string is the snapshot (stable between changes); parsing is memoised
 * on it. */
function useStoredTargets(key: string): NavTarget[] {
  const raw = useSyncExternalStore(onKept, () => kept(key))
  return useMemo(() => parseTargets(raw), [raw])
}

export function usePins() {
  const pins = useStoredTargets(pinsKey())
  const isPinned = useCallback(
    (key: string) => pins.some((p) => p.key === key),
    [pins],
  )
  return { pins, toggle: togglePin, isPinned }
}

export function useRecents(): NavTarget[] {
  return useStoredTargets(recentsKey())
}
