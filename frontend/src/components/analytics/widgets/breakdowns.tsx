import {
  useAuditEventCounts,
  useJobTriggerBreakdown,
  useRecordCounts,
  useStepFailureCounts,
} from '../../../hooks/useAnalytics'
import type { AnalyticsFiltersState } from '../../../utils/analyticsFilters'
import {
  sumAuditByEntityType,
  sumFailuresByStep,
  sumRecordCountsBySchema,
} from '../aggregate'
import { BarBreakdown, type BarBreakdownDatum } from '../BarBreakdown'
import { ChartNumbers } from '../ChartNumbers'
import { barNumbers, formatCompactNumber } from '../format'
import { WidgetCard, type WidgetCardProps } from '../WidgetCard'

interface Props {
  filters: AnalyticsFiltersState
}

/** A count per thing, as bars on their side: a snapshot of the filtered
 * range, not a time series. */
function BreakdownWidget({
  bars,
  empty,
  ...card
}: Omit<WidgetCardProps, 'children' | 'empty'> & {
  bars: BarBreakdownDatum[]
  empty: { title: string; message: string }
}) {
  return (
    <WidgetCard {...card} empty={bars.length === 0 && empty}>
      <BarBreakdown
        data={bars}
        layout="vertical"
        formatValue={formatCompactNumber}
      />
      <ChartNumbers
        label={card.title}
        rows={barNumbers(bars, formatCompactNumber)}
      />
    </WidgetCard>
  )
}

/** Current record totals by schema, summed across collections unless the
 * filter bar narrows it to one. */
export function RecordCountsWidget({ filters }: Props) {
  const query = useRecordCounts(filters)
  return (
    <BreakdownWidget
      title="Records by schema"
      description="Current record totals, by schema"
      viewRunsTo="/schemas"
      viewRunsLabel="View schemas"
      query={query}
      bars={sumRecordCountsBySchema(query.data?.items ?? [])}
      empty={{
        title: 'No records yet',
        message: 'Record totals will chart here once records exist.',
      }}
    />
  )
}

/** Failed step executions by step: which one fails most. */
export function StepFailuresWidget({ filters }: Props) {
  const query = useStepFailureCounts(filters)
  return (
    <BreakdownWidget
      title="Failures by step"
      description="Failed step executions, this range"
      viewRunsTo="/runs?status=failed"
      viewRunsLabel="View failed runs"
      query={query}
      bars={sumFailuresByStep(query.data?.items ?? [])}
      empty={{
        title: 'No failures',
        message: 'No step executions failed in this range.',
      }}
    />
  )
}

/** Audit events by what they were about (record, schema, field, collection). */
export function AuditEntityBreakdownWidget({ filters }: Props) {
  const query = useAuditEventCounts(filters)
  return (
    <BreakdownWidget
      title="Activity by entity type"
      description="What's changing most, this range"
      query={query}
      bars={sumAuditByEntityType(query.data?.items ?? [])}
      empty={{
        title: 'No activity yet',
        message:
          'Entity-type breakdown will chart here once records, schemas, or datasets change in this range.',
      }}
    />
  )
}

const TRIGGER_LABELS: Record<string, string> = {
  record_created: 'Record created',
  record_updated: 'Record updated',
  schedule: 'Schedule',
  workflow_finished: 'Another workflow finished',
  manual: 'Manual',
}

/** Runs by what started them. */
export function TriggerBreakdownWidget({ filters }: Props) {
  const query = useJobTriggerBreakdown(filters)
  const bars = (query.data?.items ?? [])
    .filter((item) => item.count > 0)
    .map((item) => ({
      label: TRIGGER_LABELS[item.trigger] ?? item.trigger,
      value: item.count,
    }))
  return (
    <BreakdownWidget
      title="Runs by trigger"
      description="How runs were started, this range"
      viewRunsTo="/runs"
      query={query}
      bars={bars}
      empty={{
        title: 'No runs yet',
        message:
          'Trigger breakdown will chart here once workflows run in this range.',
      }}
    />
  )
}
