import {
  Field,
  Button,
  FormGrid,
  FormFooter,
  DateTimeInput,
  Options,
  SelectField,
} from '../ui'
import {
  utcToDatetimeLocal,
  datetimeLocalToUTC,
  isWallTime,
} from '../../utils/dates'
import type {
  AnalyticsBucket,
  AnalyticsFiltersState,
} from '../../utils/analyticsFilters'

export interface AnalyticsFilterOption {
  value: string
  label: string
}

const BUCKET_OPTIONS: AnalyticsFilterOption[] = [
  { value: 'day', label: 'Day' },
  { value: 'week', label: 'Week' },
  { value: 'month', label: 'Month' },
]

type Dimension = (typeof DIMENSIONS)[number][1]

const DIMENSIONS = [
  ['Dataset', 'dataset'],
  ['Schema', 'schema'],
  ['Workflow', 'workflowId'],
  ['Plugin', 'pluginId'],
  ['Status', 'status'],
  ['Trigger', 'trigger'],
  ['Entity type', 'entityType'],
  ['Action', 'action'],
] as const satisfies [string, keyof AnalyticsFiltersState][]

export interface AnalyticsFilterBarProps {
  filters: AnalyticsFiltersState
  onChange: (patch: Partial<AnalyticsFiltersState>) => void
  onReset?: () => void
  /** What each dimension can be narrowed to. */
  options: Partial<Record<Dimension, AnalyticsFilterOption[]>>
}

/** Presentational, page-agnostic filter bar for the analytics dashboard --
 * every dimension it exposes maps 1:1 to the shared `AnalyticsFilters`
 * query-param contract every `/analytics/*` endpoint accepts. It has no
 * opinion on where `filters` comes from or where `onChange` writes to, so
 * it can sit above any combination of widgets: wire it to
 * `useAnalyticsFilters()` for URL-synced state, or to plain component state
 * in a test/storybook context. */
export function AnalyticsFilterBar({
  filters,
  onChange,
  onReset,
  options,
}: AnalyticsFilterBarProps) {
  return (
    <FormGrid className="p-4 border border-border rounded-md bg-canvas-subtle">
      <Field label="From" span={4}>
        <DateTimeInput
          value={utcToDatetimeLocal(filters.start)}
          onChange={(next) =>
            isWallTime(next) && onChange({ start: datetimeLocalToUTC(next) })
          }
        />
      </Field>

      <Field
        label="To"
        span={4}
        // Otherwise every chart just says there is nothing in the range.
        error={filters.end <= filters.start ? 'To is before From.' : undefined}
      >
        <DateTimeInput
          value={utcToDatetimeLocal(filters.end)}
          onChange={(next) =>
            isWallTime(next) && onChange({ end: datetimeLocalToUTC(next) })
          }
        />
      </Field>

      <SelectField
        label="Bucket"
        span={4}
        value={filters.bucket}
        onValue={(v) => onChange({ bucket: v as AnalyticsBucket })}
      >
        <Options of={BUCKET_OPTIONS} />
      </SelectField>

      {DIMENSIONS.map(([label, dimension]) => (
        <SelectField
          key={dimension}
          label={label}
          span={4}
          value={filters[dimension] ?? ''}
          onValue={(v) => onChange({ [dimension]: v || null })}
        >
          <option value="">All</option>
          <Options of={options[dimension] ?? []} />
        </SelectField>
      ))}

      {onReset && (
        <FormFooter>
          <Button size="sm" onClick={onReset}>
            Reset filters
          </Button>
        </FormFooter>
      )}
    </FormGrid>
  )
}
