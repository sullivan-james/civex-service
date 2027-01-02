import { useCallback, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router'
import {
  applyAnalyticsFilterPatch,
  clearAnalyticsFilters,
  parseAnalyticsFilters,
  type AnalyticsFiltersState,
} from '../utils/analyticsFilters'

export interface UseAnalyticsFiltersResult {
  filters: AnalyticsFiltersState
  setFilters: (patch: Partial<AnalyticsFiltersState>) => void
  resetFilters: () => void
}

/** URL-synced analytics filter state -- every widget on the analytics page
 * calls this instead of receiving filters as props, so a filter change
 * (which updates the querystring) re-renders every mounted widget without
 * prop drilling. Unset filters fall back to sensible defaults (last 30
 * days, all datasets) rather than being written into the URL, so a
 * bookmarked default view stays relative to "now" instead of freezing to
 * the date it was first opened. */
export function useAnalyticsFilters(): UseAnalyticsFiltersResult {
  const [searchParams, setSearchParams] = useSearchParams()

  // "Now" is read once per visit. Read again on each change of the address
  // (opening a chart, picking a collection), the default range would move by
  // a moment and every widget would load again for the same view.
  const [now] = useState(() => new Date())
  const filters = useMemo(
    () => parseAnalyticsFilters(searchParams, now),
    [searchParams, now],
  )

  const setFilters = useCallback(
    (patch: Partial<AnalyticsFiltersState>) => {
      setSearchParams((prev) => applyAnalyticsFilterPatch(prev, patch), {
        replace: true,
      })
    },
    [setSearchParams],
  )

  const resetFilters = useCallback(() => {
    setSearchParams((prev) => clearAnalyticsFilters(prev), { replace: true })
  }, [setSearchParams])

  return { filters, setFilters, resetFilters }
}
