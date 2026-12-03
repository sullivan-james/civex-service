/** A run's save, its own stage after the steps (`save` on a trial result,
 * a run and `/runs/{id}/changes`): per kind and field, what was saved, not
 * allowed by the workflow's Permissions (and why) and already so. */
export interface SaveRow {
  kind: string | null
  collection: string | null
  /** add, update, delete, add_files or remove_files. */
  op: string
  /** Null for adding and deleting records. */
  field: string | null
  saved: number
  not_allowed: number
  unchanged: number
  /** "Selection: can't edit". */
  reason: string | null
}

export interface SaveStage {
  rows: SaveRow[]
  more_rows: number
  saved: number
  not_allowed: number
  unchanged: number
}

/** `x.save`, on any answer that may carry one. */
export const saveOf = (x: unknown): SaveStage | null =>
  (x as { save?: SaveStage | null } | null | undefined)?.save ?? null

const plural = (n: number, one: string) =>
  `${n.toLocaleString()} ${one}${n === 1 ? '' : 's'}`

/** "Saved 3 changes · 56 not allowed · 2 unchanged" (a test: "Would save"). */
export function saveLine(stage: SaveStage, trial = false) {
  const parts = [
    stage.saved > 0 || (!stage.not_allowed && !stage.unchanged)
      ? `${trial ? 'Would save' : 'Saved'} ${plural(stage.saved, 'change')}`
      : null,
    stage.not_allowed > 0 &&
      `${stage.not_allowed.toLocaleString()} not allowed`,
    stage.unchanged > 0 && `${stage.unchanged.toLocaleString()} unchanged`,
  ]
  return parts.filter(Boolean).join(' · ')
}
