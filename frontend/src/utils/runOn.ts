import type { RecordSelection } from '../api/records'

/** What the explorer hands the Run on… page: the records it chose and how
 * many that is. */
export interface RunOnState {
  selection: RecordSelection
  count: number
}

/** "1 record", "214 records". */
export function recordsText(n: number): string {
  return `${n.toLocaleString()} ${n === 1 ? 'record' : 'records'}`
}

/** Record ids typed or pasted, one per line or separated by commas or spaces. */
export function parseIds(text: string): string[] {
  return [...new Set(text.split(/[\s,]+/).filter(Boolean))]
}

export function runOnHref(stem: string): string {
  return `/workflows/${encodeURIComponent(stem)}/run`
}
