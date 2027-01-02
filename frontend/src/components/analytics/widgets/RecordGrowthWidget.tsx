import { useMemo } from 'react'
import { useRecordGrowth } from '../../../hooks/useAnalytics'
import type { AnalyticsFiltersState } from '../../../utils/analyticsFilters'
import { recordGrowthSeries } from '../aggregate'
import { TimeSeriesChart } from '../TimeSeriesChart'
import { StatTile } from '../StatTile'
import { ChartNumbers } from '../ChartNumbers'
import { formatCompactNumber, timeSeriesNumbers } from '../format'
import { WidgetCard } from '../WidgetCard'

export interface RecordGrowthWidgetProps {
  filters: AnalyticsFiltersState
}

/** Record creation counts over time, from `Record.created_at` -- one line
 * per dataset/schema combo left in range by the shared filter bar, so
 * narrowing to a single dataset or schema collapses it to a single trend. */
export function RecordGrowthWidget({ filters }: RecordGrowthWidgetProps) {
  const query = useRecordGrowth(filters)
  const data = query.data

  const { series, seriesKeys, total } = useMemo(
    () => recordGrowthSeries(data?.items ?? []),
    [data],
  )

  return (
    <WidgetCard
      title="Record growth"
      description="New records over time, by collection and schema"
      viewRunsTo="/collections"
      viewRunsLabel="View collections"
      query={query}
      empty={
        series.length === 0 && {
          title: 'No records yet',
          message:
            'Record creation will chart here once records are added in this range.',
        }
      }
    >
      <StatTile label="New records" value={formatCompactNumber(total)} />
      <TimeSeriesChart
        data={series}
        series={seriesKeys}
        formatValue={formatCompactNumber}
      />
      <ChartNumbers
        label="Record growth"
        rows={timeSeriesNumbers(series, seriesKeys, formatCompactNumber)}
      />
    </WidgetCard>
  )
}
