/** The records a person is reviewing, in order, kept for the browser tab so the
 * record pages can show where they are in it (the stepper) and settled ones stay
 * on the list after they have nothing left to settle. */

import { projectKey } from './host'
import { keep, keptJson } from './kept'

const key = () => projectKey('civex.syncReview')

export interface ReviewStep {
  id: string
  name: string
}

export function readReview(): ReviewStep[] | null {
  const steps = keptJson<unknown>(key(), null, 'sessionStorage')
  return Array.isArray(steps) &&
    steps.every((s) => s && typeof s.id === 'string')
    ? (steps as ReviewStep[])
    : null
}

export const saveReview = (steps: ReviewStep[]) =>
  keep(key(), JSON.stringify(steps), 'sessionStorage')

export const endReview = () => keep(key(), null, 'sessionStorage')

/** The records that have something to settle, once each, in review order. */
export function stepsFrom(
  conflicts: {
    entity_id: string
    entity_type: string
    record_name: string | null
  }[],
): ReviewStep[] {
  const seen = new Map<string, ReviewStep>()
  for (const c of conflicts)
    if (c.entity_type === 'record' && !seen.has(c.entity_id))
      seen.set(c.entity_id, {
        id: c.entity_id,
        name: c.record_name ?? c.entity_id.slice(0, 8),
      })
  return [...seen.values()]
}
