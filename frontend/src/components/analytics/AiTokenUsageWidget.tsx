import { useMemo, useState } from 'react'
import { useAiTokenUsage } from '../../hooks/useAiTokenUsage'
import type { AnalyticsFiltersState } from '../../utils/analyticsFilters'
import {
  Skeleton,
  ErrorState,
  EmptyState,
  Options,
  Problem,
  SelectField,
} from '../ui'
import { errorMessage } from '../../lib/errors'
import { TimeSeriesChart, type TimeSeriesPoint } from './TimeSeriesChart'
import { StatTile } from './StatTile'
import { ChartNumbers } from './ChartNumbers'
import { formatCompactNumber, timeSeriesNumbers } from './format'

const TOKEN_SERIES = [
  { key: 'input_tokens', label: 'Input tokens' },
  { key: 'output_tokens', label: 'Output tokens' },
]

export interface AiTokenUsageWidgetProps {
  filters: AnalyticsFiltersState
}

/** Token usage over time, split into input vs. output series, with
 * provider/model as a widget-local filter -- unlike the shared filter
 * bar's dimensions (dataset, schema, workflow, ...), provider/model are
 * meaningful only to AI usage data, so they don't belong in the
 * cross-domain filter contract every other analytics endpoint accepts. */
export function AiTokenUsageWidget({ filters }: AiTokenUsageWidgetProps) {
  const [provider, setProvider] = useState<string | null>(null)
  const [model, setModel] = useState<string | null>(null)

  // Unfiltered by provider/model, so the dropdown options stay stable
  // (covering every combination in range) regardless of the current
  // selection. When no filter is picked this is the same query as the one
  // below, so TanStack Query serves both from one cached fetch.
  const optionsQuery = useAiTokenUsage(filters, null, null)
  const usageQuery = useAiTokenUsage(filters, provider, model)

  const { providerOptions, modelOptions } = useMemo(() => {
    const items = optionsQuery.data?.items ?? []
    const providers = new Set<string>()
    const models = new Set<string>()
    for (const item of items) {
      providers.add(item.provider)
      if (!provider || item.provider === provider) models.add(item.model)
    }
    return {
      providerOptions: [...providers].sort(),
      modelOptions: [...models].sort(),
    }
  }, [optionsQuery.data, provider])

  const { points, totalInput, totalOutput } = useMemo(() => {
    const items = usageQuery.data?.items ?? []
    const byBucket = new Map<string, { input: number; output: number }>()
    for (const item of items) {
      const totals = byBucket.get(item.bucket) ?? { input: 0, output: 0 }
      totals.input += item.input_tokens
      totals.output += item.output_tokens
      byBucket.set(item.bucket, totals)
    }
    const sortedEntries = [...byBucket.entries()].sort(([a], [b]) =>
      a.localeCompare(b),
    )
    const sortedPoints: TimeSeriesPoint[] = sortedEntries.map(
      ([bucket, totals]) => ({
        date: bucket,
        input_tokens: totals.input,
        output_tokens: totals.output,
      }),
    )
    const totalInput = sortedEntries.reduce((sum, [, t]) => sum + t.input, 0)
    const totalOutput = sortedEntries.reduce((sum, [, t]) => sum + t.output, 0)
    return { points: sortedPoints, totalInput, totalOutput }
  }, [usageQuery.data])

  function handleProviderChange(next: string | null) {
    setProvider(next)
    setModel(null)
  }

  return (
    <div className="flex flex-col gap-4 rounded-lg border border-border bg-canvas p-4">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h3 className="text-sm font-semibold text-fg">AI token usage</h3>
          <p className="text-xs text-fg-subtle">
            Input vs. output tokens over time, from recorded provider calls.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <SelectField
            label="Provider"
            value={provider ?? ''}
            onValue={(v) => handleProviderChange(v || null)}
          >
            <option value="">All providers</option>
            <Options of={providerOptions} />
          </SelectField>
          <SelectField
            label="Model"
            value={model ?? ''}
            onValue={(v) => setModel(v || null)}
          >
            <option value="">All models</option>
            <Options of={modelOptions} />
          </SelectField>
        </div>
      </div>

      {usageQuery.isLoading && <Skeleton className="h-60 w-full" />}
      {usageQuery.error &&
        (usageQuery.data ? (
          // A failed refresh: what is drawn stays.
          <Problem of={usageQuery.error} />
        ) : (
          <ErrorState message={errorMessage(usageQuery.error)} />
        ))}
      {usageQuery.data && points.length === 0 && (
        <EmptyState
          title="No AI usage in range"
          message="Adjust the date range or filters to see token usage."
        />
      )}
      {usageQuery.data && points.length > 0 && (
        <>
          <div className="grid grid-cols-2 gap-3 sm:max-w-md">
            <StatTile
              label="Input tokens"
              value={formatCompactNumber(totalInput)}
            />
            <StatTile
              label="Output tokens"
              value={formatCompactNumber(totalOutput)}
            />
          </div>
          <TimeSeriesChart
            data={points}
            series={TOKEN_SERIES}
            formatValue={formatCompactNumber}
          />
          <ChartNumbers
            label="AI token usage"
            rows={timeSeriesNumbers(points, TOKEN_SERIES, formatCompactNumber)}
          />
        </>
      )}
    </div>
  )
}
