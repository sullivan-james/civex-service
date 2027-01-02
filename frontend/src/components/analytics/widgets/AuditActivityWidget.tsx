import { useMemo } from 'react'
import { useAuditEventCounts } from '../../../hooks/useAnalytics'
import type { AnalyticsFiltersState } from '../../../utils/analyticsFilters'
import { auditActivitySeries } from '../aggregate'
import { TimeSeriesChart, type TimeSeriesSeries } from '../TimeSeriesChart'
import { ChartNumbers } from '../ChartNumbers'
import { formatCompactNumber, timeSeriesNumbers } from '../format'
import { WidgetCard } from '../WidgetCard'

const ACTION_LABELS: Record<string, string> = {
  create: 'Create',
  update: 'Update',
  delete: 'Delete',
  purge: 'Purge',
}

export interface AuditActivityWidgetProps {
  filters: AnalyticsFiltersState
}

/** Audit event volume over time, from `AuditLog` -- one series per action
 * (create/update/delete/purge) rather than a single combined line, so the
 * mix of activity is visible, not just its total. Responds to the shared
 * date range plus the `entityType`/`action` filters. `AuditLog` carries no
 * actor/user field, so per-user attribution isn't available here -- out of
 * scope until auth/multi-user tracking lands. */
export function AuditActivityWidget({ filters }: AuditActivityWidgetProps) {
  const query = useAuditEventCounts(filters)
  const data = query.data

  const { series, actions, total } = useMemo(
    () => auditActivitySeries(data?.items ?? []),
    [data],
  )

  const chartSeries: TimeSeriesSeries[] = actions.map((action) => ({
    key: action,
    label: ACTION_LABELS[action] ?? action,
  }))

  return (
    <WidgetCard
      title="Activity over time"
      description="Audit events by action, this range -- no per-user breakdown (AuditLog has no actor field)"
      query={query}
      empty={
        total === 0 && {
          title: 'No activity yet',
          message:
            'Audit events will chart here once records, schemas, or datasets change in this range.',
        }
      }
    >
      <TimeSeriesChart
        data={series}
        series={chartSeries}
        variant="line"
        formatValue={formatCompactNumber}
      />
      <ChartNumbers
        label="Activity over time"
        rows={timeSeriesNumbers(series, chartSeries, formatCompactNumber)}
      />
    </WidgetCard>
  )
}
