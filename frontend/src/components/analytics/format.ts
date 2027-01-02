import { formatDate, formatInstantDate } from '../../utils/dates'

/** Formats a duration given in seconds as a compact human string, e.g. for
 * axis ticks and tooltips on DurationHistogram. */
export function formatDurationSeconds(seconds: number): string {
  if (seconds < 1) return `${Math.round(seconds * 1000)}ms`
  if (seconds < 60) return `${seconds.toFixed(seconds < 10 ? 1 : 0)}s`
  if (seconds < 3600) return `${(seconds / 60).toFixed(1)}m`
  return `${(seconds / 3600).toFixed(1)}h`
}

/** Formats a count as a compact number, e.g. 12_400 -> "12.4k", for axis
 * ticks where full-precision numbers would crowd the chart. */
export function formatCompactNumber(value: number): string {
  const abs = Math.abs(value)
  if (abs < 1000) return String(value)
  if (abs < 1_000_000) return `${(value / 1000).toFixed(abs < 10_000 ? 1 : 0)}k`
  return `${(value / 1_000_000).toFixed(1)}M`
}

const BYTE_UNITS = ['B', 'KB', 'MB', 'GB', 'TB', 'PB']

/** Formats a byte count as a compact human string, e.g. 1_500_000 ->
 * "1.4 MB", for storage stat tiles. */
export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  let value = bytes
  let unitIndex = 0
  while (value >= 1024 && unitIndex < BYTE_UNITS.length - 1) {
    value /= 1024
    unitIndex++
  }
  return `${value.toFixed(value < 10 ? 1 : 0)} ${BYTE_UNITS[unitIndex]}`
}

/** A time bucket's start (a day, `2024-06-14`, or an instant) as a date in
 * the chosen pattern, for the time axis and its tooltip. */
export function formatBucketLabel(value: string): string {
  if (/^\d{4}(-\d{2}){0,2}$/.test(value)) return formatDate(value)
  return formatInstantDate(value) || value
}

/** One line per bar, for `ChartNumbers`: "Sample: 1.2k". */
export function barNumbers(
  bars: { label: string; value: number }[],
  formatValue: (value: number) => string = String,
): string[] {
  return bars.map((b) => `${b.label}: ${formatValue(b.value)}`)
}

/** One line per date, for `ChartNumbers`: "14 Jun 2024: Create 3, Update 4".
 * A series with no value at a date (a gap in its line) is left out. */
export function timeSeriesNumbers(
  points: Record<string, number | string | null>[],
  series: { key: string; label: string }[],
  formatValue: (value: number) => string = String,
): string[] {
  return points.map((point) => {
    const values = series.flatMap((s) => {
      const v = point[s.key]
      return typeof v === 'number' ? [`${s.label} ${formatValue(v)}`] : []
    })
    return `${formatBucketLabel(String(point.date))}: ${values.join(', ') || 'nothing'}`
  })
}
