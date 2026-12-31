import { useQuery } from '@tanstack/react-query'
import { analyticsApi } from '../api/analytics'
import type { AnalyticsFiltersState } from '../utils/analyticsFilters'

/** A hook that asks one of these questions of what a filter covers. */
function analytics<T>(
  name: string,
  ask: (filters: AnalyticsFiltersState) => Promise<T>,
) {
  return function useAnalytics(filters: AnalyticsFiltersState) {
    return useQuery({
      queryKey: ['analytics', name, filters],
      queryFn: () => ask(filters),
    })
  }
}

export const useRecordCounts = analytics('records', analyticsApi.recordCounts)
export const useRecordGrowth = analytics('growth', analyticsApi.recordGrowth)
export const useJobStatusCounts = analytics(
  'status',
  analyticsApi.jobStatusCounts,
)
export const useJobDurationStats = analytics(
  'duration',
  analyticsApi.jobDurationStats,
)
export const useStepFailureCounts = analytics(
  'failures',
  analyticsApi.stepFailureCounts,
)
export const useJobTriggerBreakdown = analytics(
  'triggers',
  analyticsApi.jobTriggerBreakdown,
)
export const useAuditEventCounts = analytics(
  'audit',
  analyticsApi.auditEventCounts,
)
