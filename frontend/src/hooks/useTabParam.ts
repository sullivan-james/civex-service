import { useCallback } from 'react'
import { useSearchParams, type To } from 'react-router'

/** Keeps the selected tab in the address (`?tab=`) so it can be linked to and
 * survives reload. The default tab leaves the address clean and any other
 * query parameters are kept. The third value is each tab's address, for
 * `TabNav`'s `hrefFor`, so a tab opens in a new browser tab too. */
export function useTabParam<T extends string>(
  tabs: readonly { id: T }[],
  defaultTab: T,
  key = 'tab',
): [T, (next: T) => void, (id: T) => To] {
  const [params, setParams] = useSearchParams()
  const raw = params.get(key)
  const value = tabs.find((t) => t.id === raw)?.id ?? defaultTab
  const withTab = useCallback(
    (prev: URLSearchParams, next: T) => {
      const out = new URLSearchParams(prev)
      if (next === defaultTab) out.delete(key)
      else out.set(key, next)
      return out
    },
    [defaultTab, key],
  )
  const set = useCallback(
    (next: T) =>
      setParams(
        (prev) => withTab(prev, next),
        // A tab is a place of its own: Back returns to the previous tab.
      ),
    [setParams, withTab],
  )
  const hrefFor = useCallback(
    (id: T): To => {
      const search = withTab(params, id).toString()
      return { search: search ? `?${search}` : '' }
    },
    [params, withTab],
  )
  return [value, set, hrefFor]
}
