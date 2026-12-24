import { countOf } from '../lib/utils'
/** What a run's Save steps saved, together, after its last step (`save` on a
 * trial result, a run and `/runs/{id}/changes`): per kind and field, what was
 * saved and what was already so. */
export interface SaveRow {
  kind: string | null
  collection: string | null
  /** add or update. */
  op: string
  /** Null for adding records. */
  field: string | null
  saved: number
  unchanged: number
}

export interface SaveStage {
  rows: SaveRow[]
  more_rows: number
  saved: number
  unchanged: number
}

/** `x.save`, on any answer that may carry one. */
export const saveOf = (x: unknown): SaveStage | null =>
  (x as { save?: SaveStage | null } | null | undefined)?.save ?? null

/** "Saved 3 changes · 2 unchanged" (a test: "Would save"). */
export function saveLine(stage: SaveStage, trial = false) {
  const n = stage.saved
  const parts = [
    (n > 0 || !stage.unchanged) &&
      `${trial ? 'Would save' : 'Saved'} ${countOf(n, 'change')}`,
    stage.unchanged > 0 && `${stage.unchanged.toLocaleString()} unchanged`,
  ]
  return parts.filter(Boolean).join(' · ')
}
